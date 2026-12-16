"""
tests/test_skill_api.py — WP-031: the read-only CLI behind the project skills,
the skills' frontmatter, and the GET /api/exposure endpoint it reads.

No live API or database: the CLI's getters are fakes, the endpoint runs on a
MagicMock Supabase client with the gate's builder patched.
"""
from __future__ import annotations

import asyncio
import json
import os
import re
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest
import yaml

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))

import skill_api as sa  # noqa: E402

SKILLS = ["portfolio-review", "pre-trade-check", "trade-postmortem", "market-brief"]
ALLOWED = {"Bash(python scripts/skill_api.py *)", "Read"}

MARKET_STATE = {"as_of": "2026-12-15", "status": "OK", "ceiling_pct": 80.0, "drawdown_state": "TRADING_ALLOWED",
                "distribution_days": 3, "exposure_pct": 85.2, "above_ceiling": True,
                "inputs": {"regime": "HIGH_VOLATILITY", "breadth_state": "MIXED", "paper_drawdown_pct": 2.1,
                           "holdings_drawdown_pct": 4.4, "missing": []}}

HOLDINGS = [
    {"symbol": "AAA", "sector": "IT", "qty": 10, "avgBuy": 100, "currentPrice": 150, "exitSignal": "BOOK_PARTIAL",
     "exitReason": "+50%", "reviewAction": "HOLD", "thesisStatus": "WEAKENED", "reviewReason": "one claim failed",
     "thesisClaims": [{"metric": "roce", "label": "ROCE ≥ 17", "threshold": 17, "atEntry": 20, "today": 15,
                       "status": "FAIL"},
                      {"metric": "price_vs_ema200_pct", "label": "above EMA200", "threshold": 0, "atEntry": 5,
                       "today": 3, "status": "PASS"}],
     "dangerDropPct": 0, "dangerConfidence": 0, "stoplossPrice": 120, "targetPrice": 180},
    {"symbol": "BBB", "sector": "IT", "qty": 5, "avgBuy": 200, "currentPrice": 180, "exitSignal": "HOLD",
     "thesisStatus": "INTACT", "thesisClaims": [], "dangerDropPct": 55, "dangerConfidence": 82},
    {"symbol": "CCC", "sector": "Banks", "qty": 1, "avgBuy": 100, "currentPrice": 100, "exitSignal": None},
]


def _getter(responses: dict):
    calls = []

    def get(path, **params):
        calls.append((path, params))
        return responses[path]
    get.calls = calls
    return get


# ── CLI subcommands against a mocked API ─────────────────────────────────────

class TestPortfolio:
    def test_totals_weights_and_claims(self):
        get = _getter({"/api/portfolio": HOLDINGS, "/api/exposure": {"mode": "shadow", "market_state": MARKET_STATE}})
        out = sa.cmd_portfolio(None, get=get)
        t = out["totals"]
        assert (t["holdings"], t["cost"], t["value"], t["pnl"]) == (3, 2100, 2500, 400)
        assert t["pnl_pct"] == 19.0
        a = next(h for h in out["holdings"] if h["symbol"] == "AAA")
        assert a["pnl_pct"] == 50.0 and a["weight_pct"] == 60.0
        assert a["claims_failing"] == [{"claim": "ROCE ≥ 17", "at_entry": 20, "today": 15, "threshold": 17}]
        assert a["claims_total"] == 2
        b = next(h for h in out["holdings"] if h["symbol"] == "BBB")
        assert b["danger_drop_pct"] == 55 and a["danger_drop_pct"] is None
        assert out["holdings"][0]["symbol"] == "AAA"                       # largest first
        assert out["exit_signal_counts"] == {"BOOK_PARTIAL": 1, "HOLD": 1, "NONE": 1}
        assert out["thesis_counts"]["WEAKENED"] == 1

    def test_concentration_and_market(self):
        get = _getter({"/api/portfolio": HOLDINGS, "/api/exposure": {"mode": "shadow", "market_state": MARKET_STATE}})
        out = sa.cmd_portfolio(None, get=get)
        c = out["concentration"]
        assert c["sectors"][0] == {"sector": "IT", "weight_pct": 96.0}
        assert c["sectors_over_limit"] == ["IT"]
        assert set(c["positions_over_limit"]) == {"AAA", "BBB"}
        m = out["market"]
        assert (m["ceiling_pct"], m["exposure_pct"], m["above_ceiling"], m["regime"]) == (80.0, 85.2, True,
                                                                                          "HIGH_VOLATILITY")

    def test_empty_book_and_no_market_state(self):
        out = sa.cmd_portfolio(None, get=_getter({"/api/portfolio": [], "/api/exposure": {"market_state": None}}))
        assert out["totals"]["holdings"] == 0 and out["totals"]["pnl_pct"] is None
        assert out["market"] is None


def test_alerts_recent_window_severity_then_newest():
    alerts = [
        {"severity": "INFO", "alert_type": "RESULTS_NOTE", "symbol": "AAA", "title": "Results: AAA",
         "created_at": "2026-12-15T10:00:00"},
        {"severity": "CRITICAL", "alert_type": "CRITICAL_DANGER", "symbol": "BBB", "title": "t", "detail": "x" * 500,
         "created_at": "2026-12-10T10:00:00"},
        {"severity": "CRITICAL", "alert_type": "STOPLOSS_HIT", "symbol": "CCC", "title": "t",
         "created_at": "2026-12-14T10:00:00"},
        {"severity": "CRITICAL", "alert_type": "STOPLOSS_HIT", "symbol": "OLD", "title": "t",
         "created_at": "2026-06-12T09:45:10"},
    ]
    out = sa.shape_alerts(alerts, days=14, today="2026-12-16")
    assert out["count"] == 3 and out["older_unresolved"] == 1
    assert out["by_severity"] == {"INFO": 1, "CRITICAL": 2}
    assert [a["symbol"] for a in out["alerts"]] == ["CCC", "BBB", "AAA"]
    assert len(out["alerts"][1]["detail"]) == 300
    get = _getter({"/api/portfolio/alerts": alerts})
    assert sa.cmd_alerts(SimpleNamespace(days=400), get=get)["older_unresolved"] == 0


def test_gate_pass_block_and_params():
    resp = {"mode": "shadow", "symbol": "XYZ", "yf_symbol": "XYZ.NS", "sector": "IT",
            "market_state": None, "market_state_live": MARKET_STATE,
            "pretrade": {"verdict": "BLOCK", "failed": ["sector"], "unknown": ["liquidity"], "position_pct": 2.5,
                         "checks": [{"name": "sector", "status": "FAIL", "detail": "IT 41% > 30%"}]}}
    get = _getter({"/api/exposure": resp})
    out = sa.cmd_gate(SimpleNamespace(symbol="XYZ", position_pct=None), get=get)
    assert get.calls == [("/api/exposure", {"symbol": "XYZ", "position_pct": None})]
    assert (out["verdict"], out["failed"], out["unknown"]) == ("BLOCK", ["sector"], ["liquidity"])
    assert out["market"]["ceiling_pct"] == 80.0
    assert "no order" in out["note"].lower() and "not investment advice" in out["note"].lower()


def test_gate_off_has_no_verdict():
    get = _getter({"/api/exposure": {"mode": "off", "pretrade": None, "detail": "exposure gate is off"}})
    out = sa.cmd_gate(SimpleNamespace(symbol="XYZ", position_pct=5.0), get=get)
    assert out["verdict"] is None and out["detail"] == "exposure gate is off"


def test_analyse_posts_symbol():
    seen = {}

    def post(path, body):
        seen.update(path=path, body=body)
        return {"symbol": "XYZ", "status": "OK", "analysis": {"action": "BUY", "confidence": 52, "target": 120},
                "agents": {"technical": {"signal": "BUY", "score": 70, "detail": "long"}}}
    out = sa.cmd_analyse(SimpleNamespace(symbol="XYZ"), post=post)
    assert seen == {"path": "/api/analyse", "body": {"symbol": "XYZ"}}
    assert out["action"] == "BUY" and out["target"] == 120
    assert out["agents"] == {"technical": {"signal": "BUY", "score": 70}}


def test_analyse_no_recommendation():
    out = sa.cmd_analyse(SimpleNamespace(symbol="XYZ"),
                         post=lambda p, b: {"symbol": "XYZ", "status": "NO_RECOMMENDATION", "detail": "suppressed"})
    assert out["status"] == "NO_RECOMMENDATION" and "action" not in out


def test_postmortem_labels():
    get = _getter({"/api/performance/outcomes": {"postmortemAsOf": "2026-12-15T00:00:00Z", "outcomes": [
        {"symbol": "A", "rec_date": "2026-08-01", "alpha_t90": -0.10, "postmortem": {"label": "MARKET_DRAG", "reason": "r"}},
        {"symbol": "B", "rec_date": "2026-08-03", "alpha_t90": -0.20, "postmortem": {"label": "MARKET_DRAG", "reason": "r"}},
        {"symbol": "C", "rec_date": "2026-08-02", "alpha_t90": 0.05, "postmortem": {"label": "WORKED", "reason": "r"}},
        {"symbol": "D", "rec_date": "2026-08-04", "alpha_t90": None, "postmortem": None},
        {"symbol": "E", "rec_date": "2026-08-05", "alpha_t90": 0.01, "postmortem": None}]}})
    out = sa.cmd_postmortem(SimpleNamespace(days=90), get=get)
    assert get.calls[0] == ("/api/performance/outcomes", {"days": 90, "resolved_only": "true"})
    assert out["resolved"] == 4 and out["beat_nifty"] == 2
    assert out["labels"]["MARKET_DRAG"] == {"n": 2, "avg_alpha_t90_pct": -15.0}
    assert list(out["labels"])[0] == "MARKET_DRAG"
    assert "1 call" in out["unlabelled_note"] and out["calls"][0]["symbol"] == "E"
    pending = sa.shape_postmortem({"postmortemAsOf": None, "outcomes": [{"symbol": "E", "alpha_t90": 0.01}]})
    assert "re-run" in pending["unlabelled_note"]


def test_digest_and_regime():
    get = _getter({"/api/market/digest": {"date": "2026-12-15", "digests": [
        {"digestType": "MORNING", "marketMood": "MIXED", "summary": "s", "keyEvents": [1], "id": "x"}]},
        "/api/market/regime": {"current": {"regime_date": "2026-12-15", "regime": "BULL", "breadth_state": "ADVANCING",
                                           "raw_signals": {"big": 1}},
                               "history": [{"regime_date": "2026-12-15", "regime": "BULL", "breadth_state": "ADVANCING"}]},
        "/api/exposure": {"mode": "shadow", "market_state": MARKET_STATE}})
    d = sa.cmd_digest(SimpleNamespace(date=None), get=get)
    assert d["digests"][0]["marketMood"] == "MIXED" and "id" not in d["digests"][0]
    r = sa.cmd_regime(SimpleNamespace(days=10), get=get)
    assert r["current"]["regime"] == "BULL" and "raw_signals" not in r["current"]
    assert r["exposure"]["distribution_days"] == 3


def test_main_prints_compact_json_and_error_exit(capsys, monkeypatch):
    monkeypatch.setattr(sa, "_get", _getter({"/api/portfolio/alerts": []}))
    # cmd_alerts' default getter was bound at definition; patch the function's default via parser fn
    monkeypatch.setattr(sa, "cmd_alerts", lambda args, get=None: sa.shape_alerts([]))
    assert sa.main(["alerts"]) == 0
    assert json.loads(capsys.readouterr().out)["count"] == 0

    def boom(args, get=None):
        raise sa.ApiError("GET /api/portfolio: 401 — set DASHBOARD_API_KEY in .env")
    monkeypatch.setattr(sa, "cmd_portfolio", boom)
    assert sa.main(["portfolio"]) == 1
    assert "401" in json.loads(capsys.readouterr().out)["error"]


def test_http_sends_key_and_drops_none_params(monkeypatch):
    monkeypatch.setenv("BI_API_URL", "http://api.test/")
    monkeypatch.setenv("DASHBOARD_API_KEY", "k")
    resp = MagicMock(status_code=200)
    resp.json.return_value = {"ok": 1}
    with patch("requests.request", return_value=resp) as req:
        assert sa.http("GET", "/api/exposure", {"symbol": "X", "position_pct": None}) == {"ok": 1}
    args, kw = req.call_args
    assert args == ("GET", "http://api.test/api/exposure")
    assert kw["headers"] == {"x-api-key": "k"} and kw["params"] == {"symbol": "X"}
    resp.status_code = 401
    with patch("requests.request", return_value=resp), pytest.raises(sa.ApiError, match="DASHBOARD_API_KEY"):
        sa.http("GET", "/api/portfolio")


def test_cli_is_read_only():
    """No writes: the only non-GET request is the dry-run POST /api/analyse; no broker libraries."""
    src = (ROOT / "scripts" / "skill_api.py").read_text(encoding="utf-8")
    calls = re.findall(r'http\("(\w+)", ([^,)]+)', src)
    assert {m for m, _ in calls} == {"GET", "POST"}
    assert [p for m, p in calls if m == "POST"] == ['path']           # only cmd_analyse's poster
    assert re.search(r'post\("/api/analyse"', src) and src.count('"POST"') == 1
    for word in ("kite", "breeze", "place_order", "supabase", '"PUT"', '"DELETE"', '"PATCH"'):
        assert word not in src.lower()


def test_limits_match_decision_config():
    from data import decision_config as cfg
    assert sa.MAX_SECTOR_PCT == cfg.GATE_MAX_SECTOR_PCT
    assert sa.MAX_POSITION_PCT == cfg.GATE_MAX_POSITION_PCT


# ── Skills: frontmatter ──────────────────────────────────────────────────────

def _frontmatter(path: Path) -> dict:
    text = path.read_text(encoding="utf-8")
    m = re.match(r"^---\r?\n(.*?)\r?\n---\r?\n", text, re.S)
    assert m, f"{path} has no frontmatter"
    return yaml.safe_load(m.group(1))


def test_exactly_the_four_skills_exist():
    assert sorted(p.name for p in (ROOT / ".claude" / "skills").iterdir() if p.is_dir()) == sorted(SKILLS)


@pytest.mark.parametrize("skill", SKILLS)
def test_skill_frontmatter(skill):
    path = ROOT / ".claude" / "skills" / skill / "SKILL.md"
    fm = _frontmatter(path)
    assert fm["name"] == skill
    assert isinstance(fm["description"], str) and len(fm["description"]) >= 80
    assert "Use when" in fm["description"]                 # trigger phrases
    tools = {t.strip() for t in str(fm["allowed-tools"]).split(",")}
    assert tools <= ALLOWED, f"{skill}: tools beyond the list: {tools - ALLOWED}"
    body = path.read_text(encoding="utf-8")
    assert "scripts/skill_api.py" in body
    assert "not investment advice" in body.lower()


@pytest.mark.parametrize("skill", SKILLS)
def test_skill_only_calls_known_subcommands(skill):
    body = (ROOT / ".claude" / "skills" / skill / "SKILL.md").read_text(encoding="utf-8")
    known = set(sa.parser()._subparsers._group_actions[0].choices)
    used = set(re.findall(r"skill_api\.py (\w+)", body))
    assert used and used <= known


# ── GET /api/exposure ────────────────────────────────────────────────────────

def _db_with_runs(rows):
    db = MagicMock()
    q = db.table.return_value.select.return_value.eq.return_value.order.return_value.limit.return_value
    q.execute.return_value.data = rows
    return db


def _api():
    """api.main builds a Supabase client at import; give it a mock (WP-008)."""
    if "api.main" in sys.modules:
        return sys.modules["api.main"]
    with patch("supabase.create_client", return_value=MagicMock()):
        import api.main as m
    return m


def _call(**kw):
    m = _api()
    kw.setdefault("symbol", None)
    kw.setdefault("position_pct", None)
    return asyncio.run(m.get_exposure(_=None, **kw))


def test_exposure_returns_stored_market_state():
    m = _api()
    db = _db_with_runs([{"run_date": "2026-12-15", "details": {}},
                        {"run_date": "2026-12-14", "details": {"market_state": MARKET_STATE}}])
    with patch.object(m, "_supabase", db):
        out = _call()
    assert out["market_state"] == MARKET_STATE and out["market_state_run_date"] == "2026-12-14"
    assert "pretrade" not in out


def test_exposure_symbol_runs_gate(monkeypatch):
    m = _api()
    from agents import exposure_gate as eg
    from data import decision_config as cfg
    monkeypatch.setattr(cfg, "EXPOSURE_GATE_MODE", "shadow")
    ctx = MagicMock()
    ctx.market = MARKET_STATE
    ctx.check.return_value = {"verdict": "PASS", "failed": [], "checks": []}
    with patch.object(m, "_supabase", _db_with_runs([])), \
         patch.object(m, "_resolve_yf_symbol", return_value="XYZ.NS"), \
         patch.object(eg, "build_context", return_value=ctx) as bc, \
         patch("agents.residual_alpha.load_fundamentals", return_value={"XYZ.NS": {"sector": "IT"}}):
        out = _call(symbol="xyz")
    assert bc.call_args.kwargs["prefetch"] == ["XYZ.NS"]
    ctx.check.assert_called_once_with("XYZ.NS", sector="IT", position_pct=cfg.BASE_POSITION_PCT)
    assert out["pretrade"]["verdict"] == "PASS" and out["market_state_live"] == MARKET_STATE
    assert out["symbol"] == "XYZ" and out["sector"] == "IT"


def test_exposure_gate_off_does_not_build(monkeypatch):
    m = _api()
    from agents import exposure_gate as eg
    from data import decision_config as cfg
    monkeypatch.setattr(cfg, "EXPOSURE_GATE_MODE", "off")
    with patch.object(m, "_supabase", _db_with_runs([])), \
         patch.object(m, "_resolve_yf_symbol", return_value="XYZ.NS"), \
         patch.object(eg, "build_context") as bc:
        out = _call(symbol="XYZ", position_pct=5.0)
    bc.assert_not_called()
    assert out["pretrade"] is None and "off" in out["detail"]


def test_outcomes_resolved_only_filters_unresolved():
    m = _api()
    db = MagicMock()
    q = db.table.return_value.select.return_value.gte.return_value
    q.not_.is_.return_value.order.return_value.limit.return_value.execute.return_value.data = []
    with patch.object(m, "_supabase", db), \
         patch("agents.postmortem.cached_labels", return_value=({}, None)):
        asyncio.run(m.get_performance_outcomes(days=365, resolved_only=True, _=None))
        q.not_.is_.assert_called_once_with("alpha_t90", "null")
        q.not_.is_.reset_mock()
        q.order.return_value.limit.return_value.execute.return_value.data = []
        asyncio.run(m.get_performance_outcomes(days=365, resolved_only=False, _=None))
        q.not_.is_.assert_not_called()


def test_exposure_writes_nothing():
    m = _api()
    db = _db_with_runs([])
    with patch.object(m, "_supabase", db):
        _call()
    t = db.table.return_value
    t.insert.assert_not_called(), t.update.assert_not_called(), t.upsert.assert_not_called()


def test_health_problems_first_ok_by_name():
    get = _getter({"/api/system/health": {
        "checks": [{"name": "Supabase", "severity": "ok", "status": "ok", "detail": "fine", "action": None},
                   {"name": "Trendlyne", "severity": "warning", "detail": "cookie old", "action": "refresh"},
                   {"name": "Job invariants", "severity": "error", "detail": "x missed", "action": "check"},
                   {"name": "Breeze", "severity": "info", "detail": "removed", "action": "none"}],
        "errors": 1, "warnings": 1, "ok": 1, "job_breaches": [{"job": "x"}], "checked_at": "2026-12-17T14:30:00Z"}})
    h = sa.cmd_health(SimpleNamespace(), get=get)
    assert [p["name"] for p in h["problems"]] == ["Job invariants", "Trendlyne"]
    assert h["ok_checks"] == ["Supabase"] and h["info"][0]["name"] == "Breeze"
    assert h["errors"] == 1 and h["job_breaches"] == [{"job": "x"}]
