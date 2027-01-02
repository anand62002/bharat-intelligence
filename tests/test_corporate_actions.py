"""
tests/test_corporate_actions.py — split/bonus factor for stored prices (WP-034, ADR-006).

yf.download is faked with the shape yfinance 1.2 really returns: (field, symbol)
columns, adjusted closes, "Stock Splits" in new shares per old on the ex-date,
and for a failed symbol either no column or an all-NaN Close.
"""
import sys
from datetime import date, timedelta
from pathlib import Path

import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from data import corporate_actions as ca  # noqa: E402

TODAY = date.today()
ENTRY = TODAY - timedelta(days=40)
EX = TODAY - timedelta(days=20)
NAN = float("nan")


def frame(spec, tz=None, start=None):
    """spec: {symbol: (adjusted close | list | None, {ex_date: ratio})}. None = failed symbol."""
    idx = pd.date_range(start or TODAY - timedelta(days=130), TODAY, freq="D", tz=tz)
    cols = {}
    for sym, (close, splits) in spec.items():
        cols[("Close", sym)] = pd.Series(NAN if close is None else close, index=idx, dtype=float)
        if close is not None:
            s = pd.Series(0.0, index=idx)
            for d, r in splits.items():
                s[pd.Timestamp(d, tz=tz)] = r
            cols[("Stock Splits", sym)] = s
    return pd.DataFrame(cols)


@pytest.fixture
def market(monkeypatch):
    """Set market.spec; market.calls records the symbols of each download."""
    class Market:
        spec, calls, tz, start = {}, [], None, None
    m = Market()
    m.calls = []

    def download(symbols, **kw):
        assert kw["auto_adjust"] is True and kw["actions"] is True
        m.calls.append(list(symbols))
        known = {s: m.spec[s] for s in symbols if s in m.spec}
        return frame(known, m.tz, m.start) if known else pd.DataFrame()

    monkeypatch.setattr(ca.yf, "download", download)
    ca.clear()
    yield m
    ca.clear()


@pytest.mark.parametrize("ratio", [2.0, 5.0, 2.5, 1.5, 1.1])
def test_unadjusted_entry_is_divided_by_the_split(market, ratio):
    market.spec = {"A.NS": (100.0, {EX: ratio})}
    assert ca.factor("A.NS", ENTRY, 100.0 * ratio) == pytest.approx(ratio)
    assert ca.adjusted_entry("A.NS", ENTRY, 100.0 * ratio) == pytest.approx(100.0)


def test_one_for_one_bonus_is_a_factor_of_two(market):
    market.spec = {"A.NS": (100.0, {EX: 2.0})}       # yfinance reports a 1:1 bonus as 2.0
    assert ca.factor("A.NS", ENTRY, 200.0) == 2.0


@pytest.mark.parametrize("ratio", [2.0, 5.0, 2.5])
def test_already_adjusted_entry_is_left_alone(market, ratio):
    market.spec = {"A.NS": (100.0, {EX: ratio})}
    assert ca.factor("A.NS", ENTRY, 100.0) == 1.0


def test_entry_range_and_dividend_drift_do_not_change_the_answer(market):
    market.spec = {"A.NS": (100.0, {EX: 2.0})}
    assert ca.factor("A.NS", ENTRY, 212.0) == 2.0
    assert ca.factor("A.NS", ENTRY, 94.0) == 1.0


def test_no_split_and_split_before_entry_need_nothing(market):
    market.spec = {"A.NS": (100.0, {}), "B.NS": (100.0, {ENTRY - timedelta(days=1): 2.0})}
    assert ca.factor("A.NS", ENTRY, 100.0) == 1.0
    assert ca.factor("B.NS", ENTRY, 100.0) == 1.0


def test_several_splits_after_entry_multiply(market):
    market.spec = {"A.NS": (100.0, {EX: 2.0, EX + timedelta(days=5): 5.0})}
    assert ca.factor("A.NS", ENTRY, 1000.0) == 10.0
    assert ca.factor("A.NS", ENTRY, 500.0) == 5.0    # back-filled between the two
    assert ca.factor("A.NS", ENTRY, 100.0) == 1.0


def test_split_on_the_entry_date_follows_the_stored_basis(market):
    market.spec = {"A.NS": (100.0, {ENTRY: 2.0})}
    assert ca.factor("A.NS", ENTRY, 100.0) == 1.0    # price taken after the open
    assert ca.factor("A.NS", ENTRY, 200.0) == 2.0    # pre-open run: previous close


def test_ratio_matching_neither_is_unknown(market):
    market.spec = {"A.NS": (100.0, {EX: 5.0})}
    assert ca.factor("A.NS", ENTRY, 220.0) is None
    assert ca.adjusted_entry("A.NS", ENTRY, 220.0) is None


def test_tz_aware_index_keeps_the_ex_date(market):
    market.tz = "Asia/Kolkata"
    market.spec = {"A.NS": (100.0, {EX: 2.0}), "B.NS": (100.0, {ENTRY - timedelta(days=1): 2.0})}
    assert ca.factor("A.NS", ENTRY, 200.0) == 2.0
    assert ca.factor("B.NS", ENTRY, 200.0) == 1.0    # ex-date not shifted onto the entry date


def test_nan_bar_on_the_entry_date_uses_the_nearest_close(market):
    n = len(pd.date_range(TODAY - timedelta(days=130), TODAY))
    closes = [100.0] * n
    closes[130 - 40] = NAN
    closes[-1] = NAN                                  # yfinance's partial current bar
    market.spec = {"A.NS": (closes, {EX: 2.0})}
    assert ca.factor("A.NS", ENTRY, 200.0) == 2.0


@pytest.mark.parametrize("bad", [None, NAN, 0, -5.0, "x", float("inf")])
def test_unusable_stored_entry_is_unknown(market, bad):
    market.spec = {"A.NS": (100.0, {})}
    assert ca.factor("A.NS", ENTRY, bad) is None


def test_lookup_failures_are_unknown_not_no_split(market, monkeypatch):
    market.spec = {"DEAD.NS": (None, {})}
    assert ca.factor("DEAD.NS", ENTRY, 100.0) is None      # all-NaN column
    assert ca.factor("GONE.NS", ENTRY, 100.0) is None      # empty frame

    def boom(*a, **k):
        raise RuntimeError("rate limited")
    monkeypatch.setattr(ca.yf, "download", boom)
    assert ca.factor("A.NS", ENTRY, 100.0) is None


def test_history_starting_after_the_entry_is_unknown(market):
    market.start = ENTRY + timedelta(days=15)              # an earlier split would be invisible
    market.spec = {"A.NS": (100.0, {})}
    assert ca.factor("A.NS", ENTRY, 100.0) is None


def test_lookups_are_cached_and_prefetch_is_one_batch(market):
    market.spec = {"A.NS": (100.0, {}), "B.NS": (100.0, {EX: 2.0})}
    ca.prefetch({"A.NS": ENTRY, "B.NS": ENTRY})
    ca.prefetch({"A.NS": ENTRY, "B.NS": ENTRY})
    for _ in range(3):
        assert ca.factor("A.NS", ENTRY, 100.0) == 1.0
        assert ca.factor("B.NS", ENTRY, 200.0) == 2.0
    assert market.calls == [["A.NS", "B.NS"]]


def test_failed_lookup_is_tried_once_more_then_remembered(market):
    market.spec = {"A.NS": (100.0, {})}
    ca.prefetch({"A.NS": ENTRY, "GONE.NS": ENTRY})
    for _ in range(3):
        assert ca.factor("GONE.NS", ENTRY, 100.0) is None
    assert market.calls == [["A.NS", "GONE.NS"], ["GONE.NS"]]


def test_an_older_entry_refetches_a_longer_history(market):
    market.start = TODAY - timedelta(days=450)
    market.spec = {"A.NS": (100.0, {TODAY - timedelta(days=200): 2.0})}
    assert ca.factor("A.NS", ENTRY, 100.0) == 1.0
    assert ca.factor("A.NS", TODAY - timedelta(days=365), 200.0) == 2.0
    assert len(market.calls) == 2


def test_cache_expires_between_runs(market, monkeypatch):
    market.spec = {"A.NS": (100.0, {})}
    ca.factor("A.NS", ENTRY, 100.0)
    later = ca.time.monotonic() + ca.CACHE_TTL_S + 1
    monkeypatch.setattr(ca.time, "monotonic", lambda: later)
    ca.factor("A.NS", ENTRY, 100.0)
    assert len(market.calls) == 2
