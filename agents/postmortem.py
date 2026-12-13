"""
agents/postmortem.py — why each closed call won or lost (WP-026, ADR-006)

Why this exists
---------------
outcome_tracker resolves each call to HIT / PARTIAL / MISS at 90 days, but not
WHY. A call can lose because its thesis broke, because it was right too early,
because the whole market fell, or because a stop shook it out before it
recovered. Those failures need different fixes. Without a cause, "the hit rate
is 47 %" cannot tell us which part of the system to change. The method follows
tradermonty's Signal Postmortem / Trade Performance Coach skills, re-implemented
deterministically here. No LLM.

Labels (first match wins)
-------------------------
  MARKET_DRAG             beat the Nifty (alpha > 0) but lost money (return < 0)
  STOPPED_THEN_RECOVERED  the stop was touched (daily low) yet the price at the
                          horizon is above entry: the stop rule cost the trade
  THESIS_BROKE            lost to the Nifty, and during the hold a re-check found
                          the thesis broken: a discovery call marked WEAKENED by
                          the re-checker, or a holding review with thesis BROKEN or
                          fundamental danger WARNING/CRITICAL
  TIMING                  lost to the Nifty after being up >= 10 % at some point
                          (maximum favourable excursion): right idea, exit missed
  WORKED                  alpha > 0
  NO_EDGE                 lost to the Nifty with none of the above
  NO_DATA                 no price path to judge from (never a guess)

THESIS_BROKE and TIMING apply only to calls that lost to the Nifty. A winning call
whose thesis later weakened still worked.

Conventions
-----------
- Path = adjusted daily bars strictly after the call date up to call date + 90
  days. Excursion and stop are measured against the adjusted close on or before
  the call date, so dividends and splits do not distort them. Return and alpha at
  the horizon come from recommendation_outcomes (stored as fractions).
- Stop = the call's stoploss as a % below its entry price. When none was saved
  (103 of 177 resolved discovery calls), 15 % below entry, the paper book's rule.
- Computed on read: nothing is persisted, so there is no migration.

Pure functions (classify, label_rows, summarise, render) are unit-tested; the
loaders are the only I/O.
"""

from __future__ import annotations

import logging
import math
import threading
import time
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Any, Iterable, Optional

log = logging.getLogger(__name__)

HORIZON_DAYS = 90
MFE_TIMING = 0.10          # +10 % at some point during the hold
DEFAULT_STOP_PCT = -0.15   # paper book's stop when the call saved none

MARKET_DRAG = "MARKET_DRAG"
STOPPED_THEN_RECOVERED = "STOPPED_THEN_RECOVERED"
THESIS_BROKE = "THESIS_BROKE"
TIMING = "TIMING"
WORKED = "WORKED"
NO_EDGE = "NO_EDGE"
NO_DATA = "NO_DATA"
LABELS = (WORKED, MARKET_DRAG, STOPPED_THEN_RECOVERED, THESIS_BROKE, TIMING, NO_EDGE, NO_DATA)

MEANING = {
    WORKED: "beat the Nifty",
    MARKET_DRAG: "beat the Nifty but lost money: the market fell",
    STOPPED_THEN_RECOVERED: "stop touched, price above entry at the horizon",
    THESIS_BROKE: "lost to the Nifty after a re-check found the thesis broken",
    TIMING: "lost to the Nifty after being up >= 10 %",
    NO_EDGE: "lost to the Nifty, no other cause found",
    NO_DATA: "no price path to judge from",
}


# ─────────────────────────────────────────────────────────────────────────────
# Helpers
# ─────────────────────────────────────────────────────────────────────────────

def _f(v: Any) -> Optional[float]:
    try:
        x = float(v)
    except (TypeError, ValueError):
        return None
    return x if math.isfinite(x) else None


def _d(v: Any) -> Optional[date]:
    if isinstance(v, datetime):
        return v.date()
    if isinstance(v, date):
        return v
    try:
        return date.fromisoformat(str(v)[:10])
    except (TypeError, ValueError):
        return None


def _dates(index) -> list[date]:
    return [d.date() if hasattr(d, "date") else d for d in index]


# ─────────────────────────────────────────────────────────────────────────────
# Classification (pure)
# ─────────────────────────────────────────────────────────────────────────────

@dataclass
class PathStats:
    ref_close: float        # adjusted close on or before the call date
    max_high: float         # highest high during the hold
    min_low: float          # lowest low during the hold
    bars: int


def path_stats(hist: Optional[Any], call_date: date, horizon_days: int = HORIZON_DAYS) -> Optional[PathStats]:
    """Excursion stats from a DataFrame with High/Low/Close; None when unusable."""
    if hist is None or len(hist) == 0:
        return None
    days = _dates(hist.index)
    end = call_date + timedelta(days=horizon_days)
    before = [i for i, d in enumerate(days) if d <= call_date]
    during = [i for i, d in enumerate(days) if call_date < d <= end]
    if not before or not during:
        return None
    ref = _f(hist["Close"].iloc[before[-1]])
    highs = [_f(hist["High"].iloc[i]) for i in during]
    lows = [_f(hist["Low"].iloc[i]) for i in during]
    highs = [h for h in highs if h is not None]
    lows = [lo for lo in lows if lo is not None]
    if not ref or ref <= 0 or not highs or not lows:
        return None
    return PathStats(ref, max(highs), min(lows), len(during))


def classify(alpha: Optional[float], ret: Optional[float], stats: Optional[PathStats],
             stop_pct: float = DEFAULT_STOP_PCT, thesis_broke: bool = False,
             thesis_reason: str = "") -> tuple[str, str]:
    """
    (label, reason) for one resolved call. alpha and ret are fractions at the
    horizon; stop_pct is negative (e.g. -0.15).
    """
    if alpha is None or ret is None or stats is None:
        return NO_DATA, "no price path or no resolved return"
    mfe = stats.max_high / stats.ref_close - 1
    mae = stats.min_low / stats.ref_close - 1
    stop_hit = mae <= stop_pct

    if alpha > 0 and ret < 0:
        return MARKET_DRAG, f"return {ret:+.1%}, alpha {alpha:+.1%}"
    if stop_hit and ret > 0:
        return STOPPED_THEN_RECOVERED, (f"low {mae:+.1%} breached the {stop_pct:.0%} stop; "
                                        f"{ret:+.1%} at the horizon")
    if alpha <= 0 and thesis_broke:
        return THESIS_BROKE, thesis_reason or "thesis broken at a re-check during the hold"
    if alpha <= 0 and mfe >= MFE_TIMING:
        return TIMING, f"up {mfe:+.1%} at best, alpha {alpha:+.1%} at the horizon"
    if alpha > 0:
        return WORKED, f"alpha {alpha:+.1%}"
    return NO_EDGE, f"alpha {alpha:+.1%}, best {mfe:+.1%}, worst {mae:+.1%}"


def stop_pct_for(rec: Optional[dict], entry_price: Optional[float]) -> float:
    """The call's stop as a fraction below entry, else the paper book's 15 %."""
    stop = _f((rec or {}).get("stoploss"))
    if stop and entry_price and entry_price > 0 and stop < entry_price:
        return stop / entry_price - 1
    return DEFAULT_STOP_PCT


def thesis_events(rec: Optional[dict], reviews: list[dict], call_date: date,
                  horizon_days: int = HORIZON_DAYS) -> tuple[bool, str]:
    """
    Did a re-check during the hold find the thesis broken?
    - discovery: call_status WEAKENED with last_rescored_at inside the hold
    - holdings: a HOLDING_REVIEW for the symbol inside the hold with thesis BROKEN
      or fundamental danger WARNING/CRITICAL
    """
    end = call_date + timedelta(days=horizon_days)
    md = (rec or {}).get("metadata") or {}
    rescored = _d(md.get("last_rescored_at"))
    if md.get("call_status") == "WEAKENED" and rescored and call_date < rescored <= end:
        return True, f"re-check {rescored}: {md.get('status_reason') or 'thesis weakened'}"
    for rv in reviews:
        when = _d(rv.get("created_at"))
        if not when or not (call_date < when <= end):
            continue
        rmd = rv.get("metadata") or {}
        if rmd.get("thesis_status") == "BROKEN":
            return True, f"holding review {when}: thesis BROKEN"
        if rmd.get("danger_level") in ("WARNING", "CRITICAL"):
            return True, f"holding review {when}: danger {rmd.get('danger_level')}"
    return False, ""


def label_rows(outcomes: list[dict], recs: dict[str, dict], reviews_by_ticker: dict[str, list[dict]],
               paths: dict[str, Any]) -> list[dict]:
    """
    One label per resolved outcome row. outcomes need rec_id, symbol, rec_date,
    entry_price, price_t90, alpha_t90 (fraction). Returns
    [{rec_id, symbol, rec_date, source, alpha, label, reason}].
    """
    out = []
    for o in outcomes:
        call_date = _d(o.get("rec_date"))
        rec = recs.get(o.get("rec_id"))
        sym = str(o.get("symbol") or "")
        entry = _f(o.get("entry_price"))
        p90 = _f(o.get("price_t90"))
        alpha = _f(o.get("alpha_t90"))
        ret = (p90 / entry - 1) if (p90 and entry) else None
        stats = path_stats(paths.get(sym), call_date) if call_date else None
        broke, why = (thesis_events(rec, reviews_by_ticker.get(sym.split(".")[0], []), call_date)
                      if call_date else (False, ""))
        label, reason = classify(alpha, ret, stats, stop_pct_for(rec, entry), broke, why)
        source = "unknown" if rec is None else ("discovery" if rec.get("is_discovery") else "portfolio")
        out.append({"rec_id": o.get("rec_id"), "symbol": sym, "rec_date": str(call_date),
                    "source": source, "alpha": alpha, "label": label, "reason": reason})
    return out


# ─────────────────────────────────────────────────────────────────────────────
# Summary and report (pure)
# ─────────────────────────────────────────────────────────────────────────────

def summarise(labelled: list[dict]) -> dict[str, dict]:
    """{label: {n, by_source: {source: n}, mean_alpha_pct}} in LABELS order (only labels present)."""
    out: dict[str, dict] = {}
    for lab in LABELS:
        rows = [r for r in labelled if r["label"] == lab]
        if not rows:
            continue
        alphas = [r["alpha"] for r in rows if r.get("alpha") is not None]
        by_src: dict[str, int] = {}
        for r in rows:
            by_src[r["source"]] = by_src.get(r["source"], 0) + 1
        out[lab] = {"n": len(rows), "by_source": by_src,
                    "mean_alpha_pct": (sum(alphas) / len(alphas) * 100) if alphas else None}
    return out


def render(labelled: list[dict]) -> str:
    """Markdown table for the evidence pack."""
    if not labelled:
        return "- no resolved 90-day calls yet"
    s = summarise(labelled)
    sources = sorted({r["source"] for r in labelled})
    head = "| Label | Meaning | n | " + " | ".join(sources) + " | Mean alpha |"
    sep = "|---|---|---|" + "---|" * len(sources) + "---|"
    lines = [f"{len(labelled)} resolved 90-day calls, every one labelled (first matching rule wins).", "",
             head, sep]
    for lab, v in s.items():
        ma = "—" if v["mean_alpha_pct"] is None else f"{v['mean_alpha_pct']:+.1f} pts"
        cells = " | ".join(str(v["by_source"].get(src, 0)) for src in sources)
        lines.append(f"| {lab} | {MEANING[lab]} | {v['n']} | {cells} | {ma} |")
    total = sum(v["n"] for v in s.values())
    lines.append(f"| **Total** | | **{total}** | " + " | ".join(
        str(sum(1 for r in labelled if r['source'] == src)) for src in sources) + " | |")
    lines += ["", "_Stop = the call's stoploss, else 15 % below entry. Excursions use adjusted daily "
                  "highs/lows after the call date. Source: `agents/postmortem.py` (WP-026)._"]
    return "\n".join(lines)


# ─────────────────────────────────────────────────────────────────────────────
# I/O
# ─────────────────────────────────────────────────────────────────────────────

def _page(q_fn, page: int = 1000) -> list[dict]:
    out, start = [], 0
    while True:
        rows = q_fn().range(start, start + page - 1).execute().data or []
        out.extend(rows)
        if len(rows) < page:
            return out
        start += page


def load_resolved(client) -> list[dict]:
    """Resolved 90-day BUY outcomes (the only resolved action today)."""
    return _page(lambda: client.table("recommendation_outcomes")
                 .select("rec_id,symbol,action,rec_date,entry_price,price_t90,alpha_t90")
                 .not_.is_("alpha_t90", "null").eq("action", "BUY"))


def load_recs(client, rec_ids: Iterable[str]) -> dict[str, dict]:
    ids = sorted({r for r in rec_ids if r})
    out: dict[str, dict] = {}
    for i in range(0, len(ids), 100):
        rows = (client.table("recommendations").select("id,symbol,is_discovery,stoploss,metadata")
                .in_("id", ids[i:i + 100]).execute().data or [])
        out.update({r["id"]: r for r in rows})
    return out


def load_reviews(client) -> dict[str, list[dict]]:
    """HOLDING_REVIEW rows by base ticker (thesis status and danger per day)."""
    rows = _page(lambda: client.table("recommendations").select("symbol,created_at,metadata")
                 .eq("metadata->>kind", "HOLDING_REVIEW"))
    out: dict[str, list[dict]] = {}
    for r in rows:
        out.setdefault(str(r.get("symbol") or "").split(".")[0], []).append(r)
    return out


def _yf(symbol: str) -> str:
    s = str(symbol or "").upper()
    return s if s.endswith((".NS", ".BO")) else f"{s}.NS"


def compute(client) -> list[dict]:
    """Load everything and label every resolved call."""
    from agents.residual_alpha import fetch_history

    outcomes = load_resolved(client)
    if not outcomes:
        return []
    for o in outcomes:
        o["symbol"] = _yf(o.get("symbol"))
    recs = load_recs(client, (o.get("rec_id") for o in outcomes))
    try:
        reviews = load_reviews(client)
    except Exception as exc:
        log.warning("postmortem: holding reviews unreadable (%s) — discovery re-checks only", exc)
        reviews = {}
    dates = [d for o in outcomes if (d := _d(o.get("rec_date")))]
    paths = fetch_history({o["symbol"] for o in outcomes}, min(dates) - timedelta(days=10),
                          max(dates) + timedelta(days=HORIZON_DAYS + 1),
                          fields=("High", "Low", "Close"), include_nifty=False)
    labelled = label_rows(outcomes, recs, reviews, paths)
    missing = sum(1 for r in labelled if r["label"] == NO_DATA)
    if missing:
        log.warning("postmortem: %d of %d resolved calls have no price path (NO_DATA)", missing, len(labelled))
    return labelled


def report(client) -> str:
    return render(compute(client))


# ─────────────────────────────────────────────────────────────────────────────
# API cache: labels by rec_id, refreshed in the background
# ─────────────────────────────────────────────────────────────────────────────

CACHE_TTL_S = 6 * 3600
_cache: dict = {"ts": 0.0, "labels": {}, "running": False}
_lock = threading.Lock()


def _refresh(client) -> None:
    try:
        labelled = compute(client)
        with _lock:
            _cache["labels"] = {r["rec_id"]: {"label": r["label"], "reason": r["reason"]}
                                for r in labelled if r.get("rec_id")}
            _cache["ts"] = time.time()
    except Exception as exc:
        log.warning("postmortem: background refresh failed: %s", exc)
    finally:
        with _lock:
            _cache["running"] = False


def cached_labels(client, now: Optional[float] = None,
                  start: Any = None) -> tuple[dict[str, dict], Optional[float]]:
    """
    Labels by rec_id and when they were computed. Never blocks on a price
    download: when the cache is stale it starts one background refresh and
    returns what it has (possibly nothing). `start` runs the refresh (default: a
    daemon thread); tests pass a synchronous one.
    """
    now = time.time() if now is None else now
    with _lock:
        stale = not _cache["ts"] or now - _cache["ts"] > CACHE_TTL_S
        kick = stale and not _cache["running"] and client is not None
        if kick:
            _cache["running"] = True
        labels, ts = dict(_cache["labels"]), (_cache["ts"] or None)
    if kick:
        runner = start or (lambda fn: threading.Thread(target=fn, daemon=True, name="postmortem").start())
        runner(lambda: _refresh(client))
    return labels, ts
