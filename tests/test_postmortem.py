"""Tests for agents/postmortem.py and its API / evidence-pack wiring (WP-026)."""
from __future__ import annotations

from datetime import date, timedelta

import pandas as pd
import pytest

import api.main as api_main  # noqa: E402  (import at collection — WP-008 guard)
from agents import postmortem as pm

D0 = date(2026, 6, 1)


def _stats(max_high=110.0, min_low=95.0, ref=100.0):
    return pm.PathStats(ref_close=ref, max_high=max_high, min_low=min_low, bars=60)


# ─────────────────────────────────────────────────────────────────────────────
# One fixture per label
# ─────────────────────────────────────────────────────────────────────────────

def test_worked():
    assert pm.classify(0.05, 0.08, _stats())[0] == pm.WORKED


def test_market_drag():
    lab, why = pm.classify(0.04, -0.03, _stats())
    assert lab == pm.MARKET_DRAG and "return -3.0%" in why


def test_stopped_then_recovered():
    lab, why = pm.classify(-0.02, 0.03, _stats(min_low=80.0))
    assert lab == pm.STOPPED_THEN_RECOVERED and "-15% stop" in why


def test_thesis_broke():
    lab, why = pm.classify(-0.10, -0.12, _stats(max_high=103), thesis_broke=True,
                           thesis_reason="re-check 2026-07-01: upside 3%")
    assert lab == pm.THESIS_BROKE and "upside 3%" in why


def test_timing():
    assert pm.classify(-0.05, 0.00, _stats(max_high=115.0))[0] == pm.TIMING


def test_no_edge():
    assert pm.classify(-0.05, -0.04, _stats(max_high=104.0, min_low=92.0))[0] == pm.NO_EDGE


@pytest.mark.parametrize("alpha,ret,stats", [(None, 0.1, _stats()), (0.1, None, _stats()), (0.1, 0.1, None)])
def test_missing_data_is_no_data_never_a_guess(alpha, ret, stats):
    assert pm.classify(alpha, ret, stats)[0] == pm.NO_DATA


# ─────────────────────────────────────────────────────────────────────────────
# Precedence
# ─────────────────────────────────────────────────────────────────────────────

def test_market_drag_beats_stop_and_timing():
    # alpha > 0, return < 0, stop touched, big excursion → still MARKET_DRAG
    assert pm.classify(0.02, -0.05, _stats(max_high=130, min_low=70))[0] == pm.MARKET_DRAG


def test_stopped_then_recovered_beats_thesis_broke():
    assert pm.classify(-0.01, 0.02, _stats(min_low=80), thesis_broke=True)[0] == pm.STOPPED_THEN_RECOVERED


def test_thesis_broke_beats_timing():
    assert pm.classify(-0.05, -0.02, _stats(max_high=120), thesis_broke=True)[0] == pm.THESIS_BROKE


def test_a_winner_with_a_weakened_thesis_still_worked():
    assert pm.classify(0.06, 0.09, _stats(max_high=120), thesis_broke=True)[0] == pm.WORKED


def test_call_specific_stop_is_used():
    # a -8 % stop is breached by a -10 % low; the default -15 % would not be
    assert pm.classify(-0.01, 0.02, _stats(min_low=90), stop_pct=-0.08)[0] == pm.STOPPED_THEN_RECOVERED
    assert pm.classify(-0.01, 0.02, _stats(min_low=90))[0] != pm.STOPPED_THEN_RECOVERED


# ─────────────────────────────────────────────────────────────────────────────
# Building blocks
# ─────────────────────────────────────────────────────────────────────────────

def _hist(start=D0 - timedelta(days=10), days=140, base=100.0):
    idx = pd.bdate_range(start, periods=days)
    close = pd.Series([base + i * 0.1 for i in range(days)], index=idx)
    return pd.DataFrame({"Close": close, "High": close + 1, "Low": close - 1})


def test_path_stats_uses_only_bars_after_the_call_and_within_horizon():
    h = _hist()
    h.loc[pd.Timestamp(D0), "High"] = 999           # call day itself: excluded
    h.loc[pd.Timestamp(D0 + timedelta(days=120)) if pd.Timestamp(D0 + timedelta(days=120)) in h.index
          else h.index[-1], "High"] = 888            # after the horizon: excluded
    st = pm.path_stats(h, D0)
    assert st.max_high < 888
    ref_idx = [d for d in h.index if d.date() <= D0][-1]
    assert st.ref_close == pytest.approx(h.loc[ref_idx, "Close"])


def test_path_stats_none_without_bars():
    assert pm.path_stats(None, D0) is None
    assert pm.path_stats(_hist(start=D0 + timedelta(days=200)), D0) is None


def test_stop_pct_for():
    assert pm.stop_pct_for({"stoploss": 92}, 100) == pytest.approx(-0.08)
    assert pm.stop_pct_for({"stoploss": None}, 100) == pm.DEFAULT_STOP_PCT
    assert pm.stop_pct_for({"stoploss": 120}, 100) == pm.DEFAULT_STOP_PCT   # nonsense stop above entry
    assert pm.stop_pct_for(None, 100) == pm.DEFAULT_STOP_PCT


def test_thesis_events_discovery_weakened_inside_the_hold_only():
    rec = {"metadata": {"call_status": "WEAKENED", "last_rescored_at": "2026-07-15", "status_reason": "upside 3%"}}
    assert pm.thesis_events(rec, [], D0) == (True, "re-check 2026-07-15: upside 3%")
    late = {"metadata": {"call_status": "WEAKENED", "last_rescored_at": "2026-11-10"}}
    assert pm.thesis_events(late, [], D0)[0] is False          # re-checked after the 90 days


def test_thesis_events_from_holding_reviews():
    reviews = [{"created_at": "2026-06-20T00:40:00+00:00", "metadata": {"thesis_status": "WEAKENED"}},
               {"created_at": "2026-07-02T00:40:00+00:00", "metadata": {"danger_level": "WARNING"}}]
    broke, why = pm.thesis_events(None, reviews, D0)
    assert broke and "danger WARNING" in why
    assert pm.thesis_events(None, reviews[:1], D0)[0] is False


def test_label_rows_end_to_end():
    outcomes = [
        {"rec_id": "r1", "symbol": "AAA.NS", "rec_date": str(D0), "entry_price": 100, "price_t90": 110,
         "alpha_t90": 0.07},
        {"rec_id": "r2", "symbol": "BBB.NS", "rec_date": str(D0), "entry_price": 100, "price_t90": 95,
         "alpha_t90": -0.08},
        {"rec_id": "r3", "symbol": "CCC.NS", "rec_date": str(D0), "entry_price": 100, "price_t90": 90,
         "alpha_t90": -0.1},
    ]
    recs = {"r1": {"is_discovery": True}, "r2": {"is_discovery": True,
            "metadata": {"call_status": "WEAKENED", "last_rescored_at": "2026-07-01"}}}
    paths = {"AAA.NS": _hist(), "BBB.NS": _hist()}           # CCC has no path
    rows = pm.label_rows(outcomes, recs, {}, paths)
    assert [r["label"] for r in rows] == [pm.WORKED, pm.THESIS_BROKE, pm.NO_DATA]
    assert [r["source"] for r in rows] == ["discovery", "discovery", "unknown"]


# ─────────────────────────────────────────────────────────────────────────────
# Report: counts sum to the resolved-outcome count (acceptance, offline)
# ─────────────────────────────────────────────────────────────────────────────

def _labelled():
    return ([{"label": pm.WORKED, "source": "discovery", "alpha": 0.05}] * 3
            + [{"label": pm.NO_EDGE, "source": "discovery", "alpha": -0.04}] * 2
            + [{"label": pm.TIMING, "source": "portfolio", "alpha": -0.02}])


def test_summarise_counts_and_mean_alpha():
    s = pm.summarise(_labelled())
    assert s[pm.WORKED]["n"] == 3 and s[pm.WORKED]["mean_alpha_pct"] == pytest.approx(5.0)
    assert s[pm.TIMING]["by_source"] == {"portfolio": 1}
    assert sum(v["n"] for v in s.values()) == len(_labelled())


def test_render_table_sums_to_total():
    md = pm.render(_labelled())
    assert "| **Total** | | **6** | 5 | 1 | |" in md
    assert "| WORKED |" in md and "+5.0 pts" in md


def test_render_empty():
    assert "no resolved" in pm.render([])


def test_architect_pack_has_postmortem_section(monkeypatch):
    import scripts.build_architect_pack as pack
    monkeypatch.setattr(pm, "report", lambda client: "PM")
    assert pack.section_postmortem(object()) == "PM"
    src = open(pack.__file__, encoding="utf-8").read()
    assert '("Post-mortem", lambda: section_postmortem(client))' in src


# ─────────────────────────────────────────────────────────────────────────────
# API cache: never blocks, refreshes once
# ─────────────────────────────────────────────────────────────────────────────

@pytest.fixture
def fresh_cache(monkeypatch):
    monkeypatch.setattr(pm, "_cache", {"ts": 0.0, "labels": {}, "running": False})


def test_cached_labels_kicks_one_refresh_and_returns_immediately(fresh_cache, monkeypatch):
    calls, started = [], []
    monkeypatch.setattr(pm, "compute", lambda client: calls.append(1) or [
        {"rec_id": "r1", "label": pm.WORKED, "reason": "alpha +5%"}])
    labels, ts = pm.cached_labels(object(), now=1000.0, start=lambda fn: started.append(fn))
    assert labels == {} and ts is None and len(started) == 1
    # a second call while the refresh is "running" does not start another
    pm.cached_labels(object(), now=1001.0, start=lambda fn: started.append(fn))
    assert len(started) == 1
    started[0]()                                        # the refresh completes
    labels, ts = pm.cached_labels(object(), now=1002.0, start=lambda fn: started.append(fn))
    assert labels == {"r1": {"label": pm.WORKED, "reason": "alpha +5%"}} and ts
    assert len(started) == 1 and calls == [1]


def test_refresh_failure_logs_and_clears_running(fresh_cache, monkeypatch, caplog):
    def boom(client):
        raise RuntimeError("yfinance down")
    monkeypatch.setattr(pm, "compute", boom)
    pm.cached_labels(object(), now=1.0, start=lambda fn: fn())
    assert pm._cache["running"] is False and pm._cache["labels"] == {}
    assert "background refresh failed" in caplog.text


def test_outcomes_endpoint_attaches_postmortem(monkeypatch):
    import asyncio
    api = api_main

    rows = [{"id": "o1", "rec_id": "r1", "symbol": "AAA.NS", "action": "BUY", "rec_date": "2026-06-01",
             "alpha_t90": 0.05},
            {"id": "o2", "rec_id": "r2", "symbol": "BBB.NS", "action": "BUY", "rec_date": "2026-11-01",
             "alpha_t90": None}]

    class Q:
        def __getattr__(self, _):
            return lambda *a, **k: self

        def execute(self):
            return type("R", (), {"data": [dict(r) for r in rows]})()

    monkeypatch.setattr(api, "_supabase", type("C", (), {"table": lambda self, n: Q()})())
    monkeypatch.setattr(pm, "cached_labels", lambda client: (
        {"r1": {"label": pm.WORKED, "reason": "alpha +5.0%"}, "r2": {"label": "X"}}, 1765600000.0))
    out = asyncio.run(api.get_performance_outcomes(days=180, _=None))
    by_id = {r["id"]: r for r in out["outcomes"]}
    assert by_id["o1"]["postmortem"]["label"] == pm.WORKED
    assert by_id["o2"]["postmortem"] is None             # unresolved rows get no label
    assert out["postmortemAsOf"].startswith("2025-12-13")
