"""
scheduler/portfolio_monitor.py — Bharat Intelligence Portfolio Monitor
=======================================================================
Runs in two modes:
  1. Called by orchestrator.py after every daily analysis cycle
  2. Standalone APScheduler job every 2 hours during market hours (09:00–15:30 IST)

Per-holding logic
─────────────────
  • Fetch current price via yfinance; update portfolio_holdings.current_price
  • CRITICAL DANGER detection  → severity='CRITICAL', alert_type='CRITICAL_DANGER'
      Trigger:  the holding's live HOLDING_REVIEW rec (06:00 pipeline) has
                danger_drop_pct >= 55 AND danger_confidence >= 65
                (thresholds: data/decision_config.py CRITICAL_DANGER_*;
                 the portfolio_holdings.danger_* columns are NOT read — nothing writes them)
      Also check: FII sold > ₹500 Cr in last 5 sessions
                  AND regulatory/negative news detected in RSS headlines
  • STOPLOSS_PROXIMITY alert    → severity='DANGER',  <10% above stoploss_price
  • TARGET_PROXIMITY alert      → severity='INFO',    <12% below target_price
  • REC_MILESTONE alert         → severity='INFO',    holding gained >15% vs avg_buy
  • STALE_PRICE alert           → severity='DANGER',  no fresh price in this run nor in
                                  any run of the last trading session (_check_stale_prices)

De-duplication
──────────────
  An alert is suppressed if an unresolved alert of the same
  (holding_id, alert_type) already exists in the last 24 hours.

Telegram
────────
  CRITICAL alerts are sent immediately via Telegram Bot API.
  Set TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID in .env.

Usage
─────
  python scheduler/portfolio_monitor.py              # start 2h IST scheduler
  python scheduler/portfolio_monitor.py --run-now    # run once immediately
  python scheduler/portfolio_monitor.py --run-now --dry   # no DB/Telegram writes
"""

from __future__ import annotations

import argparse
import logging
import math
import os
import sys
import time
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import NamedTuple, Optional
from zoneinfo import ZoneInfo

import requests
import yfinance as yf
from dotenv import load_dotenv

load_dotenv()

# ── Project root on sys.path ──────────────────────────────────────────────────
_ROOT = Path(__file__).resolve().parent.parent
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s — %(message)s",
)
log = logging.getLogger("portfolio_monitor")

# ── Thresholds ────────────────────────────────────────────────────────────────
from data.decision_config import (  # noqa: E402  (single home of these thresholds)
    CRITICAL_DANGER_CONF as _CRITICAL_DANGER_CONF,
    CRITICAL_DANGER_DROP_PCT as _CRITICAL_DANGER_DROP_PCT,
)
_FII_SELL_THRESHOLD_CR      = -500.0 # net FII < -500 Cr over 5 sessions
_STOPLOSS_PROXIMITY_PCT     = 10.0   # price within 10% above stoploss
_TARGET_PROXIMITY_PCT       = 12.0   # price within 12% below target
_MILESTONE_GAIN_PCT         = 15.0   # holding gained >15% vs avg_buy
_DEDUP_WINDOW_HOURS         = 24     # suppress duplicate alert within this window

# ── Concentration thresholds ──────────────────────────────────────────────────
_SECTOR_CONC_THRESHOLD  = 40.0   # % — alert when one sector > this share of portfolio
_MACRO_CLUSTER_MIN      = 3      # alert when this many holdings share macro sensitivity

# ── Correlation thresholds (P3-B) ─────────────────────────────────────────────
_CORR_THRESHOLD      = 0.75   # Pearson r — pairs above this are "highly correlated"
_CORR_MIN_PAIRS      = 2      # minimum qualifying pairs to fire CORR_CLUSTER alert
_CORR_LOOKBACK_DAYS  = 60     # days of price history used for correlation
_CORR_MIN_OVERLAP    = 20     # minimum overlapping data-points required per pair
_CORR_DEDUP_HOURS    = 168    # 7-day dedup window (correlation changes slowly)

# ── Stale price (WP-041) ──────────────────────────────────────────────────────
_IST              = ZoneInfo("Asia/Kolkata")
_STALE_MIN_RUNS   = 2     # runs of the last session that must have checked the holding

# ── Market hours (IST, 24h) ───────────────────────────────────────────────────
_MARKET_OPEN_H  = 9
_MARKET_OPEN_M  = 0
_MARKET_CLOSE_H = 15
_MARKET_CLOSE_M = 30


# ─────────────────────────────────────────────────────────────────────────────
# Supabase helper
# ─────────────────────────────────────────────────────────────────────────────

def _supabase():
    """Return a live Supabase client, or None if credentials are absent."""
    url = os.getenv("SUPABASE_URL", "")
    key = os.getenv("SUPABASE_SERVICE_KEY", "")
    if not url or not key:
        return None
    try:
        from supabase import create_client
        return create_client(url, key)
    except Exception as exc:
        log.warning("Supabase connect failed: %s", exc)
        return None


# ─────────────────────────────────────────────────────────────────────────────
# Price fetching
# ─────────────────────────────────────────────────────────────────────────────

class Quote(NamedTuple):
    price:    Optional[float]
    source:   str                 # "nse_mcp" | "yfinance" | "none"
    bar_date: Optional[date]      # session of the yfinance bar; None when undated


def _bar_date(ts) -> Optional[date]:
    """IST session date of a yfinance index entry (None if it is not a timestamp)."""
    if not hasattr(ts, "date"):
        return None
    return (ts.tz_convert(_IST) if getattr(ts, "tzinfo", None) else ts).date()


def _quote_symbol(symbol: str) -> Quote:
    """
    Latest price: NSE's own quote (NSE MCP) when it answers, else yfinance;
    a > 1 % gap between them is recorded in the run's source health
    (data/nse_mcp.checked_price). price None on failure.
    """
    from data.symbol_map import is_excluded
    if is_excluded(symbol):
        return Quote(None, "none", None)
    from data.nse_mcp import checked_price
    yf_price, bar = _fetch_yf_quote(symbol)
    price, source = checked_price(symbol, yf_price)
    return Quote(price, source, bar if source == "yfinance" else None)


def _quote_holding(holding: dict, nifty_bar: Optional[date]) -> Quote:
    """
    Price a holding by its symbol; only when that returns nothing, by its stored
    yf_symbol (if that is a different ticker). The second price is used only when
    it is fresh: an old one would replace a newer stored price in the stop check.
    """
    from data.symbol_map import resolve_yf
    symbol = holding["symbol"]
    quote  = _quote_symbol(symbol)
    alt    = holding.get("yf_symbol")
    if quote.price is None and alt and resolve_yf(alt) != resolve_yf(symbol):
        alt_quote = _quote_symbol(alt)
        if _is_fresh(alt_quote, nifty_bar):
            log.warning("[%s] priced by its yf_symbol %s — the symbol itself returned no price",
                        symbol, alt)
            return alt_quote
        if alt_quote.price is not None:
            log.warning("[%s] price from its yf_symbol %s ignored — not known to be current (bar %s)",
                        symbol, alt, alt_quote.bar_date)
    return quote


def _is_fresh(quote: Quote, nifty_bar: Optional[date]) -> Optional[bool]:
    """
    True  — NSE answered, or the yfinance bar is from the Nifty's latest session.
    False — no price, an older bar, or an undated one (info-dict fallback).
    None  — cannot tell: the Nifty lookup failed. Never counted as unpriced, so a
            Yahoo outage leaves no evidence against a holding.
    """
    if quote.source == "nse_mcp":
        return True
    if nifty_bar is None:
        return None
    return quote.price is not None and quote.bar_date is not None and quote.bar_date >= nifty_bar


def _nifty_sessions() -> list[date]:
    """
    Dates of the last ~5 sessions that have a Nifty 50 close, oldest first.
    Raises when the lookup fails or comes back empty. NaN bars (yfinance's
    placeholder for a session not traded yet) are not sessions.
    """
    from data.fetchers import yf_fetch_with_retry
    hist = yf_fetch_with_retry(yf.Ticker("^NSEI").history, period="5d")
    days = sorted({d for d in map(_bar_date, hist["Close"].dropna().index) if d}) if not hist.empty else []
    if not days:
        raise RuntimeError("no Nifty 50 bars returned")
    return days


def _fetch_yf_quote(symbol: str) -> tuple[Optional[float], Optional[date]]:
    """
    (latest close, its session date) via yfinance: 5-day history, then the info
    dict, whose price has no date. (None, None) on failure.
    """
    try:
        from data.symbol_map import resolve_yf, is_excluded  # noqa: E402
        if is_excluded(symbol):
            return None, None
        resolved = resolve_yf(symbol)
        if not resolved:
            return None, None
        from data.fetchers import yf_fetch_with_retry
        ticker = yf.Ticker(resolved)
        hist   = yf_fetch_with_retry(ticker.history, period="5d")
        # yfinance appends the new session's bar with a NaN Close before it
        # trades (see data/fetchers.get_ohlcv); taking iloc[-1] blindly
        # returned NaN for every holding outside market hours.
        closes = hist["Close"].dropna() if not hist.empty else hist
        if len(closes):
            return round(float(closes.iloc[-1]), 2), _bar_date(closes.index[-1])
        # Fallback: info dict
        info  = yf_fetch_with_retry(lambda: ticker.info)
        price = info.get("regularMarketPrice") or info.get("previousClose")
        price = float(price) if price else None
        return (round(price, 2) if price is not None and math.isfinite(price) else None), None
    except Exception as exc:
        log.warning("Price fetch failed for %s: %s", symbol, exc)
        return None, None


# ─────────────────────────────────────────────────────────────────────────────
# Concentration helpers (P2-C)
# ─────────────────────────────────────────────────────────────────────────────

# Maps a macro sensitivity category → list of sector keywords (lowercase).
# Order matters: first matching category wins.
_MACRO_SENSITIVITY_MAP: dict[str, list[str]] = {
    "Rate-Sensitive":   [
        "banking", "bank", "financial services", "nbfc", "real estate",
        "realty", "housing", "auto", "automobile", "vehicle",
    ],
    "USD-Sensitive":    [
        "it", "information technology", "software", "tech", "pharma",
        "pharmaceutical", "healthcare", "health care", "export",
    ],
    "Domestic Demand":  [
        "fmcg", "consumer", "retail", "food", "beverage", "tobacco",
        "staple", "discretionary", "apparel",
    ],
    "Commodity-Linked": [
        "metal", "mining", "steel", "aluminium", "oil", "gas", "energy",
        "material", "chemical", "fertiliser", "fertilizer",
    ],
    "Infra / Capex":    [
        "infrastructure", "infra", "construction", "power", "utility",
        "utilities", "defence", "defense", "capital goods", "engineering",
    ],
}


def _get_macro_sensitivity(sector: str) -> str:
    """
    Map a sector string to a macro sensitivity category.

    Returns one of the _MACRO_SENSITIVITY_MAP keys, or "Other" when the
    sector is missing / doesn't match any known category.

    Uses word-boundary regex matching so short keywords like "it" don't
    false-positively match as substrings of longer words (e.g. "cap**it**al").

    >>> _get_macro_sensitivity("Banking")
    'Rate-Sensitive'
    >>> _get_macro_sensitivity("Information Technology")
    'USD-Sensitive'
    >>> _get_macro_sensitivity("Capital Goods")
    'Infra / Capex'
    >>> _get_macro_sensitivity("")
    'Other'
    """
    import re as _re
    if not sector:
        return "Other"
    s = sector.strip().lower()
    for category, keywords in _MACRO_SENSITIVITY_MAP.items():
        if any(_re.search(r"\b" + _re.escape(kw) + r"\b", s) for kw in keywords):
            return category
    return "Other"


def _portfolio_alert_exists(
    client,
    alert_type: str,
    symbol:     str,
    window_hours: int = _DEDUP_WINDOW_HOURS,
) -> bool:
    """
    Deduplication check for portfolio-level (non-holding-specific) alerts.
    Checks by alert_type + symbol instead of holding_id + alert_type so that
    SECTOR_CONCENTRATION alerts for *different* sectors are independent.

    Returns True if a matching unresolved alert exists in the last window_hours.
    Returns False on any DB error (fail-open: let the alert through).
    """
    try:
        since = (
            datetime.now(timezone.utc) - timedelta(hours=window_hours)
        ).isoformat()
        resp = (
            client.table("portfolio_alerts")
            .select("id")
            .eq("alert_type", alert_type)
            .eq("symbol",     symbol)
            .eq("resolved",   False)
            .gte("created_at", since)
            .limit(1)
            .execute()
        )
        return bool(resp.data)
    except Exception as exc:
        log.warning("Portfolio alert dedup check failed: %s", exc)
        return False


def _check_concentration(
    holdings: list[dict],
    client,
    dry_run: bool = False,
) -> list[str]:
    """
    Analyse portfolio-level concentration risk across all open holdings.

    Checks
    ------
    1. Sector concentration   — any sector > 40% of total portfolio value
                                (WARNING: SECTOR_CONCENTRATION)
    2. Macro sensitivity cluster — 3+ holdings share the same macro sensitivity
                                   category (WARNING: MACRO_CLUSTER)

    Parameters
    ----------
    holdings : list of portfolio_holdings rows (already enriched with fresh
               current_price values from _analyse_holding, where available)
    client   : Supabase client (may be None in dry_run with no DB)
    dry_run  : when True, prints alerts instead of inserting

    Returns
    -------
    list of alert_type strings that were created (or "would create" in dry_run)
    """
    alerts_created: list[str] = []

    if not holdings or len(holdings) < 2:
        # Concentration risk needs at least 2 holdings to be meaningful
        return alerts_created

    # ── Build per-holding value map ───────────────────────────────────────────
    # value = current_price × qty;  fall back to avg_buy × qty if price missing
    enriched: list[dict] = []
    for h in holdings:
        qty   = float(h.get("qty")   or 0)
        if qty <= 0:
            continue
        price = float(h.get("current_price") or 0) or float(h.get("avg_buy") or 0)
        if price <= 0:
            continue
        sector = (h.get("sector") or "Other").strip() or "Other"
        enriched.append({
            "symbol": h.get("symbol", "?"),
            "sector": sector,
            "value":  round(qty * price, 2),
            "macro":  _get_macro_sensitivity(sector),
        })

    if len(enriched) < 2:
        # After filtering zero-qty / zero-price holdings, fewer than 2 valid
        # holdings remain — concentration risk is not meaningful.
        return alerts_created

    total_value = sum(e["value"] for e in enriched)
    if total_value <= 0:
        return alerts_created

    # ── 1. Sector concentration ───────────────────────────────────────────────
    sector_value:    dict[str, float]      = {}
    sector_symbols:  dict[str, list[str]]  = {}
    for e in enriched:
        s = e["sector"]
        sector_value[s]   = sector_value.get(s, 0.0) + e["value"]
        sector_symbols.setdefault(s, []).append(e["symbol"])

    for sector, sv in sorted(sector_value.items(), key=lambda x: -x[1]):
        if sector == "Other":
            # Skip uncategorised holdings — "Other" is a catch-all and should
            # not trigger a concentration alert on its own.
            continue
        pct = sv / total_value * 100
        if pct <= _SECTOR_CONC_THRESHOLD:
            continue
        symbols_str = ", ".join(sector_symbols[sector])
        if client and _portfolio_alert_exists(client, "SECTOR_CONCENTRATION", sector):
            log.info(
                "SECTOR_CONCENTRATION (%s %.1f%%) already open — suppressed (dedup)",
                sector, pct,
            )
            continue
        alert_id = _create_alert(
            client,
            holding_id = None,        # portfolio-level — no specific holding
            symbol     = sector,
            severity   = "WARNING",
            alert_type = "SECTOR_CONCENTRATION",
            title      = (
                f"Sector concentration: {sector} is {pct:.1f}% of portfolio"
            ),
            detail     = (
                f"Holdings in {sector}: {symbols_str}. "
                f"Portfolio value: ₹{total_value/1e5:.1f}L  "
                f"Sector value: ₹{sv/1e5:.1f}L  "
                f"Threshold: {_SECTOR_CONC_THRESHOLD:.0f}%. "
                f"Consider diversifying to reduce single-sector risk."
            ),
            dry_run    = dry_run,
        )
        if alert_id:
            alerts_created.append("SECTOR_CONCENTRATION")
            log.warning(
                "SECTOR_CONCENTRATION: %s = %.1f%% of portfolio (holdings: %s)",
                sector, pct, symbols_str,
            )

    # ── 2. Macro sensitivity cluster ──────────────────────────────────────────
    macro_symbols: dict[str, list[str]] = {}
    macro_value:   dict[str, float]     = {}
    for e in enriched:
        cat = e["macro"]
        if cat == "Other":
            continue
        macro_symbols.setdefault(cat, []).append(e["symbol"])
        macro_value[cat] = macro_value.get(cat, 0.0) + e["value"]

    for category, sym_list in sorted(macro_symbols.items(), key=lambda x: -len(x[1])):
        if len(sym_list) < _MACRO_CLUSTER_MIN:
            continue
        cat_pct     = macro_value[category] / total_value * 100
        symbols_str = ", ".join(sym_list)
        if client and _portfolio_alert_exists(client, "MACRO_CLUSTER", category):
            log.info(
                "MACRO_CLUSTER (%s, %d holdings) already open — suppressed (dedup)",
                category, len(sym_list),
            )
            continue
        alert_id = _create_alert(
            client,
            holding_id = None,
            symbol     = category,
            severity   = "WARNING",
            alert_type = "MACRO_CLUSTER",
            title      = (
                f"Macro cluster: {len(sym_list)} holdings are "
                f"{category} ({cat_pct:.1f}% of portfolio)"
            ),
            detail     = (
                f"Holdings: {symbols_str}. "
                f"All are correlated to the same macro factor ({category}). "
                f"A single macro shock (rate change, currency move, commodity swing) "
                f"could impact all simultaneously."
            ),
            dry_run    = dry_run,
        )
        if alert_id:
            alerts_created.append("MACRO_CLUSTER")
            log.warning(
                "MACRO_CLUSTER: %d %s holdings = %.1f%% portfolio (symbols: %s)",
                len(sym_list), category, cat_pct, symbols_str,
            )

    return alerts_created


# ─────────────────────────────────────────────────────────────────────────────
# P3-B: Correlation-aware portfolio alerts
# ─────────────────────────────────────────────────────────────────────────────

def _compute_correlation_pairs(
    holdings: list[dict],
) -> list[tuple[str, str, float]]:
    """
    Download 60-day daily closing prices for all eligible holdings in one
    batched yfinance call and return pairwise Pearson correlations that
    exceed _CORR_THRESHOLD.

    Parameters
    ----------
    holdings : list of holding dicts with keys 'symbol' and 'yf_symbol'

    Returns
    -------
    List of (symbol_a, symbol_b, correlation) tuples, sorted by correlation desc.
    Empty list on any failure or when fewer than 2 eligible symbols exist.
    """
    import pandas as pd

    # Only holdings that have a resolved yf_symbol and positive qty
    eligible = [
        h for h in holdings
        if h.get("yf_symbol") and float(h.get("qty") or 0) > 0
    ]
    if len(eligible) < 2:
        return []

    yf_syms    = [h["yf_symbol"] for h in eligible]
    disp_names = {h["yf_symbol"]: h["symbol"] for h in eligible}

    try:
        raw = yf.download(
            yf_syms,
            period=f"{_CORR_LOOKBACK_DAYS}d",
            auto_adjust=True,
        )
        if raw.empty:
            return []

        # Flatten MultiIndex → plain symbol columns
        if isinstance(raw.columns, pd.MultiIndex):
            closes = raw["Close"] if "Close" in raw.columns.get_level_values(0) else raw
        else:
            closes = raw[["Close"]] if "Close" in raw.columns else raw

        # Single-symbol download returns a Series — wrap it
        if isinstance(closes, pd.Series):
            closes = closes.to_frame(name=yf_syms[0])

        returns = closes.pct_change().dropna(how="all")

    except Exception as exc:
        log.warning("Correlation: price download failed: %s", exc)
        return []

    pairs: list[tuple[str, str, float]] = []
    syms_in_data = [s for s in yf_syms if s in returns.columns]

    for i, sym_a in enumerate(syms_in_data):
        for sym_b in syms_in_data[i + 1:]:
            paired = returns[[sym_a, sym_b]].dropna()
            if len(paired) < _CORR_MIN_OVERLAP:
                continue
            corr = float(paired.corr().iloc[0, 1])
            if not (corr == corr):      # NaN guard
                continue
            if corr >= _CORR_THRESHOLD:
                pairs.append((
                    disp_names.get(sym_a, sym_a),
                    disp_names.get(sym_b, sym_b),
                    round(corr, 3),
                ))

    pairs.sort(key=lambda x: -x[2])
    return pairs


def _check_correlation(
    holdings: list[dict],
    client,
    dry_run: bool = False,
) -> list[str]:
    """
    Detect highly correlated holding pairs and fire a CORR_CLUSTER alert.

    A CORR_CLUSTER alert fires when ≥ _CORR_MIN_PAIRS holding pairs share a
    60-day Pearson return correlation > _CORR_THRESHOLD (default 0.75).

    High correlation means the holdings tend to rise and fall together —
    providing less real diversification than the number of positions implies.

    Dedup window: 7 days (_CORR_DEDUP_HOURS) — correlation changes slowly so
    re-alerting daily would be noise.

    Returns list of alert_type strings created (max 1 element: "CORR_CLUSTER").
    """
    alerts_created: list[str] = []

    # Need at least 3 holdings to have ≥ 2 meaningful pairs
    eligible = [
        h for h in holdings
        if h.get("yf_symbol") and float(h.get("qty") or 0) > 0
    ]
    if len(eligible) < 3:
        return alerts_created

    pairs = _compute_correlation_pairs(eligible)

    if len(pairs) < _CORR_MIN_PAIRS:
        log.debug(
            "CORR_CLUSTER: only %d pair(s) above %.2f threshold — no alert",
            len(pairs), _CORR_THRESHOLD,
        )
        return alerts_created

    # Dedup: one CORR_CLUSTER alert per 7-day window (portfolio-level)
    if client and _portfolio_alert_exists(
        client, "CORR_CLUSTER", "PORTFOLIO", window_hours=_CORR_DEDUP_HOURS
    ):
        log.debug("CORR_CLUSTER already open (7-day dedup) — suppressed")
        return alerts_created

    # Build human-readable pair summary (show top 5 pairs)
    top_pairs = pairs[:5]
    pair_str = "  |  ".join(
        f"{a} & {b} (r={c:.2f})" for a, b, c in top_pairs
    )
    overflow = f" (+{len(pairs) - 5} more)" if len(pairs) > 5 else ""

    title  = f"Correlated holdings: {len(pairs)} pair(s) move together (r>{_CORR_THRESHOLD})"
    detail = (
        f"{len(pairs)} holding pair(s) show 60-day return correlation above "
        f"{_CORR_THRESHOLD:.0%}: {pair_str}{overflow}. "
        f"These positions amplify each other on large market moves — "
        f"portfolio diversification is lower than the number of holdings implies. "
        f"Consider trimming one leg of the most-correlated pairs."
    )

    if dry_run:
        print(f"\n  [DRY RUN] CORR_CLUSTER alert:")
        print(f"    {title}")
        print(f"    {detail[:120]}...")
    elif client:
        try:
            client.table("portfolio_alerts").insert({
                "severity":   "WARNING",
                "alert_type": "CORR_CLUSTER",
                "title":      title,
                "detail":     detail,
                "symbol":     "PORTFOLIO",
                "holding_id": None,
                "resolved":   False,
            }).execute()
            alerts_created.append("CORR_CLUSTER")
            log.warning(
                "CORR_CLUSTER: %d pair(s) above r=%.2f threshold. Top pair: %s & %s (r=%.3f)",
                len(pairs), _CORR_THRESHOLD,
                pairs[0][0], pairs[0][1], pairs[0][2],
            )
        except Exception as exc:
            log.error("CORR_CLUSTER insert failed: %s", exc)

    return alerts_created


# ─────────────────────────────────────────────────────────────────────────────
# FII & news helpers for CRITICAL DANGER secondary conditions
# ─────────────────────────────────────────────────────────────────────────────

def _fii_net_5session(client) -> float:
    """
    Return the sum of FII net flow over the last 5 trading sessions
    from the institutional_flows table. Returns 0.0 on any failure.
    """
    try:
        resp = (
            client.table("institutional_flows")
            .select("fii_net")
            .order("session_date", desc=True)
            .limit(5)
            .execute()
        )
        rows = resp.data or []
        return sum(float(r.get("fii_net") or 0) for r in rows)
    except Exception as exc:
        log.warning("FII 5-session fetch failed: %s", exc)
        return 0.0


def _has_negative_news(symbol: str) -> bool:
    """
    Return True if RSS headlines for this symbol contain regulatory /
    negative sentiment keywords in the last 48 hours.
    """
    _NEGATIVE_KEYWORDS = [
        "sebi", "ed probe", "enforcement", "fraud", "scam", "default",
        "ban", "suspension", "penalty", "fine", "raid", "investigation",
        "insolvency", "nclt", "downgrade", "delist", "blow", "crisis",
    ]
    try:
        from data.fetchers import get_rss_headlines  # noqa: E402
        headlines = get_rss_headlines(symbol) or []
        for h in headlines:
            title = (h.get("title") or "").lower()
            if any(kw in title for kw in _NEGATIVE_KEYWORDS):
                return True
    except Exception as exc:
        log.warning("News check failed for %s: %s", symbol, exc)
    return False


# ─────────────────────────────────────────────────────────────────────────────
# Alert de-duplication
# ─────────────────────────────────────────────────────────────────────────────

def _alert_exists(
    client,
    holding_id: str,
    alert_type: str,
    window_hours: int = _DEDUP_WINDOW_HOURS,
    symbol: str = "",
) -> bool:
    """
    Return True if an unresolved alert of this (holding_id, alert_type)
    was already created in the last `window_hours` hours.
    Also checks by symbol + alert_type as a belt-and-suspenders guard so that
    schema mismatches on holding_id never cause duplicate alerts.
    """
    try:
        since = (
            datetime.now(timezone.utc) - timedelta(hours=window_hours)
        ).isoformat()
        # Primary check: holding_id + alert_type
        resp = (
            client.table("portfolio_alerts")
            .select("id")
            .eq("holding_id", holding_id)
            .eq("alert_type", alert_type)
            .eq("resolved", False)
            .gte("created_at", since)
            .limit(1)
            .execute()
        )
        if bool(resp.data):
            return True
        # Secondary check: symbol + alert_type (catches duplicates from older rows
        # where holding_id was not reliably stored)
        if symbol:
            resp2 = (
                client.table("portfolio_alerts")
                .select("id")
                .eq("symbol", symbol)
                .eq("alert_type", alert_type)
                .eq("resolved", False)
                .gte("created_at", since)
                .limit(1)
                .execute()
            )
            return bool(resp2.data)
        return False
    except Exception as exc:
        log.warning("Alert dedup check failed: %s", exc)
        return False  # fail open: let the alert through if we can't check


# ─────────────────────────────────────────────────────────────────────────────
# Alert creation
# ─────────────────────────────────────────────────────────────────────────────

def _create_alert(
    client,
    holding_id: str,
    symbol:     str,
    severity:   str,
    alert_type: str,
    title:      str,
    detail:     str,
    dry_run:    bool = False,
) -> Optional[str]:
    """
    Insert a row into portfolio_alerts. Returns the new alert id, or None.
    In dry_run mode prints the alert and returns a fake id.
    """
    if dry_run:
        tag = {"CRITICAL": "!!", "DANGER": "! ", "WARNING": "* ", "INFO": "  "}.get(severity, "  ")
        print(f"  [{tag}] [{severity}] [{alert_type}] {title}")
        print(f"       {detail}")
        return "dry-run-id"

    try:
        resp = (
            client.table("portfolio_alerts")
            .insert({
                "holding_id": holding_id,
                "symbol":     symbol,
                "severity":   severity,
                "alert_type": alert_type,
                "title":      title,
                "detail":     detail,
                "resolved":   False,
            })
            .execute()
        )
        if resp.data:
            return str(resp.data[0]["id"])
    except Exception as exc:
        log.error("Alert insert failed (%s / %s): %s", symbol, alert_type, exc)
    return None


# ─────────────────────────────────────────────────────────────────────────────
# Telegram notification
# ─────────────────────────────────────────────────────────────────────────────

def _send_telegram(message: str, dry_run: bool = False) -> bool:
    """
    Send a message via Telegram Bot API.
    Requires TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID in environment.
    Returns True on success.
    """
    token   = os.getenv("TELEGRAM_BOT_TOKEN", "")
    chat_id = os.getenv("TELEGRAM_CHAT_ID", "")

    if dry_run:
        print(f"\n  [TELEGRAM DRY RUN]\n{message}\n")
        return True

    if not token or not chat_id:
        log.warning(
            "Telegram not configured — set TELEGRAM_BOT_TOKEN and "
            "TELEGRAM_CHAT_ID in .env to enable critical alerts"
        )
        return False

    try:
        url  = f"https://api.telegram.org/bot{token}/sendMessage"
        resp = requests.post(
            url,
            json={
                "chat_id":    chat_id,
                "text":       message,
                "parse_mode": "HTML",
            },
            timeout=10,
        )
        resp.raise_for_status()
        log.info("Telegram alert sent OK (chat_id=%s)", chat_id)
        return True
    except Exception as exc:
        log.error("Telegram send failed: %s", exc)
        return False


def _build_telegram_message(
    symbol:          str,
    danger_drop_pct: float,
    danger_window:   Optional[int],
    danger_confidence: float,
    trigger_summary: str,
) -> str:
    """Build the critical danger Telegram message in the required format."""
    window_str = f"{danger_window} days" if danger_window else "near term"
    # Plain ASCII for the base; HTML bold tags for Telegram's parse_mode=HTML
    return (
        f"<b>CRITICAL DANGER -- {symbol}</b>\n"
        f"{danger_drop_pct:.1f}% drop predicted in {window_str}\n"
        f"Confidence: {danger_confidence:.0f}%\n\n"
        f"{trigger_summary}\n\n"
        f"Open dashboard for full analysis."
    )


# ─────────────────────────────────────────────────────────────────────────────
# Per-holding analysis
# ─────────────────────────────────────────────────────────────────────────────

def _load_live_reviews(client) -> dict[str, dict]:
    """
    Live HOLDING_REVIEW rows (one per holding, saved by the 06:00 pipeline),
    keyed by canonical ticker. Empty dict on any failure — the danger check then
    sees zeros and stays quiet, which is logged.
    """
    if not client:
        return {}
    from scheduler.decision import KIND_HOLDING_REVIEW, REVIEW_DANGER_COLUMNS, live_reviews_by_ticker
    try:
        rows = (client.table("recommendations")
                .select(REVIEW_DANGER_COLUMNS)
                .eq("metadata->>kind", KIND_HOLDING_REVIEW)
                .gte("valid_till", datetime.now(timezone.utc).date().isoformat())
                .order("created_at", desc=True)
                .execute().data or [])
    except Exception as exc:
        log.warning("Live holding reviews fetch failed — danger check sees no data: %s", exc)
        return {}
    return live_reviews_by_ticker(rows)


def _analyse_holding(
    holding:     dict,
    client,
    fii_5session: float,
    dry_run:     bool = False,
    reviews:     Optional[dict] = None,
    nifty_bar:   Optional[date] = None,
) -> dict:
    """
    Run all alert checks for a single holding.

    `reviews` is _load_live_reviews() output (canonical ticker → live HOLDING_REVIEW
    row); the CRITICAL DANGER check reads its danger values from there.
    `nifty_bar` is the Nifty's latest session (None = lookup failed), see _is_fresh().

    Returns a summary dict:
        {symbol, holding_id, current_price, price_fresh, price_source, pnl_pct,
         alerts_created: list[str]}
    """
    from scheduler.decision import holding_danger, review_for_holding

    holding_id = holding["id"]
    symbol     = holding["symbol"]
    avg_buy    = float(holding.get("avg_buy") or 0)
    stoploss   = float(holding.get("stoploss_price") or 0) or None
    target     = float(holding.get("target_price") or 0) or None

    alerts_created: list[str] = []

    # ── 1. Fetch & update current price ──────────────────────────────────────
    quote = _quote_holding(holding, nifty_bar)
    current_price = quote.price

    if current_price is not None and not dry_run:
        try:
            client.table("portfolio_holdings") \
                .update({"current_price": current_price}) \
                .eq("id", holding_id) \
                .execute()
        except Exception as exc:
            log.warning("[%s] current_price update failed: %s", symbol, exc)

    price = current_price or float(holding.get("current_price") or avg_buy)
    pnl_pct = ((price - avg_buy) / avg_buy * 100) if avg_buy > 0 else 0.0

    log.info(
        "[%s] price=%.2f  avg_buy=%.2f  pnl=%.1f%%",
        symbol, price, avg_buy, pnl_pct,
    )

    # ── 2. Danger values from the holding's live HOLDING_REVIEW ──────────────
    # The 06:00 pipeline saves danger_drop_pct / danger_confidence on each
    # holding's HOLDING_REVIEW row in `recommendations` (WP-021), with the
    # fundamental agent's danger triggers in its metadata. That row is the only
    # source: the portfolio_holdings.danger_* columns are never written by any
    # code (all null in production, 2026-11-30), so reading them — as this did
    # until then — meant the alert below could never fire.
    review = review_for_holding(holding, reviews or {})
    if review is None:
        log.warning("[%s] no live holding review — danger check skipped", symbol)
    danger = holding_danger(review)
    eff_danger_drop = danger["drop_pct"]
    eff_danger_conf = danger["confidence"]
    eff_danger_trig = danger["trigger"] or "Multi-agent danger signal"
    eff_danger_win  = None   # no producer emits a time window

    # ── 3. CRITICAL DANGER alert ─────────────────────────────────────────────
    is_critical = (
        eff_danger_drop >= _CRITICAL_DANGER_DROP_PCT
        and eff_danger_conf >= _CRITICAL_DANGER_CONF
    )

    # Secondary confirmation: FII heavy selling + negative news
    fii_selling_heavy = fii_5session < _FII_SELL_THRESHOLD_CR
    has_neg_news      = _has_negative_news(symbol) if is_critical else False

    # CRITICAL requires primary signal; secondary conditions raise severity further
    # but are not required (defence-in-depth: don't miss critical on FII data lag)
    if is_critical:
        trigger_parts = [eff_danger_trig]
        if fii_selling_heavy:
            trigger_parts.append(
                f"FII net sold Rs {abs(fii_5session):.0f} Cr over last 5 sessions"
            )
        if has_neg_news:
            trigger_parts.append("Negative regulatory/news signals detected")
        trigger_summary = " | ".join(filter(None, trigger_parts))

        if not _alert_exists(client, holding_id, "CRITICAL_DANGER"):
            alert_id = _create_alert(
                client, holding_id, symbol,
                severity   = "CRITICAL",
                alert_type = "CRITICAL_DANGER",
                title      = (
                    f"CRITICAL DANGER: {symbol} — "
                    f"{eff_danger_drop:.0f}% drawdown predicted "
                    f"(confidence {eff_danger_conf:.0f}%)"
                ),
                detail     = trigger_summary,
                dry_run    = dry_run,
            )
            if alert_id:
                alerts_created.append("CRITICAL_DANGER")
                log.warning(
                    "[%s] CRITICAL DANGER alert created — "
                    "drop=%.0f%% conf=%.0f%% fii_heavy=%s neg_news=%s",
                    symbol, eff_danger_drop, eff_danger_conf,
                    fii_selling_heavy, has_neg_news,
                )

                # Telegram — fire immediately, don't wait for daily run
                tg_msg = _build_telegram_message(
                    symbol           = symbol,
                    danger_drop_pct  = eff_danger_drop,
                    danger_window    = eff_danger_win,
                    danger_confidence= eff_danger_conf,
                    trigger_summary  = trigger_summary,
                )
                _send_telegram(tg_msg, dry_run=dry_run)
        else:
            log.info("[%s] CRITICAL_DANGER already open — suppressed (dedup)", symbol)

    # ── 4. STOPLOSS_PROXIMITY alert ───────────────────────────────────────────
    if stoploss and stoploss > 0 and price > 0:
        pct_above_sl = (price - stoploss) / stoploss * 100
        if 0 <= pct_above_sl < _STOPLOSS_PROXIMITY_PCT:
            if not _alert_exists(client, holding_id, "STOPLOSS_PROXIMITY", symbol=symbol):
                alert_id = _create_alert(
                    client, holding_id, symbol,
                    severity   = "DANGER",
                    alert_type = "STOPLOSS_PROXIMITY",
                    title      = (
                        f"Stoploss proximity: {symbol} is "
                        f"{pct_above_sl:.1f}% above stoploss Rs {stoploss:.2f}"
                    ),
                    detail     = (
                        f"Current price Rs {price:.2f} | "
                        f"Stoploss Rs {stoploss:.2f} | "
                        f"Buffer {pct_above_sl:.1f}%"
                    ),
                    dry_run    = dry_run,
                )
                if alert_id:
                    alerts_created.append("STOPLOSS_PROXIMITY")
        elif price <= stoploss:
            # Price has actually hit or breached stoploss
            if not _alert_exists(client, holding_id, "STOPLOSS_HIT", symbol=symbol):
                alert_id = _create_alert(
                    client, holding_id, symbol,
                    severity   = "CRITICAL",
                    alert_type = "STOPLOSS_HIT",
                    title      = (
                        f"Stoploss HIT: {symbol} at Rs {price:.2f} "
                        f"— below stoploss Rs {stoploss:.2f}"
                    ),
                    detail     = (
                        f"Current Rs {price:.2f} | "
                        f"Stoploss Rs {stoploss:.2f} | "
                        f"PnL {pnl_pct:.1f}% vs avg buy"
                    ),
                    dry_run    = dry_run,
                )
                if alert_id:
                    alerts_created.append("STOPLOSS_HIT")
                    tg_msg = (
                        f"<b>STOPLOSS HIT -- {symbol}</b>\n"
                        f"Price Rs {price:.2f} breached stoploss Rs {stoploss:.2f}\n"
                        f"PnL: {pnl_pct:.1f}% vs avg buy\n\n"
                        f"Review position immediately."
                    )
                    _send_telegram(tg_msg, dry_run=dry_run)

    # ── 5. TARGET_PROXIMITY alert ─────────────────────────────────────────────
    if target and target > 0 and price > 0:
        pct_to_target = (target - price) / target * 100
        if 0 < pct_to_target < _TARGET_PROXIMITY_PCT:
            if not _alert_exists(client, holding_id, "TARGET_PROXIMITY"):
                alert_id = _create_alert(
                    client, holding_id, symbol,
                    severity   = "INFO",
                    alert_type = "TARGET_PROXIMITY",
                    title      = (
                        f"Near target: {symbol} is "
                        f"{pct_to_target:.1f}% below target Rs {target:.2f}"
                    ),
                    detail     = (
                        f"Current Rs {price:.2f} | "
                        f"Target Rs {target:.2f} | "
                        f"Gap {pct_to_target:.1f}%"
                    ),
                    dry_run    = dry_run,
                )
                if alert_id:
                    alerts_created.append("TARGET_PROXIMITY")
        elif price >= target:
            # Target reached
            if not _alert_exists(client, holding_id, "TARGET_HIT"):
                alert_id = _create_alert(
                    client, holding_id, symbol,
                    severity   = "INFO",
                    alert_type = "TARGET_HIT",
                    title      = (
                        f"Target reached: {symbol} at Rs {price:.2f} "
                        f"— hit target Rs {target:.2f}"
                    ),
                    detail     = (
                        f"Current Rs {price:.2f} | "
                        f"Target Rs {target:.2f} | "
                        f"PnL {pnl_pct:.1f}% vs avg buy. Consider booking profits."
                    ),
                    dry_run    = dry_run,
                )
                if alert_id:
                    alerts_created.append("TARGET_HIT")

    # ── 6. REC_MILESTONE alert (>15% gain vs avg_buy) ─────────────────────────
    if avg_buy > 0 and pnl_pct >= _MILESTONE_GAIN_PCT:
        if not _alert_exists(client, holding_id, "REC_MILESTONE"):
            alert_id = _create_alert(
                client, holding_id, symbol,
                severity   = "INFO",
                alert_type = "REC_MILESTONE",
                title      = (
                    f"Milestone: {symbol} up {pnl_pct:.1f}% vs avg buy "
                    f"Rs {avg_buy:.2f}"
                ),
                detail     = (
                    f"Current Rs {price:.2f} | "
                    f"Avg buy Rs {avg_buy:.2f} | "
                    f"Gain {pnl_pct:.1f}%"
                ),
                dry_run    = dry_run,
            )
            if alert_id:
                alerts_created.append("REC_MILESTONE")

    return {
        "symbol":         symbol,
        "holding_id":     holding_id,
        "current_price":  price,
        "price_fresh":    _is_fresh(quote, nifty_bar),
        "price_source":   quote.source,
        "pnl_pct":        round(pnl_pct, 2),
        "alerts_created": alerts_created,
    }


# ─────────────────────────────────────────────────────────────────────────────
# Stale prices (WP-041)
# ─────────────────────────────────────────────────────────────────────────────

def _today_ist() -> date:
    return datetime.now(_IST).date()


def _load_price_checks(client, since: date) -> list[dict]:
    """
    Earlier monitor runs since `since`: {run_date, price_check}. price_check is
    None for FAILED runs and runs from before WP-041. Raises on a failed read.
    """
    rows = (client.table("daily_runs")
            .select("run_date,price_check:details->output->price_check")
            .eq("pipeline", "portfolio_monitor")
            .gte("run_date", since.isoformat())
            .order("created_at", desc=True)
            .execute().data)
    if rows is None:
        raise RuntimeError("daily_runs read returned no data")
    return rows


def _unpriced_since(runs: list[dict], sessions: list[date], today: date) -> tuple[Optional[date], set[str]]:
    """
    (last session before today with a monitor run, holding ids no run has priced
    since it began). An id needs _STALE_MIN_RUNS unpriced checks within that
    session and no price from then on, today's earlier runs included.

    A yfinance price counts only if that run's Nifty bar had reached the session.
    At 09:15 the Nifty may still show the day before, and a stock bar from that
    day says nothing about this session: the run is then ignored, neither for nor
    against. NSE quotes always count, and so does every price in a row without
    the nifty_bar / yfinance fields.
    """
    open_days = {d.isoformat() for d in sessions if d < today}
    session   = max((str(r["run_date"]) for r in runs if str(r["run_date"]) in open_days), default=None)
    if session is None:
        return None, set()
    failed: dict[str, int] = {}
    priced: set[str] = set()
    for r in runs:
        pc = r.get("price_check")
        if str(r["run_date"]) < session or not isinstance(pc, dict):
            continue
        checked, unpriced, by_yf = (
            {str(i) for i in pc.get(k) or []} for k in ("checked", "unpriced", "yfinance"))
        got = checked - unpriced
        if pc.get("nifty_bar") and str(pc["nifty_bar"]) < session:
            got -= by_yf
        priced |= got
        if str(r["run_date"]) == session:
            for i in unpriced:
                failed[i] = failed.get(i, 0) + 1
    return date.fromisoformat(session), {
        i for i, n in failed.items() if n >= _STALE_MIN_RUNS and i not in priced}


def _check_stale_prices(
    unpriced: list[dict],
    sessions: list[date],
    client,
    dry_run:  bool = False,
) -> tuple[int, list[str]]:
    """
    STALE_PRICE (DANGER) for each holding in `unpriced` (this run's
    _analyse_holding results without a fresh price) that also had none in any
    run of the last trading session. Silent unless the Nifty has traded today.

    Returns (alerts created, errors). If the run history cannot be read there is
    no alert, and the error marks the run WARNING.
    """
    today = _today_ist()
    if not unpriced or not client or today not in sessions:
        return 0, []
    try:
        runs = _load_price_checks(client, sessions[0])
    except Exception as exc:
        log.error("Stale-price check: could not read earlier runs: %s", exc)
        return 0, [f"stale-price history: {exc}"]

    session, stale = _unpriced_since(runs, sessions, today)
    created, errors = 0, []
    for r in unpriced:
        holding_id, symbol = r["holding_id"], r["symbol"]
        if str(holding_id) not in stale:
            continue
        if _alert_exists(client, holding_id, "STALE_PRICE"):
            log.info("[%s] STALE_PRICE already open — suppressed (dedup)", symbol)
            continue
        alert_id = _create_alert(
            client, holding_id, symbol,
            severity   = "DANGER",
            alert_type = "STALE_PRICE",
            title      = f"Stale price: {symbol} has had no fresh price since before {session:%d %b %Y}",
            detail     = (
                f"No source gave a current price in any check on {session:%d %b %Y} or since. "
                f"Stop and target checks are running on the stored price Rs {r['current_price']:.2f}, "
                f"so a breach may go unseen. Check the live price and the holding's ticker."
            ),
            dry_run    = dry_run,
        )
        if alert_id:
            created += 1
            log.warning("[%s] STALE_PRICE: no fresh price since before %s", symbol, session)
        else:
            errors.append(f"{symbol}: STALE_PRICE alert not saved")
    return created, errors


# ─────────────────────────────────────────────────────────────────────────────
# Main run function
# ─────────────────────────────────────────────────────────────────────────────

def run(dry_run: bool = False) -> dict:
    """
    Execute a full portfolio monitor cycle.

    Called by orchestrator.monitor_node() after each daily pipeline run
    and directly by the 2-hour APScheduler job.

    Returns:
        {
            "holdings_checked": int,
            "prices_updated":   int,
            "alerts_created":   int,
            "errors":           list[str],
            "duration_seconds": float,
            "price_check":      {"checked": [ids], "unpriced": [ids], "yfinance": [ids],
                                 "nifty_bar": "YYYY-MM-DD" | None},
        }

    price_check is stored in daily_runs.details.output and read back by the
    stale-price check of later runs: holding ids judged, without a fresh price,
    and priced by yfinance (the rest by NSE), with the Nifty's latest session.
    A holding whose freshness could not be judged (Nifty lookup failed) or whose
    check raised is in none of the lists.
    """
    t0     = time.time()
    errors: list[str] = []

    client = _supabase()
    if not client and not dry_run:
        log.error("Supabase unavailable — portfolio monitor cannot run")
        return {
            "holdings_checked": 0, "prices_updated": 0,
            "alerts_created": 0, "errors": ["Supabase unavailable"],
            "duration_seconds": round(time.time() - t0, 2),
        }

    # ── Load open holdings ────────────────────────────────────────────────────
    holdings: list[dict] = []
    if client:
        try:
            resp = (
                client.table("portfolio_holdings")
                .select("*")
                .eq("status", "OPEN")
                .execute()
            )
            holdings = resp.data or []
        except Exception as exc:
            log.error("Failed to load portfolio holdings: %s", exc)
            errors.append(f"Holdings load: {exc}")

    if not holdings:
        log.info("No open holdings found — nothing to monitor")
        return {
            "holdings_checked": 0, "prices_updated": 0,
            "alerts_created": 0, "errors": errors,
            "duration_seconds": round(time.time() - t0, 2),
        }

    log.info("Monitoring %d open holding(s)...", len(holdings))

    # ── Pre-fetch FII 5-session net once (shared across all holdings) ─────────
    fii_5session = _fii_net_5session(client) if client else 0.0
    log.info("FII net 5-session: Rs %.0f Cr", fii_5session)

    # ── Live holding reviews once (danger source for every holding) ───────────
    reviews = _load_live_reviews(client)
    log.info("Live holding reviews: %d for %d holding(s)", len(reviews), len(holdings))

    # ── Nifty sessions once (what counts as a fresh price, WP-041) ────────────
    sessions: list[date] = []
    try:
        sessions = _nifty_sessions()
    except Exception as exc:
        log.error("Nifty lookup failed — stale-price check skipped: %s", exc)
        errors.append(f"Nifty lookup: {exc}")
    nifty_bar = sessions[-1] if sessions else None
    price_check: dict = {"checked": [], "unpriced": [], "yfinance": [],
                         "nifty_bar": nifty_bar.isoformat() if nifty_bar else None}
    unpriced: list[dict] = []

    # ── Dry run header ────────────────────────────────────────────────────────
    if dry_run:
        print("\n" + "-" * 65)
        print(f"  PORTFOLIO MONITOR DRY RUN -- {len(holdings)} holding(s)")
        print(f"  FII 5-session net: Rs {fii_5session:.0f} Cr")
        print("-" * 65)

    # ── Analyse each holding ──────────────────────────────────────────────────
    total_alerts    = 0
    prices_updated  = 0
    enriched_holdings: list[dict] = []   # holdings with fresh prices for concentration check

    for holding in holdings:
        symbol = holding.get("symbol", "?")
        try:
            result = _analyse_holding(
                holding      = holding,
                client       = client,
                fii_5session = fii_5session,
                dry_run      = dry_run,
                reviews      = reviews,
                nifty_bar    = nifty_bar,
            )
            fresh_price = result.get("price_fresh")
            if fresh_price is not None:
                price_check["checked"].append(holding["id"])
            if fresh_price is False:
                price_check["unpriced"].append(holding["id"])
                unpriced.append(result)
            elif fresh_price and result.get("price_source") == "yfinance":
                price_check["yfinance"].append(holding["id"])
            if result["current_price"] is not None:
                prices_updated += 1
            total_alerts += len(result["alerts_created"])

            # Build enriched holding with fresh price for concentration check
            fresh = dict(holding)
            if result.get("current_price") is not None:
                fresh["current_price"] = result["current_price"]
            enriched_holdings.append(fresh)

        except Exception as exc:
            log.error("[%s] analyse_holding failed: %s", symbol, exc)
            errors.append(f"{symbol}: {exc}")
            enriched_holdings.append(holding)   # use original on failure

    # ── Holdings without a fresh price for a full session (WP-041) ────────────
    if unpriced:
        log.warning("No fresh price this run for %d of %d holding(s): %s", len(unpriced),
                    len(holdings), ", ".join(r["symbol"] for r in unpriced))
        try:
            n_stale, stale_errors = _check_stale_prices(unpriced, sessions, client, dry_run=dry_run)
            total_alerts += n_stale
            errors.extend(stale_errors)
        except Exception as exc:
            log.error("Stale-price check failed: %s", exc)
            errors.append(f"stale-price: {exc}")

    # ── Portfolio-level concentration check (P2-C) ────────────────────────────
    if len(enriched_holdings) >= 2:
        try:
            conc_alerts = _check_concentration(
                enriched_holdings, client, dry_run=dry_run
            )
            total_alerts += len(conc_alerts)
            if conc_alerts:
                log.info(
                    "Concentration alerts: %d created (%s)",
                    len(conc_alerts), ", ".join(conc_alerts),
                )
        except Exception as exc:
            log.error("Concentration check failed: %s", exc)
            errors.append(f"concentration: {exc}")

    # ── Correlation-aware portfolio check (P3-B) ──────────────────────────────
    if len(enriched_holdings) >= 3:
        try:
            corr_alerts = _check_correlation(
                enriched_holdings, client, dry_run=dry_run
            )
            total_alerts += len(corr_alerts)
            if corr_alerts:
                log.info(
                    "Correlation alerts: %d created (%s)",
                    len(corr_alerts), ", ".join(corr_alerts),
                )
        except Exception as exc:
            log.error("Correlation check failed: %s", exc)
            errors.append(f"correlation: {exc}")

    duration = round(time.time() - t0, 2)

    if dry_run:
        print("-" * 65)
        print(
            f"  Summary: {len(holdings)} checked | "
            f"{prices_updated} prices updated | "
            f"{total_alerts} alerts | "
            f"{len(errors)} errors | "
            f"{duration}s"
        )
        print("-" * 65 + "\n")

    log.info(
        "Monitor complete — checked=%d  prices_updated=%d  "
        "alerts=%d  errors=%d  duration=%.1fs",
        len(holdings), prices_updated, total_alerts, len(errors), duration,
    )

    return {
        "holdings_checked": len(holdings),
        "prices_updated":   prices_updated,
        "alerts_created":   total_alerts,
        "errors":           errors,
        "duration_seconds": duration,
        "price_check":      price_check,
    }


# ─────────────────────────────────────────────────────────────────────────────
# Market-hours guard
# ─────────────────────────────────────────────────────────────────────────────

def _is_market_hours() -> bool:
    """
    Return True if current IST time is within NSE market hours
    (09:00 – 15:30, Monday–Friday).
    """
    try:
        from zoneinfo import ZoneInfo
        IST = ZoneInfo("Asia/Kolkata")
    except ImportError:
        import pytz
        IST = pytz.timezone("Asia/Kolkata")

    now = datetime.now(tz=IST)
    if now.weekday() >= 5:          # Saturday=5, Sunday=6
        return False
    open_t  = now.replace(hour=_MARKET_OPEN_H,  minute=_MARKET_OPEN_M,  second=0, microsecond=0)
    close_t = now.replace(hour=_MARKET_CLOSE_H, minute=_MARKET_CLOSE_M, second=0, microsecond=0)
    return open_t <= now <= close_t


# ─────────────────────────────────────────────────────────────────────────────
# APScheduler + CLI
# ─────────────────────────────────────────────────────────────────────────────

def main() -> None:
    parser = argparse.ArgumentParser(
        description="Bharat Intelligence Portfolio Monitor",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  python scheduler/portfolio_monitor.py              # start 2h scheduler (market hours)
  python scheduler/portfolio_monitor.py --run-now    # run once immediately
  python scheduler/portfolio_monitor.py --run-now --dry   # dry run, no DB/Telegram writes
        """,
    )
    parser.add_argument(
        "--run-now", action="store_true",
        help="Execute one monitor cycle immediately",
    )
    parser.add_argument(
        "--dry", action="store_true",
        help="Dry run: no Supabase writes, no Telegram messages; prints to stdout",
    )
    args = parser.parse_args()

    if args.run_now:
        log.info("Running portfolio monitor immediately (dry=%s)...", args.dry)
        result = run(dry_run=args.dry)
        if result["errors"]:
            log.warning(
                "%d error(s):\n  %s",
                len(result["errors"]),
                "\n  ".join(result["errors"]),
            )
        return

    # ── Scheduled mode: every 2 hours during market hours ────────────────────
    try:
        from apscheduler.schedulers.blocking import BlockingScheduler
        from apscheduler.triggers.cron       import CronTrigger
    except ImportError:
        log.error("apscheduler not installed — run: pip install apscheduler")
        sys.exit(1)

    try:
        from zoneinfo import ZoneInfo
        IST = ZoneInfo("Asia/Kolkata")
    except ImportError:
        import pytz
        IST = pytz.timezone("Asia/Kolkata")

    def _scheduled_job() -> None:
        if not _is_market_hours():
            log.info("Outside market hours — skipping monitor cycle")
            return
        log.info("Scheduled monitor cycle firing...")
        run(dry_run=False)

    scheduler = BlockingScheduler(timezone=IST)

    # Fire at 09:15, 11:15, 13:15, 15:15 — 4 times during market hours
    # (avoids open/close auction noise at exact 09:00 and 15:30)
    for hour in [9, 11, 13, 15]:
        scheduler.add_job(
            _scheduled_job,
            CronTrigger(hour=hour, minute=15, day_of_week="mon-fri", timezone=IST),
            id              = f"portfolio_monitor_{hour}h",
            name            = f"Portfolio Monitor {hour}:15 IST",
            max_instances   = 1,
            coalesce        = True,
            misfire_grace_time = 300,   # 5 min grace — don't skip if slightly late
        )

    log.info("-" * 60)
    log.info("  Portfolio Monitor — scheduler started")
    log.info("  Schedule: 09:15 / 11:15 / 13:15 / 15:15 IST (Mon-Fri)")
    log.info("  Press Ctrl+C to stop")
    log.info("-" * 60)

    try:
        scheduler.start()
    except (KeyboardInterrupt, SystemExit):
        log.info("Portfolio monitor scheduler stopped cleanly")


if __name__ == "__main__":
    main()
