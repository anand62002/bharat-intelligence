"""
agents/paper_portfolio.py — Paper Portfolio Simulation (P5-B)
=============================================================
Simulates a virtual portfolio that auto-follows the system's BUY
recommendations using fixed-INR allocations per position tier.

This is the validation layer before live trading (Phase 7). It lets us
measure whether the agents actually generate alpha before real capital is
deployed.

Allocation per position tier
─────────────────────────────
  Full position  (5%)   → INR 10,000
  Half position  (2.5%) → INR  5,000
  Quarter position (1.25%) → INR 2,500
  Avoid / no tier       → skip (no position opened)
  Unknown / None        → INR 5,000 (conservative default)

Exit rules (checked daily after market close)
──────────────────────────────────────────────
  STOPLOSS    : current_price ≤ stoploss_price (from rec, or entry × 0.85)
  TARGET      : current_price ≥ target_price   (from rec, or entry × 1.40)
  HORIZON     : entry_date + 90 trading-calendar days
  SELL_SIGNAL : a new SELL/AVOID rec for the same symbol appears

India T+1 rule: positions opened today cannot be exited on the same day.

Usage
-----
  python -m agents.paper_portfolio                      # dry run
  python -m agents.paper_portfolio --run                # live run
  python -m agents.paper_portfolio --report             # print summary
  python -m agents.paper_portfolio --run --backfill     # seed historical recs
"""

from __future__ import annotations

import argparse
import logging
import math
import os
import sys
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Optional

import yfinance as yf

log = logging.getLogger(__name__)

_ROOT = Path(__file__).resolve().parent.parent
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from data.db_paging import fetch_all  # noqa: E402

# ─────────────────────────────────────────────────────────────────────────────
# Constants
# ─────────────────────────────────────────────────────────────────────────────

NIFTY_SYMBOL          = "^NSEI"
DEFAULT_ALLOCATION_INR = 5_000
DEFAULT_STOPLOSS_PCT   = 0.15          # 15% below entry if no stoploss in rec
DEFAULT_TARGET_PCT     = 0.40          # 40% above entry if no target in rec
HORIZON_DAYS           = 90            # calendar days before forced exit
MAX_ENTRY_AGE_DAYS     = 5             # oldest rec to open; covers a few missed daily runs
PRICE_WINDOW           = 4             # ±days for historical price lookup

# Map position_label substring → INR allocation
_TIER_ALLOCATIONS: dict[str, float] = {
    # WP-019 calibrated tiers (checked first): BASE is the ₹5k every paper
    # position has had; CONVICTION unlocks only for a band that proves an edge.
    "conviction": 10_000,
    "base":        5_000,
    # legacy calc_position_size tiers
    "full":    10_000,
    "half":     5_000,
    "quarter":  2_500,
    "avoid":    0,
}


# ─────────────────────────────────────────────────────────────────────────────
# Supabase helper
# ─────────────────────────────────────────────────────────────────────────────

def _supabase():
    url = os.getenv("SUPABASE_URL", "")
    key = os.getenv("SUPABASE_SERVICE_KEY", "")
    if not (url and key):
        return None
    try:
        from supabase import create_client
        return create_client(url, key)
    except Exception as exc:
        log.warning("Supabase init failed: %s", exc)
        return None


# ─────────────────────────────────────────────────────────────────────────────
# Price helpers
# ─────────────────────────────────────────────────────────────────────────────

def _resolve_yf_symbol(symbol: str) -> str:
    """
    Convert a plain NSE symbol to its yfinance ticker.

    Consults YF_SYMBOL_MAP first — appending ".NS" is wrong for every
    brand-name alias (IHCL -> INDHOTEL.NS, BHARATSEAT -> BHARATSE.NS,
    HITACHIENERGYINDIA -> POWERINDIA.NS). Without this those positions never
    price: the batch download logs "No data found, symbol may be delisted",
    current_price stays at entry, and stoploss/target exits never fire.
    """
    try:
        from data.symbol_map import YF_SYMBOL_MAP
        base = symbol.replace(".NS", "").replace(".BO", "").upper()
        if base in YF_SYMBOL_MAP:
            return YF_SYMBOL_MAP[base]
    except Exception as exc:
        log.warning("_resolve_yf_symbol(%s): symbol map lookup failed: %s", symbol, exc)
    if "." in symbol or symbol.startswith("^"):
        return symbol
    return f"{symbol}.NS"


def _fetch_price_on_date(
    yf_symbol: str,
    target_date: date,
    window: int = PRICE_WINDOW,
) -> Optional[float]:
    """Fetch closing price on or nearest to target_date (±window days)."""
    try:
        import pandas as pd
        start = target_date - timedelta(days=window + 5)
        end   = target_date + timedelta(days=window + 5)
        hist  = yf.Ticker(yf_symbol).history(
            start=str(start), end=str(end), auto_adjust=True
        )
        if hist.empty:
            return None
        # Drop yfinance's partial current-session bar (Volume present, OHLC NaN)
        # so the closest-date match can never resolve to a NaN entry/exit price.
        hist = hist.dropna(subset=["Close"])
        if hist.empty:
            return None
        hist.index = pd.to_datetime(hist.index)
        # yfinance returns a tz-AWARE index for NSE symbols (Asia/Kolkata) while
        # every Timestamp built from `target_date` below is tz-naive. Subtracting
        # the two raises TypeError, which the except clause swallows into a
        # silent None — the same defect that NULLed every nifty_entry in
        # recommendation_outcomes. Normalise to tz-naive before any date maths.
        if getattr(hist.index, "tz", None) is not None:
            hist.index = hist.index.tz_localize(None)
        hist.index = hist.index.normalize()
        mask    = (hist.index >= pd.Timestamp(start)) & (hist.index <= pd.Timestamp(end))
        subset  = hist.loc[mask].copy()
        if subset.empty:
            return None
        # Build the deltas as a Series: `index - Timestamp` yields a
        # TimedeltaIndex, which has no .abs() in this pandas version.
        subset["delta"] = pd.Series(
            subset.index - pd.Timestamp(target_date), index=subset.index
        ).abs()
        closest = subset.sort_values("delta").iloc[0]
        if closest["delta"].days <= window:
            return float(closest["Close"])
        return None
    except Exception as exc:
        log.warning("Price fetch failed for %s on %s: %s: %s",
                    yf_symbol, target_date, type(exc).__name__, exc)
        return None


def _fetch_current_price(yf_symbol: str) -> Optional[float]:
    """Fetch latest available closing price (single symbol fallback)."""
    try:
        hist = yf.Ticker(yf_symbol).history(period="10d", auto_adjust=True)
        if hist.empty:
            return None
        return float(hist["Close"].dropna().iloc[-1])
    except Exception as exc:
        log.warning("Current price fetch failed for %s: %s", yf_symbol, exc)
        return None


def _batch_fetch_prices(yf_symbols: list[str]) -> dict[str, Optional[float]]:
    """
    Fetch latest closing prices for a batch of symbols in a single yfinance call.

    Returns mapping {yf_symbol → price_or_None}.  Falls back to single-ticker
    calls only when the batch download returns no data at all, to avoid
    per-symbol rate-limiting that causes ~50 of 60 symbols to silently fail.
    """
    if not yf_symbols:
        return {}

    prices: dict[str, Optional[float]] = {s: None for s in yf_symbols}

    try:
        import pandas as pd
        # Single download for all symbols — one HTTP session, no per-call rate-limit
        raw = yf.download(
            yf_symbols,
            period="10d",
            auto_adjust=True,
            actions=False,
        )
        if raw.empty:
            raise ValueError("Empty batch download response")

        close = raw.get("Close", raw.get("Adj Close"))
        if close is None or (hasattr(close, "empty") and close.empty):
            raise ValueError("No Close column in batch result")

        # Handle single-symbol result (returns plain Series, not DataFrame)
        if isinstance(close, pd.Series):
            close = close.to_frame(name=yf_symbols[0])

        for sym in yf_symbols:
            try:
                col = close[sym] if sym in close.columns else None
                if col is not None:
                    last = col.dropna()
                    if not last.empty:
                        prices[sym] = float(last.iloc[-1])
            except Exception as exc:
                log.warning("_batch_fetch_prices: no price for %s (stays None): %s", sym, exc)

        missing = [s for s, v in prices.items() if v is None]
        log.info(
            "Batch price fetch: %d symbols, %d resolved, %d missing",
            len(yf_symbols), len(yf_symbols) - len(missing), len(missing),
        )

        # Per-symbol retry only for the small subset that failed
        for sym in missing:
            prices[sym] = _fetch_current_price(sym)
            if prices[sym] is not None:
                log.debug("Single-ticker fallback resolved %s → %.2f", sym, prices[sym])

    except Exception as exc:
        log.warning("Batch price fetch failed (%s) — falling back to single-ticker calls", exc)
        for sym in yf_symbols:
            prices[sym] = _fetch_current_price(sym)

    return prices


# ─────────────────────────────────────────────────────────────────────────────
# Allocation / sizing helpers
# ─────────────────────────────────────────────────────────────────────────────

def _get_allocation_inr(position_label: Optional[str]) -> float:
    """Return INR allocation based on position_label from position_sizer."""
    if not position_label:
        return DEFAULT_ALLOCATION_INR
    lower = position_label.lower()
    for tier_key, alloc in _TIER_ALLOCATIONS.items():
        if tier_key in lower:
            return alloc
    return DEFAULT_ALLOCATION_INR


def _entry_price_from_rec(rec: dict) -> Optional[float]:
    """Best-effort entry price: mid(entry_low, entry_high) → either → metadata.price."""
    lo = _safe_float(rec.get("entry_low"))
    hi = _safe_float(rec.get("entry_high"))
    if lo and hi:
        return (lo + hi) / 2
    if lo:
        return lo
    if hi:
        return hi
    # Discovery recs store snapshot price in metadata (set by discovery_screener._save_discovery)
    meta = rec.get("metadata") or {}
    if isinstance(meta, dict) and meta.get("price"):
        return _safe_float(meta["price"])
    return None


def _safe_float(v) -> Optional[float]:
    try:
        f = float(v)
        return None if (math.isnan(f) or math.isinf(f)) else f
    except (TypeError, ValueError):
        return None


# ─────────────────────────────────────────────────────────────────────────────
# Exit checkers
# ─────────────────────────────────────────────────────────────────────────────

def _is_stoploss_hit(current: float, entry: float, stoploss_price: Optional[float]) -> bool:
    sl = stoploss_price if stoploss_price else entry * (1 - DEFAULT_STOPLOSS_PCT)
    return current <= sl


def _is_target_hit(current: float, entry: float, target_price: Optional[float]) -> bool:
    tp = target_price if target_price else entry * (1 + DEFAULT_TARGET_PCT)
    return current >= tp


def _is_horizon_reached(entry_date: date, today: date = None) -> bool:
    today = today or date.today()
    return (today - entry_date).days >= HORIZON_DAYS


# ─────────────────────────────────────────────────────────────────────────────
# Core operations
# ─────────────────────────────────────────────────────────────────────────────

def _drop_holding_reviews(recs: list[dict]) -> tuple[list[dict], int]:
    """Remove recs with metadata.kind == 'HOLDING_REVIEW'. Returns (kept, n_dropped)."""
    kept = [
        r for r in recs
        if not (isinstance(r.get("metadata"), dict)
                and r["metadata"].get("kind") == "HOLDING_REVIEW")
    ]
    return kept, len(recs) - len(kept)


def open_new_positions(client, dry_run: bool = True, backfill: bool = False) -> dict:
    """
    Open paper positions for BUY recs that don't have a position yet.

    Only recs from the last MAX_ENTRY_AGE_DAYS count. A position is entered at the
    rec's own date and price, so opening an older one books a move that is already
    known; before WP-032 that happened when an earlier position in the same stock
    closed. backfill=True (CLI only) lifts the limit.

    If either read fails nothing is opened: a partial list of existing positions
    would open the same call again.

    Returns: { opened: int, skipped: int, errors: list[str] }
    """
    log.info("=== Paper Portfolio: open_new_positions (dry_run=%s) ===", dry_run)
    today   = date.today()
    errors: list[str] = []
    opened  = 0
    skipped = 0

    def _buy_recs():
        q = (client.table("recommendations")
             .select("id,symbol,action,entry_low,entry_high,target,stoploss,"
                     "created_at,position_label,metadata")
             .eq("action", "BUY"))
        since = today - timedelta(days=MAX_ENTRY_AGE_DAYS)
        return q if backfill else q.gte("created_at", since.isoformat())

    try:
        recs = fetch_all(_buy_recs)
        recs.sort(key=lambda r: str(r.get("created_at") or ""))      # oldest call wins a symbol
    except Exception as exc:
        log.error("Failed to fetch recommendations: %s", exc)
        return {"opened": 0, "skipped": 0, "errors": [str(exc)]}

    if not recs:
        log.info("No BUY recommendations to consider")
        return {"opened": 0, "skipped": 0, "errors": []}

    # Fetch existing paper position rec_ids + open symbols (for symbol-level dedup)
    try:
        existing_rows = fetch_all(lambda: client.table("paper_portfolio_positions")
                                  .select("id,rec_id,symbol,status"))
        existing_rec_ids: set[str] = {
            str(r["rec_id"]) for r in existing_rows if r.get("rec_id")
        }
        # Symbol-level dedup: don't open a new position if one is already OPEN
        open_symbols: set[str] = {
            r["symbol"].upper() for r in existing_rows
            if r.get("status") == "OPEN" and r.get("symbol")
        }
    except Exception as exc:
        log.error("Could not read existing positions: %s — opening nothing", exc)
        return {"opened": 0, "skipped": 0,
                "errors": [f"existing positions unreadable, nothing opened: {exc}"]}

    log.info(
        "BUY recs: %d considered, %d without a position; %d open symbols",
        len(recs), sum(1 for r in recs if str(r.get("id", "")) not in existing_rec_ids),
        len(open_symbols),
    )

    # ADR-007 / WP-004: holdings reviews are not entry calls. Keeping them out
    # keeps the 90-day paper book a single strategy (discovery calls).
    recs, n_reviews = _drop_holding_reviews(recs)
    if n_reviews:
        log.info("Skipped %d HOLDING_REVIEW recs (not part of the 90-day paper book)", n_reviews)
        skipped += n_reviews

    for rec in recs:
        rec_id  = str(rec.get("id", ""))
        symbol  = rec.get("symbol", "UNKNOWN")
        action  = rec.get("action", "BUY")

        if rec_id in existing_rec_ids:
            skipped += 1
            continue

        # Symbol-level dedup: skip if this stock already has an OPEN position
        # (same stock recommended multiple days should not stack positions)
        if symbol.upper() in open_symbols:
            log.debug(
                "[%s] Already has OPEN paper position — skipping duplicate rec %s",
                symbol, rec_id,
            )
            skipped += 1
            continue

        # Determine INR allocation from position_label
        position_label = rec.get("position_label") or ""
        allocation_inr = _get_allocation_inr(position_label)

        if allocation_inr == 0:
            log.debug("[%s] AVOID tier — skipping paper position", symbol)
            skipped += 1
            continue

        # Entry date
        created_at = rec.get("created_at") or ""
        try:
            entry_date = date.fromisoformat(created_at[:10])
        except (ValueError, TypeError):
            log.warning("[%s] Invalid created_at '%s' — skipping", symbol, created_at)
            skipped += 1
            errors.append(f"{symbol}: invalid created_at '{created_at}'")
            continue

        # Entry price (try rec fields first, fall back to historical price)
        entry_price = _entry_price_from_rec(rec)
        if entry_price is None:
            yf_sym = _resolve_yf_symbol(symbol)
            entry_price = _fetch_price_on_date(yf_sym, entry_date)
        if entry_price is None or entry_price <= 0:
            log.warning("[%s] Could not determine entry price — skipping", symbol)
            skipped += 1
            errors.append(f"{symbol}: no entry price available")
            continue

        entry_price = float(entry_price)
        yf_sym      = _resolve_yf_symbol(symbol)

        # Quantity = floor(allocation / price), minimum 1
        quantity = max(1, int(allocation_inr / entry_price))

        # Stoploss / target from rec
        stoploss_price = _safe_float(rec.get("stoploss"))
        target_price   = _safe_float(rec.get("target"))

        # Nifty at entry
        nifty_entry = _fetch_price_on_date(NIFTY_SYMBOL, entry_date, window=3)

        row = {
            "rec_id":          rec_id,
            "symbol":          symbol,
            "yf_symbol":       yf_sym,
            "action":          action,
            "entry_date":      str(entry_date),
            "entry_price":     round(entry_price, 4),
            "quantity":        quantity,
            "allocation_inr":  round(allocation_inr, 2),
            "position_label":  position_label,
            "stoploss_price":  round(stoploss_price, 4) if stoploss_price else None,
            "target_price":    round(target_price, 4) if target_price else None,
            "nifty_entry":     round(nifty_entry, 2) if nifty_entry else None,
            "status":          "OPEN",
            "current_price":   round(entry_price, 4),
            "current_value":   round(entry_price * quantity, 2),
            "unrealized_pnl":  0.0,
            "unrealized_pnl_pct": 0.0,
        }

        if dry_run:
            log.info(
                "[DRY RUN] Would open: %s %s entry=%.2f qty=%d alloc=₹%.0f tier=%s",
                action, symbol, entry_price, quantity, allocation_inr, position_label or "default",
            )
            opened += 1
            continue

        try:
            client.table("paper_portfolio_positions").insert(row).execute()
            opened += 1
            open_symbols.add(symbol.upper())   # prevent double-open in same batch
            log.info(
                "[%s] Paper position opened: entry=%.2f qty=%d alloc=₹%.0f %s",
                symbol, entry_price, quantity, allocation_inr, entry_date,
            )
        except Exception as exc:
            log.error("[%s] Insert failed: %s", symbol, exc)
            errors.append(f"{symbol}: {exc}")
            skipped += 1

    log.info(
        "=== open_new_positions done: opened=%d skipped=%d errors=%d ===",
        opened, skipped, len(errors),
    )
    return {"opened": opened, "skipped": skipped, "errors": errors}


def update_open_positions(client, dry_run: bool = True) -> dict:
    """
    Refresh prices for all OPEN positions, check exit conditions, close if triggered.

    Returns: { updated: int, closed: int, errors: list[str],
               closed_details: list[dict] }
    """
    log.info("=== Paper Portfolio: update_open_positions (dry_run=%s) ===", dry_run)
    today  = date.today()
    errors: list[str] = []
    updated = 0
    closed  = 0
    closed_details: list[dict] = []

    # Fetch OPEN positions
    try:
        positions = fetch_all(lambda: client.table("paper_portfolio_positions")
                              .select("*").eq("status", "OPEN"))
    except Exception as exc:
        log.error("Failed to fetch open positions: %s", exc)
        return {"updated": 0, "closed": 0, "errors": [str(exc)], "closed_details": []}

    if not positions:
        log.info("No OPEN positions to update")
        return {"updated": 0, "closed": 0, "errors": [], "closed_details": []}

    log.info("Updating %d OPEN positions", len(positions))

    # ── Batch price fetch (one yfinance call for all symbols) ───────────────
    all_yf_syms = list({
        pos.get("yf_symbol") or _resolve_yf_symbol(pos["symbol"])
        for pos in positions
    })
    all_yf_syms.append(NIFTY_SYMBOL)   # pre-fetch Nifty for exit alpha calc
    price_cache: dict[str, Optional[float]] = _batch_fetch_prices(all_yf_syms)
    nifty_now: Optional[float] = price_cache.get(NIFTY_SYMBOL)
    log.info(
        "Price cache ready: %d symbols, %d with prices (Nifty=%.0f)",
        len(all_yf_syms),
        sum(1 for v in price_cache.values() if v is not None),
        nifty_now or 0,
    )
    # ────────────────────────────────────────────────────────────────────────

    for pos in positions:
        pos_id       = pos["id"]
        symbol       = pos["symbol"]
        yf_sym       = pos.get("yf_symbol") or _resolve_yf_symbol(symbol)
        entry_price  = float(pos.get("entry_price") or 0)
        quantity     = float(pos.get("quantity") or 1)
        stoploss_price = _safe_float(pos.get("stoploss_price"))
        target_price   = _safe_float(pos.get("target_price"))
        nifty_entry    = _safe_float(pos.get("nifty_entry"))

        try:
            entry_date = date.fromisoformat(str(pos["entry_date"])[:10])
        except (ValueError, TypeError):
            log.warning("[%s] Invalid entry_date '%s' — skipping", symbol, pos.get("entry_date"))
            continue

        # T+1 rule: don't close positions opened today (but still update price)
        skip_exits = (entry_date >= today)
        if skip_exits:
            log.debug("[%s] Entry today — updating price but skipping exit checks (T+1 rule)", symbol)

        # Get price from cache (already fetched in batch above)
        current_price = price_cache.get(yf_sym)
        if current_price is None:
            log.warning("[%s] Could not fetch current price — skipping update", symbol)
            errors.append(f"{symbol}: current price unavailable")
            continue

        current_value    = current_price * quantity
        unrealized_pnl   = current_value - (entry_price * quantity)
        unrealized_pnl_pct = ((current_price / entry_price) - 1) * 100 if entry_price else 0

        # Check exit conditions (skip for T+1 — positions opened today)
        exit_reason = None
        if not skip_exits:
            if _is_stoploss_hit(current_price, entry_price, stoploss_price):
                exit_reason = "STOPLOSS"
            elif _is_target_hit(current_price, entry_price, target_price):
                exit_reason = "TARGET"
            elif _is_horizon_reached(entry_date, today):
                exit_reason = "HORIZON"

        if exit_reason:
            # Close position
            exit_price   = current_price
            nifty_exit   = nifty_now  # already in price_cache from batch fetch
            realized_pnl = (exit_price - entry_price) * quantity
            realized_pnl_pct = ((exit_price / entry_price) - 1) * 100 if entry_price else 0

            # Alpha = stock return - nifty return over same period
            alpha_pct: Optional[float] = None
            if nifty_entry and nifty_exit and nifty_entry > 0:
                nifty_ret_pct = ((nifty_exit / nifty_entry) - 1) * 100
                alpha_pct = realized_pnl_pct - nifty_ret_pct

            close_updates = {
                "status":            "CLOSED",
                "current_price":     round(current_price, 4),
                "current_value":     round(current_value, 2),
                "unrealized_pnl":    0.0,
                "unrealized_pnl_pct": 0.0,
                "exit_date":         str(today),
                "exit_price":        round(exit_price, 4),
                "nifty_exit":        round(nifty_exit, 2) if nifty_exit else None,
                "realized_pnl":      round(realized_pnl, 2),
                "realized_pnl_pct":  round(realized_pnl_pct, 2),
                "alpha_pct":         round(alpha_pct, 2) if alpha_pct is not None else None,
                "exit_reason":       exit_reason,
                "updated_at":        datetime.now(timezone.utc).isoformat(),
            }

            log.info(
                "[%s] CLOSING — reason=%s exit=%.2f pnl=%.1f%% alpha=%s",
                symbol, exit_reason, exit_price, realized_pnl_pct,
                f"{alpha_pct:.1f}%" if alpha_pct is not None else "N/A",
            )

            closed_details.append({
                "symbol": symbol, "exit_reason": exit_reason,
                "realized_pnl": round(realized_pnl, 2),
                "realized_pnl_pct": round(realized_pnl_pct, 2),
                "alpha_pct": round(alpha_pct, 2) if alpha_pct is not None else None,
            })

            if not dry_run:
                try:
                    client.table("paper_portfolio_positions").update(close_updates).eq("id", pos_id).execute()
                    closed += 1
                except Exception as exc:
                    log.error("[%s] Close update failed: %s", symbol, exc)
                    errors.append(f"{symbol}: close failed — {exc}")
            else:
                log.info("[DRY RUN] Would close %s at %.2f (%s)", symbol, exit_price, exit_reason)
                closed += 1

        else:
            # Update price only
            price_updates = {
                "current_price":      round(current_price, 4),
                "current_value":      round(current_value, 2),
                "unrealized_pnl":     round(unrealized_pnl, 2),
                "unrealized_pnl_pct": round(unrealized_pnl_pct, 2),
                "updated_at":         datetime.now(timezone.utc).isoformat(),
            }
            if not dry_run:
                try:
                    client.table("paper_portfolio_positions").update(price_updates).eq("id", pos_id).execute()
                    updated += 1
                except Exception as exc:
                    log.error("[%s] Price update failed: %s", symbol, exc)
                    errors.append(f"{symbol}: price update failed — {exc}")
            else:
                log.debug("[DRY RUN] Would update %s → %.2f (pnl=%.1f%%)", symbol, current_price, unrealized_pnl_pct)
                updated += 1

    log.info(
        "=== update_open_positions done: updated=%d closed=%d errors=%d ===",
        updated, closed, len(errors),
    )
    return {
        "updated": updated, "closed": closed,
        "errors": errors, "closed_details": closed_details,
    }


def _cost(p: dict) -> float:
    """
    Capital actually deployed in a position: entry_price × quantity. quantity is
    floor(allocation / price), so this is ≤ allocation_inr — dividing by the
    nominal allocation would understate returns. Falls back to the allocation
    for rows that predate entry_price / quantity.
    """
    c = (_safe_float(p.get("entry_price")) or 0) * (_safe_float(p.get("quantity")) or 0)
    return c if c > 0 else (_safe_float(p.get("allocation_inr")) or 0)


_PNL_COLS = ("id,status,entry_price,quantity,allocation_inr,current_value,unrealized_pnl,"
             "realized_pnl,alpha_pct,entry_date,exit_date,nifty_entry,nifty_exit")


def _all_positions(client) -> list[dict]:
    """Every position, open and closed."""
    return fetch_all(lambda: client.table("paper_portfolio_positions").select(_PNL_COLS))


def compute_pnl_metrics(positions: list[dict], nifty_now: Optional[float],
                        as_of: Optional[date] = None) -> dict:
    """
    Portfolio P&L as of `as_of` (default today) — one definition for the daily
    snapshot, the API summary and the history backfill.

      total_pnl_pct       (realised + unrealised) / ALL capital ever deployed
      unrealized_pnl_pct  open P&L / open cost basis
      nifty_return_pct    the SAME rupees put into the Nifty 50 on each
                          position's entry date and taken out on its exit date
                          (or held to `as_of` if still open)
      alpha_pct           total_pnl_pct − nifty_return_pct, over the positions
                          that have Nifty prices recorded

    Before 2026-11-12 total_pnl_pct was unrealised P&L / open capital, so it left
    out every realised loss: the snapshot read +5.42% while total P&L was
    −₹31,899. Alpha subtracted the Nifty's return since the very first position,
    which compares a basket of 90-day trades with a single buy-and-hold.

    Positions count from their entry date; one closed after `as_of` counts as
    open on that date.
    """
    as_of = as_of or date.today()
    live = [p for p in positions if p.get("status") in ("OPEN", "CLOSED")
            and str(p.get("entry_date") or "")[:10] <= as_of.isoformat()]

    def closed_by(p):
        return p.get("status") == "CLOSED" and str(p.get("exit_date") or "9999")[:10] <= as_of.isoformat()

    deployed   = sum(_cost(p) for p in live)
    open_cost  = sum(_cost(p) for p in live if not closed_by(p))
    unrealized = sum(_safe_float(p.get("unrealized_pnl")) or 0 for p in live if not closed_by(p))
    realized   = sum(_safe_float(p.get("realized_pnl")) or 0 for p in live if closed_by(p))
    total      = unrealized + realized

    # Benchmark on the positions that have Nifty prices at both ends.
    bench = matched_cost = matched_pnl = 0.0
    for p in live:
        n0 = _safe_float(p.get("nifty_entry"))
        n1 = _safe_float(p.get("nifty_exit")) if closed_by(p) else nifty_now
        if not n0 or not n1:
            continue
        cost = _cost(p)
        matched_cost += cost
        bench += cost * (n1 / n0 - 1)
        matched_pnl += (_safe_float(p.get("realized_pnl")) or 0) if closed_by(p) \
            else (_safe_float(p.get("unrealized_pnl")) or 0)

    nifty_ret = bench / matched_cost * 100 if matched_cost else None
    alpha = (matched_pnl / matched_cost * 100 - nifty_ret) if matched_cost else None
    return {
        "deployed_capital":   round(deployed, 2),
        "open_cost":          round(open_cost, 2),
        "unrealized_pnl":     round(unrealized, 2),
        "realized_pnl":       round(realized, 2),
        "total_pnl":          round(total, 2),
        "total_pnl_pct":      round(total / deployed * 100, 2) if deployed else 0.0,
        "unrealized_pnl_pct": round(unrealized / open_cost * 100, 2) if open_cost else 0.0,
        "nifty_return_pct":   round(nifty_ret, 2) if nifty_ret is not None else None,
        "alpha_pct":          round(alpha, 2) if alpha is not None else None,
    }


def save_daily_snapshot(client, dry_run: bool = True) -> dict:
    """
    Compute portfolio-level metrics and upsert today's snapshot row.

    Returns: the snapshot dict.
    """
    log.info("=== Paper Portfolio: save_daily_snapshot (dry_run=%s) ===", dry_run)
    today = date.today()

    try:
        positions = _all_positions(client)
    except Exception as exc:
        log.error("Failed to fetch positions for snapshot: %s", exc)
        return {}

    open_positions   = [p for p in positions if p.get("status") == "OPEN"]
    closed_positions = [p for p in positions if p.get("status") == "CLOSED"]

    nifty_value = _fetch_current_price(NIFTY_SYMBOL)
    m = compute_pnl_metrics(positions, nifty_value, today)
    total_invested   = m["open_cost"]            # capital currently at work
    total_cur_value  = sum(_safe_float(p.get("current_value")) or 0 for p in open_positions)
    total_pnl        = m["total_pnl"]
    total_pnl_pct    = m["total_pnl_pct"]
    alpha_pct        = m["alpha_pct"]
    nifty_return_pct = m["nifty_return_pct"]
    unrealized_pnl, realized_pnl = m["unrealized_pnl"], m["realized_pnl"]

    snapshot = {
        "snapshot_date":       str(today),
        "total_invested":      round(total_invested, 2),
        "total_current_value": round(total_cur_value, 2),
        "unrealized_pnl":      round(unrealized_pnl, 2),
        "realized_pnl":        round(realized_pnl, 2),
        "total_pnl":           round(total_pnl, 2),
        "total_pnl_pct":       round(total_pnl_pct, 2),
        "open_positions":      len(open_positions),
        "closed_positions":    len(closed_positions),
        "nifty_value":         round(nifty_value, 2) if nifty_value else None,
        "nifty_return_pct":    round(nifty_return_pct, 2) if nifty_return_pct is not None else None,
        "alpha_pct":           round(alpha_pct, 2) if alpha_pct is not None else None,
    }

    log.info(
        "Snapshot: invested=₹%.0f pnl=₹%.0f (%.1f%%) alpha=%s open=%d closed=%d",
        total_invested, total_pnl, total_pnl_pct,
        f"{alpha_pct:.1f}%" if alpha_pct is not None else "N/A",
        len(open_positions), len(closed_positions),
    )

    if not dry_run:
        try:
            client.table("paper_portfolio_snapshots").upsert(snapshot, on_conflict="snapshot_date").execute()
            log.info("Snapshot saved for %s", today)
        except Exception as exc:
            log.error("Failed to save snapshot: %s", exc)

    return snapshot


def get_portfolio_summary(client) -> dict:
    """
    Return current paper portfolio summary for the API.
    Fetches open positions + latest snapshot + closed P&L stats.
    """
    try:
        open_positions = fetch_all(lambda: client.table("paper_portfolio_positions")
                                   .select("*").eq("status", "OPEN"))
        open_positions.sort(key=lambda p: str(p.get("entry_date") or ""), reverse=True)
    except Exception as exc:
        log.error("Failed to fetch open positions: %s", exc)
        open_positions = []

    try:
        closed_positions = (
            client.table("paper_portfolio_positions")
            .select(
                "symbol,entry_date,exit_date,entry_price,exit_price,"
                "quantity,allocation_inr,position_label,"
                "realized_pnl,realized_pnl_pct,alpha_pct,exit_reason"
            )
            .eq("status", "CLOSED")
            .order("exit_date", desc=True)
            .limit(200)
            .execute()
            .data or []
        )
    except Exception:
        closed_positions = []

    # Live P&L with the same definition as the snapshot (needs ALL positions,
    # not just the 200 most recent closed ones listed above).
    live_metrics: dict = {}
    try:
        live_metrics = compute_pnl_metrics(_all_positions(client), _fetch_current_price(NIFTY_SYMBOL))
    except Exception as exc:
        log.warning("live paper P&L metrics unavailable: %s", exc)

    try:
        latest_snapshot = (
            client.table("paper_portfolio_snapshots")
            .select("*")
            .order("snapshot_date", desc=True)
            .limit(1)
            .execute()
            .data or [{}]
        )[0]
    except Exception:
        latest_snapshot = {}

    # Closed stats
    alpha_vals  = [float(p["alpha_pct"]) for p in closed_positions if p.get("alpha_pct") is not None]
    pnl_vals    = [float(p["realized_pnl_pct"]) for p in closed_positions if p.get("realized_pnl_pct") is not None]
    wins        = sum(1 for v in pnl_vals if v > 0)
    win_rate    = round(wins / len(pnl_vals) * 100, 1) if pnl_vals else None
    avg_alpha   = round(sum(alpha_vals) / len(alpha_vals), 2) if alpha_vals else None

    return {
        "open_positions":     open_positions,
        "closed_count":       len(closed_positions),
        "trade_history":      closed_positions,
        # Snapshot row, overlaid with live metrics (incl. unrealized_pnl_pct and
        # deployed_capital, which the snapshot table has no column for).
        "summary":            {**latest_snapshot, **live_metrics},
        "win_rate":           win_rate,
        "avg_alpha_closed":   avg_alpha,
        "closed_count_total": len(closed_positions),
    }


# ─────────────────────────────────────────────────────────────────────────────
# Main entry point
# ─────────────────────────────────────────────────────────────────────────────

def run_paper_portfolio(dry_run: bool = True, backfill: bool = False) -> dict:
    """
    Main job entry point called by worker.py.

    - open_new_positions: seeds paper positions for any untracked BUY recs
    - update_open_positions: refreshes prices, handles exits
    - save_daily_snapshot: upserts today's portfolio-level metrics

    Set backfill=True to open BUY recs of any age, not just recent ones.
    """
    client = _supabase()
    if client is None:
        log.error("Supabase not configured")
        return {"error": "Supabase not configured"}

    log.info("=== Paper Portfolio run (dry_run=%s, backfill=%s) ===", dry_run, backfill)

    open_result   = open_new_positions(client, dry_run=dry_run, backfill=backfill)
    update_result = update_open_positions(client, dry_run=dry_run)
    snapshot      = save_daily_snapshot(client, dry_run=dry_run) if not dry_run else {}

    return {
        "open_new":   open_result,
        "updates":    update_result,
        "snapshot":   snapshot,
    }


def _print_report() -> None:
    client = _supabase()
    if client is None:
        print("Supabase not configured — set SUPABASE_URL and SUPABASE_SERVICE_KEY")
        return

    summary = get_portfolio_summary(client)
    snap    = summary.get("summary", {})

    print(f"\n{'='*60}")
    print("  BHARAT INTELLIGENCE — PAPER PORTFOLIO SUMMARY")
    print(f"{'='*60}")
    print(f"  Open positions        : {len(summary['open_positions'])}")
    print(f"  Closed positions      : {summary['closed_count']}")
    if snap:
        print(f"  Total invested        : ₹{snap.get('total_invested', 0):,.0f}")
        print(f"  Unrealized P&L        : ₹{snap.get('unrealized_pnl', 0):,.0f}")
        print(f"  Total P&L             : ₹{snap.get('total_pnl', 0):,.0f}  ({snap.get('total_pnl_pct', 0):.1f}% of capital deployed)")
        print(f"  Realized P&L          : ₹{snap.get('realized_pnl', 0):,.0f}")
        nrp = snap.get("nifty_return_pct")
        alp = snap.get("alpha_pct")
        if nrp is not None:
            print(f"  Nifty return (same period): {nrp:+.1f}%")
        if alp is not None:
            print(f"  Portfolio alpha       : {alp:+.1f}%")
    if summary.get("win_rate") is not None:
        print(f"  Win rate (closed)     : {summary['win_rate']:.1f}%")
    if summary.get("avg_alpha_closed") is not None:
        print(f"  Avg alpha (closed)    : {summary['avg_alpha_closed']:+.2f}%")
    print()
    if summary["open_positions"]:
        print("  Top open positions:")
        for p in summary["open_positions"][:5]:
            pnl = p.get("unrealized_pnl_pct") or 0
            print(f"    {p['symbol']:15s}  entry=₹{p.get('entry_price',0):,.0f}  pnl={pnl:+.1f}%  {p.get('position_label','')}")
    print(f"{'='*60}")


# ─────────────────────────────────────────────────────────────────────────────
# CLI
# ─────────────────────────────────────────────────────────────────────────────

if __name__ == "__main__":
    import logging as _logging
    from dotenv import load_dotenv
    load_dotenv()

    _logging.basicConfig(
        level=_logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s — %(message)s",
    )

    parser = argparse.ArgumentParser(description="Bharat Intelligence — Paper Portfolio (P5-B)")
    parser.add_argument("--run",      action="store_true", help="Live run — write to DB (default: dry run)")
    parser.add_argument("--backfill", action="store_true", help="Process all historical BUY recs")
    parser.add_argument("--report",   action="store_true", help="Print summary and exit")
    args = parser.parse_args()

    if args.report:
        _print_report()
        sys.exit(0)

    result = run_paper_portfolio(dry_run=not args.run, backfill=args.backfill)
    opened = result.get("open_new", {}).get("opened", 0)
    closed = result.get("updates", {}).get("closed", 0)
    upd    = result.get("updates", {}).get("updated", 0)
    print(f"\nDone: opened={opened} updated={upd} closed={closed}")
