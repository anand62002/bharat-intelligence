"""
tests/test_holding_danger.py — a holding's danger comes from its live HOLDING_REVIEW.

portfolio_holdings.danger_drop_pct / danger_confidence / danger_trigger /
danger_window / danger_sources were read by the portfolio monitor (CRITICAL
DANGER alert + Telegram) and the dashboard danger card, but no code ever wrote
them — all null in production (checked 2026-11-30), so the alert could never
fire. The 06:00 pipeline already saves danger on each holding's HOLDING_REVIEW
row in `recommendations`; that row is now the only source.
"""
import inspect
import sys
from datetime import date
from pathlib import Path
from unittest.mock import patch

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import api.main as api  # noqa: E402  (import at collection — WP-008 guard)
from data import decision_config as dc  # noqa: E402
from scheduler import decision as d  # noqa: E402
from scheduler import orchestrator as orch  # noqa: E402
from scheduler import portfolio_monitor as pm  # noqa: E402
from tests.test_holdings_review import AGENTS_INTACT, FakeDB, _save, holding, rec  # noqa: E402

TODAY = date.today()


def review_row(sym="AAA.NS", drop=75.0, conf=80.0, created="2026-11-30T00:30:00Z", **meta):
    return {"symbol": sym, "created_at": created, "valid_till": str(TODAY),
            "danger_drop_pct": drop, "danger_confidence": conf,
            "metadata": {"kind": "HOLDING_REVIEW", **meta}}


# ── thresholds have one home ─────────────────────────────────────────────────

def test_thresholds_live_in_decision_config():
    assert dc.CRITICAL_DANGER_DROP_PCT == 55.0 and dc.CRITICAL_DANGER_CONF == 65.0
    assert pm._CRITICAL_DANGER_DROP_PCT is dc.CRITICAL_DANGER_DROP_PCT
    assert pm._CRITICAL_DANGER_CONF is dc.CRITICAL_DANGER_CONF


def test_is_critical_danger_needs_both_and_is_inclusive():
    assert dc.is_critical_danger(55, 65)
    assert not dc.is_critical_danger(54.9, 99)
    assert not dc.is_critical_danger(99, 64.9)
    assert not dc.is_critical_danger(None, None)
    assert not dc.is_critical_danger("abc", 80)


# ── decision helpers ─────────────────────────────────────────────────────────

def test_holding_danger_without_review_is_quiet():
    out = d.holding_danger(None)
    assert out["drop_pct"] == 0.0 and out["confidence"] == 0.0 and not out["critical"]
    assert out["trigger"] is None and out["sources"] == []


def test_holding_danger_reads_review_columns_and_trigger_metadata():
    rv = review_row(drop=72.0, conf=82.0, danger_level="CRITICAL",
                    danger_triggers=["dangerous_leverage_de_3.4", "critical_pledging_61pct"])
    out = d.holding_danger(rv)
    assert out["drop_pct"] == 72.0 and out["confidence"] == 82.0 and out["critical"]
    assert out["trigger"] == ("Fundamental danger CRITICAL: dangerous leverage de 3.4, "
                              "critical pledging 61pct")
    assert out["review_date"] == "2026-11-30"
    assert out["sources"] == ["Holding review 2026-11-30"]


def test_holding_danger_tolerates_nulls():
    out = d.holding_danger(review_row(drop=None, conf=None))
    assert out["drop_pct"] == 0.0 and out["confidence"] == 0.0 and not out["critical"]


def test_newest_review_wins_and_matches_by_yf_symbol_or_base():
    old = review_row("BHARATSE.NS", drop=10, created="2026-11-29T00:30:00Z")
    new = review_row("BHARATSE.NS", drop=20, created="2026-11-30T00:30:00Z")
    bse = review_row("ELFORGE.BO", drop=30)
    by = d.live_reviews_by_ticker([old, new, bse])
    # holding symbol is the brand name; yf_symbol carries the ticker
    assert d.review_for_holding({"symbol": "BHARATSEAT", "yf_symbol": "BHARATSE.NS"}, by) is new
    assert d.review_for_holding({"symbol": "ELFORGE", "yf_symbol": "ELFORGE.BO"}, by) is bse
    assert d.review_for_holding({"symbol": "BHARATSE", "yf_symbol": None}, by) is new
    assert d.review_for_holding({"symbol": "NOPE", "yf_symbol": "NOPE.NS"}, by) is None


@pytest.mark.parametrize("name,old,new", [
    ("IHCL", "IHCL.NS", "INDHOTEL.NS"),
    ("HITACHIENERGYINDIA", "HITACHIENERGYINDIA.NS", "POWERINDIA.NS"),
    ("BHARATSEAT", "BHARATSEAT.NS", "BHARATSE.NS"),
    ("GEVERNOVA", "522275.BO", "GVT&D.NS"),
])
def test_review_matches_whichever_code_either_side_was_stored_under(name, old, new):
    for review_sym in (old, new):
        rv = review_row(review_sym, drop=75, conf=82)
        by = d.live_reviews_by_ticker([rv, review_row("TCS.NS")])
        for stored in (old, new, None):
            h = _quiet_holding(symbol=name, yf_symbol=stored)
            assert d.review_for_holding(h, by) is rv
            assert _run_analyse(h, by)[0]["alerts_created"] == ["CRITICAL_DANGER"]


def test_newest_review_wins_across_old_and_new_codes():
    old = review_row("522275.BO", created="2026-11-29T00:30:00Z")
    new = review_row("GVT&D.NS", created="2026-11-30T00:30:00Z")
    assert d.live_reviews_by_ticker([old, new]) == {"GVT&D": new}


def test_monitor_warns_naming_each_holding_without_a_review(caplog):
    by = d.live_reviews_by_ticker([review_row("AAA.NS", drop=0)])
    with caplog.at_level("WARNING", logger=pm.log.name):
        _run_analyse(_quiet_holding(), by)
        _run_analyse(_quiet_holding(symbol="BBB", yf_symbol="BBB.NS"), by)
    msgs = [r.getMessage() for r in caplog.records if "no live holding review" in r.getMessage()]
    assert msgs == ["[BBB] no live holding review — danger check skipped"]


def test_pipeline_matches_and_supersedes_across_codes():
    h = dict(holding("GEVERNOVA"), yf_symbol="522275.BO")
    assert orch._match_holding("GVT&D.NS", [holding("TCS"), h]) is h
    db = FakeDB([])
    db.tables["recommendations"] = [review_row("522275.BO"), review_row("TCS.NS")]
    errors = []
    orch._supersede_reviews(db, ["GVT&D.NS"], errors)
    live = [r["symbol"] for r in db.tables["recommendations"] if r["valid_till"] >= str(TODAY)]
    assert live == ["TCS.NS"] and errors == []


def test_fundamental_danger_extraction():
    agents = {"fundamental": {"detail": {"danger": {"level": "WARNING",
                                                    "triggers": ["high_leverage_de_2.5"]}}}}
    assert d.fundamental_danger(agents) == {"danger_level": "WARNING",
                                            "danger_triggers": ["high_leverage_de_2.5"]}
    assert d.fundamental_danger(None) == {"danger_level": None, "danger_triggers": []}
    assert d.fundamental_danger({"fundamental": {"detail": "x"}})["danger_triggers"] == []


# ── portfolio monitor ────────────────────────────────────────────────────────

def _run_analyse(h, reviews):
    created = []

    def fake_create(client, holding_id, symbol, severity, alert_type, title, detail, dry_run=False):
        created.append({"alert_type": alert_type, "title": title, "detail": detail})
        return "id-1"

    with patch.object(pm, "_quote_holding", return_value=pm.Quote(None, "none", None)), \
         patch.object(pm, "_alert_exists", return_value=False), \
         patch.object(pm, "_create_alert", side_effect=fake_create), \
         patch.object(pm, "_has_negative_news", return_value=False), \
         patch.object(pm, "_send_telegram", return_value=True) as tg:
        res = pm._analyse_holding(h, client=None, fii_5session=0.0, dry_run=True, reviews=reviews)
    return res, created, tg


def _quiet_holding(**extra):
    # stop/target far away and no gain, so only the danger check can alert
    return {"id": "h1", "symbol": "AAA", "yf_symbol": "AAA.NS", "avg_buy": 100.0,
            "current_price": 100.0, "stoploss_price": 50.0, "target_price": 500.0, **extra}


def test_monitor_fires_critical_danger_from_the_review():
    rv = review_row(drop=75.0, conf=82.0, danger_level="CRITICAL",
                    danger_triggers=["interest_not_covered_icr_0.60"])
    res, created, tg = _run_analyse(_quiet_holding(), d.live_reviews_by_ticker([rv]))
    assert res["alerts_created"] == ["CRITICAL_DANGER"]
    assert "75% drawdown" in created[0]["title"] and "confidence 82%" in created[0]["title"]
    assert "interest not covered icr 0.60" in created[0]["detail"]
    assert tg.call_count == 1 and "CRITICAL DANGER -- AAA" in tg.call_args[0][0]


def test_monitor_ignores_the_unwritten_holding_columns():
    h = _quiet_holding(danger_drop_pct=90.0, danger_confidence=90.0, danger_trigger="stale")
    res, created, tg = _run_analyse(h, {})
    assert res["alerts_created"] == [] and tg.call_count == 0


def test_monitor_stays_quiet_below_threshold():
    rv = review_row(drop=30.0, conf=55.0)        # fundamental WARNING level
    res, _, _ = _run_analyse(_quiet_holding(), d.live_reviews_by_ticker([rv]))
    assert res["alerts_created"] == []


def test_threshold_is_reachable_by_the_fundamental_agent():
    """The 70 % threshold was above anything fundamental can emit; 55/65 matches its CRITICAL level."""
    from agents.fundamental import _DANGER_DROP
    drop, conf = _DANGER_DROP["CRITICAL"]
    assert dc.is_critical_danger(drop, conf * 100)          # decide() scales 0–1 → 0–100
    w_drop, w_conf = _DANGER_DROP["WARNING"]
    assert not dc.is_critical_danger(w_drop, w_conf * 100)


def test_decide_carries_fundamental_critical_into_an_alertable_review():
    """End of the chain that was broken: fundamental CRITICAL → decide() → monitor alert."""
    from agents.fundamental import _DANGER_DROP
    from tests.test_decision import Cal, agents
    drop, conf = _DANGER_DROP["CRITICAL"]
    a = agents()
    a["fundamental"].update(danger_drop_pct=drop, danger_confidence=conf)   # agent's 0–1 scale
    out = d.decide("AAA.NS", a, 50.0, 1000.0, Cal())
    assert out["danger_drop_pct"] == 55.0 and out["danger_confidence"] == 82.0
    rv = review_row(drop=out["danger_drop_pct"], conf=out["danger_confidence"])
    res, _, _ = _run_analyse(_quiet_holding(), d.live_reviews_by_ticker([rv]))
    assert res["alerts_created"] == ["CRITICAL_DANGER"]



def test_monitor_no_longer_claims_the_orchestrator_writes_holdings():
    src = inspect.getsource(pm._analyse_holding)
    assert "written there by the orchestrator" not in src
    assert 'holding.get("danger_' not in src


def test_load_live_reviews_reads_only_live_review_rows():
    db = FakeDB([])
    db.tables["recommendations"] = [
        review_row("AAA.NS", drop=75),
        {**review_row("AAA.NS", drop=99, created="2026-11-29T00:30:00Z"), "valid_till": "2000-01-01"},
        {"symbol": "AAA.NS", "created_at": "2026-11-30T09:00:00Z", "valid_till": str(TODAY),
         "danger_drop_pct": 88.0, "danger_confidence": 88.0, "metadata": {}},   # not a review
    ]
    by = pm._load_live_reviews(db)
    assert list(by) == ["AAA"] and by["AAA"]["danger_drop_pct"] == 75
    assert pm._load_live_reviews(None) == {}


# ── end to end: pipeline save → monitor read ─────────────────────────────────

def test_pipeline_review_carries_danger_into_the_monitor():
    db = FakeDB([holding("AAA")])
    r = rec("AAA")
    r.update(danger_drop_pct=72.0, danger_confidence=82.0)
    agents = dict(AGENTS_INTACT, fundamental=dict(
        AGENTS_INTACT["fundamental"],
        detail={"danger": {"level": "CRITICAL", "triggers": ["revenue_decline_40pct_yoy"]}}))
    _save(db, [r], {"AAA.NS": agents})

    saved = db.live_reviews()[0]
    assert saved["danger_drop_pct"] == 72.0 and saved["danger_confidence"] == 82.0
    assert saved["metadata"]["danger_level"] == "CRITICAL"
    assert saved["metadata"]["danger_triggers"] == ["revenue_decline_40pct_yoy"]

    res, created, _ = _run_analyse(_quiet_holding(), pm._load_live_reviews(db))
    assert res["alerts_created"] == ["CRITICAL_DANGER"]
    assert "revenue decline 40pct yoy" in created[0]["detail"]


# ── API: /api/portfolio danger fields ────────────────────────────────────────

def test_transform_holding_takes_danger_from_review_not_columns():
    row = {"id": "h1", "symbol": "AAA", "danger_drop_pct": 90, "danger_confidence": 90,
           "danger_trigger": "stale", "danger_sources": ["stale"]}
    out = api._transform_holding(row)
    assert out["dangerDropPct"] == 0.0 and out["dangerTrigger"] is None and out["dangerSources"] == []

    row["_danger"] = d.holding_danger(review_row(drop=74.0, conf=71.0, danger_level="CRITICAL",
                                                 danger_triggers=["x_y"]))
    out = api._transform_holding(row)
    assert out["dangerDropPct"] == 74.0 and out["dangerConfidence"] == 71.0
    assert out["dangerTrigger"] == "Fundamental danger CRITICAL: x y"
    assert out["dangerSources"] == ["Holding review 2026-11-30"] and out["dangerWindow"] == ""


def test_orchestrator_review_meta_has_danger_keys():
    out = orch._to_holding_review(rec("AAA"), holding("AAA"), AGENTS_INTACT)
    assert out["review_meta"]["danger_level"] is None
    assert out["review_meta"]["danger_triggers"] == []
