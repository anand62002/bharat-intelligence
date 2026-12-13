"""
agents/results_note.py — WP-029 (ADR-001): a short note when a holding reports.

When a holding publishes quarterly results the user heard nothing until the
next 06:00 run re-scored it. This writes the analyst's first deliverable — what
the numbers were and what they do to the thesis — the evening the results land.

Numbers from code, narrative from the LLM (ADR-001):
  • every figure (YoY / QoQ growth, margin change, thesis claims re-tested) is
    computed here from screener's quarterly P&L (data/fetchers.py
    quarterly_results);
  • one Haiku call writes ≤150 words from those numbers only. A note citing any
    number that is not in its input is rejected and replaced by a template, as
    is any LLM failure or a missing key.

Trigger (worker 19:15 IST Mon–Fri, after the 18:45 NSE archives): each OPEN
holding whose earnings_calendar date falls in the last RESULTS_WINDOW_DAYS days
and whose latest screener quarter has no note yet. The note is a
portfolio_alerts row (severity INFO, alert_type RESULTS_NOTE, quarter in the
title — that is the duplicate key), so GET /api/portfolio/alerts already serves it.

CLI:  python -m agents.results_note [SYMBOL] [--save]
"""
from __future__ import annotations

import calendar
import logging
import os
import re
from datetime import date, datetime, timedelta
from typing import Any, Optional

log = logging.getLogger("results_note")

ALERT_TYPE = "RESULTS_NOTE"
RESULTS_WINDOW_DAYS = 2        # earnings date within the last 2 days
MAX_WORDS = 150
# The quarter screener shows must have ended within this many days before the
# results date; otherwise screener has not posted the new quarter yet (retry tomorrow).
MAX_QUARTER_LAG_DAYS = 120
# Claim metrics the fresh screener snapshot can re-test (scheduler/decision.py::_metric);
# price/EMA and FII+DII claims keep the status from the latest daily review.
_SCREENER_CLAIM_FIELDS = {"revenue_growth_yoy": "revenue_growth", "roce": "roce",
                          "promoter_holding": "promoter_holding"}
_MONTHS = {m.lower(): i for i, m in enumerate(calendar.month_abbr) if m}


# ─────────────────────────────────────────────────────────────────────────────
# Maths (pure)
# ─────────────────────────────────────────────────────────────────────────────

def _f(v: Any) -> Optional[float]:
    try:
        x = float(v)
        return x if x == x and abs(x) != float("inf") else None
    except (TypeError, ValueError):
        return None


def _growth(new: Any, old: Any) -> Optional[float]:
    n, o = _f(new), _f(old)
    if n is None or o is None or o <= 0:
        return None                      # growth off a loss or zero base is not meaningful
    return round((n / o - 1) * 100, 1)


def _at(series: Any, i: int) -> Optional[float]:
    try:
        return _f(series[i])
    except (TypeError, IndexError):
        return None


def quarter_end(label: str) -> Optional[date]:
    """'Sep 2026' → 2026-09-30."""
    try:
        mon, yr = label.split()
        m, y = _MONTHS[mon[:3].lower()], int(yr)
        return date(y, m, calendar.monthrange(y, m)[1])
    except (ValueError, KeyError, AttributeError):    # not a "Mon YYYY" label
        return None


def compute(quarterly: dict) -> Optional[dict]:
    """
    Figures for the latest quarter from screener's last-5-quarters table:
    values, YoY (vs 4 quarters back), QoQ (vs the previous quarter) and the
    operating-margin change in points. None without at least 2 quarters.
    """
    if not isinstance(quarterly, dict):
        return None
    quarters = quarterly.get("quarters") or []
    if len(quarters) < 2:
        return None
    last, prev = -1, -2
    year_ago = -5 if len(quarters) >= 5 else None
    out: dict = {"quarter": quarters[last], "prev_quarter": quarters[prev],
                 "year_ago_quarter": quarters[year_ago] if year_ago else None, "lines": {}}
    for key in ("sales", "operating_profit", "net_profit", "eps"):
        s = quarterly.get(key) or []
        if _at(s, last) is None:
            continue
        out["lines"][key] = {
            "value": _at(s, last),
            "yoy_pct": _growth(_at(s, last), _at(s, year_ago)) if year_ago else None,
            "qoq_pct": _growth(_at(s, last), _at(s, prev)),
        }

    def opm(i):
        sales, op = _at(quarterly.get("sales") or [], i), _at(quarterly.get("operating_profit") or [], i)
        return round(op / sales * 100, 1) if (sales and op is not None and sales > 0) else None

    m_now, m_ago = opm(last), (opm(year_ago) if year_ago else None)
    out["margin_pct"] = m_now
    out["margin_year_ago_pct"] = m_ago
    out["margin_change_pts"] = round(m_now - m_ago, 1) if (m_now is not None and m_ago is not None) else None
    return out if out["lines"] else None


def recheck_claims(claims: list, screener: dict, review_claims: Optional[list] = None) -> list[dict]:
    """
    Re-test the holding's WP-028 thesis claims. Fundamental claims are evaluated
    against the fresh screener snapshot; the others keep the status from the
    latest daily review, marked as such.
    """
    from scheduler.decision import claim_definitions, evaluate_claims
    fund = {"detail": {"growth_quality": {}, "governance": {}}}
    for metric, field in _SCREENER_CLAIM_FIELDS.items():
        v = _f((screener or {}).get(field))
        if v is None:
            continue
        if metric == "promoter_holding":
            fund["detail"]["governance"]["promoter_holding"] = v
        else:
            fund["detail"]["growth_quality"][metric] = v
    evaluated = evaluate_claims(claim_definitions(claims), {"fundamental": fund})
    prior = {c.get("metric"): c for c in (review_claims or []) if isinstance(c, dict)}
    for c in evaluated:
        c["source"] = "results"
        if c["status"] == "UNKNOWN" and c["metric"] in prior and prior[c["metric"]].get("status"):
            c["status"] = prior[c["metric"]]["status"]
            c["today"] = prior[c["metric"]].get("today")
            c["source"] = "daily review"
    return evaluated


# ─────────────────────────────────────────────────────────────────────────────
# Wording: template, LLM, grounding check
# ─────────────────────────────────────────────────────────────────────────────

_LABELS = {"sales": "Revenue", "operating_profit": "Operating profit",
           "net_profit": "Net profit", "eps": "EPS"}


def _fmt(v: Optional[float], unit: str = "") -> str:
    if v is None:
        return "n/a"
    s = f"{v:,.2f}" if unit == "₹" else f"{v:,.1f}" if abs(v) < 1000 else f"{v:,.0f}"
    return f"₹{s}" if unit == "₹" else s


def _signed(v: Optional[float], suffix: str = "%") -> str:
    return "n/a" if v is None else f"{v:+.1f}{suffix}"


def facts(symbol: str, fig: dict, claims: list[dict]) -> list[str]:
    """The fact lines given to the LLM and used by the template — the only numbers allowed."""
    lines = []
    for key, lab in _LABELS.items():
        ln = fig["lines"].get(key)
        if not ln:
            continue
        val = _fmt(ln["value"], "₹") if key == "eps" else f"₹{_fmt(ln['value'])} Cr"
        lines.append(f"{lab} {val}: {_signed(ln['yoy_pct'])} YoY, {_signed(ln['qoq_pct'])} QoQ")
    if fig.get("margin_pct") is not None:
        ch = fig.get("margin_change_pts")
        lines.append(f"Operating margin {fig['margin_pct']:.1f}%"
                     + (f" ({_signed(ch, ' pts')} vs {fig['year_ago_quarter']})" if ch is not None else ""))
    for c in claims:
        today = "n/a" if c.get("today") is None else f"{c['today']}"
        lines.append(f"Thesis claim — {c.get('label')}: {c['status']} (now {today}, needs ≥ {c.get('threshold')})")
    return lines


def thesis_line(claims: list[dict]) -> str:
    from scheduler.decision import thesis_from_claims
    verdict = thesis_from_claims(claims) if claims else None
    if not verdict:
        return "No testable entry thesis on record; the daily review keeps the fallback rule."
    return f"Thesis {verdict[0]}: {verdict[1]}."


def template_note(symbol: str, fig: dict, claims: list[dict]) -> str:
    return (f"{symbol} reported its {fig['quarter']} quarter. "
            + "; ".join(facts(symbol, fig, [])) + ". " + thesis_line(claims))


_NUM = re.compile(r"(?<![A-Za-z])[-+]?\d[\d,]*(?:\.\d+)?")


def _numbers(text: str) -> list[float]:
    out = []
    for m in _NUM.findall(text or ""):
        v = _f(m.replace(",", "").lstrip("+"))
        if v is not None:
            out.append(abs(v))
    return out


def ungrounded_numbers(text: str, allowed_text: str) -> list[float]:
    """
    Numbers in `text` that do not appear in `allowed_text` (the note's input).
    A number matches when equal to an input number, or to it rounded to 0 or 1
    decimals (the LLM may write 12.6% as 13%). Anything else is invented.
    """
    allowed = set()
    for a in _numbers(allowed_text):
        allowed |= {a, round(a), round(a, 1)}
    return [n for n in _numbers(text) if n not in allowed and round(n, 1) not in allowed]


def _prompt(symbol: str, name: str, fig: dict, fact_lines: list[str], thesis: str) -> str:
    return (
        f"Write a results note of at most {MAX_WORDS} words for an investor who holds "
        f"{name or symbol} ({symbol}). It reported the {fig['quarter']} quarter.\n"
        "Use ONLY these figures — do not add, derive or round any other number, "
        "and do not give a buy/sell recommendation:\n"
        + "\n".join(f"- {ln}" for ln in fact_lines)
        + f"\n- {thesis}\n"
        "Say what was strong, what was weak, and what it means for the thesis. "
        "Plain prose, no headings, no bullet points."
    )


def llm_note(prompt: str) -> Optional[str]:
    """One Haiku call. None (with a WARNING) when unavailable or failed."""
    key = os.environ.get("ANTHROPIC_API_KEY")
    if not key:
        log.warning("results note: ANTHROPIC_API_KEY not set — using the template")
        return None
    try:
        from data.llm_utils import anthropic_client, first_text
        from data.model_config import HAIKU_MODEL, HAIKU_THINKING
        msg = anthropic_client(key).messages.create(
            model=HAIKU_MODEL, max_tokens=400, thinking=HAIKU_THINKING,
            messages=[{"role": "user", "content": prompt}])
        text = first_text(msg).strip()
        return text or None
    except Exception as exc:
        from data.llm_utils import note_llm_failure
        note_llm_failure(exc)
        log.warning("results note: Haiku call failed — using the template: %s", exc)
        return None


def build(holding: dict, screener: dict, claims: Optional[list] = None,
          review_claims: Optional[list] = None, *, use_llm: bool = True) -> Optional[dict]:
    """
    The note for one holding: {symbol, quarter, figures, claims, text, source,
    rejected_numbers}. None when screener has no quarterly table.
    """
    symbol = _base(holding.get("symbol") or holding.get("yf_symbol"))
    fig = compute((screener or {}).get("quarterly_results"))
    if not fig:
        return None
    rechecked = recheck_claims(claims or [], screener, review_claims) if claims else []
    fact_lines = facts(symbol, fig, rechecked)
    thesis = thesis_line(rechecked)
    text, source, rejected = None, "template", []
    if use_llm:
        prompt = _prompt(symbol, holding.get("name"), fig, fact_lines, thesis)
        text = llm_note(prompt)
        if text:
            rejected = ungrounded_numbers(text, prompt)
            if rejected:
                log.warning("results note %s: LLM cited numbers not in its input %s — using the template",
                            symbol, rejected)
                text = None
            elif len(text.split()) > MAX_WORDS * 1.2:
                log.warning("results note %s: LLM note %d words — using the template",
                            symbol, len(text.split()))
                text = None
            else:
                source = "llm"
    if not text:
        text = template_note(symbol, fig, rechecked)
    return {"symbol": symbol, "quarter": fig["quarter"], "figures": fig, "claims": rechecked,
            "fact_lines": fact_lines, "text": text, "source": source, "rejected_numbers": rejected}


# ─────────────────────────────────────────────────────────────────────────────
# Job
# ─────────────────────────────────────────────────────────────────────────────

def _base(sym: Any) -> str:
    return str(sym or "").strip().upper().replace(".NS", "").replace(".BO", "")


def alert_title(symbol: str, quarter: str) -> str:
    return f"Results: {symbol} — {quarter} quarter"


def _due_holdings(client, today: date) -> list[tuple[dict, date]]:
    """OPEN holdings whose earnings date is within the last RESULTS_WINDOW_DAYS days."""
    holdings = (client.table("portfolio_holdings").select("*").eq("status", "OPEN")
                .execute().data or [])
    since = today - timedelta(days=RESULTS_WINDOW_DAYS)
    rows = (client.table("earnings_calendar").select("symbol,earnings_date")
            .gte("earnings_date", since.isoformat()).lte("earnings_date", today.isoformat())
            .execute().data or [])
    reported = {}
    for r in rows:
        d = r.get("earnings_date")
        if d:
            reported[_base(r.get("symbol"))] = date.fromisoformat(str(d)[:10])
    out = []
    for h in holdings:
        for key in (_base(h.get("yf_symbol")), _base(h.get("symbol"))):
            if key and key in reported:
                out.append((h, reported[key]))
                break
    return out


def _review_claims(client, h: dict) -> tuple[list, list]:
    """(claim definitions, evaluated claims) from the holding's latest HOLDING_REVIEW."""
    rows = (client.table("recommendations").select("symbol,metadata,created_at")
            .eq("metadata->>kind", "HOLDING_REVIEW").eq("metadata->>holding_id", h.get("id"))
            .order("created_at", desc=True).limit(1).execute().data or [])
    if not rows:
        return [], []
    m = rows[0].get("metadata") or {}
    return m.get("thesis_claims") or [], m.get("thesis_claims") or []


def _already_noted(client, symbol: str, quarter: str) -> bool:
    rows = (client.table("portfolio_alerts").select("id").eq("alert_type", ALERT_TYPE)
            .eq("symbol", symbol).eq("title", alert_title(symbol, quarter)).limit(1)
            .execute().data or [])
    return bool(rows)


def _screener(fetch, symbol: str) -> dict:
    """
    Screener snapshot with the quarterly table. A cached row saved before WP-029
    (or a degraded fetch served from cache) has none: retry once uncached.
    """
    data = fetch(symbol) or {}
    if data.get("quarterly_results"):
        return data
    raw = getattr(getattr(fetch, "__wrapped__", None), "_persist_cache_uncached", None)
    if raw is None:
        return data
    log.info("results note %s: cached snapshot has no quarterly table — fetching live", symbol)
    return raw(symbol) or data


def run(client=None, today: Optional[date] = None, *, save: bool = True, use_llm: bool = True) -> dict:
    """Write one RESULTS_NOTE alert per holding that just reported. Never raises."""
    today = today or datetime.now().date()
    out: dict = {"count": 0, "due": 0, "notes": [], "skipped": {}, "errors": []}
    if client is None:
        try:
            from supabase import create_client
            client = create_client(os.environ["SUPABASE_URL"], os.environ["SUPABASE_SERVICE_KEY"])
        except Exception as exc:
            out["errors"].append(f"no database client: {exc}")
            log.warning("results note: no database client: %s", exc)
            return out
    try:
        due = _due_holdings(client, today)
    except Exception as exc:
        log.warning("results note: could not load holdings / earnings calendar: %s", exc)
        out["errors"].append(f"load failed: {exc}")
        return out
    out["due"] = len(due)
    from data.fetchers import get_screener_data
    for h, reported_on in due:
        sym = _base(h.get("symbol"))
        try:
            screener = _screener(get_screener_data, _base(h.get("yf_symbol")) or sym)
            quarters = (screener.get("quarterly_results") or {}).get("quarters") or []
            if not quarters:
                out["skipped"][sym] = "no quarterly table from screener"
                log.warning("results note %s: screener returned no quarterly results", sym)
                continue
            q_end = quarter_end(quarters[-1])
            if q_end is None or (reported_on - q_end).days > MAX_QUARTER_LAG_DAYS:
                out["skipped"][sym] = f"screener still shows {quarters[-1]} — new quarter not posted yet"
                log.info("results note %s: %s", sym, out["skipped"][sym])
                continue
            if _already_noted(client, sym, quarters[-1]):
                out["skipped"][sym] = f"note for {quarters[-1]} already written"
                continue
            claims, review_claims = _review_claims(client, h)
            note = build(h, screener, claims, review_claims, use_llm=use_llm)
            if not note:
                out["skipped"][sym] = "could not compute figures"
                continue
            out["notes"].append({k: note[k] for k in ("symbol", "quarter", "source", "text")})
            if save:
                client.table("portfolio_alerts").insert({
                    "holding_id": h.get("id"), "symbol": sym, "severity": "INFO",
                    "alert_type": ALERT_TYPE, "title": alert_title(sym, note["quarter"]),
                    "detail": note["text"], "resolved": False,
                }).execute()
            out["count"] += 1
            log.info("results note %s %s (%s): %s", sym, note["quarter"], note["source"], note["text"])
        except Exception as exc:
            log.warning("results note %s failed: %s", sym, exc)
            out["errors"].append(f"{sym}: {exc}")
    return out


if __name__ == "__main__":
    import argparse
    import json
    from dotenv import load_dotenv
    load_dotenv()
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    ap = argparse.ArgumentParser(description="Results note for one symbol, or the daily job")
    ap.add_argument("symbol", nargs="?")
    ap.add_argument("--save", action="store_true", help="job mode: write alerts (default: dry run)")
    a = ap.parse_args()
    if a.symbol:
        from data.fetchers import get_screener_data
        n = build({"symbol": a.symbol}, _screener(get_screener_data, a.symbol))
        print(json.dumps(n, indent=2, default=str, ensure_ascii=False))
    else:
        print(json.dumps(run(save=a.save), indent=2, default=str, ensure_ascii=False))
