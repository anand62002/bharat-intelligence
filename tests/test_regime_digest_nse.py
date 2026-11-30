"""
tests/test_regime_digest_nse.py — the regime detector and market digest use NSE's own numbers.

Regime (05:45 IST): breadth was a proxy (Midcap 50 vs Nifty, 20 days) whose
yfinance series came back too short, so breadth read MIXED; it is now the
share of advancing stocks over the last 10 sessions from NSE, with the proxy as
fallback. yfinance's Nifty and VIX history stopped at 27 Nov on the evening of
30 Nov; NSE's close for the missing session is appended.

Digest: the prompt carries NSE's figures (closing bell / previous session) so
index levels and sector moves are the exchange's, not whatever a headline said.
"""
import sys
from datetime import date
from pathlib import Path
from unittest.mock import patch

import numpy as np
import pandas as pd
import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from agents import market_digest as md  # noqa: E402
from agents import regime_detector as rd  # noqa: E402
from data import nse_mcp  # noqa: E402


def _hist(n=260, last="2026-11-27", start=20000.0, step=20.0):
    idx = pd.bdate_range(end=last, periods=n, tz="Asia/Kolkata")
    close = start + step * np.arange(n)
    return pd.DataFrame({"Open": close, "High": close, "Low": close, "Close": close,
                         "Volume": np.zeros(n)}, index=idx)


# ── regime: appending NSE's session ──────────────────────────────────────────

def test_append_session_adds_only_a_newer_day():
    h = _hist(30)
    out = rd._append_session(h, "2026-11-30", 26150.55)
    assert out.index[-1].date() == date(2026, 11, 30) and out["Close"].iloc[-1] == 26150.55
    assert len(rd._append_session(h, "2026-11-27", 1.0)) == 30       # same day: unchanged
    assert rd._append_session(h, None, 1.0) is h
    assert rd._append_session(h, "2026-11-30", None) is h
    assert rd._append_session(None, "2026-11-30", 1.0) is None


# ── regime: official breadth ─────────────────────────────────────────────────

def _breadth_reply(adv, dec):
    def call(server, tool, args):
        assert tool == "get_market_breadth"
        return {"date": args["date"], "advances": adv, "declines": dec}
    return call


@pytest.mark.parametrize("adv, dec, state", [(1600, 1000, "BROAD_ADVANCE"),
                                             (1000, 1600, "BROAD_DECLINE"),
                                             (1300, 1250, "MIXED")])
def test_official_breadth_states(adv, dec, state):
    days = [d.date().isoformat() for d in pd.bdate_range(end="2026-11-30", periods=10)]
    with patch.object(nse_mcp, "call_tool", _breadth_reply(adv, dec)):
        label, raw = rd._official_breadth(days)
    assert label == state and raw["sessions"] == 10 and raw["source"] == "nse_breadth"


def test_official_breadth_needs_enough_sessions_and_skips_holiday_answers():
    days = [d.date().isoformat() for d in pd.bdate_range(end="2026-11-30", periods=10)]

    def holiday(server, tool, args):          # NSE answers with another day's data
        return {"date": "2026-01-01", "advances": 1, "declines": 1}
    with patch.object(nse_mcp, "call_tool", holiday):
        assert rd._official_breadth(days) is None
    assert rd._official_breadth(days) is None   # conftest: NSE MCP offline → fallback


def test_detect_regime_uses_nse_breadth_and_fills_the_last_session():
    mood = {"date": "2026-11-30", "benchmarks": {"Nifty 50": {"close": 30000.0}},
            "india_vix": {"level": 26.0}}

    def call(server, tool, args):
        if tool == "get_market_mood":
            return mood
        return {"date": args["date"], "advances": 900, "declines": 1800}
    with patch.object(rd, "_fetch_ohlcv", side_effect=lambda s: _hist(260) if s != rd.VIX_SYMBOL
                      else _hist(260, start=14.0, step=0.0)), \
         patch.object(rd, "_fii_trend", return_value=("NEUTRAL", {})), \
         patch.object(nse_mcp, "call_tool", call):
        r = rd.detect_regime(run_date=date(2026, 12, 1), dry_run=True)
    assert r["breadth_state"] == "BROAD_DECLINE"
    assert r["raw_signals"]["breadth"]["source"] == "nse_breadth"
    assert r["raw_signals"]["nifty"]["price"] == 30000.0             # NSE's 30 Nov close appended
    assert r["vix_state"] == "STRESSED" and r["raw_signals"]["vix"]["vix"] == 26.0


def test_detect_regime_falls_back_to_the_proxy_without_nse():
    with patch.object(rd, "_fetch_ohlcv", return_value=_hist(260)), \
         patch.object(rd, "_fii_trend", return_value=("NEUTRAL", {})):
        r = rd.detect_regime(run_date=date(2026, 12, 1), dry_run=True)
    assert r["raw_signals"]["breadth"]["source"] == "midcap_relative_proxy"


# ── digest ───────────────────────────────────────────────────────────────────

CLOSING_BELL = {"final": True, "hook": {"last": 26150.55, "percChange": 2.12, "low": 25729.65,
                                         "high": 26150.55, "closedNear": "day high"},
                "scoreboard": [{"name": "Nifty Bank", "percChange": 2.77}],
                "sectors": {"count": 23, "rose": 21, "hero": {"name": "Nifty Bank", "percChange": 2.77},
                            "villain": {"name": "Nifty Media", "percChange": -0.47}}}
MOOD = {"date": "2026-11-30", "benchmarks": {"Nifty 50": {"close": 26150.55, "change_pct": 2.12}},
        "stock_breadth": {"up": 1697, "down": 1257, "reading": "mixed", "stocks": 3008},
        "india_vix": {"level": 16.16, "change_1d_pct": -2.36}}


def test_closing_facts_from_the_closing_bell():
    with patch.object(nse_mcp, "call_tool", return_value=CLOSING_BELL):
        facts = md._nse_market_facts("CLOSING")
    assert facts[0].startswith("Nifty 50 26,150.55 (+2.12%)") and "closed near day high" in facts[0]
    assert "21 of 23 rose" in facts[2] and "Nifty Media -0.47%" in facts[2]


def test_morning_facts_from_the_previous_session():
    with patch.object(nse_mcp, "call_tool", return_value=MOOD):
        facts = md._nse_market_facts("MORNING")
    assert "Previous session (2026-11-30): Nifty 50 26,150.55 (+2.12%)" in facts[0]
    assert facts[1] == "Breadth: 1697 stocks up, 1257 down (mixed)"
    assert facts[2].startswith("India VIX 16.16")


def test_no_facts_when_nse_is_down_and_prompt_is_unchanged():
    assert md._nse_market_facts("CLOSING") == []          # conftest: NSE MCP offline
    assert md._market_data_block([]) == ""
    prompt = md._MORNING_PROMPT.format(today="2026-12-01", n=1, headlines="- x", market_data="")
    assert prompt.count("HEADLINES:") == 1 and "MARKET DATA" not in prompt


def test_prompt_carries_the_market_data_block():
    block = md._market_data_block(["Nifty 50 26,150.55 (+2.12%)"])
    prompt = md._CLOSING_PROMPT.format(today="2026-11-30", n=1, headlines="- x", market_data=block)
    assert "MARKET DATA (NSE, official" in prompt and "- Nifty 50 26,150.55 (+2.12%)" in prompt
    assert prompt.index("MARKET DATA") < prompt.index("HEADLINES:")


def test_keyword_fallback_digest_states_the_facts():
    with patch.object(md, "_fetch_market_headlines", return_value=[]), \
         patch.object(nse_mcp, "call_tool", return_value=MOOD), \
         patch.dict("os.environ", {"ANTHROPIC_API_KEY": ""}):
        d = md.generate_digest("MORNING")
    assert d["source"] == "keyword_fallback"
    assert d["summary"].startswith("Previous session (2026-11-30): Nifty 50 26,150.55")
    assert d["market_data"]
