"""tests/test_performance_endpoints.py — /api/performance/* and live attribution past 1,000 rows (WP-032)."""

import asyncio
from datetime import date, timedelta

import pytest

import api.main as api  # noqa: E402  (import at collection — WP-008 guard)
from agents import outcome_tracker as ot
from tests.fake_postgrest import FakeClient

OUTCOMES = "recommendation_outcomes"
DAY = (date.today() - timedelta(days=100)).isoformat()


def _wire(monkeypatch, rows):
    client = FakeClient({OUTCOMES: rows})
    monkeypatch.setattr(api, "_supabase", client)
    monkeypatch.setattr(ot, "_supabase", lambda: client)
    monkeypatch.setattr(api, "_live_attribution_cache", {"ts": 0.0, "agents": None})
    return client


def _resolved(n):
    return [{"action": "BUY", "outcome_t90": "HIT" if i % 2 else "MISS", "alpha_t90": 0.01,
             "composite_score": 65.0, "rec_date": DAY} for i in range(n)]


def test_scorecard_calibration_and_chart_use_every_row(monkeypatch):
    _wire(monkeypatch, _resolved(2500))
    acc = asyncio.run(api.get_performance_accuracy(_=None))
    assert acc["total_tracked"] == acc["by_action"]["BUY"]["resolved_90d"] == 2500
    assert asyncio.run(api.get_performance_calibration(_=None))["total_resolved"] == 2500
    (week,) = asyncio.run(api.get_performance_alpha_chart(weeks=26, _=None))["series"]
    assert week["n"] == 2500


@pytest.mark.parametrize("call", [
    lambda: api.get_performance_accuracy(_=None),
    lambda: api.get_performance_calibration(_=None),
    lambda: api.get_performance_alpha_chart(weeks=26, _=None),
])
def test_a_failed_page_is_an_error_not_a_partial_answer(monkeypatch, call):
    _wire(monkeypatch, _resolved(2500)).fail[OUTCOMES] = 2
    with pytest.raises(api.HTTPException) as err:
        asyncio.run(call())
    assert err.value.status_code == 500


def test_live_totals_cover_every_row_but_the_list_is_capped(monkeypatch):
    _wire(monkeypatch, [{"action": "BUY", "outcome_t90": "PENDING", "alpha_live": i / 1e4}
                        for i in range(2500)])
    out = asyncio.run(api.get_live_performance(_=None))
    assert out["total_open"] == 2500 and len(out["recs"]) == api.MAX_LIVE_RECS
    assert out["recs"][0]["alpha_live"] == 0.2499


def test_live_summary_stays_empty_when_the_read_fails(monkeypatch):
    _wire(monkeypatch, _resolved(1)).fail[OUTCOMES] = 1
    assert asyncio.run(api.get_live_performance(_=None)) == {}


def test_live_attribution_is_cached_but_an_empty_answer_is_not(monkeypatch):
    client = _wire(monkeypatch, [])
    asyncio.run(api.get_live_attribution(_=None))
    asyncio.run(api.get_live_attribution(_=None))
    assert client.selects[OUTCOMES] == 2

    client.tables[OUTCOMES].append({"id": "a", "alpha_live": 0.01, "return_live": 0.01, "days_live": 5,
                                    "agent_signals": {"technical": {"signal": "BUY"}}})
    first = asyncio.run(api.get_live_attribution(_=None))
    n = client.selects[OUTCOMES]
    assert first["agents"] and asyncio.run(api.get_live_attribution(_=None)) == first
    assert client.selects[OUTCOMES] == n
