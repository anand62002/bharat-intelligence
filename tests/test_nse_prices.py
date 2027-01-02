"""
tests/test_nse_prices.py — holding prices: yfinance, cross-checked against NSE.

Holding prices come from NSE's own quote (NSE MCP, no key) whenever NSE
answers, with yfinance as the fallback; gaps above 1 % are recorded in the
run's source health. yfinance left a whole session's close NaN on 2026-12-01
(one day stale for every holding), and a tolerance alone cannot catch that.
"""
import sys
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from data import nse_mcp  # noqa: E402
from data import source_health as sh  # noqa: E402
from data.symbol_map import nse_ticker  # noqa: E402
import api.main as api_main  # noqa: E402  (import at collection — WP-008 guard)


def test_nse_ticker_resolves_brand_names_and_skips_bse_only():
    assert nse_ticker("TITAN.NS") == "TITAN"
    assert nse_ticker("IHCL") == "INDHOTEL"
    assert nse_ticker("HITACHIENERGYINDIA.NS") == "POWERINDIA"
    assert nse_ticker("ELFORGE") is None            # BSE-only
    assert nse_ticker("500325.BO") is None


def test_ge_vernova_is_quoted_on_nse_under_any_stored_code():
    for s in ("GEVERNOVA", "GE VERNOVA", "GETDINDIA", "522275.BO", "GVT&D.NS"):
        assert nse_ticker(s) == "GVT&D"
        with patch.object(nse_mcp, "call_tool", return_value=_quote(101.0)) as c:
            assert nse_mcp.live_price(s) == 101.0
        assert c.call_args.args[2] == {"symbol": "GVT&D"}      # a JSON argument, not a URL


def _quote(ltp, prev=100.0):
    return {"stock": {"symbol": "X", "lastTradedPrice": ltp, "preClosePrice": prev}}


def test_live_price_uses_ltp_then_previous_close():
    with patch.object(nse_mcp, "call_tool", return_value=_quote(4706.4)) as c:
        assert nse_mcp.live_price("IHCL.NS") == 4706.4
    assert c.call_args.args[2] == {"symbol": "INDHOTEL"}
    with patch.object(nse_mcp, "call_tool", return_value=_quote(0, prev=4675.3)):
        assert nse_mcp.live_price("TITAN") == 4675.3       # pre-open: LTP 0


def test_live_price_none_for_bse_only_and_failures():
    with patch.object(nse_mcp, "call_tool") as c:
        assert nse_mcp.live_price("ELFORGE.BO") is None
    c.assert_not_called()
    assert nse_mcp.live_price("TITAN") is None             # conftest: NSE MCP offline


def test_checked_price_falls_back_to_nse_when_yfinance_has_none():
    with sh.source_health_scope() as h, patch.object(nse_mcp, "live_price", return_value=101.0):
        assert nse_mcp.checked_price("TITAN", None) == (101.0, "nse_mcp")
    assert h.as_dict()["price_fallback_nse"]["calls"] == 1


def test_checked_price_prefers_nse_and_records_big_gaps():
    with sh.source_health_scope() as h, patch.object(nse_mcp, "live_price", return_value=100.0):
        assert nse_mcp.checked_price("TITAN", 100.5) == (100.0, "nse_mcp")    # small gap: still NSE
        assert nse_mcp.checked_price("IHCL", 120.0) == (100.0, "nse_mcp")     # 20 %: recorded
    d = h.as_dict()["price_crosscheck"]
    assert d["calls"] == 2 and d["failures"] == 1 and "IHCL" in d["last_error"]


def test_checked_price_when_neither_source_has_a_price():
    with patch.object(nse_mcp, "live_price", return_value=None):
        assert nse_mcp.checked_price("TITAN", None) == (None, "none")
        assert nse_mcp.checked_price("TITAN", 50.0) == (50.0, "yfinance")        # NSE down
        assert nse_mcp.checked_price("TITAN", float("nan")) == (None, "none")


def test_portfolio_monitor_price_goes_through_the_check():
    from scheduler import portfolio_monitor as pm
    with patch.object(pm, "_fetch_yf_quote", return_value=(None, None)), \
         patch.object(nse_mcp, "live_price", return_value=88.8):
        assert pm._quote_symbol("TITAN.NS").price == 88.8


def test_api_portfolio_refresh_uses_the_checked_price(monkeypatch):
    import asyncio
    api = api_main
    rows = [{"id": "h1", "symbol": "TITAN", "yf_symbol": "TITAN.NS", "status": "OPEN",
             "qty": 1, "avg_buy": 4000}]

    class Q:
        def __getattr__(self, _):
            return lambda *a, **k: self
        def execute(self):
            return type("R", (), {"data": rows})()
    monkeypatch.setattr(api, "_supabase", type("C", (), {"table": lambda self, n: Q()})())
    monkeypatch.setattr(api, "_fetch_current_price", lambda s: 4500.0)     # stale yfinance (4.6 % off)
    with patch("data.nse_mcp.live_price", return_value=4715.0),          patch("agents.earnings_guard.check_pre_earnings",
               return_value={"has_upcoming_earnings": False, "warning_level": None}):
        out = asyncio.run(api.get_portfolio(refresh_prices=True, _=None))
    assert out[0]["currentPrice"] == 4715.0


def test_nan_yfinance_price_is_treated_as_missing():
    with patch.object(nse_mcp, "live_price", return_value=17.91):
        assert nse_mcp.checked_price("YESBANK", float("nan")) == (17.91, "nse_mcp")


def test_monitor_skips_the_nan_partial_bar():
    import pandas as pd
    from scheduler import portfolio_monitor as pm

    class T:
        def history(self, period):
            return pd.DataFrame({"Close": [101.0, float("nan")]})
    with patch.object(pm.yf, "Ticker", return_value=T()):
        assert pm._fetch_yf_quote("TITAN.NS")[0] == 101.0
