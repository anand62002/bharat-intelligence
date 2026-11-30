"""
tests/test_ohlcv_nse_fill.py — price history gets the sessions yfinance has not filled.

17–30 Nov 2026: on 9 weekday 06:00 runs, five holdings (BHARATSEAT,
HITACHIENERGYINDIA, MCLEODRUSS, SCHNEIDER, YESBANK) were analysed on the close
from two sessions back — yfinance left the latest session's Close NaN, the NaN
row was dropped, and the "current" price was a day old. get_ohlcv() now appends
the missing session(s) from NSE's own daily file (sec_bhavdata_full).
"""
import sys
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

import pandas as pd
import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from data import fetchers as f  # noqa: E402
from data import nse_archives as na  # noqa: E402

IST = timezone(timedelta(hours=5, minutes=30))
HEADER = ("SYMBOL, SERIES, DATE1, PREV_CLOSE, OPEN_PRICE, HIGH_PRICE, LOW_PRICE, LAST_PRICE, "
          "CLOSE_PRICE, AVG_PRICE, TTL_TRD_QNTY, TURNOVER_LACS, NO_OF_TRADES, DELIV_QTY, DELIV_PER\n")


def _file(day: str, close: float = 1088.0) -> str:
    return HEADER + (f"SCHNEIDER, EQ, {day}, 1032.00, 1035.00, 1095.00, 1030.00, 1088.00, "
                     f"{close}, 1070.00, 500000, 5350.00, 9000, 250000, 50.00\n"
                     f"SOMEBOND, N1, {day}, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1\n")


def test_parse_bars_reads_ohlcv_for_equities_only():
    bars = na.parse_bars(_file("30-Nov-2026"))
    assert set(bars) == {"SCHNEIDER"}
    b = bars["SCHNEIDER"]
    assert (b["date"], b["Open"], b["High"], b["Low"], b["Close"], b["Volume"]) == \
           ("2026-11-30", 1035.0, 1095.0, 1030.0, 1088.0, 500000.0)


def test_missing_bars_fills_monday_before_tuesday_open():
    seen = []

    def fetch(url, timeout=None):
        seen.append(url)
        return _file("30-Nov-2026")
    with patch.object(na, "fetch_text", fetch):
        out = na.missing_bars("SCHNEIDER", date(2026, 11, 27),
                              now=datetime(2026, 12, 1, 6, 0, tzinfo=IST))
    assert [b["date"] for b in out] == ["2026-11-30"]
    assert len(seen) == 1 and seen[0].endswith("30112026.csv")     # today (1 Dec) not tried yet


def test_nothing_to_fill_on_a_weekend_after_a_fresh_friday():
    with patch.object(na, "fetch_text", side_effect=AssertionError("no fetch expected")):
        assert na.missing_bars("SCHNEIDER", date(2026, 11, 27),
                               now=datetime(2026, 11, 29, 6, 0, tzinfo=IST)) == []


def test_today_is_tried_after_publication():
    with patch.object(na, "fetch_text", return_value=_file("30-Nov-2026")) as fetch:
        out = na.missing_bars("SCHNEIDER", date(2026, 11, 27),
                              now=datetime(2026, 11, 30, 19, 0, tzinfo=IST))
    assert [b["date"] for b in out] == ["2026-11-30"] and fetch.call_count == 1


def test_holiday_file_with_another_date_is_not_duplicated():
    # NSE served a file on weekday holidays that repeats another session's rows
    with patch.object(na, "fetch_text", return_value=_file("27-Nov-2026")):
        assert na.missing_bars("SCHNEIDER", date(2026, 11, 27),
                               now=datetime(2026, 12, 1, 6, 0, tzinfo=IST)) == []


def test_unpublished_file_is_not_refetched_for_every_symbol():
    with patch.object(na, "fetch_text", side_effect=na.ArchiveNotPublished("404")) as fetch:
        for _ in range(5):
            na.missing_bars("SCHNEIDER", date(2026, 11, 27), now=datetime(2026, 12, 1, 6, 0, tzinfo=IST))
    assert fetch.call_count == 1


class _Ticker:
    def __init__(self, df):
        self.df = df

    def history(self, period="1y"):
        return self.df


def _yf_frame():
    idx = pd.DatetimeIndex(["2026-11-26", "2026-11-27", "2026-11-30"], name="Date").tz_localize("Asia/Kolkata")
    return pd.DataFrame({"Open": [1020.0, 1030.0, None], "High": [1030.0, 1040.0, None],
                         "Low": [1010.0, 1025.0, None], "Close": [1028.4, 1032.0, None],
                         "Volume": [1e5, 1.2e5, 3e5]}, index=idx)


def test_get_ohlcv_appends_the_nse_session_yfinance_left_nan():
    bar = {"date": "2026-11-30", "Open": 1035.0, "High": 1095.0, "Low": 1030.0,
           "Close": 1088.0, "Volume": 5e5}
    with patch.object(f.yf, "Ticker", return_value=_Ticker(_yf_frame())), \
         patch("data.nse_archives.missing_bars", return_value=[bar]) as mb:
        df = f.get_ohlcv("SCHNEIDER.NS")
    assert mb.call_args.args == ("SCHNEIDER", date(2026, 11, 27))
    assert df["Close"].iloc[-1] == 1088.0 and df.index[-1] == pd.Timestamp("2026-11-30")
    assert df.index.is_monotonic_increasing and len(df) == 3


def test_get_ohlcv_keeps_yfinance_data_when_nse_check_fails():
    with patch.object(f.yf, "Ticker", return_value=_Ticker(_yf_frame())), \
         patch("data.nse_archives.missing_bars", side_effect=RuntimeError("down")):
        df = f.get_ohlcv("SCHNEIDER.NS")
    assert df["Close"].iloc[-1] == 1032.0 and len(df) == 2


def test_indices_and_bse_only_stocks_are_not_looked_up():
    with patch("data.nse_archives.missing_bars", side_effect=AssertionError("not for these")):
        frame = _yf_frame().dropna()
        frame.index = frame.index.tz_localize(None)
        assert len(f._fill_from_nse(frame, "^NSEI")) == 2
        assert len(f._fill_from_nse(frame, "ELFORGE.BO")) == 2


def test_index_and_fx_tickers_pass_through_resolve_yf():
    from data.symbol_map import resolve_yf, nse_ticker
    assert resolve_yf("^NSEI") == "^NSEI" and resolve_yf("USDINR=X") == "USDINR=X"
    assert resolve_yf("TITAN") == "TITAN.NS"
    assert nse_ticker("^NSEI") is None


def test_candidate_ledger_gets_a_nifty_level():
    from data import candidate_ledger as cl
    idx = pd.DatetimeIndex(["2026-11-27", "2026-11-30"], name="Date").tz_localize("Asia/Kolkata")
    frame = pd.DataFrame({"Open": [1, 1], "High": [1, 1], "Low": [1, 1],
                          "Close": [26000.0, 26150.55], "Volume": [0, 0]}, index=idx)
    with patch.object(f.yf, "Ticker", return_value=_Ticker(frame)) as t:
        assert cl.nifty_level() == 26150.55
    assert t.call_args.args[0] == "^NSEI"
