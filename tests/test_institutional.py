"""
tests/test_institutional.py — the institutional agent scores each STOCK (2026-11-30).

It used to score every stock from market-wide FII/DII flows: on 2026-11-30 all
24 holdings got 85 STRONG_BUY from one "FIIs bought ₹19,264 Cr" number. Now the
score is 50 ± four stock-level parts — quarterly FII/DII ownership change,
institutional bulk/block deals, delivery-backed accumulation, promoter trend —
and market flows are context only.
"""
import os
import sys
from datetime import date, timedelta
from unittest.mock import patch

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import agents.institutional as inst  # noqa: E402
from agents.institutional import (  # noqa: E402
    _build_flow_history, _consecutive_direction, _net_totals,
    score_deals, score_delivery, score_ownership,
)

VALID_SIGNALS = {"STRONG_BUY", "BUY", "HOLD", "AVOID", "SELL", "NO_DATA"}
MARKET = {"_ts": 0, "live": {"date": "2026-11-30", "fii_net": 1634.0, "dii_net": -556.0},
          "rows_10d": [], "fii_net_5d": 19264.0, "dii_net_5d": 4000.0,
          "fii_buy_streak": 5, "sessions": 5}


def _flow(fii, dii, d="2026-11-20"):
    return {"session_date": d, "fii_net": fii, "dii_net": dii}


def _rows(fii_vals, dii_vals=None):
    dii_vals = dii_vals or [0.0] * len(fii_vals)
    return [_flow(f, d, f"2026-11-{10 + i:02d}") for i, (f, d) in enumerate(zip(fii_vals, dii_vals))]


def _own(fii, dii):
    return {"quarters": ["Dec 2025", "Mar 2026", "Jun 2026", "Sep 2026", "Dec 2026"][-len(fii):],
            "fii": fii, "dii": dii}


def _delivery(n=100, pct_old=40.0, pct_new=40.0, px_old=100.0, px_new=100.0, turnover_lacs=2000.0):
    rows = []
    for i in range(n):
        recent = i >= n - 20
        rows.append({"trade_date": (date(2026, 7, 1) + timedelta(days=i)).isoformat(),
                     "series": "EQ", "deliv_pct": pct_new if recent else pct_old,
                     "close": px_new if i == n - 1 else px_old, "turnover_lacs": turnover_lacs})
    return rows


def _deal(side="BUY", value_cr=10.0, client_type="MF", round_trip=False):
    return {"deal_date": "2026-11-25", "kind": "BULK", "client_name": "X", "client_type": client_type,
            "side": side, "value_cr": value_cr, "round_trip": round_trip}


def run(own=None, deals=None, delivery=None, promoter=None, pledging=None, market=None):
    """analyse() with every source stubbed (no network, no database)."""
    promoter = promoter or {"signal": "NEUTRAL"}
    with patch.object(inst, "_db", return_value=object()), \
         patch.object(inst, "_fetch_ownership", return_value=own or {}), \
         patch.object(inst, "_fetch_delivery", return_value=delivery or []), \
         patch.object(inst, "_fetch_deals", return_value=deals), \
         patch.object(inst, "get_promoter_signal", return_value=promoter), \
         patch.object(inst, "_market_flows", return_value=market or MARKET), \
         patch.object(inst, "_write_agent_performance"):
        return inst.analyse("TEST.NS", promoter_pledging=pledging)


# ── the reason for the change ────────────────────────────────────────────────

def test_market_flows_alone_no_longer_produce_a_score():
    out = run()                                    # huge market FII buying, no stock data
    assert out["signal"] == "NO_DATA" and out["score"] == 50
    assert out["detail"]["market_flows"]["fii_net_5d_cr"] == 19264.0
    assert out["fii_net_5d"] == 19264.0            # still reported as context


def test_two_stocks_with_the_same_market_get_different_scores():
    buyer = run(own=_own([10, 12], [10, 11]), delivery=_delivery())
    seller = run(own=_own([12, 10], [11, 10]), delivery=_delivery())
    assert buyer["score"] > 55 > 45 > seller["score"]


# ── ownership ────────────────────────────────────────────────────────────────

def test_ownership_rising_is_positive_falling_negative():
    up = score_ownership(_own([10.0, 10.5, 11.0, 11.5, 12.0], [8.0, 8.0, 8.5, 8.5, 9.0]))
    down = score_ownership(_own([12.0, 11.5, 11.0, 10.5, 10.0], [9.0, 8.5, 8.5, 8.0, 8.0]))
    assert up["points"] > 0 > down["points"]
    assert up["fii_change_1q_pp"] == 0.5 and up["fii_change_4q_pp"] == 2.0
    assert abs(up["points"]) <= inst.OWNERSHIP_MAX


def test_fii_exit_absorbed_by_dii_is_neutral():
    out = score_ownership(_own([12.0, 11.0], [8.0, 9.0]))
    assert out["points"] == 0.0


def test_ownership_handles_missing_cells_and_no_history():
    assert score_ownership({})["available"] is False
    out = score_ownership(_own([None, 10.0], [9.0, 9.5]))
    assert out["fii_change_1q_pp"] is None and out["dii_change_1q_pp"] == 0.5 and out["available"]


# ── deals ────────────────────────────────────────────────────────────────────

def test_round_trips_and_prop_desks_do_not_count():
    deals = [_deal("BUY", 500, "PROP"), _deal("BUY", 500, "FII", round_trip=True),
             _deal("BUY", 20, "MF")]
    out = score_deals(deals, _delivery(turnover_lacs=1000.0))      # 10 Cr/day turnover
    assert out["net_cr"] == 20.0 and out["deals"] == 1
    assert out["points"] == pytest.approx(10.0)                    # 2 days of turnover × 5


def test_institutional_selling_is_negative_and_capped():
    out = score_deals([_deal("SELL", 1000, "FII")], _delivery(turnover_lacs=1000.0))
    assert out["points"] == -inst.DEALS_MAX and out["by_type"] == {"FII": -1000.0}


def test_unreadable_deal_table_is_not_zero_deals():
    assert score_deals(None, [])["available"] is False
    assert score_deals([], [])["available"] is True and score_deals([], [])["points"] == 0


# ── delivery ─────────────────────────────────────────────────────────────────

def test_high_delivery_on_rising_price_is_accumulation():
    out = score_delivery(_delivery(pct_old=40, pct_new=60, px_old=100, px_new=110))
    assert out["reading"] == "accumulation" and out["points"] > 0


def test_high_delivery_on_falling_price_is_distribution():
    out = score_delivery(_delivery(pct_old=40, pct_new=60, px_old=100, px_new=90))
    assert out["reading"] == "distribution" and out["points"] < 0


def test_normal_delivery_scores_nothing_and_short_history_is_unavailable():
    assert score_delivery(_delivery())["points"] == 0
    assert score_delivery(_delivery(n=30))["available"] is False


# ── whole agent ──────────────────────────────────────────────────────────────

def test_schema_and_score_range():
    out = run(own=_own([10, 11], [10, 11]), delivery=_delivery(), deals=[_deal()])
    assert out["signal"] in VALID_SIGNALS and 0 <= out["score"] <= 100
    for k in ("ownership", "deals", "delivery", "promoter", "market_flows"):
        assert k in out["detail"]
    assert out["data_quality"] == "FULL" and out["agent_name"] == "institutional"
    assert out["today_fii_net"] == 1634.0                         # orchestrator still saves flows


def test_everything_bullish_is_strong_buy_and_bounded():
    out = run(own=_own([8, 9, 10, 11, 13], [8, 9, 10, 11, 12]),
              delivery=_delivery(pct_old=30, pct_new=60, px_new=120),
              deals=[_deal("BUY", 500, "FII")], promoter={"signal": "ACCUMULATING"})
    assert out["score"] == 100 and out["signal"] == "STRONG_BUY"


def test_three_stock_level_danger_triggers_force_sell():
    out = run(own=_own([12, 10], [10, 9.5]), delivery=_delivery(),
              deals=[_deal("SELL", 50, "MF")], pledging=35)
    assert out["signal"] == "SELL"
    assert any(s["type"] == "CRITICAL_DANGER" for s in out["danger_signals"])


def test_promoter_distribution_now_counts():
    base = run(own=_own([10, 10], [10, 10]), delivery=_delivery())
    dist = run(own=_own([10, 10], [10, 10]), delivery=_delivery(),
               promoter={"signal": "DISTRIBUTING"})
    assert base["score"] - dist["score"] == pytest.approx(inst.PROMOTER_MAX, abs=1)


def test_partial_when_only_delivery_exists():
    out = run(delivery=_delivery())
    assert out["data_quality"] == "PARTIAL" and out["signal"] != "NO_DATA"


def test_stock_symbol_is_normalised_for_nse_tables():
    assert inst._nse_symbol("indhotel.ns") == "INDHOTEL" and inst._nse_symbol("ELFORGE.BO") == "ELFORGE"
    assert inst._nse_symbol("IHCL.NS") == "INDHOTEL"             # brand name → NSE ticker
    assert inst._nse_symbol("HITACHIENERGYINDIA") == "POWERINDIA"


def test_market_flows_are_fetched_once_and_cached():
    inst._market_cache.clear()
    with patch.object(inst, "get_nse_fii_dii", return_value=None) as live, \
         patch.object(inst, "_fetch_historical_flows", return_value=_rows([100, 200])):
        a = inst._market_flows()
        b = inst._market_flows()
    assert live.call_count == 1 and a["fii_net_5d"] == 300.0 and b is a
    inst._market_cache.clear()


def test_rationale_reports_stock_level_first_and_market_as_context():
    from agents.rationale import _institutional
    out = run(own=_own([10, 11], [10, 10.5]), delivery=_delivery(pct_old=40, pct_new=60, px_new=110))
    lines = _institutional(out)
    assert lines[0].startswith("Dec 2026: FII +1.0 pp, DII +0.5 pp")
    assert any("accumulation" in ln for ln in lines)
    assert lines[-1].endswith("(context only, not scored).")


# ── kept helpers (market context) ────────────────────────────────────────────

def test_net_totals_and_none():
    assert _net_totals([_flow(100, 50), _flow(-200, 300), _flow(150, -80)]) == (50.0, 270.0)
    assert _net_totals([{"fii_net": None, "dii_net": None}]) == (0.0, 0.0)


def test_consecutive_direction():
    assert _consecutive_direction(_rows([200, 300, -50, 100, 150]), "fii_net", "buy") == 2
    assert _consecutive_direction(_rows([-1, -2, -3]), "fii_net", "sell") == 3
    assert _consecutive_direction([], "fii_net", "buy") == 0


def test_build_flow_history_appends_live_once_and_caps():
    hist = [_flow(200.0, 80.0, "2026-11-30")]
    live = {"date": "2026-11-30", "fii_net": 200.0, "dii_net": 80.0}
    assert len(_build_flow_history(live, hist, sessions=10)) == 1
    assert len(_build_flow_history(None, _rows([100] * 12), sessions=5)) == 5
