"""
scripts/skill_api.py — read-only CLI over the dashboard API for the Claude Code
project skills (WP-031).

Why this exists
---------------
The owner reviews the book and plans trades inside Claude Code. The skills in
.claude/skills/ (portfolio-review, pre-trade-check, trade-postmortem,
market-brief) may run only this script, so every figure they quote comes from
our own API, shaped here deterministically. It never writes, never calls a
broker and never places an order: it issues GET requests, plus POST
/api/analyse, which is a dry run (nothing is saved).

Configuration (environment or .env at the project root)
-------------------------------------------------------
  BI_API_URL          API base URL (default: the Railway production URL)
  DASHBOARD_API_KEY   sent as x-api-key (the same value as Vercel's REACT_APP_API_KEY)

Usage
-----
  python scripts/skill_api.py portfolio            holdings, exit/review/thesis, concentration, exposure
  python scripts/skill_api.py alerts [--days 14]   unresolved portfolio alerts raised recently
  python scripts/skill_api.py gate SYMBOL [--position-pct 2.5]   exposure-gate PASS/BLOCK
  python scripts/skill_api.py analyse SYMBOL       full on-demand analysis (dry run, ~1–4 min)
  python scripts/skill_api.py postmortem [--days 365]   WP-026 labels for resolved calls
  python scripts/skill_api.py digest [--date YYYY-MM-DD]   morning/closing digest
  python scripts/skill_api.py regime [--days 10]   regime, breadth, distribution days, ceiling
  python scripts/skill_api.py health               system health checks: problems first, then ok names (agent team: Ops)

Output: compact JSON on stdout. On failure: {"error": ...} and exit code 1.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path
from typing import Any, Callable, Optional

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_URL = "https://bharat-intelligence-two-production.up.railway.app"
TIMEOUT_S = 60
ANALYSE_TIMEOUT_S = 300

# Same limits the exposure gate uses (data/decision_config.py), repeated here so
# the script runs without importing the backend. tests/test_skill_api.py keeps
# them in step.
MAX_SECTOR_PCT = 30.0
MAX_POSITION_PCT = 10.0

Getter = Callable[..., Any]


class ApiError(RuntimeError):
    pass


# ─────────────────────────────────────────────────────────────────────────────
# HTTP
# ─────────────────────────────────────────────────────────────────────────────

def _config() -> tuple[str, Optional[str]]:
    try:
        from dotenv import load_dotenv
        load_dotenv(ROOT / ".env")
    except ImportError:
        pass
    return (os.getenv("BI_API_URL") or DEFAULT_URL).rstrip("/"), os.getenv("DASHBOARD_API_KEY")


def http(method: str, path: str, params: Optional[dict] = None, body: Optional[dict] = None,
         timeout: int = TIMEOUT_S) -> Any:
    import requests
    base, key = _config()
    headers = {"x-api-key": key} if key else {}
    try:
        r = requests.request(method, base + path, params={k: v for k, v in (params or {}).items()
                                                          if v is not None},
                             json=body, headers=headers, timeout=timeout)
    except requests.RequestException as exc:
        raise ApiError(f"{method} {path}: {exc}") from exc
    if r.status_code == 401:
        raise ApiError(f"{method} {path}: 401 — set DASHBOARD_API_KEY in .env")
    if r.status_code >= 400:
        raise ApiError(f"{method} {path}: HTTP {r.status_code} {r.text[:300]}")
    return r.json()


def _get(path: str, **params: Any) -> Any:
    return http("GET", path, params)


# ─────────────────────────────────────────────────────────────────────────────
# Shaping (pure)
# ─────────────────────────────────────────────────────────────────────────────

def _num(v: Any) -> Optional[float]:
    try:
        x = float(v)
    except (TypeError, ValueError):
        return None
    return x if x == x and x not in (float("inf"), float("-inf")) else None


def _r(v: Optional[float], nd: int = 2) -> Optional[float]:
    return None if v is None else round(v, nd)


def market_summary(exposure: Optional[dict]) -> Optional[dict]:
    ms = (exposure or {}).get("market_state")
    if not ms:
        return None
    i = ms.get("inputs") or {}
    return {
        "as_of": ms.get("as_of"), "status": ms.get("status"), "gate_mode": (exposure or {}).get("mode"),
        "ceiling_pct": ms.get("ceiling_pct"), "exposure_pct": ms.get("exposure_pct"),
        "above_ceiling": ms.get("above_ceiling"), "drawdown_state": ms.get("drawdown_state"),
        "distribution_days": ms.get("distribution_days"), "regime": i.get("regime"),
        "breadth_state": i.get("breadth_state"), "paper_drawdown_pct": i.get("paper_drawdown_pct"),
        "holdings_drawdown_pct": i.get("holdings_drawdown_pct"), "missing": i.get("missing") or [],
    }


def shape_portfolio(holdings: list[dict], exposure: Optional[dict] = None) -> dict:
    rows = []
    for h in holdings or []:
        qty = _num(h.get("qty")) or 0
        avg = _num(h.get("avgBuy")) or 0
        px = _num(h.get("currentPrice")) or avg
        cost, value = qty * avg, qty * px
        failing = [{"claim": c.get("label") or c.get("metric"), "at_entry": c.get("atEntry"),
                    "today": c.get("today"), "threshold": c.get("threshold")}
                   for c in h.get("thesisClaims") or [] if c.get("status") == "FAIL"]
        rows.append({
            "symbol": h.get("symbol"), "sector": h.get("sector"), "qty": qty,
            "avg_buy": _r(avg), "price": _r(px), "value": round(value), "cost": round(cost),
            "pnl_pct": _r((value / cost - 1) * 100 if cost else None, 1),
            "stoploss": _num(h.get("stoplossPrice")) or None, "target": _num(h.get("targetPrice")) or None,
            "exit_signal": h.get("exitSignal"), "exit_reason": h.get("exitReason"),
            "review_action": h.get("reviewAction"), "thesis": h.get("thesisStatus"),
            "review_reason": h.get("reviewReason"), "review_date": h.get("reviewDate"),
            "claims_failing": failing, "claims_total": len(h.get("thesisClaims") or []),
            "danger_drop_pct": _num(h.get("dangerDropPct")) or None,
            "danger_confidence": _num(h.get("dangerConfidence")) or None,
            "earnings_alert": h.get("earningsAlert"),
        })
    total_v = sum(r["value"] for r in rows)
    total_c = sum(r["cost"] for r in rows)
    for r in rows:
        r["weight_pct"] = _r(r["value"] / total_v * 100 if total_v else None, 1)
    sectors: dict[str, float] = {}
    for r in rows:
        sectors[r["sector"] or "—"] = sectors.get(r["sector"] or "—", 0) + r["value"]
    sector_w = sorted(({"sector": s, "weight_pct": round(v / total_v * 100, 1) if total_v else None}
                       for s, v in sectors.items()), key=lambda x: -(x["weight_pct"] or 0))
    counts: dict[str, int] = {}
    for r in rows:
        k = r["exit_signal"] or "NONE"
        counts[k] = counts.get(k, 0) + 1
    rows.sort(key=lambda r: -r["value"])
    return {
        "totals": {"holdings": len(rows), "cost": round(total_c), "value": round(total_v),
                   "pnl": round(total_v - total_c),
                   "pnl_pct": _r((total_v / total_c - 1) * 100 if total_c else None, 1)},
        "exit_signal_counts": counts,
        "thesis_counts": _count(rows, "thesis"),
        "concentration": {
            "limits": {"sector_pct": MAX_SECTOR_PCT, "position_pct": MAX_POSITION_PCT},
            "sectors": sector_w,
            "sectors_over_limit": [s["sector"] for s in sector_w if (s["weight_pct"] or 0) > MAX_SECTOR_PCT],
            "positions_over_limit": [r["symbol"] for r in rows if (r["weight_pct"] or 0) > MAX_POSITION_PCT],
        },
        "market": market_summary(exposure),
        "holdings": rows,
    }


def _count(rows: list[dict], key: str) -> dict:
    out: dict[str, int] = {}
    for r in rows:
        k = r.get(key) or "NONE"
        out[k] = out.get(k, 0) + 1
    return out


_SEVERITY = {"CRITICAL": 0, "DANGER": 1, "WARNING": 2, "INFO": 3}


def shape_alerts(alerts: list[dict], days: int = 14, limit: int = 40,
                 today: Optional[str] = None) -> dict:
    """Unresolved alerts raised in the last `days` days, most severe then newest first.
    Older unresolved rows (the table keeps them for years) are counted, not listed."""
    from datetime import date, timedelta
    cutoff = ((date.fromisoformat(today) if today else date.today()) - timedelta(days=days)).isoformat()
    rows = [{"severity": a.get("severity"), "type": a.get("alert_type"), "symbol": a.get("symbol"),
             "title": a.get("title"), "detail": (a.get("detail") or "")[:300],
             "created_at": a.get("created_at")} for a in alerts or []]
    recent = [r for r in rows if str(r["created_at"] or "")[:10] >= cutoff]
    recent.sort(key=lambda r: str(r["created_at"] or ""), reverse=True)
    recent.sort(key=lambda r: _SEVERITY.get(str(r["severity"] or "").upper(), 9))
    return {"window_days": days, "count": len(recent), "by_severity": _count(recent, "severity"),
            "older_unresolved": len(rows) - len(recent), "alerts": recent[:limit]}


def shape_gate(exposure: dict) -> dict:
    pre = exposure.get("pretrade") or {}
    return {
        "symbol": exposure.get("symbol"), "yf_symbol": exposure.get("yf_symbol"),
        "gate_mode": exposure.get("mode"), "sector": exposure.get("sector"),
        "verdict": pre.get("verdict"), "failed": pre.get("failed") or [],
        "unknown": pre.get("unknown") or [], "position_pct": pre.get("position_pct"),
        "checks": pre.get("checks") or [],
        "market": market_summary({"mode": exposure.get("mode"),
                                  "market_state": exposure.get("market_state_live") or exposure.get("market_state")}),
        "detail": exposure.get("detail"),
        "note": "Read-only check. Not investment advice; no order is placed.",
    }


def shape_analyse(res: dict) -> dict:
    a = res.get("analysis") or {}
    return {
        "symbol": res.get("symbol"), "yf_symbol": res.get("yf_symbol"), "status": res.get("status"),
        "detail": res.get("detail"),
        **({k: a.get(k) for k in ("action", "confidence", "headline", "entry_low", "entry_high", "target",
                                  "stoploss", "upside_pct", "horizon_days", "bull_case", "bear_case")}
           if a else {}),
        "agents": {k: {"signal": v.get("signal"), "score": v.get("score")}
                   for k, v in (res.get("agents") or {}).items()},
    }


def shape_postmortem(resp: dict, limit: int = 30) -> dict:
    rows = []
    for o in resp.get("outcomes") or []:
        pm = o.get("postmortem")
        if o.get("alpha_t90") is None:
            continue
        rows.append({"symbol": o.get("symbol"), "action": o.get("action"), "rec_date": o.get("rec_date"),
                     "outcome_t90": o.get("outcome_t90"),
                     "alpha_t90_pct": _r((_num(o.get("alpha_t90")) or 0) * 100, 1),
                     "label": (pm or {}).get("label") or "UNLABELLED", "reason": (pm or {}).get("reason")})
    by: dict[str, dict] = {}
    for r in rows:
        b = by.setdefault(r["label"], {"n": 0, "alpha_sum": 0.0})
        b["n"] += 1
        b["alpha_sum"] += r["alpha_t90_pct"] or 0
    labels = {k: {"n": v["n"], "avg_alpha_t90_pct": round(v["alpha_sum"] / v["n"], 1)} for k, v in by.items()}
    n = len(rows)
    return {
        "resolved": n, "postmortem_as_of": resp.get("postmortemAsOf"),
        "beat_nifty": sum(1 for r in rows if (r["alpha_t90_pct"] or 0) > 0),
        "labels": dict(sorted(labels.items(), key=lambda kv: -kv[1]["n"])),
        "unlabelled_note": _unlabelled_note(rows, resp.get("postmortemAsOf")),
        "calls": sorted(rows, key=lambda r: r["rec_date"] or "", reverse=True)[:limit],
    }


def _unlabelled_note(rows: list[dict], as_of: Optional[str]) -> Optional[str]:
    n = sum(1 for r in rows if r["label"] == "UNLABELLED")
    if not n:
        return None
    if not as_of:
        return "labels are computed in the background; re-run in a few minutes"
    return f"{n} call(s) have no label in the latest post-mortem run (not in its window)"


def shape_digest(resp: dict) -> dict:
    return {"date": resp.get("date"), "digests": [
        {k: d.get(k) for k in ("digestType", "digestDate", "marketMood", "niftySignal", "summary",
                               "keyEvents", "topThemes", "sectorsInFocus")}
        for d in resp.get("digests") or []]}


def shape_regime(resp: dict, exposure: Optional[dict] = None) -> dict:
    cur = resp.get("current") or {}
    return {
        "current": {k: cur.get(k) for k in ("regime_date", "regime", "confidence", "nifty_trend", "vix_state",
                                            "fii_trend", "breadth_state", "momentum_state")} if cur else None,
        "history": [{"date": h.get("regime_date"), "regime": h.get("regime"), "breadth": h.get("breadth_state")}
                    for h in resp.get("history") or []],
        "exposure": market_summary(exposure),
    }


_HEALTH_ORDER = {"error": 0, "warning": 1, "info": 2, "ok": 3}


def shape_health(resp: dict) -> dict:
    """/api/system/health → counts, every non-ok check in full (errors first), ok checks by name."""
    checks = resp.get("checks") or []
    problems = [{k: c.get(k) for k in ("name", "severity", "detail", "action")}
                for c in checks if (c.get("severity") or "") not in ("ok", "info")]
    problems.sort(key=lambda c: _HEALTH_ORDER.get(c["severity"] or "", 9))
    return {
        "checked_at": resp.get("checked_at"),
        "errors": resp.get("errors"), "warnings": resp.get("warnings"), "ok": resp.get("ok"),
        "job_breaches": resp.get("job_breaches"),
        "problems": problems,
        "info": [{"name": c.get("name"), "detail": c.get("detail")} for c in checks if c.get("severity") == "info"],
        "ok_checks": [c.get("name") for c in checks if c.get("severity") == "ok"],
    }


# ─────────────────────────────────────────────────────────────────────────────
# Subcommands
# ─────────────────────────────────────────────────────────────────────────────

def cmd_portfolio(args, get: Getter = _get) -> dict:
    return shape_portfolio(get("/api/portfolio"), get("/api/exposure"))


def cmd_alerts(args, get: Getter = _get) -> dict:
    return shape_alerts(get("/api/portfolio/alerts"), days=getattr(args, "days", 14))


def cmd_gate(args, get: Getter = _get) -> dict:
    return shape_gate(get("/api/exposure", symbol=args.symbol, position_pct=args.position_pct))


def cmd_analyse(args, post: Callable[..., Any] = None) -> dict:
    post = post or (lambda path, body: http("POST", path, body=body, timeout=ANALYSE_TIMEOUT_S))
    return shape_analyse(post("/api/analyse", {"symbol": args.symbol}))


def cmd_postmortem(args, get: Getter = _get) -> dict:
    return shape_postmortem(get("/api/performance/outcomes", days=args.days, resolved_only="true"))


def cmd_digest(args, get: Getter = _get) -> dict:
    return shape_digest(get("/api/market/digest", digest_date=args.date))


def cmd_regime(args, get: Getter = _get) -> dict:
    return shape_regime(get("/api/market/regime", days=args.days), get("/api/exposure"))


def cmd_health(args, get: Getter = _get) -> dict:
    return shape_health(get("/api/system/health"))


def parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="Read-only CLI over the Bharat Intelligence API (WP-031)")
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("portfolio").set_defaults(fn=cmd_portfolio)
    al = sub.add_parser("alerts")
    al.add_argument("--days", type=int, default=14)
    al.set_defaults(fn=cmd_alerts)
    g = sub.add_parser("gate")
    g.add_argument("symbol")
    g.add_argument("--position-pct", type=float, default=None)
    g.set_defaults(fn=cmd_gate)
    a = sub.add_parser("analyse")
    a.add_argument("symbol")
    a.set_defaults(fn=cmd_analyse)
    pm = sub.add_parser("postmortem")
    pm.add_argument("--days", type=int, default=365)
    pm.set_defaults(fn=cmd_postmortem)
    d = sub.add_parser("digest")
    d.add_argument("--date", default=None)
    d.set_defaults(fn=cmd_digest)
    r = sub.add_parser("regime")
    r.add_argument("--days", type=int, default=10)
    r.set_defaults(fn=cmd_regime)
    sub.add_parser("health").set_defaults(fn=cmd_health)
    return p


def main(argv: Optional[list[str]] = None) -> int:
    args = parser().parse_args(argv)
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")       # ₹ and — on a Windows console
    try:
        out = args.fn(args)
    except ApiError as exc:
        print(json.dumps({"error": str(exc)}))
        return 1
    print(json.dumps(out, ensure_ascii=False, separators=(",", ":"), default=str))
    return 0


if __name__ == "__main__":
    sys.exit(main())
