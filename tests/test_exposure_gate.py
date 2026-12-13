"""Tests for agents/exposure_gate.py and its shadow wiring (WP-027, ADR-009)."""
from __future__ import annotations

import logging
from datetime import date, timedelta

import numpy as np
import pandas as pd
import pytest

from agents import exposure_gate as g
from tests.test_candidate_ledger import RUN_DATE, discovery_env  # noqa: F401  (fixture)
from data import decision_config as dc

D = date(2026, 12, 11)


@pytest.fixture
def shadow(monkeypatch):
    monkeypatch.setattr(dc, "EXPOSURE_GATE_MODE", "shadow")


# ─────────────────────────────────────────────────────────────────────────────
# Distribution days, ceiling, drawdown
# ─────────────────────────────────────────────────────────────────────────────

def _series(n=27, drops=(), quiet_drops=(), small_drops=()):
    """n sessions; `drops` = indices down 0.5 % on higher turnover (count),
    quiet_drops = down 0.5 % on LOWER turnover (no count), small_drops = down 0.1 % on higher (no count)."""
    days = [D - timedelta(days=n - i) for i in range(n)]
    close, turn = {}, {}
    px, tv = 24000.0, 1000.0
    for i, d in enumerate(days):
        if i in drops:
            px *= 0.995; tv *= 1.10
        elif i in quiet_drops:
            px *= 0.995; tv *= 0.90
        elif i in small_drops:
            px *= 0.999; tv *= 1.10
        else:
            px *= 1.002; tv = 1000.0
        close[d], turn[d] = px, tv
    return close, turn


def test_distribution_days_counts_only_drops_on_higher_turnover():
    close, turn = _series(drops=(5, 9, 20), quiet_drops=(12,), small_drops=(15,))
    n, used = g.distribution_days(close, turn)
    assert (n, used) == (3, 25)


def test_distribution_days_only_looks_back_25_sessions():
    close, turn = _series(n=40, drops=(3, 30))          # session 3 is outside the window
    assert g.distribution_days(close, turn)[0] == 1


def test_distribution_days_unknown_with_too_few_sessions():
    close, turn = _series(n=15, drops=(3,))
    assert g.distribution_days(close, turn) == (None, 14)


def test_distribution_days_needs_both_inputs_for_a_session():
    close, turn = _series(drops=(5,))
    for d in list(turn)[:10]:
        del turn[d]
    n, used = g.distribution_days(close, turn)
    assert n is None and used < dc.DISTRIBUTION_MIN_SESSIONS


@pytest.mark.parametrize("regime,dist,expect", [
    ("BULL", 0, 100), ("SIDEWAYS", 4, 100), ("HIGH_VOLATILITY", 0, 80), ("BEAR", 5, 50),
    ("BEAR", 7, 30), ("BEAR", 12, 20), (None, None, 100), ("BULL", None, 100),
])
def test_ceiling(regime, dist, expect):
    assert g.ceiling_pct(regime, dist) == expect


@pytest.mark.parametrize("dd,state", [(None, g.UNKNOWN), (0.0, g.TRADING_ALLOWED), (7.99, g.TRADING_ALLOWED),
                                      (8.0, g.COOLDOWN), (14.99, g.COOLDOWN), (15.0, g.HALTED), (40, g.HALTED)])
def test_drawdown_thresholds(dd, state):
    assert g.drawdown_state(dd) == state


def test_drawdown_pct():
    assert g.drawdown_pct([100, 120, 90, 108]) == pytest.approx(10.0)
    assert g.drawdown_pct([]) is None
    assert g.drawdown_pct([100, 110]) == 0.0


def test_paper_drawdown_uses_peak_capital_as_the_account():
    snaps = [{"total_invested": 1000, "total_pnl": 0}, {"total_invested": 2000, "total_pnl": 200},
             {"total_invested": 800, "total_pnl": -100}]
    dd, exposure = g.paper_drawdown_pct(snaps)
    # equity = 2000 + pnl → 2000, 2200, 1900 → (2200 − 1900) / 2200
    assert dd == pytest.approx(300 / 2200 * 100)
    assert exposure == pytest.approx(40.0)
    assert g.paper_drawdown_pct([]) == (None, None)


def _closes(vals, start=D - timedelta(days=200)):
    idx = pd.bdate_range(start, periods=len(vals))
    return pd.DataFrame({"Close": vals}, index=idx)


def test_holdings_value_series_excludes_and_names_missing_history():
    holdings = [{"yf_symbol": "A.NS", "qty": 10}, {"yf_symbol": "B.NS", "qty": 5}, {"yf_symbol": "C.BO", "qty": 1}]
    closes = {"A.NS": _closes([100, 110, 99]), "B.NS": _closes([20, 20, 20])}
    vals, missing = g.holdings_value_series(holdings, closes)
    assert vals == [1100.0, 1200.0, 1090.0] and missing == ["C.BO"]


def test_market_state_ceiling_from_regime_and_distribution_days():
    close, turn = _series(drops=(3, 5, 7, 9, 11, 13, 15))    # 7 distribution days, all in the window
    ms = g.build_market_state({"regime": "HIGH_VOLATILITY", "breadth_state": "MIXED"}, close, turn,
                              paper_snapshots=[], holdings_values=[100, 104, 100], missing_holdings=[],
                              run_date=D)
    assert ms["distribution_days"] == 7
    assert ms["ceiling_pct"] == 100 - 20 - 30
    assert ms["drawdown_state"] == g.TRADING_ALLOWED          # (104 − 100) / 104 = 3.8 %
    assert ms["inputs"]["breadth_state"] == "MIXED"


def test_market_state_drawdown_state_and_status():
    ms = g.build_market_state({"regime": "BULL"}, {}, {}, paper_snapshots=[{"total_invested": 100, "total_pnl": 0}],
                              holdings_values=[100, 120, 100], missing_holdings=["X.NS"], run_date=D)
    assert ms["drawdown_state"] == g.HALTED                  # (120 − 100) / 120 = 16.7 %
    assert ms["status"] == "PARTIAL" and "distribution_days" in ms["inputs"]["missing"]
    assert ms["inputs"]["holdings_without_history"] == ["X.NS"]
    assert ms["ceiling_pct"] == 100                          # unknown distribution count cuts nothing


# ─────────────────────────────────────────────────────────────────────────────
# Each check: PASS / FAIL / UNKNOWN
# ─────────────────────────────────────────────────────────────────────────────

def test_earnings_check():
    assert g.check_earnings({"has_upcoming_earnings": True, "earnings_date": "2026-12-15",
                             "days_until": 4})["status"] == g.FAIL
    assert g.check_earnings({"has_upcoming_earnings": False, "source": None})["status"] == g.PASS
    assert g.check_earnings({"has_upcoming_earnings": False, "source": "error"})["status"] == g.UNKNOWN
    assert g.check_earnings(None)["status"] == g.UNKNOWN


@pytest.mark.parametrize("tier,status", [("LOW", g.FAIL), ("ILLIQUID", g.FAIL), ("MEDIUM", g.PASS),
                                         ("HIGH", g.PASS), ("UNKNOWN", g.UNKNOWN), (None, g.UNKNOWN)])
def test_liquidity_check(tier, status):
    assert g.check_liquidity(tier)["status"] == status


def test_sector_check():
    sv = {"industrials": 280.0, "it": 50.0}
    assert g.check_sector("Industrials", 2.5, sv, 1000.0)["status"] == g.PASS     # (280+25)/1025 = 29.8 %
    assert g.check_sector("Industrials", 5.0, sv, 1000.0)["status"] == g.FAIL     # (280+50)/1050 = 31.4 %
    assert g.check_sector(None, 2.5, sv, 1000.0)["status"] == g.UNKNOWN
    assert g.check_sector("IT", None, sv, 1000.0)["status"] == g.UNKNOWN
    assert g.check_sector("IT", 2.5, sv, 0.0)["status"] == g.UNKNOWN


def test_position_check():
    hv = {"BEL": 80.0}
    assert g.check_position("BEL.NS", 2.5, hv, 1000.0)["status"] == g.FAIL       # (80+25)/1025 = 10.2 %
    assert g.check_position("TCS.NS", 2.5, hv, 1000.0)["status"] == g.PASS
    assert g.check_position("TCS.NS", None, hv, 1000.0)["status"] == g.UNKNOWN


def _corr_closes():
    rng = np.random.default_rng(7)
    base = rng.normal(0, 0.01, 80)
    noise = lambda s: rng.normal(0, s, 80)  # noqa: E731
    mk = lambda r: _closes(list(100 * np.cumprod(1 + r)))  # noqa: E731
    return {"CAND.NS": mk(base), "H1.NS": mk(base + noise(0.002)), "H2.NS": mk(base + noise(0.002)),
            "H3.NS": mk(rng.normal(0, 0.01, 80))}


def test_correlation_check_fails_with_two_correlated_holdings():
    c = _corr_closes()
    r = g.check_correlation("CAND", c, ["H1.NS", "H2.NS", "H3.NS"])
    assert r["status"] == g.FAIL and "2 of 3" in r["detail"]


def test_correlation_check_passes_with_one_correlated_holding():
    assert g.check_correlation("CAND", _corr_closes(), ["H1.NS", "H3.NS"])["status"] == g.PASS


def test_correlation_check_unknown_without_candidate_history():
    assert g.check_correlation("NEW", _corr_closes(), ["H1.NS"])["status"] == g.UNKNOWN


def test_correlation_ignores_the_candidate_itself_when_held():
    c = _corr_closes()
    c["CAND.NS"] = c["H1.NS"]
    assert g.check_correlation("H1", c, ["H1.NS", "H3.NS"])["detail"].startswith("0 of 1")


def test_verdict_any_fail_blocks_unknown_does_not():
    assert g.verdict([g._check("a", g.PASS, ""), g._check("b", g.UNKNOWN, "")]) == g.PASS
    assert g.verdict([g._check("a", g.PASS, ""), g._check("b", g.FAIL, "")]) == g.BLOCK


# ─────────────────────────────────────────────────────────────────────────────
# Context: per-trade verdict, failures
# ─────────────────────────────────────────────────────────────────────────────

def _ctx(**kw):
    c = _corr_closes()
    holdings = [{"symbol": "H1", "yf_symbol": "H1.NS", "value": 300.0, "sector": "Industrials"},
                {"symbol": "H2", "yf_symbol": "H2.NS", "value": 300.0, "sector": "Industrials"},
                {"symbol": "H3", "yf_symbol": "H3.NS", "value": 400.0, "sector": "IT"}]
    return g.GateContext(run_date=D, market={"status": "OK", "ceiling_pct": 80.0, "drawdown_state": g.COOLDOWN,
                                             "distribution_days": 2, "exposure_pct": 40.0, "above_ceiling": False},
                         holdings=holdings, closes=c, **kw)


def test_context_check_blocks_and_lists_failures(shadow):
    v = _ctx().check("CAND", sector="industrials", position_pct=2.5, liquidity_tier="LOW",
                     earnings={"has_upcoming_earnings": False})
    assert v["verdict"] == g.BLOCK
    assert set(v["failed"]) == {"liquidity", "sector", "correlation"}
    assert v["market"]["drawdown_state"] == g.COOLDOWN and v["mode"] == "shadow"
    assert [c["name"] for c in v["checks"]] == ["earnings", "liquidity", "sector", "correlation", "position"]


def test_context_check_pass(shadow):
    v = _ctx().check("CAND", sector="Pharma", position_pct=2.5, liquidity_tier="HIGH",
                     earnings={"has_upcoming_earnings": False})
    # still correlated with H1/H2 → BLOCK on correlation only
    assert v["failed"] == ["correlation"]
    ctx = _ctx()
    ctx.holdings = ctx.holdings[2:]
    v = ctx.check("CAND", sector="Pharma", position_pct=2.5, liquidity_tier="HIGH",
                  earnings={"has_upcoming_earnings": False})
    assert v["verdict"] == g.PASS and v["unknown"] == []


def test_context_check_failure_marks_remaining_checks_unknown(shadow, monkeypatch, caplog):
    def boom(*a, **k):
        raise RuntimeError("impact cost down")
    monkeypatch.setattr(g, "check_liquidity", boom)
    with caplog.at_level(logging.WARNING):
        v = _ctx().check("CAND", sector="IT", position_pct=2.5, liquidity_tier="HIGH",
                         earnings={"has_upcoming_earnings": False})
    assert {c["name"] for c in v["checks"]} == {"earnings", "liquidity", "sector", "correlation", "position"}
    assert set(v["unknown"]) == {"liquidity", "sector", "correlation", "position"}
    assert "pre-trade check for CAND failed" in caplog.text


def test_context_fetches_a_missed_candidate_once(shadow):
    calls = []
    ctx = _ctx(fetch=lambda syms: calls.append(syms) or {})
    ctx.check("NEW", sector="IT", position_pct=2.5, liquidity_tier="HIGH", earnings={"has_upcoming_earnings": False})
    assert calls == [["NEW.NS"]]


def test_build_context_off_returns_none():
    assert dc.EXPOSURE_GATE_MODE == "off"            # conftest default
    assert g.build_context(D, client=object()) is None


def test_market_state_failure_logs_warning_and_records_unavailable(shadow, monkeypatch, caplog):
    monkeypatch.setattr("data.candidate_ledger.get_client", lambda: None)
    with caplog.at_level(logging.WARNING):
        ctx = g.build_context(D)
    assert ctx.market["status"] == g.UNAVAILABLE and ctx.market["drawdown_state"] == g.UNKNOWN
    assert "gate UNAVAILABLE" in caplog.text
    assert "UNAVAILABLE" in g.summary_line(ctx.market)


def test_build_context_end_to_end_with_fakes(shadow, monkeypatch):
    close, turn = _series(drops=(2, 4, 6, 8, 10, 12))
    nifty = pd.DataFrame({"Close": list(close.values())}, index=pd.to_datetime(list(close)))
    monkeypatch.setattr(g, "_load_holdings", lambda c: [
        {"symbol": "H3", "yf_symbol": "H3.NS", "qty": 1.0, "value": 100.0, "sector": "IT"}])
    monkeypatch.setattr(g, "_cache_sectors", lambda c, h: None)
    monkeypatch.setattr(g, "_download", lambda syms, s, e: {"^NSEI": nifty, "H3.NS": _closes([100, 120, 108])})
    monkeypatch.setattr(g, "_market_turnover", lambda c, sessions: {d: turn[d] for d in sessions})
    monkeypatch.setattr(g, "_load_paper_snapshots", lambda c, d: [])
    monkeypatch.setattr("agents.regime_detector.load_current_regime", lambda: {"regime": "BEAR"})
    ctx = g.build_context(D, client=object(), prefetch=["CAND"])
    m = ctx.market
    assert m["distribution_days"] == 6 and m["ceiling_pct"] == 100 - 40 - 20
    assert m["drawdown_state"] == g.COOLDOWN                 # (120 − 108) / 120 = 10 %


# ─────────────────────────────────────────────────────────────────────────────
# Evidence pack
# ─────────────────────────────────────────────────────────────────────────────

def test_render_evidence_empty_and_with_rows(shadow):
    assert "No gate verdicts recorded yet" in g.render_evidence([])
    pv = {"verdict": g.PASS, "failed": [], "unknown": ["earnings"], "market": {"drawdown_state": g.TRADING_ALLOWED}}
    bv = {"verdict": g.BLOCK, "failed": ["liquidity"], "unknown": [], "market": {"drawdown_state": g.COOLDOWN}}
    rows = ([{"run_date": "2026-12-01", "features": {"exposure_gate": pv}, "alpha_t30": 0.02}] * 3
            + [{"run_date": "2026-12-08", "features": {"exposure_gate": bv}, "alpha_t30": -0.01}] * 2
            + [{"run_date": "2026-12-08", "features": {}}])
    md = g.render_evidence(rows)
    assert "Verdicts: 5 over 2 weeks — PASS 3, BLOCK 2 (40% blocked)" in md
    assert "| liquidity | 2 | 0 | 40% |" in md and "| earnings | 0 | 3 | 0% |" in md
    assert "- PASS: 100.0%" in md and "- BLOCK: 0.0%" in md
    assert "have 0 over 0 — not yet" in md


def test_architect_pack_has_exposure_gate_section(monkeypatch):
    import scripts.build_architect_pack as pack
    monkeypatch.setattr(g, "evidence", lambda client: "EG")
    assert pack.section_exposure_gate(object()) == "EG"
    src = open(pack.__file__, encoding="utf-8").read()
    assert '("Exposure gate (shadow)", lambda: section_exposure_gate(client))' in src


def test_gate_counts():
    c = g.gate_counts([{"verdict": g.PASS, "failed": []}, {"verdict": g.BLOCK, "failed": ["sector", "position"]},
                       None])
    assert c == {"n": 2, "pass": 1, "block": 1, "by_check": {"sector": 1, "position": 1}}


# ─────────────────────────────────────────────────────────────────────────────
# Shadow mode is a no-op on decisions (acceptance)
# ─────────────────────────────────────────────────────────────────────────────

FAKE_VERDICT = {"mode": "shadow", "verdict": "BLOCK", "failed": ["liquidity"], "unknown": [], "checks": [],
                "market": {"drawdown_state": "HALTED"}}


class FakeCtx:
    def __init__(self):
        self.market = {"status": "OK", "drawdown_state": "HALTED", "ceiling_pct": 20.0}
        self.calls = []

    def check(self, symbol, **kw):
        self.calls.append((symbol, kw))
        return dict(FAKE_VERDICT)


def _strip_gate(rows):
    out = []
    for r in rows:
        r = {k: v for k, v in r.items()}
        if isinstance(r.get("features"), dict):
            r["features"] = {k: v for k, v in r["features"].items() if k != "exposure_gate"}
        out.append(r)
    return out


def test_discovery_shadow_is_a_no_op_and_logs_one_verdict_per_deep_symbol(discovery_env, monkeypatch, caplog):
    """Same saved calls, sizes and ledger rows with the gate on or off; verdicts only added."""
    import copy
    ds, client, logged, _ = discovery_env
    results = {}
    for on in (False, True):
        with monkeypatch.context() as mp:
            saved = []
            mp.setattr(ds, "_save_discovery", lambda d: saved.append(d) or f"rec-{len(saved)}")
            mp.setattr(dc, "EXPOSURE_GATE_MODE", "shadow" if on else "off")
            fake = FakeCtx()
            if on:
                mp.setattr("agents.exposure_gate.build_context", lambda *a, **k: fake)
            client.rows.clear()
            logged.clear()
            caplog.clear()
            with caplog.at_level(logging.INFO):
                ds.run_discovery(max_candidates=25, max_prescreen=200, save_to_db=True, inter_delay=0,
                                 _run_date=RUN_DATE)
            rows = copy.deepcopy(sorted(client.rows.values(), key=lambda r: r["symbol"]))
            results[on] = {
                "saved": [(d.symbol, d.opportunity_tier, d.upside_pct, (d.sizing or {}).get("suggested_position_pct"))
                          for d in saved],
                "gate": [d.exposure_gate for d in saved],
                "rows": _strip_gate(rows),
                "gated_rows": sum(1 for r in rows if "exposure_gate" in (r.get("features") or {})),
                "details": dict(logged.get("details") or {}), "calls": len(fake.calls), "log": caplog.text,
            }
    off, on = results[False], results[True]
    assert off["saved"] == on["saved"] and off["saved"]              # identical calls and sizes
    assert off["rows"] == on["rows"]                                  # ledger identical apart from the verdict
    assert all(gv is None for gv in off["gate"]) and all(gv["verdict"] == "BLOCK" for gv in on["gate"])
    assert on["calls"] == 5 and on["gated_rows"] == 5                 # one verdict per deep-analysed symbol
    assert on["log"].count("exposure gate SYM") == 5
    assert on["details"]["market_state"]["drawdown_state"] == "HALTED"
    assert on["details"]["exposure_gate"] == {"n": 5, "pass": 0, "block": 5, "by_check": {"liquidity": 5}}
    assert "market_state" not in off["details"]


def test_discovery_no_save_logs_market_state_and_verdicts(discovery_env, monkeypatch, caplog):
    """Acceptance: --no-save logs the market_state line and one verdict per deep-analysed symbol."""
    ds, _, _, _ = discovery_env
    monkeypatch.setattr(dc, "EXPOSURE_GATE_MODE", "shadow")
    monkeypatch.setattr(g, "_load_holdings", lambda c: [])
    monkeypatch.setattr(g, "_cache_sectors", lambda c, h: None)
    monkeypatch.setattr(g, "_download", lambda syms, s, e: {})
    monkeypatch.setattr(g, "_market_turnover", lambda c, sessions: {})
    monkeypatch.setattr(g, "_load_paper_snapshots", lambda c, d: [])
    monkeypatch.setattr("agents.regime_detector.load_current_regime", lambda: {"regime": "BULL"})
    monkeypatch.setattr("agents.earnings_guard.check_pre_earnings",
                        lambda *a, **k: {"has_upcoming_earnings": False, "source": None})
    with caplog.at_level(logging.INFO):
        ds.run_discovery(max_candidates=25, max_prescreen=200, save_to_db=False, inter_delay=0,
                         _run_date=RUN_DATE)
    assert caplog.text.count("exposure gate [shadow]: market_state") == 1
    assert caplog.text.count("  exposure gate SYM") == 5


def test_orchestrator_shadow_is_a_no_op_on_action_and_size(monkeypatch):
    import tests.test_decision as td
    out = {}
    for on in (False, True):
        with monkeypatch.context() as mp:
            mp.setattr(dc, "EXPOSURE_GATE_MODE", "shadow" if on else "off")
            fake = FakeCtx()
            if on:
                mp.setattr("agents.exposure_gate.build_context", lambda *a, **k: fake)
            res = td._run(mp, symbols=("TITAN.NS", "BEL.NS"))
            out[on] = (res, fake)
    (off, _), (on, fake) = out[False], out[True]
    key = lambda r: (r["symbol"], r["action"], r["confidence"], r.get("suggested_position_pct"),  # noqa: E731
                     r.get("position_label"), r.get("target"), r.get("stoploss"))
    assert [key(r) for r in off["recommendations"]] == [key(r) for r in on["recommendations"]]
    buys = [r for r in on["recommendations"] if r["action"] == "BUY"]
    assert buys and all(r["decision_meta"]["exposure_gate"]["verdict"] == "BLOCK" for r in buys)
    assert all("exposure_gate" not in (r.get("decision_meta") or {}) for r in off["recommendations"])
    assert len(fake.calls) == len(buys)
    assert on["exposure_market"]["drawdown_state"] == "HALTED" and "exposure_market" not in off


def test_on_demand_runs_skip_the_gate(monkeypatch):
    import tests.test_decision as td
    from scheduler import orchestrator as orch
    monkeypatch.setattr(dc, "EXPOSURE_GATE_MODE", "shadow")
    built = []
    monkeypatch.setattr("agents.exposure_gate.build_context", lambda *a, **k: built.append(1))
    state = td._state()
    state["on_demand"] = True
    import asyncio
    from unittest.mock import patch
    monkeypatch.setattr(orch, "_supabase", lambda: None)
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    with patch("agents.earnings_guard.check_pre_earnings", return_value={"has_upcoming_earnings": False}), \
         patch("agents.governance_screener.screen_governance", return_value={"flag_count": 0}):
        asyncio.run(orch.synthesise_node(state))
    assert built == []


def test_paper_portfolio_never_reads_the_gate():
    """Shadow: nothing that opens or sizes a position may read the verdict."""
    from pathlib import Path
    root = Path(__file__).resolve().parent.parent
    for f in ("agents/paper_portfolio.py", "agents/position_sizer.py", "scheduler/decision.py",
              "agents/long_horizon_book.py"):
        assert "exposure_gate" not in (root / f).read_text(encoding="utf-8"), f
