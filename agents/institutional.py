"""
agents/institutional.py — stock-level institutional activity.

Why it changed (2026-11-30)
---------------------------
The agent used to score every stock from MARKET-wide FII/DII flows (±30 of its
range) plus a bulk-deal API that NSE blocks from servers, falling back to
yfinance holders that report ~0 % for Indian stocks. On 2026-11-30 all 24
holdings scored 85 STRONG_BUY from the same "FIIs bought ₹19,264 Cr" number —
about +5 composite points to every stock, telling nothing apart.

Daily FII flows per stock are not published. What is, per stock:
  • quarterly FII / DII holding % (screener.in shareholding table)
  • named-client bulk/block deals (NSE archives → bulk_block_deals)
  • daily delivery % (NSE archives → stock_delivery_daily)
  • promoter holding trend (data/insider_signal.py)

Market-wide flows remain in the output as context (and feed the
institutional_flows table via the orchestrator) but no longer move the score.

Entry point: analyse(symbol, promoter_pledging=None) -> dict
"""

import logging
import os
import sys
import time
from datetime import date, timedelta
from typing import Optional

from dotenv import load_dotenv

load_dotenv()

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

from data.fetchers import get_nse_fii_dii  # noqa: E402
from data.insider_signal import get_promoter_signal  # noqa: E402  # P3-C-P6

log = logging.getLogger(__name__)
AGENT_NAME = "institutional"


# ──────────────────────────────────────────────────────────────────────────────
# Supabase: rolling flow history
# ──────────────────────────────────────────────────────────────────────────────

def _fetch_historical_flows(sessions: int = 10) -> list[dict]:
    """
    Pull the last `sessions` rows of FII/DII data from Supabase daily_runs
    or a dedicated flow cache.  Falls back to an empty list if Supabase is
    unconfigured — callers handle missing history gracefully.

    Returns list of {date, fii_net, dii_net} sorted oldest-first.

    Zero-filter: rows where BOTH fii_net=0.0 AND dii_net=0.0 are treated as
    missing-data placeholders (not real zero-flow trading days).  Real zero-flow
    days (market holidays, rare genuine flat days) are extremely uncommon and
    would have at least one non-zero field.  Storing 0.0 has been the system's
    default when the NSE API was blocked and no live data was available.
    Excluding these prevents stale zeros from masking a NO_DATA state.
    """
    url = os.environ.get("SUPABASE_URL")
    key = os.environ.get("SUPABASE_SERVICE_KEY")
    if not url or not key:
        return []
    try:
        from supabase import create_client
        # Fetch more rows than needed so we still have enough after zero-filtering
        client = create_client(url, key)
        # Try with fii_buy/fii_sell columns (requires add_institutional_flows_buysell.sql
        # migration to have been applied).  Fall back to net-only columns if the migration
        # has not been run yet (PGRST column-not-found → HTTP 400).
        try:
            resp = (
                client.table("institutional_flows")
                .select("session_date, fii_net, dii_net, fii_buy, fii_sell")
                .order("session_date", desc=True)
                .limit(sessions * 3)
                .execute()
            )
        except Exception as col_exc:
            err_str = str(col_exc).lower()
            if "fii_buy" in err_str or "fii_sell" in err_str or "pgrst" in err_str or "400" in err_str:
                log.info(
                    "_fetch_historical_flows: fii_buy/fii_sell columns not yet in DB "
                    "(run add_institutional_flows_buysell.sql migration) — falling back "
                    "to net-only columns. Error: %s", col_exc
                )
                resp = (
                    client.table("institutional_flows")
                    .select("session_date, fii_net, dii_net")
                    .order("session_date", desc=True)
                    .limit(sessions * 3)
                    .execute()
                )
            else:
                raise
        rows = resp.data or []
        # Filter: skip rows where both fii_net and dii_net are 0 or None
        # (treat as data-unavailable placeholders, not real zero-flow days)
        valid = [
            r for r in rows
            if (r.get("fii_net") or 0.0) != 0.0 or (r.get("dii_net") or 0.0) != 0.0
        ]
        if not valid:
            log.warning(
                "_fetch_historical_flows: all %d DB rows have fii_net=dii_net=0 "
                "(stale placeholders). Treating as no data available.",
                len(rows),
            )
        # Sort oldest-first and keep only the requested number of sessions
        valid_sorted = sorted(valid, key=lambda r: r.get("session_date", ""))
        return valid_sorted[-sessions:]
    except Exception as exc:
        log.debug("Supabase flow fetch failed (non-critical): %s", exc)
        return []


def _store_flow(session_date: str, fii_net: float, dii_net: float) -> None:
    """Upsert today's FII/DII flow into Supabase institutional_flows."""
    url = os.environ.get("SUPABASE_URL")
    key = os.environ.get("SUPABASE_SERVICE_KEY")
    if not url or not key:
        return
    try:
        from supabase import create_client
        create_client(url, key).table("institutional_flows").upsert({
            "session_date": session_date,
            "fii_net": fii_net,
            "dii_net": dii_net,
        }, on_conflict="session_date").execute()
    except Exception as exc:
        log.debug("Supabase flow store failed (non-critical): %s", exc)


def _save_institutional_flows(result: dict, client) -> None:
    """
    Upsert today's market-wide FII/DII flow into institutional_flows.

    Designed to be called ONCE per pipeline run from the orchestrator
    save_recs node, using the Supabase client already open for the run.
    Supplements the per-symbol _store_flow() calls inside analyse() by
    ensuring the write always happens even when get_nse_fii_dii() fails
    mid-pipeline, and adds fii_buy/fii_sell when available.
    """
    fii_net      = result.get("today_fii_net")
    dii_net      = result.get("today_dii_net")
    if fii_net is None and dii_net is None:
        log.debug("_save_institutional_flows: no live data in result, skipping")
        return
    session_date = result.get("today_date") or date.today().isoformat()
    try:
        client.table("institutional_flows").upsert(
            {
                "session_date": session_date,
                "fii_net":      float(fii_net)  if fii_net  is not None else None,
                "dii_net":      float(dii_net)  if dii_net  is not None else None,
                "fii_buy":      result.get("today_fii_buy"),
                "fii_sell":     result.get("today_fii_sell"),
            },
            on_conflict="session_date",
        ).execute()
        log.info(
            "institutional_flows upserted: date=%s fii_net=%.0f dii_net=%.0f",
            session_date, fii_net or 0, dii_net or 0,
        )
    except Exception as exc:
        log.warning("_save_institutional_flows failed (non-critical): %s", exc)


def _write_agent_performance() -> None:
    url = os.environ.get("SUPABASE_URL")
    key = os.environ.get("SUPABASE_SERVICE_KEY")
    if not url or not key:
        return
    try:
        from supabase import create_client
        create_client(url, key).table("agent_performance").insert({
            "agent_name": AGENT_NAME,
            "accuracy_90d": None,
            "hallucination_rate": None,
            "trend": "STABLE",
            "audit_date": date.today().isoformat(),
        }).execute()
    except Exception as exc:
        log.warning("agent_performance write failed: %s", exc)


# ──────────────────────────────────────────────────────────────────────────────
# Flow aggregation
# ──────────────────────────────────────────────────────────────────────────────

def _build_flow_history(
    live: Optional[dict],
    historical: list[dict],
    sessions: int,
) -> list[dict]:
    """
    Merge live (today's) flow with Supabase history.
    Returns list of up to `sessions` records, oldest-first.
    """
    rows = list(historical)           # already sorted oldest-first
    if live:
        today = live.get("date", date.today().isoformat())
        # Avoid duplicating today if already stored
        if not rows or rows[-1].get("session_date", rows[-1].get("date")) != today:
            rows.append({"session_date": today,
                         "fii_net": live["fii_net"],
                         "dii_net": live["dii_net"]})
    return rows[-sessions:]           # keep most recent N


def _net_totals(rows: list[dict]) -> tuple[float, float]:
    """Return (fii_net_total, dii_net_total) across all rows."""
    fii = sum(float(r.get("fii_net") or 0) for r in rows)
    dii = sum(float(r.get("dii_net") or 0) for r in rows)
    return round(fii, 2), round(dii, 2)


def _consecutive_direction(rows: list[dict], key: str, direction: str) -> int:
    """
    Count the longest streak of sessions where `key` has the given `direction`
    ('buy' if value > 0, 'sell' if value < 0), reading backwards from most recent.
    """
    streak = 0
    for r in reversed(rows):
        val = float(r.get(key) or 0)
        if direction == "buy"  and val > 0:
            streak += 1
        elif direction == "sell" and val < 0:
            streak += 1
        else:
            break
    return streak


# ──────────────────────────────────────────────────────────────────────────────
# Market-wide flows — CONTEXT ONLY (identical for every stock; never scored)
# ──────────────────────────────────────────────────────────────────────────────

_MARKET_TTL_S = 900
_market_cache: dict = {}


def _market_flows() -> dict:
    """Live + 10-session FII/DII market flows, cached 15 min (same for every symbol)."""
    if _market_cache and time.time() - _market_cache.get("_ts", 0) < _MARKET_TTL_S:
        return _market_cache
    live = None
    try:
        live = get_nse_fii_dii()
    except Exception as exc:
        log.warning("institutional: market FII/DII fetch failed (context only): %s", exc)
    try:
        historical = _fetch_historical_flows(sessions=10)
    except Exception as exc:
        log.warning("institutional: market flow history failed (context only): %s", exc)
        historical = []
    rows_10d = _build_flow_history(live, historical, sessions=10)
    rows_5d = rows_10d[-5:]
    fii_5d, dii_5d = _net_totals(rows_5d)
    _market_cache.clear()
    _market_cache.update({
        "_ts": time.time(), "live": live, "rows_10d": rows_10d,
        "fii_net_5d": fii_5d if rows_5d else None, "dii_net_5d": dii_5d if rows_5d else None,
        "fii_buy_streak": _consecutive_direction(rows_5d, "fii_net", "buy"),
        "sessions": len(rows_5d),
    })
    return _market_cache


# ──────────────────────────────────────────────────────────────────────────────
# Stock-level inputs
# ──────────────────────────────────────────────────────────────────────────────

# Client types whose buying/selling counts as institutional (data/nse_archives.py)
_INSTITUTIONS = ("FII", "MF", "INSURANCE", "BANK")
_DEAL_WINDOW_DAYS = 30
_DELIVERY_ROWS = 100            # ~ 5 months of trading days


def _nse_symbol(symbol: str) -> str:
    """NSE ticker for the archive tables. Brand names resolve through the symbol
    map (IHCL → INDHOTEL, HITACHIENERGYINDIA → POWERINDIA); a BSE-only stock
    keeps its code and simply has no NSE rows."""
    base = symbol.upper().replace(".NS", "").replace(".BO", "").strip()
    try:
        from data.symbol_map import YF_SYMBOL_MAP
        mapped = YF_SYMBOL_MAP.get(base)
    except Exception as exc:
        log.warning("institutional: symbol map unavailable (%s)", exc)
        mapped = None
    if mapped and mapped.endswith(".NS"):
        return mapped[:-3]
    return base


def _db():
    from data.candidate_ledger import get_client
    return get_client()


def _fetch_deals(client, sym: str, today: date) -> Optional[list[dict]]:
    """Institutional, non-round-trip bulk/block deals in the last 30 days; None if unreadable."""
    if client is None:
        return None
    try:
        since = (today - timedelta(days=_DEAL_WINDOW_DAYS)).isoformat()
        return (client.table("bulk_block_deals")
                .select("deal_date,kind,client_name,client_type,side,value_cr,round_trip")
                .eq("symbol", sym).gte("deal_date", since)
                .execute().data or [])
    except Exception as exc:
        log.warning("institutional(%s): bulk/block deals unreadable: %s", sym, exc)
        return None


def _fetch_delivery(client, sym: str) -> list[dict]:
    """Latest ~100 trading days of delivery data, oldest first."""
    if client is None:
        return []
    try:
        rows = (client.table("stock_delivery_daily")
                .select("trade_date,series,close,deliv_pct,turnover_lacs")
                .eq("symbol", sym).in_("series", ["EQ", "BE", "BZ", "SM", "ST"])
                .order("trade_date", desc=True).limit(_DELIVERY_ROWS)
                .execute().data or [])
        return list(reversed(rows))
    except Exception as exc:
        log.warning("institutional(%s): delivery history unreadable: %s", sym, exc)
        return []


def _fetch_ownership(symbol: str) -> dict:
    """Quarterly FII/DII/promoter % from screener history (cached across agents)."""
    try:
        from data.fetchers import get_screener_history
        h = get_screener_history(_nse_symbol(symbol)) or {}
    except Exception as exc:
        log.warning("institutional(%s): screener history failed: %s", symbol, exc)
        return {}
    return {"quarters": h.get("promoter_holding_quarters") or [],
            "fii": h.get("fii_holding_history") or [],
            "dii": h.get("dii_holding_history") or []}


# ──────────────────────────────────────────────────────────────────────────────
# Scoring — four stock-level parts around a neutral 50 (max 100, min 0)
# ──────────────────────────────────────────────────────────────────────────────
#   ownership trend   ±20   change in FII % + DII % (last quarter, last 4 quarters)
#   bulk/block deals  ±12.5 net institutional ₹, in days of the stock's turnover
#   delivery          ±10   20-day delivery % vs its 90-day level, signed by price
#   promoter trend    ±7.5  ACCUMULATING / DISTRIBUTING (data/insider_signal.py)
OWNERSHIP_MAX, DEALS_MAX, DELIVERY_MAX, PROMOTER_MAX = 20.0, 12.5, 10.0, 7.5


def _clamp(x: float, lim: float) -> float:
    return max(-lim, min(lim, x))


def _vals(series: list) -> list[float]:
    out = []
    for v in series:
        try:
            out.append(float(v))
        except (TypeError, ValueError):
            out.append(None)
    return out


def _change(series: list, quarters_back: int) -> Optional[float]:
    s = _vals(series)
    if len(s) <= quarters_back or s[-1] is None or s[-1 - quarters_back] is None:
        return None
    return round(s[-1] - s[-1 - quarters_back], 2)


def score_ownership(own: dict) -> dict:
    """FII and DII % change. FII selling that DII absorbs nets to ~0 (neutral)."""
    f1, d1 = _change(own.get("fii", []), 1), _change(own.get("dii", []), 1)
    f4, d4 = _change(own.get("fii", []), 4), _change(own.get("dii", []), 4)
    if f1 is None and d1 is None:
        return {"available": False, "points": 0.0, "note": "No quarterly FII/DII history"}
    c1 = (f1 or 0) + (d1 or 0)
    c4 = (f4 or 0) + (d4 or 0) if (f4 is not None or d4 is not None) else 0.0
    # +1 pp combined in a quarter → +8; +3 pp over a year → +9
    pts = _clamp(_clamp(c1 * 8, 12) + _clamp(c4 * 3, 8), OWNERSHIP_MAX)
    quarters = own.get("quarters") or []
    latest = quarters[-1] if quarters else "latest quarter"
    parts = []
    if f1 is not None:
        parts.append(f"FII {'+' if f1 >= 0 else ''}{f1} pp")
    if d1 is not None:
        parts.append(f"DII {'+' if d1 >= 0 else ''}{d1} pp")
    return {"available": True, "points": round(pts, 1), "fii_change_1q_pp": f1,
            "dii_change_1q_pp": d1, "fii_change_4q_pp": f4, "dii_change_4q_pp": d4,
            "fii_pct": _vals(own.get("fii", []))[-1] if own.get("fii") else None,
            "dii_pct": _vals(own.get("dii", []))[-1] if own.get("dii") else None,
            "quarter": latest,
            "note": f"{latest}: {', '.join(parts)} vs the previous quarter"}


def _avg_turnover_cr(delivery: list[dict], n: int = 20) -> Optional[float]:
    t = [float(r["turnover_lacs"]) / 100 for r in delivery[-n:] if r.get("turnover_lacs")]
    return sum(t) / len(t) if t else None


def score_deals(deals: Optional[list[dict]], delivery: list[dict]) -> dict:
    """Net institutional ₹ (round trips excluded), scaled by the stock's daily turnover."""
    if deals is None:
        return {"available": False, "points": 0.0, "note": "bulk/block deal table unreadable"}
    inst = [d for d in deals if d.get("client_type") in _INSTITUTIONS and not d.get("round_trip")]
    buy = sum(float(d["value_cr"]) for d in inst if d["side"] == "BUY")
    sell = sum(float(d["value_cr"]) for d in inst if d["side"] == "SELL")
    net = round(buy - sell, 2)
    by_type: dict[str, float] = {}
    for d in inst:
        sign = 1 if d["side"] == "BUY" else -1
        by_type[d["client_type"]] = round(by_type.get(d["client_type"], 0) + sign * float(d["value_cr"]), 2)
    if not inst:
        return {"available": True, "points": 0.0, "net_cr": 0.0, "deals": 0, "by_type": {},
                "note": f"No institutional bulk/block deals in {_DEAL_WINDOW_DAYS} days"}
    adv = _avg_turnover_cr(delivery)
    # net buying worth 2.5 days of normal turnover → full ±12.5
    pts = _clamp(net / adv * 5, DEALS_MAX) if adv else _clamp(net / 20, DEALS_MAX)
    who = ", ".join(f"{k} {'+' if v >= 0 else ''}{v:.0f} Cr" for k, v in sorted(by_type.items()))
    return {"available": True, "points": round(pts, 1), "net_cr": net, "deals": len(inst),
            "by_type": by_type, "avg_turnover_cr": round(adv, 2) if adv else None,
            "note": f"Institutional deals in {_DEAL_WINDOW_DAYS} days: {who}"}


def score_delivery(delivery: list[dict]) -> dict:
    """Rising delivery with rising price = accumulation; with falling price = distribution."""
    pct = [float(r["deliv_pct"]) for r in delivery if r.get("deliv_pct") is not None]
    closes = [float(r["close"]) for r in delivery if r.get("close")]
    if len(pct) < 40 or len(closes) < 21:
        return {"available": False, "points": 0.0,
                "note": f"Only {len(pct)} days of delivery data (need 40)"}
    d20 = sum(pct[-20:]) / 20
    d90 = sum(pct[-90:]) / len(pct[-90:])
    delta = round(d20 - d90, 1)
    move = round((closes[-1] / closes[-21] - 1) * 100, 1)
    if delta < 2:
        pts, read = 0.0, "no unusual delivery"
    else:
        pts = _clamp(delta * 0.5, DELIVERY_MAX) * (1 if move >= 0 else -1)
        read = "accumulation" if move >= 0 else "distribution"
    return {"available": True, "points": round(pts, 1), "deliv_pct_20d": round(d20, 1),
            "deliv_pct_90d": round(d90, 1), "price_change_20d_pct": move, "reading": read,
            "note": (f"Delivery {d20:.0f}% (20d) vs {d90:.0f}% (90d), price "
                     f"{'+' if move >= 0 else ''}{move}% in 20 days: {read}")}


def _get_insider_signal(symbol: str) -> tuple[float, str, dict]:
    """Promoter trend → ±7.5 (now symmetric: market FII flows no longer stand in for it)."""
    try:
        data = get_promoter_signal(symbol)
    except Exception as exc:
        log.warning("institutional(%s): promoter signal failed: %s", symbol, exc)
        return 0.0, "Promoter signal unavailable", {}
    sig = data.get("signal", "NEUTRAL")
    pts = PROMOTER_MAX if sig == "ACCUMULATING" else -PROMOTER_MAX if sig == "DISTRIBUTING" else 0.0
    return pts, f"Promoter {sig.lower()}: {data.get('note', '')}".strip(), data


def _detect_signals(own: dict, deals: dict, delivery: dict,
                    promoter_pledging: Optional[float]) -> list[dict]:
    """Stock-level danger / opportunity flags."""
    signals: list[dict] = []
    c1 = (own.get("fii_change_1q_pp") or 0) + (own.get("dii_change_1q_pp") or 0)
    triggers = []
    if own.get("available") and c1 <= -1.5:
        triggers.append(f"institutions_cut_{abs(c1):.1f}pp_last_quarter")
    if deals.get("available") and (deals.get("net_cr") or 0) < 0:
        triggers.append(f"institutional_net_selling_{abs(deals['net_cr']):.0f}cr_30d")
    if promoter_pledging is not None and promoter_pledging > 20:
        triggers.append(f"promoter_pledging_{promoter_pledging:.0f}pct_above_20")
    if delivery.get("reading") == "distribution":
        triggers.append("high_delivery_on_falling_price")
    if len(triggers) >= 3:
        signals.append({"type": "CRITICAL_DANGER", "label": "institutional_exit",
                        "triggers": triggers,
                        "description": "Institutions reducing: " + ", ".join(triggers)})
    elif len(triggers) == 2:
        signals.append({"type": "WARNING", "label": "partial_institutional_danger",
                        "triggers": triggers, "description": "2 institutional danger triggers active"})
    elif triggers:
        signals.append({"type": "WATCH", "label": "single_institutional_concern",
                        "triggers": triggers, "description": f"Monitoring: {triggers[0]}"})
    f1, d1 = own.get("fii_change_1q_pp"), own.get("dii_change_1q_pp")
    if (f1 or 0) >= 0.5 and (d1 or 0) >= 0.5 and delivery.get("reading") == "accumulation":
        signals.append({"type": "CRITICAL_OPPORTUNITY", "label": "fii_dii_both_adding",
                        "description": (f"FII +{f1} pp and DII +{d1} pp last quarter, with "
                                        f"delivery-backed accumulation")})
    return signals


# ──────────────────────────────────────────────────────────────────────────────
# Public entry point
# ──────────────────────────────────────────────────────────────────────────────

def analyse(symbol: str, promoter_pledging: Optional[float] = None) -> dict:
    """
    Stock-level institutional activity for one NSE symbol.

    Score = 50 + ownership trend (±20) + bulk/block deals (±12.5) + delivery (±10)
    + promoter trend (±7.5), clamped to 0–100. Market-wide FII/DII flows are
    reported in detail.market_flows (and fii_net_5d / dii_net_5d / today_*) as
    context and for the institutional_flows table — they do not move the score.

    data_quality: FULL (ownership + delivery) | PARTIAL (one of them) | NO_DATA.
    NO_DATA → signal NO_DATA, score 50: a data gap is not a bearish signal.
    """
    sym = _nse_symbol(symbol)
    today = date.today()
    data_sources: list[str] = []

    client = _db()
    own = score_ownership(_fetch_ownership(symbol))
    delivery_rows = _fetch_delivery(client, sym)
    deals = score_deals(_fetch_deals(client, sym, today), delivery_rows)
    delivery = score_delivery(delivery_rows)
    promoter_pts, promoter_note, promoter_raw = _get_insider_signal(symbol)
    market = _market_flows()

    if own["available"]:
        data_sources.append("screener_shareholding")
    if delivery["available"]:
        data_sources.append("nse_delivery")
    if deals["available"]:
        data_sources.append("nse_bulk_block_deals")
    if promoter_raw:
        data_sources.append("insider_promoter_signal")
    if market.get("sessions"):
        data_sources.append("nse_fii_dii_market_context")

    if own["available"] and delivery["available"]:
        data_quality = "FULL"
    elif own["available"] or delivery["available"]:
        data_quality = "PARTIAL"
    else:
        data_quality = "NO_DATA"

    raw = own["points"] + deals["points"] + delivery["points"] + promoter_pts
    total_score = 50 if data_quality == "NO_DATA" else int(round(max(0, min(100, 50 + raw))))

    danger_signals = _detect_signals(own, deals, delivery, promoter_pledging)
    critical_danger = any(s["type"] == "CRITICAL_DANGER" for s in danger_signals)
    critical_oppty = any(s["type"] == "CRITICAL_OPPORTUNITY" for s in danger_signals)

    if data_quality == "NO_DATA" and not critical_danger:
        signal = "NO_DATA"
    elif critical_danger:
        signal = "SELL"
    elif critical_oppty or total_score >= 72:
        signal = "STRONG_BUY"
    elif total_score >= 55:
        signal = "BUY"
    elif total_score >= 40:
        signal = "HOLD"
    elif total_score >= 25:
        signal = "AVOID"
    else:
        signal = "SELL"

    live = market.get("live")
    detail = {
        "ownership": own,
        "deals": deals,
        "delivery": delivery,
        "promoter": {"points": promoter_pts, "signal": promoter_raw.get("signal", "NEUTRAL"),
                     "current_holding": promoter_raw.get("current_holding"),
                     "change_1y": promoter_raw.get("change_1y"), "note": promoter_note},
        "raw_points": round(raw, 1),
        "market_flows": {   # context only — identical for every stock, not scored
            "fii_net_5d_cr": market.get("fii_net_5d"), "dii_net_5d_cr": market.get("dii_net_5d"),
            "fii_buy_streak": market.get("fii_buy_streak"), "sessions": market.get("sessions"),
        },
    }
    result = {
        "signal": signal,
        "score": total_score,
        "detail": detail,
        # stock-level headline numbers (read by discovery's upside narrative)
        "fii_change_1q_pp": own.get("fii_change_1q_pp"),
        "dii_change_1q_pp": own.get("dii_change_1q_pp"),
        "inst_deal_net_cr_30d": deals.get("net_cr"),
        # market context (unchanged keys; not scored)
        "fii_net_5d": market.get("fii_net_5d"),
        "dii_net_5d": market.get("dii_net_5d"),
        "danger_signals": danger_signals,
        "data_sources": data_sources,
        "data_quality": data_quality,
        "data_unavailable_note": ("No quarterly ownership history and under 40 days of delivery "
                                  "data — score held at 50; not a bearish signal."
                                  if data_quality == "NO_DATA" else ""),
        "agent_name": AGENT_NAME,
        # today's market values for the orchestrator's institutional_flows write
        "today_fii_net":  live["fii_net"] if live else None,
        "today_dii_net":  live["dii_net"] if live else None,
        "today_fii_buy":  live.get("fii_buy") if live else None,
        "today_fii_sell": live.get("fii_sell") if live else None,
        "today_date":     live.get("date", today.isoformat()) if live else today.isoformat(),
    }

    try:
        _write_agent_performance()
    except Exception as exc:
        log.warning("Persisting agent run failed (non-critical): %s", exc)
    return result


if __name__ == "__main__":
    import json
    sym = sys.argv[1] if len(sys.argv) > 1 else "RELIANCE"
    print(json.dumps(analyse(sym), indent=2, default=str))
