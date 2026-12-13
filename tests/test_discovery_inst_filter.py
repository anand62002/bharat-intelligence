"""
tests/test_discovery_inst_filter.py — discovery picks up institutional accumulation (Filter 7).

Filter 3 only checks that institutions hold ≥ 5 %; a stock they are selling
passed it all the same. Filter 7 fires on delivery-backed buying (20-day
delivery ≥ 3 points above its 90-day level, price up, turnover ≥ ₹1 Cr/day) or
net institutional bulk/block buying over 30 days, and counts toward the ≥ 4.
"""
import sys
from datetime import date, timedelta
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from agents import discovery_screener as ds  # noqa: E402


def _rows(n=100, old=40.0, new=45.0, px_old=100.0, px_new=110.0, turnover_lacs=500.0, sym="AAA"):
    out = []
    for i in range(n):
        recent = i >= n - 20
        out.append({"symbol": sym, "trade_date": (date(2026, 7, 1) + timedelta(days=i)).isoformat(),
                    "deliv_pct": new if recent else old,
                    "close": px_new if i == n - 1 else px_old, "turnover_lacs": turnover_lacs})
    return out


def test_delivery_accumulation_fires():
    out = ds._accumulation(_rows(), None)
    assert out["accumulating"] and "delivery" in out["reason"]
    assert out["avg_turnover_cr"] == 5.0


def test_needs_price_up_liquidity_and_a_real_rise():
    assert not ds._accumulation(_rows(px_new=90.0), None)["accumulating"]          # price down
    assert not ds._accumulation(_rows(turnover_lacs=50.0), None)["accumulating"]   # 0.5 Cr/day
    assert not ds._accumulation(_rows(new=42.0), None)["accumulating"]             # +2 pp only
    assert not ds._accumulation(_rows(n=30), None)["accumulating"]                 # too little history


def test_net_institutional_deal_buying_fires_alone():
    out = ds._accumulation([], 3522.0)
    assert out["accumulating"] and "Rs 3522 Cr" in out["reason"]
    assert not ds._accumulation([], -50.0)["accumulating"]


class _Q:
    def __init__(self, table, data):
        self.table, self.data, self.filters = table, data, {}

    def select(self, *a): return self
    def order(self, *a, **k): return self
    def limit(self, *a): return self
    def gte(self, *a): return self

    def in_(self, col, vals):
        self.filters[col] = set(vals)
        return self

    def execute(self):
        rows = [r for r in self.data.get(self.table, [])
                if all(r.get(c) in v for c, v in self.filters.items() if c == "symbol")]
        return type("R", (), {"data": rows})()


class _Client:
    def __init__(self, data): self.data = data
    def table(self, name): return _Q(name, self.data)


def test_load_signals_for_a_slice_excludes_round_trips_and_prop():
    data = {"stock_delivery_daily": _rows(sym="AAA") + _rows(sym="BBB", new=40.0),
            "bulk_block_deals": [
                {"symbol": "BBB", "client_type": "PROP", "side": "BUY", "value_cr": 500, "round_trip": False},
                {"symbol": "BBB", "client_type": "FII", "side": "BUY", "value_cr": 500, "round_trip": True},
                {"symbol": "CCC", "client_type": "MF", "side": "BUY", "value_cr": 20, "round_trip": False}]}
    sig = ds._load_institutional_signals(["AAA.NS", "BBB", "CCC"], date(2026, 12, 1), client=_Client(data))
    assert sig["AAA"]["accumulating"] and not sig["BBB"]["accumulating"]
    assert sig["CCC"]["accumulating"] and sig["CCC"]["inst_net_cr_30d"] == 20


def test_no_database_means_no_filter():
    with patch.object(ds, "_read_client", return_value=None):
        assert ds._load_institutional_signals(["AAA"], date(2026, 12, 1)) == {}


def test_prescreen_counts_filter_7_toward_the_threshold():
    import numpy as np
    import pandas as pd
    n = 260
    close = 100 + np.arange(n) * 0.2                      # gentle uptrend: above EMA-200
    df = pd.DataFrame({"Open": close, "High": close, "Low": close, "Close": close,
                       "Volume": np.full(n, 1e6)}, index=pd.bdate_range(end="2026-11-30", periods=n))
    sig = {"accumulating": True, "reason": "delivery 48% vs 42% (90d) with price +5.0%"}
    base: dict = {}
    with_7: dict = {}
    with patch.object(ds, "get_ohlcv", return_value=df),          patch.object(ds, "get_screener_data", return_value=None),          patch("agents.earnings_guard.check_pre_earnings",
               return_value={"has_upcoming_earnings": False, "warning_level": None}):
        _, t0 = ds.prescreen("AAA", features=base)
        _, t1 = ds.prescreen("AAA", features=with_7, inst_signal=sig)
    assert len(t1) == len(t0) + 1
    assert t1[-1].startswith("Institutions accumulating: delivery 48%")
    assert with_7["filters_passed"] == base["filters_passed"] + 1
    assert with_7["inst_accumulation"] == sig
