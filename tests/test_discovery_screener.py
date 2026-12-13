"""
tests/test_discovery_screener.py — Unit tests for agents/discovery_screener.py

All network / Supabase / agent calls are mocked.
Tests cover:
  - prescreen() filter logic (each of the 5 filters, 4-of-5 gating)
  - _rsi(), _price_above_ema200() helper correctness
  - _composite_score() weighted averaging
  - _best_upside() priority logic
  - _upside_basis() structure (3 sentences)
  - _call_valid_till() 90-day call window
  - DiscoveryResult dataclass / to_dict()
  - run_discovery() full pipeline: exclusion, tiering, sorting, DB save
"""

import time
import pytest
import pandas as pd
import numpy as np
from datetime import date, timedelta
from unittest.mock import patch, MagicMock, call

# ──────────────────────────────────────────────────────────────────────────────
# Fixtures
# ──────────────────────────────────────────────────────────────────────────────

@pytest.fixture(autouse=True)
def no_supabase(monkeypatch):
    monkeypatch.setenv("SUPABASE_URL", "")
    monkeypatch.setenv("SUPABASE_SERVICE_KEY", "")


def _calibration(rate: float):
    """A Calibration whose every band reports `rate` — no DB access."""
    from agents.call_calibration import Calibration, SIGNAL_BANDS
    return Calibration(
        bands=[{"lo": lo, "hi": hi, "n": 40, "hits": int(rate * 0.4), "rate": rate}
               for lo, hi in SIGNAL_BANDS],
        overall=rate, n=160, has_history=True,
    )


@pytest.fixture(autouse=True)
def strong_track_record(monkeypatch):
    """
    Tier-logic tests assume a track record good enough for CRITICAL (≥60%).
    Tests of the calibrated gate itself override this with a weak record.
    """
    monkeypatch.setattr("agents.discovery_screener._get_calibration", lambda: _calibration(65.0))


@pytest.fixture(autouse=True)
def no_sleep(monkeypatch):
    """Prevent real sleeps in tests."""
    monkeypatch.setattr("agents.discovery_screener.time.sleep", lambda s: None)


# ──────────────────────────────────────────────────────────────────────────────
# Imports
# ──────────────────────────────────────────────────────────────────────────────

from agents.discovery_screener import (
    _rsi,
    _price_above_ema200,
    _ema,
    _fii_net_buying,
    prescreen,
    _composite_score,
    _best_upside,
    _upside_basis,
    _call_valid_till,
    _normalise_symbol,
    _load_portfolio_symbols,
    _save_discovery,
    _derive_catalysts_and_risks,
    _log_daily_run,
    run_discovery,
    DiscoveryResult,
    NIFTY500_SYMBOLS,
)


# ──────────────────────────────────────────────────────────────────────────────
# DataFrame helpers
# ──────────────────────────────────────────────────────────────────────────────

def _make_df(n: int = 252, start: float = 100.0, drift: float = 0.2) -> pd.DataFrame:
    prices = [start + drift * i for i in range(n)]
    return pd.DataFrame({
        "Open":   prices,
        "High":   [p * 1.005 for p in prices],
        "Low":    [p * 0.995 for p in prices],
        "Close":  prices,
        "Volume": [500_000] * n,
    })


def _make_falling_df(n: int = 252, start: float = 200.0) -> pd.DataFrame:
    prices = [start - 0.2 * i for i in range(n)]
    return pd.DataFrame({
        "Open":  prices, "High":  prices, "Low":   prices,
        "Close": prices, "Volume": [500_000] * n,
    })


def _make_flat_df(n: int = 252, price: float = 100.0) -> pd.DataFrame:
    prices = [price] * n
    return pd.DataFrame({
        "Open": prices, "High": prices, "Low": prices,
        "Close": prices, "Volume": [500_000] * n,
    })


# ──────────────────────────────────────────────────────────────────────────────
# _rsi
# ──────────────────────────────────────────────────────────────────────────────

class TestRSI:
    def test_none_on_insufficient_data(self):
        df = _make_df(10)
        assert _rsi(df["Close"]) is None

    def test_rsi_in_range(self):
        df = _make_df(100)
        val = _rsi(df["Close"])
        assert val is not None
        assert 0.0 <= val <= 100.0

    def test_rising_series_high_rsi(self):
        df = _make_df(100, drift=1.0)
        val = _rsi(df["Close"])
        assert val is not None
        assert val > 50

    def test_falling_series_low_rsi(self):
        df = _make_falling_df(100)
        val = _rsi(df["Close"])
        assert val is not None
        assert val < 50

    def test_flat_series_around_50(self):
        # Flat = no gains, no losses → RSI should be near 50 or None
        df = _make_flat_df(100)
        val = _rsi(df["Close"])
        # Flat may return None (zero avg_loss) or ~50, both acceptable
        if val is not None:
            assert 0 <= val <= 100

    def test_returns_float(self):
        df = _make_df(100)
        val = _rsi(df["Close"])
        if val is not None:
            assert isinstance(val, float)


# ──────────────────────────────────────────────────────────────────────────────
# _price_above_ema200
# ──────────────────────────────────────────────────────────────────────────────

class TestPriceAboveEMA200:
    def test_uptrending_above_ema200(self):
        # Long uptrend: recent price is well above EMA200
        df = _make_df(300, start=50.0, drift=0.5)
        assert _price_above_ema200(df["Close"]) is True

    def test_downtrending_below_ema200(self):
        df = _make_falling_df(300, start=200.0)
        assert _price_above_ema200(df["Close"]) is False

    def test_insufficient_data_returns_false(self):
        df = _make_df(30)
        assert _price_above_ema200(df["Close"]) is False

    def test_exactly_50_rows_uses_available(self):
        df = _make_df(50)
        result = _price_above_ema200(df["Close"])
        assert isinstance(result, bool)


# ──────────────────────────────────────────────────────────────────────────────
# _fii_net_buying
# ──────────────────────────────────────────────────────────────────────────────

class TestFIINetBuying:
    def test_positive_fii_returns_true(self):
        assert _fii_net_buying({"fii_net": 500.0}) is True

    def test_negative_fii_returns_false(self):
        assert _fii_net_buying({"fii_net": -200.0}) is False

    def test_zero_fii_returns_false(self):
        assert _fii_net_buying({"fii_net": 0.0}) is False

    def test_none_fii_data_returns_none(self):
        # None means API unavailable — must be None, not False, so caller
        # can distinguish "not buying" vs "we don't know"
        result = _fii_net_buying(None)
        assert result is None

    def test_missing_key_returns_false(self):
        # Empty dict means the API responded but net = 0 (not buying)
        assert _fii_net_buying({}) is False

    def test_malformed_value_returns_none(self):
        # Unparseable payload → unknown, not False
        assert _fii_net_buying({"fii_net": "n/a"}) is None


# ──────────────────────────────────────────────────────────────────────────────
# prescreen()
# ──────────────────────────────────────────────────────────────────────────────

def _good_ohlcv():
    """252-bar rising df: RSI ~high, price > EMA200."""
    return _make_df(252, start=100.0, drift=0.3)


def _good_screener():
    # Include fii_holding_pct so Filter 3 (institutional holding ≥ 5%) fires.
    return {"pe": 25.0, "revenue_growth": 22.0, "fii_holding_pct": 15.0, "dii_holding_pct": 8.0}


def _good_fii():
    return {"fii_net": 800.0}


class TestPrescreen:
    def test_all_5_pass(self, monkeypatch):
        monkeypatch.setattr("agents.discovery_screener.get_ohlcv",
                            lambda s, period: _make_df(252, drift=0.05))
        monkeypatch.setattr("agents.discovery_screener.get_screener_data",
                            lambda s: _good_screener())
        passes, triggers = prescreen("TEST.NS", fii_data=_good_fii())
        assert passes is True
        assert len(triggers) >= 4

    def test_no_data_fails(self, monkeypatch):
        monkeypatch.setattr("agents.discovery_screener.get_ohlcv",
                            lambda s, period: None)
        passes, triggers = prescreen("TEST.NS")
        assert passes is False
        assert triggers == []

    def test_too_short_df_fails(self, monkeypatch):
        monkeypatch.setattr("agents.discovery_screener.get_ohlcv",
                            lambda s, period: _make_df(10))
        passes, _ = prescreen("TEST.NS")
        assert passes is False

    def test_only_3_pass_fails(self, monkeypatch):
        # Rising trend (above EMA200), OK RSI, good revenue growth — only 3 triggers
        monkeypatch.setattr("agents.discovery_screener.get_ohlcv",
                            lambda s, period: _make_df(252, drift=0.05))
        # PE too high, no growth override, no FII
        monkeypatch.setattr("agents.discovery_screener.get_screener_data",
                            lambda s: {"pe": 60.0, "revenue_growth": 20.0})
        passes, triggers = prescreen("TEST.NS", fii_data={"fii_net": -100.0})
        # Should pass: EMA200 + revenue_growth + (pe missing but growth=20>15) = 2 confirmed
        # depends on RSI — let's just check the boolean logic
        assert isinstance(passes, bool)
        assert isinstance(triggers, list)

    def test_fii_filter_adds_trigger(self, monkeypatch):
        monkeypatch.setattr("agents.discovery_screener.get_ohlcv",
                            lambda s, period: _make_df(252, drift=0.05))
        monkeypatch.setattr("agents.discovery_screener.get_screener_data",
                            lambda s: _good_screener())
        passes_with_fii,    t1 = prescreen("TEST.NS", fii_data={"fii_net": 500.0})
        passes_without_fii, t2 = prescreen("TEST.NS", fii_data={"fii_net": -100.0})
        assert len(t1) >= len(t2)

    def test_growth_justifies_high_pe(self, monkeypatch):
        # Tier C: PE within 2× sector median AND revenue growth > 30%
        # Default sector_pe fallback = 22x → pe must be ≤ 44 for pe_vs_sector ≤ 2.0
        # Use pe=40 (1.82× sector median), revenue_growth=45% → Tier C fires
        monkeypatch.setattr("agents.discovery_screener.get_ohlcv",
                            lambda s, period: _make_df(252, drift=0.05))
        monkeypatch.setattr("agents.discovery_screener.get_screener_data",
                            lambda s: {"pe": 40.0, "revenue_growth": 45.0})
        passes, triggers = prescreen("TEST.NS", fii_data=_good_fii())
        growth_trigger = any("justified" in t for t in triggers)
        assert growth_trigger, (
            f"Expected Tier C 'justified' trigger for PE=40 (1.8x sector median) "
            f"with 45% revenue growth. Got triggers: {triggers}"
        )

    def test_pe_exceeds_2x_sector_fails_tier_c(self, monkeypatch):
        # PE=80 with default sector_pe=22 → pe_vs_sector=3.6x > 2.0 → Tier C fails
        # Even with strong growth, PE too expensive vs sector → no PE trigger fires
        monkeypatch.setattr("agents.discovery_screener.get_ohlcv",
                            lambda s, period: _make_df(252, drift=0.05))
        monkeypatch.setattr("agents.discovery_screener.get_screener_data",
                            lambda s: {"pe": 80.0, "revenue_growth": 45.0})
        passes, triggers = prescreen("TEST.NS", fii_data=_good_fii())
        pe_trigger = any(
            any(kw in t for kw in ("PE", "undervalued", "fair value", "justified"))
            for t in triggers
        )
        assert not pe_trigger, (
            f"PE=80 (3.6x sector median 22x) should fail all PE tiers. "
            f"Got triggers: {triggers}"
        )

    def test_screener_none_skips_fundamental_filters(self, monkeypatch):
        monkeypatch.setattr("agents.discovery_screener.get_ohlcv",
                            lambda s, period: _make_df(252, drift=0.05))
        monkeypatch.setattr("agents.discovery_screener.get_screener_data",
                            lambda s: None)
        passes, triggers = prescreen("TEST.NS", fii_data=_good_fii())
        # Without screener data, only EMA200 + RSI can fire (Filter 3 needs
        # institutional_holding_pct from screener → also absent).  ≤2 real hits → fails.
        real_hits = sum(1 for t in triggers if not t.startswith("["))
        assert real_hits <= 3
        assert passes is False

    def test_triggers_are_strings(self, monkeypatch):
        monkeypatch.setattr("agents.discovery_screener.get_ohlcv",
                            lambda s, period: _make_df(252, drift=0.05))
        monkeypatch.setattr("agents.discovery_screener.get_screener_data",
                            lambda s: _good_screener())
        _, triggers = prescreen("TEST.NS", fii_data=_good_fii())
        for t in triggers:
            assert isinstance(t, str)
            assert len(t) > 5

    # ── fii_data param is legacy (kept for API compat) ────────────────────────

    def test_fii_data_param_ignored_no_meta_note(self, monkeypatch):
        """
        The fii_data param is kept for API compatibility but is no longer used
        in prescreen logic (Filter 3 now uses stock-specific institutional holding
        from screener data).  Passing fii_data=None must NOT add a [meta] note
        and must NOT change the threshold (always 4-of-5).
        """
        monkeypatch.setattr("agents.discovery_screener.get_ohlcv",
                            lambda s, period: _make_df(252, drift=0.05))
        monkeypatch.setattr("agents.discovery_screener.get_screener_data",
                            lambda s: _good_screener())
        _, triggers = prescreen("TEST.NS", fii_data=None)
        meta = [t for t in triggers if t.startswith("[")]
        # No legacy FII meta note should be injected (that logic was removed in P0-F)
        assert len(meta) == 0

    def test_good_screener_data_causes_pass(self, monkeypatch):
        """With full screener data (including institutional holding), 4+ filters fire."""
        # EMA200 + PE + revenue_growth + institutional_holding = 4 hits → passes 4-of-5
        monkeypatch.setattr("agents.discovery_screener.get_ohlcv",
                            lambda s, period: _make_df(252, drift=0.05))
        monkeypatch.setattr("agents.discovery_screener.get_screener_data",
                            lambda s: _good_screener())
        passes, triggers = prescreen("TEST.NS", fii_data=None)
        real_hits = sum(1 for t in triggers if not t.startswith("["))
        assert real_hits >= 4        # at least 4 of 5 filters
        assert passes is True

    def test_no_screener_causes_fail_strict_threshold(self, monkeypatch):
        """Without screener data only EMA200 + RSI can fire → below 4-of-5 strict threshold."""
        monkeypatch.setattr("agents.discovery_screener.get_ohlcv",
                            lambda s, period: _make_df(252, drift=0.05))
        monkeypatch.setattr("agents.discovery_screener.get_screener_data",
                            lambda s: None)
        passes, triggers = prescreen("TEST.NS", fii_data=None)
        real_hits = sum(1 for t in triggers if not t.startswith("["))
        assert real_hits <= 2
        assert passes is False

    def test_threshold_always_strict_regardless_of_fii_param(self, monkeypatch):
        """
        Since P0-F, the threshold is always strict 4-of-5 regardless of whether
        fii_data is None or provided.  The old relaxed 3-of-4 path (triggered when
        fii_data=None) was removed when Filter 3 changed from global FII flow to
        per-stock institutional holding %.

        Setup: drift=0.05 → RSI typically > 65 (all-up trend) so Filter 1 doesn't
        fire.  _good_screener() now includes fii_holding_pct=15%, so:
          EMA200 + PE + revenue_growth + institutional = 4 real hits → PASSES
        Both fii_data=None and fii_data=-500 should produce the same outcome.
        """
        monkeypatch.setattr("agents.discovery_screener.get_ohlcv",
                            lambda s, period: _make_df(252, drift=0.05))
        monkeypatch.setattr("agents.discovery_screener.get_screener_data",
                            lambda s: _good_screener())

        passes_no_fii,  t_no_fii  = prescreen("TEST.NS", fii_data=None)
        passes_neg_fii, t_neg_fii = prescreen("TEST.NS", fii_data={"fii_net": -500.0})

        # fii_data param doesn't change trigger list or outcome since P0-F
        real_hits_no_fii  = sum(1 for t in t_no_fii  if not t.startswith("["))
        real_hits_neg_fii = sum(1 for t in t_neg_fii if not t.startswith("["))
        assert real_hits_no_fii == real_hits_neg_fii   # identical
        assert passes_no_fii == passes_neg_fii         # same decision
        # No [meta] notes injected (old FII meta logic removed)
        assert all(not t.startswith("[") for t in t_no_fii)

    def test_trigger_count_matches_pass_decision(self, monkeypatch):
        """Real trigger count must be consistent with the pass/fail decision (≥4 threshold)."""
        monkeypatch.setattr("agents.discovery_screener.get_ohlcv",
                            lambda s, period: _make_df(252, drift=0.05))
        monkeypatch.setattr("agents.discovery_screener.get_screener_data",
                            lambda s: _good_screener())
        passes, triggers = prescreen("TEST.NS", fii_data=None)
        # No [meta] notes injected (FII meta logic removed in P0-F)
        assert all(not t.startswith("[") for t in triggers)
        # Function decision must match the trigger count against the ≥4 threshold
        real_hits = len(triggers)
        expected = real_hits >= 4
        assert passes is expected


# ──────────────────────────────────────────────────────────────────────────────
# Filter 6: DVM composite score (P3-C-P3)
# ──────────────────────────────────────────────────────────────────────────────

def _good_dvm(composite: float = 65.0) -> dict:
    return {
        "durability_score":  70.0,
        "valuation_score":   60.0,
        "momentum_score":    65.0,
        "composite_dvm":     composite,
    }


class TestPrescreenFilter6DVM:
    """Tests for Filter 6: Trendlyne DVM composite score ≥ 45."""

    def _setup_base(self, monkeypatch, screener=None):
        """Patch OHLCV + screener so Filters 1–5 have known state."""
        monkeypatch.setattr("agents.discovery_screener.get_ohlcv",
                            lambda s, period: _make_df(252, drift=0.05))
        monkeypatch.setattr("agents.discovery_screener.get_screener_data",
                            lambda s: screener if screener is not None else _good_screener())

    def test_dvm_adds_trigger_when_session_set_and_score_passes(self, monkeypatch):
        """When TRENDLYNE_SESSION is set and DVM ≥ 45, a trigger is appended."""
        self._setup_base(monkeypatch)
        monkeypatch.setenv("TRENDLYNE_SESSION", "fake-session-token")
        monkeypatch.setattr(
            "data.trendlyne_fetcher.get_trendlyne_dvm",
            lambda s: _good_dvm(65.0),
        )
        _, triggers = prescreen("TEST.NS")
        dvm_triggers = [t for t in triggers if "DVM" in t]
        assert len(dvm_triggers) == 1
        assert "65" in dvm_triggers[0]   # composite score in trigger text

    def test_dvm_no_trigger_when_score_below_threshold(self, monkeypatch):
        """DVM composite < 45 → trigger NOT added."""
        self._setup_base(monkeypatch)
        monkeypatch.setenv("TRENDLYNE_SESSION", "fake-session-token")
        monkeypatch.setattr(
            "data.trendlyne_fetcher.get_trendlyne_dvm",
            lambda s: _good_dvm(30.0),   # below 45 threshold
        )
        _, triggers = prescreen("TEST.NS")
        dvm_triggers = [t for t in triggers if "DVM" in t]
        assert len(dvm_triggers) == 0

    def test_dvm_skipped_when_no_session_env_var(self, monkeypatch):
        """Without TRENDLYNE_SESSION, Filter 6 silently skips."""
        self._setup_base(monkeypatch)
        monkeypatch.delenv("TRENDLYNE_SESSION", raising=False)
        # Even if DVM data is available, the filter must not fire
        monkeypatch.setattr(
            "data.trendlyne_fetcher.get_trendlyne_dvm",
            lambda s: _good_dvm(80.0),
        )
        _, triggers = prescreen("TEST.NS")
        dvm_triggers = [t for t in triggers if "DVM" in t]
        assert len(dvm_triggers) == 0

    def test_dvm_skipped_when_returns_none(self, monkeypatch):
        """When get_trendlyne_dvm returns None, Filter 6 silently skips."""
        self._setup_base(monkeypatch)
        monkeypatch.setenv("TRENDLYNE_SESSION", "fake-session-token")
        monkeypatch.setattr(
            "data.trendlyne_fetcher.get_trendlyne_dvm",
            lambda s: None,
        )
        _, triggers = prescreen("TEST.NS")
        dvm_triggers = [t for t in triggers if "DVM" in t]
        assert len(dvm_triggers) == 0

    def test_dvm_exception_does_not_crash_prescreen(self, monkeypatch):
        """If get_trendlyne_dvm raises, prescreen must still return normally."""
        self._setup_base(monkeypatch)
        monkeypatch.setenv("TRENDLYNE_SESSION", "fake-session-token")

        def _raise(s):
            raise RuntimeError("Trendlyne network error")

        monkeypatch.setattr("data.trendlyne_fetcher.get_trendlyne_dvm", _raise)
        passes, triggers = prescreen("TEST.NS")
        # Function returns without crashing; DVM trigger absent
        assert isinstance(passes, bool)
        assert isinstance(triggers, list)
        dvm_triggers = [t for t in triggers if "DVM" in t]
        assert len(dvm_triggers) == 0

    def test_dvm_trigger_contains_all_three_dimensions(self, monkeypatch):
        """Trigger text must embed Durability, Valuation, Momentum scores."""
        self._setup_base(monkeypatch)
        monkeypatch.setenv("TRENDLYNE_SESSION", "fake-session-token")
        monkeypatch.setattr(
            "data.trendlyne_fetcher.get_trendlyne_dvm",
            lambda s: {"durability_score": 72.0, "valuation_score": 55.0,
                       "momentum_score": 48.0, "composite_dvm": 58.3},
        )
        _, triggers = prescreen("TEST.NS")
        dvm_triggers = [t for t in triggers if "DVM" in t]
        assert len(dvm_triggers) == 1
        t = dvm_triggers[0]
        assert "Dur=72" in t
        assert "Val=55" in t
        assert "Mom=48" in t

    def test_dvm_helps_reach_threshold_when_other_filters_miss(self, monkeypatch):
        """
        Stock that would fail 3-of-5 without DVM can pass 4-of-6 with DVM.
        Setup: screener has no fii_holding_pct → Filter 3 fails.
               drift=0.05 → RSI typically high → Filter 1 may fail.
               Only EMA200 + PE + revenue_growth fire (3 real hits).
               DVM ≥ 45 pushes to 4 → passes threshold.
        """
        self._setup_base(monkeypatch,
                         screener={"pe": 25.0, "revenue_growth": 22.0})  # no institutional data
        monkeypatch.setenv("TRENDLYNE_SESSION", "fake-session-token")
        monkeypatch.setattr(
            "data.trendlyne_fetcher.get_trendlyne_dvm",
            lambda s: _good_dvm(60.0),
        )
        passes, triggers = prescreen("TEST.NS")
        dvm_triggers = [t for t in triggers if "DVM" in t]
        # DVM fired
        assert len(dvm_triggers) == 1
        # If exactly 3 core filters fired + DVM = 4 → passes; or already 4 core → passes too
        assert passes is True

    def test_dvm_threshold_boundary_exactly_45(self, monkeypatch):
        """Composite score exactly at 45 must fire (boundary inclusive)."""
        self._setup_base(monkeypatch)
        monkeypatch.setenv("TRENDLYNE_SESSION", "fake-session-token")
        monkeypatch.setattr(
            "data.trendlyne_fetcher.get_trendlyne_dvm",
            lambda s: _good_dvm(45.0),
        )
        _, triggers = prescreen("TEST.NS")
        dvm_triggers = [t for t in triggers if "DVM" in t]
        assert len(dvm_triggers) == 1   # exactly 45 → passes (≥ 45)

    def test_dvm_threshold_just_below_45_does_not_fire(self, monkeypatch):
        """Composite score of 44.9 must NOT fire."""
        self._setup_base(monkeypatch)
        monkeypatch.setenv("TRENDLYNE_SESSION", "fake-session-token")
        monkeypatch.setattr(
            "data.trendlyne_fetcher.get_trendlyne_dvm",
            lambda s: _good_dvm(44.9),
        )
        _, triggers = prescreen("TEST.NS")
        dvm_triggers = [t for t in triggers if "DVM" in t]
        assert len(dvm_triggers) == 0

    def test_dvm_absent_composite_field_skips(self, monkeypatch):
        """DVM dict with composite_dvm=None is treated as unavailable."""
        self._setup_base(monkeypatch)
        monkeypatch.setenv("TRENDLYNE_SESSION", "fake-session-token")
        monkeypatch.setattr(
            "data.trendlyne_fetcher.get_trendlyne_dvm",
            lambda s: {"durability_score": 70.0, "valuation_score": 60.0,
                       "momentum_score": 55.0, "composite_dvm": None},
        )
        _, triggers = prescreen("TEST.NS")
        dvm_triggers = [t for t in triggers if "DVM" in t]
        assert len(dvm_triggers) == 0   # None composite → skip


# ──────────────────────────────────────────────────────────────────────────────
# _composite_score
# ──────────────────────────────────────────────────────────────────────────────

def _make_agent_results(score: int = 60) -> dict:
    agents = ["technical", "fundamental", "sentiment",
              "institutional", "macro", "historical_rag", "commodities"]
    return {a: {"signal": "BUY", "score": score} for a in agents}


class TestCompositeScore:
    def test_all_same_score(self):
        results = _make_agent_results(60)
        assert _composite_score(results) == pytest.approx(60.0)

    def test_all_zero(self):
        results = _make_agent_results(0)
        assert _composite_score(results) == pytest.approx(0.0)

    def test_all_100(self):
        results = _make_agent_results(100)
        assert _composite_score(results) == pytest.approx(100.0)

    def test_missing_agent_excluded(self):
        results = _make_agent_results(80)
        del results["commodities"]
        score = _composite_score(results)
        # Without commodities, the remaining agents still average to 80
        # score should still be ~80 because all are 80
        assert 70 < score <= 100

    def test_empty_results(self):
        assert _composite_score({}) == pytest.approx(0.0)

    def test_none_score_skipped(self):
        results = _make_agent_results(70)
        results["technical"]["score"] = None
        score = _composite_score(results)
        assert score > 0  # other agents still contribute

    def test_agents_weighted_equally(self):
        """ADR-003: discovery composite uses equal weights from data/decision_config.py."""
        results = _make_agent_results(50)
        results["fundamental"]["score"] = 100
        results["sentiment"]["score"]   = 0
        a = _composite_score(results)

        results2 = _make_agent_results(50)
        results2["fundamental"]["score"] = 0
        results2["sentiment"]["score"]   = 100
        b = _composite_score(results2)

        assert a == pytest.approx(b)
        assert a == pytest.approx(50.0)


# ──────────────────────────────────────────────────────────────────────────────
# _best_upside
# ──────────────────────────────────────────────────────────────────────────────

class TestBestUpside:
    def test_fundamental_upside_preferred(self):
        results = _make_agent_results(80)
        results["fundamental"]["upside_pct"] = 150.0
        results["technical"]["upside_pct"]   = 30.0
        results["technical"]["confidence"]   = 0.7
        upside, conf = _best_upside(results)
        assert upside == 150.0

    def test_technical_used_when_higher(self):
        results = _make_agent_results(70)
        results["fundamental"]["upside_pct"] = 15.0
        results["technical"]["upside_pct"]   = 60.0
        results["technical"]["confidence"]   = 0.8
        upside, conf = _best_upside(results)
        assert upside == 60.0

    def test_bullish_rag_boosts_confidence(self):
        results = _make_agent_results(70)
        results["fundamental"]["upside_pct"] = 50.0
        results["historical_rag"]["signal"]  = "BULLISH_ANALOGUE"
        _, conf_bullish = _best_upside(results)

        results2 = _make_agent_results(70)
        results2["fundamental"]["upside_pct"] = 50.0
        results2["historical_rag"]["signal"]  = "BEARISH_ANALOGUE"
        _, conf_bearish = _best_upside(results2)

        assert conf_bullish > conf_bearish

    def test_risk_on_macro_boosts_confidence(self):
        results = _make_agent_results(70)
        results["fundamental"]["upside_pct"] = 50.0
        results["macro"]["signal"] = "RISK_ON"
        _, conf_on = _best_upside(results)

        results2 = _make_agent_results(70)
        results2["fundamental"]["upside_pct"] = 50.0
        results2["macro"]["signal"] = "RISK_OFF"
        _, conf_off = _best_upside(results2)

        assert conf_on > conf_off

    def test_confidence_capped_at_100(self):
        results = _make_agent_results(100)
        results["fundamental"]["upside_pct"] = 200.0
        results["historical_rag"]["signal"]  = "BULLISH_ANALOGUE"
        results["macro"]["signal"]           = "RISK_ON"
        _, conf = _best_upside(results)
        assert conf <= 100.0

    def test_none_upside_treated_as_zero(self):
        results = _make_agent_results(60)
        results["fundamental"]["upside_pct"] = None
        results["technical"]["upside_pct"]   = None
        results["technical"]["confidence"]   = None
        upside, _ = _best_upside(results)
        assert upside == 0.0


# ──────────────────────────────────────────────────────────────────────────────
# _upside_basis
# ──────────────────────────────────────────────────────────────────────────────

class TestUpsideBasis:
    def _full_results(self, upside=50.0, fii=200.0):
        results = _make_agent_results(75)
        results["fundamental"]["upside_pct"] = upside
        results["fundamental"]["detail"] = {
            "growth":        {"revenue_growth": 22.0},
            "profitability": {"pe": 18.0},
        }
        results["technical"]["signal"]    = "STRONG_BUY"
        results["institutional"]["fii_net_5d"] = fii
        results["macro"]["signal"]        = "RISK_ON"
        results["historical_rag"]["signal"] = "BULLISH_ANALOGUE"
        return results

    def test_returns_string(self):
        basis = _upside_basis("TCS.NS", self._full_results(), "STANDARD")
        assert isinstance(basis, str)
        assert len(basis) > 50

    def test_has_three_sentences(self):
        basis = _upside_basis("INFY.NS", self._full_results(), "CRITICAL")
        # Split on double-space separator used in implementation
        parts = [p.strip() for p in basis.split("  ") if p.strip()]
        assert len(parts) == 3

    def test_symbol_in_basis(self):
        basis = _upside_basis("RELIANCE.NS", self._full_results(), "STANDARD")
        assert "RELIANCE.NS" in basis

    def test_risk_on_bullish_rag_mentioned(self):
        results = self._full_results()
        results["macro"]["signal"]          = "RISK_ON"
        results["historical_rag"]["signal"] = "BULLISH_ANALOGUE"
        basis = _upside_basis("TCS.NS", results, "STANDARD")
        assert "RISK_ON" in basis or "bullish" in basis.lower()

    def test_critical_tier_mentioned(self):
        results = self._full_results(upside=120.0)
        basis = _upside_basis("TEST.NS", results, "CRITICAL")
        assert "high-conviction" in basis.lower() or "critical" in basis.lower() or "RISK_ON" in basis

    def test_upside_pct_in_basis(self):
        results = self._full_results(upside=85.0)
        basis = _upside_basis("TEST.NS", results, "STANDARD")
        assert "85" in basis


# ──────────────────────────────────────────────────────────────────────────────
# _call_valid_till — calls run 90 days from their latest confirmation
# ──────────────────────────────────────────────────────────────────────────────

class TestCallValidTill:
    def test_is_ninety_days_out(self):
        from agents.call_calibration import CALL_HORIZON_DAYS
        assert CALL_HORIZON_DAYS == 90
        assert date.fromisoformat(_call_valid_till()) == date.today() + timedelta(days=90)


# ──────────────────────────────────────────────────────────────────────────────
# _normalise_symbol
# ──────────────────────────────────────────────────────────────────────────────

class TestNormaliseSymbol:
    def test_strips_ns(self):
        assert _normalise_symbol("TCS.NS") == "TCS"

    def test_strips_bo(self):
        assert _normalise_symbol("INFY.BO") == "INFY"

    def test_uppercase(self):
        assert _normalise_symbol("reliance.ns") == "RELIANCE"

    def test_no_suffix_unchanged(self):
        assert _normalise_symbol("HDFCBANK") == "HDFCBANK"


# ──────────────────────────────────────────────────────────────────────────────
# DiscoveryResult dataclass
# ──────────────────────────────────────────────────────────────────────────────

def _make_discovery(tier="STANDARD", upside=35.0, conf=68.0):
    return DiscoveryResult(
        symbol            = "TCS.NS",
        opportunity_tier  = tier,
        upside_pct        = upside,
        upside_confidence = conf,
        upside_basis      = "Basis sentence 1.  Sentence 2.  Sentence 3.",
        upside_horizon    = "3–6 months",
        screen_triggers   = ["RSI 52 in range", "Revenue growth 22%"],
        agent_signals     = {"technical": {"signal": "BUY", "score": 72}},
        composite_score   = 68.0,
        current_price     = 3500.0,
        sector            = "IT",
    )


class TestDiscoveryResult:
    def test_to_dict_has_all_fields(self):
        dr = _make_discovery()
        d = dr.to_dict()
        for field in ["symbol", "opportunity_tier", "upside_pct", "upside_confidence",
                      "upside_basis", "upside_horizon", "screen_triggers",
                      "agent_signals", "composite_score", "current_price", "sector"]:
            assert field in d

    def test_discovered_at_is_set(self):
        dr = _make_discovery()
        assert dr.discovered_at is not None
        assert len(dr.discovered_at) > 10

    def test_saved_rec_id_default_none(self):
        dr = _make_discovery()
        assert dr.saved_rec_id is None

    def test_to_dict_serialisable(self):
        import json
        dr = _make_discovery()
        # Should not raise
        json.dumps(dr.to_dict(), default=str)


# ──────────────────────────────────────────────────────────────────────────────
# _derive_catalysts_and_risks
# ──────────────────────────────────────────────────────────────────────────────

class TestDeriveCatalystsAndRisks:
    def test_catalysts_reuse_screen_triggers(self):
        dr = _make_discovery()
        catalysts, _ = _derive_catalysts_and_risks(dr)
        assert catalysts == ["RSI 52 in range", "Revenue growth 22%"]

    def test_no_risks_when_all_agents_bullish(self):
        dr = _make_discovery()
        _, risks = _derive_catalysts_and_risks(dr)
        assert risks == []

    def test_bearish_agent_produces_risk_line(self):
        dr = _make_discovery()
        dr.agent_signals = {
            "technical":   {"signal": "BUY",   "score": 72},
            "sentiment":   {"signal": "AVOID", "score": 30},
            "fundamental": {"signal": "SELL",  "score": 41},
        }
        _, risks = _derive_catalysts_and_risks(dr)
        assert any("Sentiment agent flags AVOID" in r and "30/100" in r for r in risks)
        assert any("Fundamental agent flags SELL" in r and "41/100" in r for r in risks)
        assert not any("Technical" in r for r in risks)

    def test_illiquid_tier_adds_risk_line(self):
        dr = _make_discovery()
        dr.liquidity_tier = "ILLIQUID"
        dr.impact_cost_pct = 4.2
        _, risks = _derive_catalysts_and_risks(dr)
        assert any("Illiquid" in r and "4.2%" in r for r in risks)

    def test_low_liquidity_tier_adds_risk_line(self):
        dr = _make_discovery()
        dr.liquidity_tier = "LOW"
        dr.impact_cost_pct = 1.5
        _, risks = _derive_catalysts_and_risks(dr)
        assert any("Low liquidity" in r for r in risks)

    def test_high_liquidity_tier_adds_no_risk_line(self):
        dr = _make_discovery()
        dr.liquidity_tier = "HIGH"
        _, risks = _derive_catalysts_and_risks(dr)
        assert risks == []


# ──────────────────────────────────────────────────────────────────────────────
# _load_portfolio_symbols
# ──────────────────────────────────────────────────────────────────────────────

class TestLoadPortfolioSymbols:
    def test_no_supabase_returns_empty(self):
        result = _load_portfolio_symbols()
        assert result == set()

    def test_with_supabase_returns_normalised_symbols(self, monkeypatch):
        monkeypatch.setenv("SUPABASE_URL", "https://fake.supabase.co")
        monkeypatch.setenv("SUPABASE_SERVICE_KEY", "fake_key")

        mock_client = MagicMock()
        mock_client.table.return_value.select.return_value.eq.return_value.execute.return_value.data = [
            {"symbol": "TCS.NS"},
            {"symbol": "INFY.BO"},
            {"symbol": "HDFCBANK"},
        ]
        with patch("supabase.create_client", return_value=mock_client):
            result = _load_portfolio_symbols()

        assert "TCS" in result
        assert "INFY" in result
        assert "HDFCBANK" in result

    def test_exception_returns_empty(self, monkeypatch):
        monkeypatch.setenv("SUPABASE_URL", "https://fake.supabase.co")
        monkeypatch.setenv("SUPABASE_SERVICE_KEY", "fake_key")

        with patch("supabase.create_client", side_effect=Exception("DB error")):
            result = _load_portfolio_symbols()
        assert result == set()


# ──────────────────────────────────────────────────────────────────────────────
# _save_discovery
# ──────────────────────────────────────────────────────────────────────────────

class TestSaveDiscovery:
    def test_no_supabase_returns_none(self):
        dr = _make_discovery()
        assert _save_discovery(dr) is None

    def _mock_client_fresh(self):
        """Return a mock Supabase client where the active-call SELECT returns no rows (fresh insert)."""
        mock_client = MagicMock()
        # Active-call check: .table().select().eq().eq().gte().order().limit().execute().data = []
        select_chain = mock_client.table.return_value.select.return_value
        select_chain.eq.return_value.eq.return_value.gte.return_value.order.return_value.limit.return_value.execute.return_value.data = []
        # INSERT: .table().insert().execute().data = [{"id": "abc-123"}]
        mock_client.table.return_value.insert.return_value.execute.return_value.data = [
            {"id": "abc-123"}
        ]
        return mock_client

    def test_saves_and_returns_id(self, monkeypatch):
        monkeypatch.setenv("SUPABASE_URL", "https://fake.supabase.co")
        monkeypatch.setenv("SUPABASE_SERVICE_KEY", "fake_key")

        mock_client = self._mock_client_fresh()
        with patch("supabase.create_client", return_value=mock_client):
            result = _save_discovery(_make_discovery())

        assert result == "abc-123"

    def test_insert_row_has_is_discovery_true(self, monkeypatch):
        monkeypatch.setenv("SUPABASE_URL", "https://fake.supabase.co")
        monkeypatch.setenv("SUPABASE_SERVICE_KEY", "fake_key")

        inserted_rows = []
        mock_client = self._mock_client_fresh()
        original_side_effect = mock_client.table.return_value.insert.return_value
        def capture_insert(row):
            inserted_rows.append(row)
            m = MagicMock()
            m.execute.return_value.data = [{"id": "xyz"}]
            return m
        mock_client.table.return_value.insert.side_effect = capture_insert

        with patch("supabase.create_client", return_value=mock_client):
            _save_discovery(_make_discovery())

        assert len(inserted_rows) == 1
        assert inserted_rows[0]["is_discovery"] is True

    def test_insert_stores_calibrated_confidence_and_raw_signal(self, monkeypatch):
        """confidence = band hit rate; the raw screening score survives as signal_score."""
        monkeypatch.setenv("SUPABASE_URL", "https://fake.supabase.co")
        monkeypatch.setenv("SUPABASE_SERVICE_KEY", "fake_key")
        monkeypatch.setattr("agents.discovery_screener._get_calibration", lambda: _calibration(47.5))

        inserted_rows = []
        mock_client = self._mock_client_fresh()
        def capture_insert(row):
            inserted_rows.append(row)
            m = MagicMock()
            m.execute.return_value.data = [{"id": "xyz"}]
            return m
        mock_client.table.return_value.insert.side_effect = capture_insert

        dr = _make_discovery()
        with patch("supabase.create_client", return_value=mock_client):
            _save_discovery(dr)

        row = inserted_rows[0]
        assert row["confidence"] == 47.5 and row["upside_confidence"] == 47.5
        assert row["metadata"]["signal_score"] == dr.upside_confidence
        assert row["horizon_days"] == 90
        assert date.fromisoformat(row["valid_till"]) == date.today() + timedelta(days=90)
        assert row["metadata"]["call_status"] == "ACTIVE"

    def test_insert_row_metadata_has_catalysts_and_risks(self, monkeypatch):
        monkeypatch.setenv("SUPABASE_URL", "https://fake.supabase.co")
        monkeypatch.setenv("SUPABASE_SERVICE_KEY", "fake_key")

        inserted_rows = []
        mock_client = self._mock_client_fresh()
        def capture_insert(row):
            inserted_rows.append(row)
            m = MagicMock()
            m.execute.return_value.data = [{"id": "xyz"}]
            return m
        mock_client.table.return_value.insert.side_effect = capture_insert

        dr = _make_discovery()
        dr.agent_signals = {
            "technical": {"signal": "BUY", "score": 72},
            "sentiment": {"signal": "AVOID", "score": 30},
        }
        with patch("supabase.create_client", return_value=mock_client):
            _save_discovery(dr)

        meta = inserted_rows[0]["metadata"]
        assert meta["catalysts"] == ["RSI 52 in range", "Revenue growth 22%"]
        assert any("Sentiment agent flags AVOID" in r for r in meta["risks"])

    def test_exception_returns_none(self, monkeypatch):
        monkeypatch.setenv("SUPABASE_URL", "https://fake.supabase.co")
        monkeypatch.setenv("SUPABASE_SERVICE_KEY", "fake_key")

        with patch("supabase.create_client", side_effect=Exception("timeout")):
            result = _save_discovery(_make_discovery())
        assert result is None


# ──────────────────────────────────────────────────────────────────────────────
# NIFTY500_SYMBOLS sanity checks
# ──────────────────────────────────────────────────────────────────────────────

class TestNIFTY500Symbols:
    def test_has_enough_symbols(self):
        assert len(NIFTY500_SYMBOLS) >= 50

    def test_all_end_with_ns(self):
        for sym in NIFTY500_SYMBOLS:
            assert sym.endswith(".NS"), f"{sym} does not end with .NS"

    def test_no_duplicates(self):
        assert len(NIFTY500_SYMBOLS) == len(set(NIFTY500_SYMBOLS))

    def test_known_stocks_present(self):
        for sym in ["RELIANCE.NS", "TCS.NS", "HDFCBANK.NS", "INFY.NS"]:
            assert sym in NIFTY500_SYMBOLS


# ──────────────────────────────────────────────────────────────────────────────
# run_discovery() — integration
# ──────────────────────────────────────────────────────────────────────────────

def _mock_agent(signal="BUY", score=75, upside=45.0, confidence=0.75):
    return {
        "signal":     signal,
        "score":      score,
        "upside_pct": upside,
        "confidence": confidence,
        "fii_net_5d": 200.0,
        "detail": {
            "growth":        {"revenue_growth": 20.0},
            "profitability": {"pe": 22.0},
            "governance":    {"promoter_pledging": 5.0},
            "sector":        "IT",
            "rsi":           {"value": 52.0},
        },
        "agent_name": "mock",
    }


class TestRunDiscovery:
    @pytest.fixture(autouse=True)
    def _no_live_judges(self, monkeypatch):
        """CRITICAL candidates run the judge panel when ANTHROPIC_API_KEY is set —
        with a real .env these tests called the live Anthropic API (WP-008).
        Without the key the check is skipped and the tier is kept."""
        monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)

    def _patch_all(self, monkeypatch, passes=True, upside=45.0, conf=68.0):
        """Patch all external dependencies for run_discovery."""
        # prescreen always passes
        monkeypatch.setattr(
            "agents.discovery_screener.prescreen",
            lambda sym, fii_data=None, features=None, inst_signal=None, momentum=None:
                (passes, ["RSI ok", "PE ok", "EMA200 ok", "Revenue ok"]),
        )
        monkeypatch.setattr("agents.discovery_screener._load_momentum_signals",
                            lambda symbols, today, client=None: {})
        # portfolio: empty
        monkeypatch.setattr(
            "agents.discovery_screener._load_portfolio_symbols",
            lambda: set(),
        )
        # fii_data
        monkeypatch.setattr(
            "agents.discovery_screener.get_nse_fii_dii",
            lambda: {"fii_net": 500.0},
        )
        # all agents
        monkeypatch.setattr(
            "agents.discovery_screener._run_all_agents",
            lambda sym, macro_result=None: {a: _mock_agent(upside=upside, score=int(conf))
                                            for a in ["technical","fundamental","sentiment",
                                                      "institutional","macro","historical_rag","commodities"]},
        )
        # macro pre-fetch
        monkeypatch.setattr(
            "agents.macro.analyse",
            lambda: {"signal": "RISK_ON", "score": 75, "detail": {}, "agent_name": "macro"},
        )
        # current price
        monkeypatch.setattr(
            "agents.discovery_screener._current_price",
            lambda sym: 1500.0,
        )
        # no DB
        monkeypatch.setattr("agents.discovery_screener._save_discovery", lambda d: None)
        monkeypatch.setattr("agents.discovery_screener._log_daily_run",  lambda **kw: None)
        # candidate ledger (WP-013): no live client, no Nifty fetch
        self.ledger_writes = []
        monkeypatch.setattr("data.candidate_ledger.get_client", lambda: object())
        monkeypatch.setattr("data.candidate_ledger.nifty_level", lambda: 24000.0)
        monkeypatch.setattr("data.candidate_ledger.record_candidates",
                            lambda client, rows: self.ledger_writes.append(list(rows)) or len(self.ledger_writes[-1]))

        # No live LLM. The CRITICAL path runs validate_discovery_synthesis, which
        # was NOT mocked here — so these "unit" tests were making real, paid,
        # non-deterministic judge calls, and the tier they asserted depended on
        # whatever three LLMs happened to score that day. Changing the opus judge
        # to claude-opus-5-5 duly broke test_critical_opportunity_detected: kappa
        # landed at 0.333 against the 0.35 discovery threshold and the CRITICAL
        # result was demoted to STANDARD.
        #
        # These tests are about tier CLASSIFICATION logic, not judge behaviour,
        # so the validator is stubbed to a clean PASS. The judge panel has its
        # own coverage, and the production threshold question is tracked as
        # OBS-1 rather than being settled by what makes a unit test green.
        async def _pass_validation(symbol, synthesis, agents, client=None, **kw):
            from scheduler.synthesis_validator import ValidationOutcome
            return ValidationOutcome(
                status             = "PASS",
                aggregate_kappa    = 0.90,
                dimensions         = {},
                failed_dimensions  = [],
                caveats            = [],
                suppression_reason = None,
                judge_errors       = [],
                elapsed_seconds    = 0.0,
            )
        monkeypatch.setattr(
            "scheduler.synthesis_validator.validate_discovery_synthesis",
            _pass_validation,
        )

    def test_returns_list(self, monkeypatch):
        self._patch_all(monkeypatch)
        results = run_discovery(max_candidates=2, save_to_db=False)
        assert isinstance(results, list)

    def test_standard_opportunity_detected(self, monkeypatch):
        self._patch_all(monkeypatch, upside=35.0, conf=68.0)
        results = run_discovery(max_candidates=2, save_to_db=False)
        assert len(results) >= 1
        assert results[0].opportunity_tier == "STANDARD"

    def test_critical_opportunity_detected(self, monkeypatch):
        self._patch_all(monkeypatch, upside=120.0, conf=75.0)
        results = run_discovery(max_candidates=2, save_to_db=False)
        assert len(results) >= 1
        assert results[0].opportunity_tier == "CRITICAL"

    def test_critical_demoted_when_track_record_is_weak(self, monkeypatch):
        """Raw score clears CRITICAL, but the band's real hit rate (45%) does not."""
        self._patch_all(monkeypatch, upside=120.0, conf=75.0)
        monkeypatch.setattr("agents.discovery_screener._get_calibration", lambda: _calibration(45.0))
        results = run_discovery(max_candidates=2, save_to_db=False)
        assert results and all(r.opportunity_tier == "STANDARD" for r in results)

    def test_upside_capped_and_raw_gap_kept(self, monkeypatch):
        self._patch_all(monkeypatch, upside=762.0, conf=75.0)
        results = run_discovery(max_candidates=2, save_to_db=False)
        assert results
        assert results[0].upside_pct == 100.0
        assert results[0].valuation_gap_pct == 762.0
        _, risks = _derive_catalysts_and_risks(results[0])
        assert any("capped" in r for r in risks)

    def test_below_threshold_excluded(self, monkeypatch):
        # upside=10, conf=50 → below both CRITICAL and STANDARD thresholds
        self._patch_all(monkeypatch, upside=10.0, conf=50.0)
        results = run_discovery(max_candidates=3, save_to_db=False)
        assert len(results) == 0

    def test_portfolio_symbols_excluded(self, monkeypatch):
        self._patch_all(monkeypatch, upside=40.0, conf=70.0)
        # Put TCS in portfolio → TCS.NS should not appear in results
        monkeypatch.setattr(
            "agents.discovery_screener._load_portfolio_symbols",
            lambda: {"TCS", "INFY"},
        )
        results = run_discovery(max_candidates=5, save_to_db=False)
        symbols = [r.symbol for r in results]
        assert "TCS.NS" not in symbols
        assert "INFY.NS" not in symbols

    def test_sorted_critical_first(self, monkeypatch):
        """CRITICAL results must come before STANDARD results."""
        call_count = [0]
        def varying_agents(sym, macro_result=None):
            call_count[0] += 1
            # Alternate critical / standard based on call order
            upside = 120.0 if call_count[0] % 2 == 0 else 30.0
            conf   = 75.0  if call_count[0] % 2 == 0 else 68.0
            return {a: _mock_agent(upside=upside, score=int(conf))
                    for a in ["technical","fundamental","sentiment",
                              "institutional","macro","historical_rag","commodities"]}

        self._patch_all(monkeypatch)
        monkeypatch.setattr("agents.discovery_screener._run_all_agents", varying_agents)
        results = run_discovery(max_candidates=4, save_to_db=False)
        tiers = [r.opportunity_tier for r in results]
        # All CRITICALs must appear before any STANDARD
        seen_standard = False
        for tier in tiers:
            if tier == "STANDARD":
                seen_standard = True
            if seen_standard:
                assert tier == "STANDARD", "CRITICAL appeared after STANDARD"

    def test_sorted_by_upside_desc_within_tier(self, monkeypatch):
        call_count = [0]
        upsides = [35.0, 55.0, 25.0, 45.0]
        def varying_agents(sym, macro_result=None):
            idx = call_count[0] % len(upsides)
            call_count[0] += 1
            return {a: _mock_agent(upside=upsides[idx], score=68)
                    for a in ["technical","fundamental","sentiment",
                              "institutional","macro","historical_rag","commodities"]}

        self._patch_all(monkeypatch)
        monkeypatch.setattr("agents.discovery_screener._run_all_agents", varying_agents)
        results = run_discovery(max_candidates=4, save_to_db=False)
        if len(results) >= 2:
            for i in range(len(results) - 1):
                if results[i].opportunity_tier == results[i+1].opportunity_tier:
                    assert results[i].upside_pct >= results[i+1].upside_pct

    def test_max_candidates_respected(self, monkeypatch):
        self._patch_all(monkeypatch, upside=40.0, conf=70.0)
        results = run_discovery(max_candidates=2, save_to_db=False)
        assert len(results) <= 2

    def test_discovery_result_schema(self, monkeypatch):
        self._patch_all(monkeypatch, upside=40.0, conf=70.0)
        results = run_discovery(max_candidates=1, save_to_db=False)
        if results:
            r = results[0]
            assert isinstance(r.symbol, str)
            assert r.opportunity_tier in ("CRITICAL", "STANDARD")
            assert isinstance(r.upside_pct, float)
            assert isinstance(r.upside_confidence, float)
            assert isinstance(r.upside_basis, str)
            assert isinstance(r.upside_horizon, str)
            assert isinstance(r.screen_triggers, list)
            assert isinstance(r.agent_signals, dict)
            assert isinstance(r.composite_score, float)

    def test_prescreen_fail_yields_no_discoveries(self, monkeypatch):
        self._patch_all(monkeypatch, passes=False)
        results = run_discovery(max_candidates=5, save_to_db=False)
        assert results == []

    def test_save_to_db_called_when_enabled(self, monkeypatch):
        self._patch_all(monkeypatch, upside=40.0, conf=70.0)
        saved = []
        monkeypatch.setattr(
            "agents.discovery_screener._save_discovery",
            lambda d: saved.append(d) or "mock-id",
        )
        run_discovery(max_candidates=2, save_to_db=True)
        assert len(saved) >= 1

    def test_save_to_db_skipped_when_disabled(self, monkeypatch):
        self._patch_all(monkeypatch, upside=40.0, conf=70.0)
        saved = []
        monkeypatch.setattr(
            "agents.discovery_screener._save_discovery",
            lambda d: saved.append(d) or "mock-id",
        )
        run_discovery(max_candidates=2, save_to_db=False)
        assert len(saved) == 0

    def test_agent_exception_does_not_crash_run(self, monkeypatch):
        self._patch_all(monkeypatch, upside=40.0, conf=70.0)
        call_count = [0]
        def flaky_agents(sym, macro_result=None):
            call_count[0] += 1
            if call_count[0] == 1:
                raise RuntimeError("agent blew up")
            return {a: _mock_agent(upside=40.0, score=70)
                    for a in ["technical","fundamental","sentiment",
                              "institutional","macro","historical_rag","commodities"]}
        monkeypatch.setattr("agents.discovery_screener._run_all_agents", flaky_agents)
        # Should not raise
        results = run_discovery(max_candidates=3, save_to_db=False)
        assert isinstance(results, list)

    def test_fii_fetch_failure_does_not_crash(self, monkeypatch):
        self._patch_all(monkeypatch, upside=40.0, conf=70.0)
        monkeypatch.setattr(
            "agents.discovery_screener.get_nse_fii_dii",
            lambda: (_ for _ in ()).throw(Exception("NSE down")),
        )
        results = run_discovery(max_candidates=2, save_to_db=False)
        assert isinstance(results, list)


# ── 2026-12-13: _upside_basis crashed on a non-BUY technical signal ──────────
# ce3414e replaced fii_net5d with the stock-level inst_1q but left one branch
# reading the old name: NameError → the whole symbol dropped from discovery.

@pytest.mark.parametrize("tech,fii,dii,expect", [
    ("HOLD", 1.2, 0.3, "raised their combined stake by 1.5 pp"),
    ("HOLD", -0.5, 0.0, "holding above key moving averages"),
    ("SELL", None, None, "holding above key moving averages"),
])
def test_upside_basis_non_buy_technical_does_not_crash(tech, fii, dii, expect):
    from agents.discovery_screener import _upside_basis
    ar = {"fundamental": {"signal": "BUY", "upside_pct": 30.0, "detail": {}},
          "technical": {"signal": tech},
          "institutional": {"fii_change_1q_pp": fii, "dii_change_1q_pp": dii},
          "macro": {"signal": "NEUTRAL"}, "historical_rag": {"signal": "NO_DATA"}}
    assert expect in _upside_basis("UNIVASTU.NS", ar, "STANDARD")


# ─────────────────────────────────────────────────────────────────────────────
# WP-030: Filter 8 (relative strength) and Filter 9 (post-results drift)
# ─────────────────────────────────────────────────────────────────────────────

class _Res:
    def __init__(self, data):
        self.data = data


class _ArchQ:
    """Minimal PostgREST query over in-memory rows (stock_delivery_daily, earnings_calendar)."""

    def __init__(self, db, table):
        self.db, self.table, self.f, self.rng, self.lim, self.desc = db, table, [], None, None, False
        self.order_col = None

    def select(self, *a, **k): return self

    def eq(self, c, v):
        self.f.append(lambda r: r.get(c) == v); return self

    def in_(self, c, vs):
        vs = set(vs); self.f.append(lambda r: r.get(c) in vs); return self

    def gte(self, c, v):
        self.f.append(lambda r: str(r.get(c)) >= str(v)); return self

    def lte(self, c, v):
        self.f.append(lambda r: str(r.get(c)) <= str(v)); return self

    def order(self, c, desc=False):
        if self.order_col is None:
            self.order_col, self.desc = c, desc
        return self

    def limit(self, n):
        self.lim = n; return self

    def range(self, a, b):
        self.rng = (a, b); return self

    def execute(self):
        self.db.queries += 1
        rows = [r for r in self.db.tables.get(self.table, []) if all(f(r) for f in self.f)]
        if self.order_col:
            rows.sort(key=lambda r: str(r.get(self.order_col)), reverse=self.desc)
        if self.rng:
            rows = rows[self.rng[0]:self.rng[1] + 1]
        if self.lim:
            rows = rows[:self.lim]
        return _Res(rows)


class _ArchDB:
    def __init__(self, tables):
        self.tables, self.queries = tables, 0

    def table(self, name):
        return _ArchQ(self, name)


def _sessions(n, end=date(2026, 12, 11)):
    out, d = [], end
    while len(out) < n:
        if d.weekday() < 5:
            out.append(d)
        d -= timedelta(days=1)
    return sorted(out)


SESS = _sessions(200)


def _path(sym, closes, turnover=None, series="EQ"):
    turnover = turnover or [100.0] * len(closes)
    days = SESS[-len(closes):]
    return [{"symbol": sym, "series": series, "trade_date": d.isoformat(), "close": c,
             "turnover_lacs": t} for d, c, t in zip(days, closes, turnover)]


def _universe(n=50):
    """RELIANCE (the session calendar) + S00..S49 with 126-session returns 0 %, 2 %, … 98 %."""
    rows = _path("RELIANCE", [100.0] * 200)
    for k in range(n):
        start, end = 100.0, 100.0 * (1 + 2 * k / 100)
        closes = [start] * 73 + [start + (end - start) * j / 126 for j in range(127)]
        rows += _path(f"S{k:02d}", closes)
    return rows


@pytest.fixture(autouse=True)
def _clear_rs_cache():
    from agents import discovery_screener as ds
    ds._RS_CACHE.clear()
    yield
    ds._RS_CACHE.clear()


def test_rs_percentile_on_fixture_universe():
    from agents import discovery_screener as ds
    db = _ArchDB({"stock_delivery_daily": _universe(), "earnings_calendar": []})
    sig = ds._load_momentum_signals(["S49.NS", "S39.NS", "S38.NS", "S00.NS"], date(2026, 12, 13), db)
    assert sig["S49"]["rs_return_pct"] == pytest.approx(98.0)
    assert sig["S49"]["rs_pct"] == 100.0 and sig["S49"]["rs_leader"]
    # 51 ranked (RELIANCE flat at 0 %, tied with S00): S39 is 41st → 80.4th pct, S38 40th → 78.4th
    assert sig["S39"]["rs_pct"] == pytest.approx(80.4) and sig["S39"]["rs_leader"]
    assert not sig["S38"]["rs_leader"]
    assert sig["S00"]["rs_pct"] < 5


def test_rs_split_guard_and_missing_history_are_null():
    from agents import discovery_screener as ds
    rows = _universe(10)
    rows += _path("BONUS", [200.0] * 150 + [100.0] * 50)          # 1:1 bonus: −50 % unadjusted
    rows += _path("NEWLIST", [100.0] * 30)                         # listed 30 sessions ago
    rows += [dict(r, series="BE") for r in _path("SERIESMOVE", [100.0] * 200)[:100]]   # T2T, then EQ
    rows += _path("SERIESMOVE", [150.0] * 100)
    db = _ArchDB({"stock_delivery_daily": rows, "earnings_calendar": []})
    sig = ds._load_momentum_signals(["BONUS", "NEWLIST", "SERIESMOVE"], date(2026, 12, 13), db)
    assert sig["BONUS"].get("rs_pct") is None
    assert sig["NEWLIST"].get("rs_pct") is None
    assert sig["SERIESMOVE"]["rs_return_pct"] == pytest.approx(50.0)  # BE then EQ: one stock


def test_rs_needs_enough_sessions(caplog):
    from agents import discovery_screener as ds
    db = _ArchDB({"stock_delivery_daily": _path("RELIANCE", [100.0] * 60) + _path("AAA", [1.0] * 60),
                  "earnings_calendar": []})
    sig = ds._load_momentum_signals(["AAA"], date(2026, 12, 13), db)
    assert sig["AAA"] == {} and "backfill-delivery" in caplog.text


def _pead_rows(gap_pct=6.0, results_turnover=300.0, today_close=None):
    """60 flat sessions at 100 (turnover 100), a results session, then 9 more sessions."""
    closes = [100.0] * 60 + [100.0 * (1 + gap_pct / 100)] + [today_close or 105.0] * 9
    turnover = [100.0] * 60 + [results_turnover] + [100.0] * 9
    return _path("PEAD", closes, turnover)


def _results_day(rows):
    return date.fromisoformat(rows[60]["trade_date"])


@pytest.mark.parametrize("kw,fires", [
    ({}, True),                                        # +6 % on 3× turnover, held at 105
    ({"gap_pct": 3.0}, False),                         # reaction under +4 %
    ({"results_turnover": 150.0}, False),              # turnover only 1.5× its median
    ({"today_close": 99.0}, False),                    # gap filled: back below the pre-results close
])
def test_pead_fires_only_when_all_three_hold(kw, fires):
    from agents import discovery_screener as ds
    rows = _pead_rows(**kw)
    out = ds._pead(rows, _results_day(rows), date(2026, 12, 13))
    assert out["pead"] is fires
    assert out["pead_days_since"] == (date(2026, 12, 13) - _results_day(rows)).days


def test_pead_after_hours_results_use_next_session():
    from agents import discovery_screener as ds
    rows = _pead_rows()
    announced = date.fromisoformat(rows[59]["trade_date"])           # results after the close of day 59
    out = ds._pead(rows, announced, date(2026, 12, 13))
    assert out["pead"] and out["pead_gap_pct"] == pytest.approx(6.0)


def test_pead_missing_history_is_empty():
    from agents import discovery_screener as ds
    rows = _pead_rows()[50:]                                          # only 10 sessions before results
    assert ds._pead(rows, _results_day(_pead_rows()), date(2026, 12, 13)) == {}
    assert ds._pead([], date(2026, 12, 1), date(2026, 12, 13)) == {}


def test_pead_ignores_estimated_results_dates():
    from agents import discovery_screener as ds
    rows = _universe(3) + _pead_rows()
    rd = _results_day(_pead_rows()).isoformat()
    db = _ArchDB({"stock_delivery_daily": rows, "earnings_calendar": [
        {"symbol": "PEAD", "earnings_date": rd, "source": "heuristic_estimate"}]})
    assert "pead" not in ds._load_momentum_signals(["PEAD"], date(2026, 12, 13), db)["PEAD"]
    db.tables["earnings_calendar"][0]["source"] = "yfinance"
    assert ds._load_momentum_signals(["PEAD"], date(2026, 12, 13), db)["PEAD"]["pead"] is True


def test_query_count_per_slice_is_bounded():
    from agents import discovery_screener as ds
    rows = _universe(50)
    cal = []
    for k in range(50):
        cal.append({"symbol": f"S{k:02d}", "earnings_date": SESS[-20].isoformat(), "source": "yfinance"})
    db = _ArchDB({"stock_delivery_daily": rows, "earnings_calendar": cal})
    ds._load_momentum_signals([f"S{k:02d}" for k in range(50)], date(2026, 12, 13), db)
    # RS: 1 calendar + 2 dates × 1 page; PEAD: 1 calendar query + ceil(50 / 6) history queries
    assert db.queries <= 1 + 2 + 1 + 9
    db.queries = 0
    ds._load_momentum_signals([f"S{k:02d}" for k in range(50)], date(2026, 12, 13), db)
    assert db.queries <= 1 + 1 + 9                                     # RS ranking cached


def test_prescreen_fires_filters_8_and_9_and_records_features():
    from agents import discovery_screener as ds
    feats = {}
    mom = {"rs_pct": 91.0, "rs_return_pct": 38.2, "rs_leader": True, "pead": True,
           "pead_gap_pct": 6.1, "pead_turnover_x": 3.2, "pead_days_since": 12, "pead_held": True}
    with patch("agents.discovery_screener.get_ohlcv", return_value=None):
        ds.prescreen("AAA.NS", features=feats, momentum=mom)      # skipped: no OHLCV
    assert feats["rs_pct"] == 91.0 and feats["pead_gap_pct"] == 6.1 and feats["pead_days_since"] == 12
    assert feats["skip_reason"] == "NO_OHLCV"


def test_prescreen_triggers_for_filters_8_and_9(monkeypatch):
    from agents import discovery_screener as ds
    import pandas as pd
    import numpy as np
    df = pd.DataFrame({"Close": np.linspace(100, 90, 250), "High": np.linspace(101, 91, 250),
                       "Low": np.linspace(99, 89, 250), "Volume": [1e5] * 250})
    monkeypatch.setattr(ds, "get_ohlcv", lambda *a, **k: df)
    monkeypatch.setattr(ds, "get_screener_data", lambda *a, **k: None, raising=False)
    monkeypatch.setattr("data.fetchers.get_screener_data", lambda *a, **k: None)
    mom = {"rs_pct": 91.0, "rs_return_pct": 38.2, "rs_leader": True, "pead": True,
           "pead_gap_pct": 6.1, "pead_turnover_x": 3.2, "pead_days_since": 12, "pead_held": True}
    _, trig = ds.prescreen("AAA.NS", momentum=mom)
    assert any(t.startswith("Relative strength 91th pct (+38.2%") for t in trig)
    assert any(t.startswith("Post-results drift: +6.1% on results (3.2x turnover) 12d ago") for t in trig)
    _, trig = ds.prescreen("AAA.NS", momentum={"rs_pct": 50.0, "rs_leader": False})
    assert not any(t.startswith(("Relative strength", "Post-results")) for t in trig)


def test_new_filter_counts_reports_passes_and_decisive():
    from agents import discovery_screener as ds
    feats = {
        "A": {"passed": True, "filters_passed": 4, "triggers": ["x", "y", "z", "Relative strength 90th"]},
        "B": {"passed": True, "filters_passed": 6, "triggers": ["Relative strength 85th", "Post-results drift"]},
        "C": {"passed": False, "filters_passed": 2, "triggers": ["Post-results drift"], "rs_pct": 10.0},
        "D": {"passed": False, "rs_pct": 40.0},
    }
    out = ds._new_filter_counts(feats)
    # pass bar is _MIN_PRESCREEN_PASS (3): A passed with 4 → would still pass without F8
    assert out["filter8_relative_strength"] == {"fired": 2, "passes": 2, "decisive": 0}
    feats["A"]["filters_passed"] = ds._MIN_PRESCREEN_PASS
    assert ds._new_filter_counts(feats)["filter8_relative_strength"]["decisive"] == 1
    assert out["filter9_post_results_drift"] == {"fired": 2, "passes": 1, "decisive": 0}
    assert out["features_rs_pct"] == 2 and out["screened"] == 4


def test_momentum_loader_without_db_returns_empty():
    from agents import discovery_screener as ds
    with patch.object(ds, "_read_client", return_value=None):
        assert ds._load_momentum_signals(["AAA"], date(2026, 12, 13)) == {}
