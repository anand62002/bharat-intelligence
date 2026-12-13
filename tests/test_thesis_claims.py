"""Tests for testable thesis claims (WP-028, ADR-007)."""
from __future__ import annotations

import copy
import json
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

import api.main as api  # noqa: F401  (import at collection — WP-008 guard)
from scheduler import decision as d
from scheduler import orchestrator as orch
from tests.test_holdings_review import FakeDB, _save, holding, rec

FIX = Path(__file__).parent / "fixtures" / "agent_outputs"


def _fixtures() -> dict:
    return {n: json.loads((FIX / f"{n}.json").read_text(encoding="utf-8"))
            for n in ("fundamental", "technical", "institutional", "sentiment", "macro")}


def agents(rev=20.0, roce=18.0, px=110.0, ema=100.0, prom=55.0, fii=15.0, dii=10.0,
           signals=("BUY", "BUY", "BUY")):
    return {
        "fundamental": {"signal": signals[0], "score": 70, "detail": {
            "growth_quality": {"revenue_growth_yoy": rev, "roce": roce},
            "governance": {"promoter_holding": prom}}},
        "technical": {"signal": signals[1], "score": 65, "detail": {
            "indicators": {"current_price": px, "ema200": ema}}},
        "institutional": {"signal": signals[2], "score": 60, "detail": {
            "ownership": {"fii_pct": fii, "dii_pct": dii}}},
    }


# ─────────────────────────────────────────────────────────────────────────────
# Building claims
# ─────────────────────────────────────────────────────────────────────────────

def test_claims_from_recorded_agent_outputs_use_only_present_metrics():
    """Contract fixtures: every claim's metric is readable from real agent output."""
    ar = _fixtures()
    claims = d.thesis_claims(ar)
    assert d.MIN_CLAIMS <= len(claims) <= d.MAX_CLAIMS
    for c in claims:
        assert set(c) == set(d.CLAIM_KEYS)
        assert d._metric(ar, c["metric"]) == pytest.approx(c["value_at_entry"], abs=0.01)
        assert c["source_agent"] in ar
    # technical is the fixture's only bullish agent → its claim comes first
    assert claims[0]["metric"] == "price_vs_ema200_pct"


def test_claim_thresholds():
    by = {c["metric"]: c for c in d._candidate_claims(agents())}
    assert by["revenue_growth_yoy"]["threshold"] == 16.0          # 0.8 × 20
    assert by["roce"]["threshold"] == 15.0                        # 18 − 3
    assert by["price_vs_ema200_pct"]["threshold"] == 0.0
    assert by["promoter_holding"]["threshold"] == 53.0            # 55 − 2
    assert by["institutional_stake_pct"]["threshold"] == 23.0     # 25 − 2


def test_at_most_four_claims_bullish_agents_first():
    claims = d.thesis_claims(agents(signals=("HOLD", "HOLD", "BUY")))
    assert len(claims) == 4
    assert claims[0]["metric"] == "institutional_stake_pct"


def test_claims_skip_metrics_the_entry_does_not_support():
    # falling revenue, price below EMA200: no growth or trend claim to make
    claims = d.thesis_claims(agents(rev=-5.0, px=90.0))
    assert {c["metric"] for c in claims}.isdisjoint({"revenue_growth_yoy", "price_vs_ema200_pct"})


def test_fewer_than_two_supportable_claims_gives_none():
    assert d.thesis_claims({"technical": {"signal": "BUY", "detail": {
        "indicators": {"current_price": 110.0, "ema200": 100.0}}}}) == []
    assert d.thesis_claims({}) == []
    assert d.thesis_claims(None) == []


# ─────────────────────────────────────────────────────────────────────────────
# Evaluating claims drives the status
# ─────────────────────────────────────────────────────────────────────────────

CLAIMS = d.thesis_claims(agents(signals=("BUY", "BUY", "HOLD")))   # rev, roce, ema, promoter


def test_claims_fixture_shape():
    assert [c["metric"] for c in CLAIMS] == ["revenue_growth_yoy", "roce", "price_vs_ema200_pct",
                                             "promoter_holding"]


@pytest.mark.parametrize("today,status", [
    (agents(), "INTACT"),
    (agents(rev=10.0), "WEAKENED"),                         # 1 of 4 fails
    (agents(rev=10.0, px=95.0), "BROKEN"),                  # 2 of 4 = half
    (agents(rev=10.0, roce=10.0, px=95.0, prom=40.0), "BROKEN"),
])
def test_claim_evaluation_drives_the_status(today, status):
    assert d.thesis_from_claims(d.evaluate_claims(CLAIMS, today))[0] == status


def test_unknown_claims_do_not_count():
    today = agents(rev=10.0)
    today["fundamental"]["detail"]["governance"] = {}        # promoter unknown today
    ev = d.evaluate_claims(CLAIMS, today)
    assert [c["status"] for c in ev] == ["FAIL", "PASS", "PASS", "UNKNOWN"]
    st, why = d.thesis_from_claims(ev)
    assert st == "WEAKENED" and "1 of 3 entry claims failed" in why and "now 10.0" in why
    assert d.thesis_from_claims(d.evaluate_claims(CLAIMS, {})) is None


def test_review_holding_uses_claims_and_says_so():
    r = d.review_holding(holding("AAA"), agents(rev=10.0, px=95.0), claims=CLAIMS)
    assert r["thesis_rule"] == "claims" and r["thesis_status"] == "BROKEN"
    assert r["review_action"] == "REVIEW"                  # BROKEN turns a HOLD into REVIEW
    assert [c["status"] for c in r["thesis_claims"]] == ["FAIL", "PASS", "FAIL", "PASS"]


def test_no_claims_fallback_unchanged():
    ar = agents()
    r = d.review_holding(holding("AAA"), ar)
    st, why = d.thesis_status(ar, None)
    assert r["thesis_rule"] == "fallback" and r["thesis_status"] == st
    assert r["thesis_reason"].startswith(why) and "fallback rule" in r["thesis_reason"]


def test_claims_without_agent_data_are_carried_unevaluated():
    r = d.review_holding(holding("AAA"), None, claims=CLAIMS)
    assert r["thesis_rule"] == "fallback"
    assert r["thesis_claims"] == d.claim_definitions(CLAIMS)


# ─────────────────────────────────────────────────────────────────────────────
# Where claims are written and read
# ─────────────────────────────────────────────────────────────────────────────

def test_orchestrator_buy_rows_carry_entry_claims(monkeypatch):
    import tests.test_decision as td
    out = td._run(monkeypatch)
    buys = [r for r in out["recommendations"] if r["action"] == "BUY"]
    assert buys
    for r in buys:
        claims = r["decision_meta"].get("thesis_claims") or []
        assert claims == d.thesis_claims(td.AG) or len(d.thesis_claims(td.AG)) < 2


def test_first_review_freezes_claims_then_they_carry_forward():
    db = FakeDB([holding("AAA")])
    _save(db, [rec("AAA")], {"AAA.NS": agents()})
    first = db.live_reviews()[0]["metadata"]
    assert first["thesis_rule"] == "claims" and first["thesis_claims_origin"] == "frozen_first_review"
    assert all(c["status"] == "PASS" for c in first["thesis_claims"])

    # next day: revenue growth collapses and price is below EMA200. The frozen claims
    # (not ones rebuilt from today's data) are what the review tests.
    _save(db, [rec("AAA")], {"AAA.NS": agents(rev=5.0, px=90.0)})
    second = db.live_reviews()[-1]["metadata"]
    assert second["thesis_claims_origin"] == "frozen_first_review"
    assert [c["value_at_entry"] for c in second["thesis_claims"]] == \
           [c["value_at_entry"] for c in first["thesis_claims"]]
    assert second["thesis_status"] == "BROKEN"


def test_linked_rec_claims_take_precedence():
    entry_claims = d.thesis_claims(agents(rev=40.0))
    h = dict(holding("AAA"), linked_rec_id="rec-entry")
    db = FakeDB([h])
    db.tables["recommendations"].append({"id": "rec-entry", "symbol": "AAA.NS", "valid_till": "2026-01-01",
                                         "metadata": {"thesis_claims": entry_claims}})
    _save(db, [rec("AAA")], {"AAA.NS": agents(rev=20.0)})           # 20 < 0.8 × 40
    m = db.live_reviews()[0]["metadata"]
    assert m["thesis_claims_origin"] == "linked_rec"
    assert m["thesis_claims"][0]["metric"] == "revenue_growth_yoy" and m["thesis_claims"][0]["status"] == "FAIL"


def test_holding_with_no_analysis_keeps_its_claims():
    db = FakeDB([holding("AAA")])
    _save(db, [rec("AAA")], {"AAA.NS": agents()})
    _save(db, [rec("ZZZ")], {})                                       # AAA got no analysis today
    m = db.live_reviews()[-1]["metadata"]
    assert m["thesis_rule"] == "fallback" and len(m["thesis_claims"]) >= 2


def test_load_holding_claims_failure_falls_back_to_freezing(caplog):
    class Boom:
        def table(self, *_):
            raise RuntimeError("db down")
    assert orch._load_holding_claims(Boom(), [holding("AAA")]) == {}
    assert "freezing from today" in caplog.text


def test_api_portfolio_exposes_thesis_claims():
    ev = d.evaluate_claims(CLAIMS, agents(rev=10.0))
    row = {"id": "h1", "symbol": "AAA", "qty": 1, "avg_buy": 100, "current_price": 110,
           "_review": {"action": "HOLD", "thesis": "WEAKENED", "reason": "x", "claims": ev}}
    out = api._transform_holding(row)
    assert out["thesisClaims"][0] == {"metric": "revenue_growth_yoy", "label": ev[0]["label"],
                                      "threshold": 16.0, "atEntry": 20.0, "today": 10.0, "status": "FAIL"}
    assert api._transform_holding({"id": "h2", "symbol": "B", "qty": 1, "avg_buy": 1})["thesisClaims"] == []


# ─────────────────────────────────────────────────────────────────────────────
# Discovery: claims on insert only
# ─────────────────────────────────────────────────────────────────────────────

def _discovery_client(existing_meta=None):
    client = MagicMock()
    sel = client.table.return_value.select.return_value
    chain = sel.eq.return_value.eq.return_value.gte.return_value.order.return_value.limit.return_value
    chain.execute.return_value.data = ([{"id": "old", "metadata": existing_meta, "upside_pct": 30.0,
                                         "upside_confidence": 70.0, "created_at": "2026-12-01T00:00:00Z",
                                         "entry_low": 95.0, "entry_high": 101.0, "target": 130.0,
                                         "stoploss": 85.0}] if existing_meta is not None else [])
    inserted, updated = [], []
    def ins(row):
        inserted.append(copy.deepcopy(row)); m = MagicMock(); m.execute.return_value.data = [{"id": "new"}]; return m
    def upd(row):
        updated.append(copy.deepcopy(row)); return MagicMock()
    client.table.return_value.insert.side_effect = ins
    client.table.return_value.update.side_effect = upd
    return client, inserted, updated


def test_new_discovery_call_stores_claims(monkeypatch):
    from tests.test_discovery_screener import _make_discovery
    from agents.discovery_screener import _save_discovery
    monkeypatch.setenv("SUPABASE_URL", "https://fake.supabase.co")
    monkeypatch.setenv("SUPABASE_SERVICE_KEY", "fake_key")
    dr = _make_discovery()
    dr.thesis_claims = CLAIMS
    client, inserted, _ = _discovery_client()
    with patch("supabase.create_client", return_value=client):
        _save_discovery(dr)
    assert inserted[0]["metadata"]["thesis_claims"] == CLAIMS


def test_reconfirmation_does_not_rewrite_claims(monkeypatch):
    from tests.test_discovery_screener import _make_discovery
    from agents.discovery_screener import _save_discovery
    monkeypatch.setenv("SUPABASE_URL", "https://fake.supabase.co")
    monkeypatch.setenv("SUPABASE_SERVICE_KEY", "fake_key")
    original = d.thesis_claims(agents(rev=40.0))
    dr = _make_discovery()
    dr.thesis_claims = CLAIMS                                        # today's claims differ
    client, inserted, updated = _discovery_client({"thesis_claims": original, "discovery_count": 1,
                                                   "discovery_dates": ["2026-12-01"]})
    with patch("supabase.create_client", return_value=client):
        _save_discovery(dr)
    assert not inserted
    meta = next(u["metadata"] for u in updated if "metadata" in u)
    assert meta["thesis_claims"] == original


def test_run_discovery_attaches_claims(monkeypatch):
    from agents import discovery_screener as ds
    monkeypatch.setattr(ds, "_entry_claims", lambda ar: ["sentinel"])
    assert ds._entry_claims({}) == ["sentinel"]
    src = Path(ds.__file__).read_text(encoding="utf-8")
    assert "thesis_claims     = _entry_claims(agent_results)," in src
