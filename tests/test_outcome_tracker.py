"""
tests/test_outcome_tracker.py
Unit tests for agents/outcome_tracker.py

Uses unittest.mock to patch yfinance and Supabase — no real network calls.
Run:
    python -m pytest tests/test_outcome_tracker.py -v
"""

from __future__ import annotations

import sys
from datetime import date, timedelta
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

# ── project root on path ──────────────────────────────────────────────────────
_ROOT = Path(__file__).resolve().parent.parent
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from agents import outcome_tracker as ot
from agents.outcome_tracker import (
    _classify_outcome,
    _resolve_yf_symbol,
    run_outcome_tracking,
    seed_pending_outcome,
)
from tests.fake_postgrest import FakeClient


@pytest.fixture(autouse=True)
def splits(monkeypatch):
    """No live split lookups: {symbol: factor}, default 1.0, None = lookup failed (WP-034)."""
    table: dict = {}
    monkeypatch.setattr(ot.corporate_actions, "prefetch", lambda entries: None)
    monkeypatch.setattr(ot.corporate_actions, "factor", lambda sym, d, entry: table.get(sym, 1.0))
    return table


# =============================================================================
# Unit tests — outcome classification
# =============================================================================

class TestClassifyOutcome:
    """Tests for _classify_outcome()."""

    def test_buy_hit_positive_alpha_and_return(self):
        assert _classify_outcome("BUY", abs_return=0.20, alpha=0.10) == "HIT"

    def test_buy_miss_large_loss(self):
        assert _classify_outcome("BUY", abs_return=-0.15, alpha=-0.20) == "MISS"

    def test_buy_partial_small_negative(self):
        assert _classify_outcome("BUY", abs_return=-0.03, alpha=-0.01) == "PARTIAL"

    def test_buy_partial_positive_return_negative_alpha(self):
        # Positive return but underperformed NIFTY — not a clean HIT
        assert _classify_outcome("BUY", abs_return=0.05, alpha=-0.05) == "PARTIAL"

    def test_hold_hit(self):
        assert _classify_outcome("HOLD", abs_return=0.08, alpha=0.03) == "HIT"

    def test_sell_hit_stock_fell(self):
        assert _classify_outcome("SELL", abs_return=-0.10, alpha=-0.08) == "HIT"

    def test_sell_miss_stock_rose(self):
        assert _classify_outcome("SELL", abs_return=0.15, alpha=0.10) == "MISS"

    def test_avoid_hit_stock_fell(self):
        assert _classify_outcome("AVOID", abs_return=-0.08, alpha=-0.05) == "HIT"

    def test_avoid_miss_stock_rose_strongly(self):
        assert _classify_outcome("AVOID", abs_return=0.20, alpha=0.15) == "MISS"

    def test_avoid_partial(self):
        assert _classify_outcome("AVOID", abs_return=0.03, alpha=0.01) == "PARTIAL"


# =============================================================================
# Unit tests — symbol resolver
# =============================================================================

class TestResolveYfSymbol:

    def test_plain_symbol(self):
        assert _resolve_yf_symbol("RELIANCE") == "RELIANCE.NS"

    def test_already_has_ns(self):
        assert _resolve_yf_symbol("RELIANCE.NS") == "RELIANCE.NS"

    def test_already_has_bo(self):
        assert _resolve_yf_symbol("500325.BO") == "500325.BO"

    def test_index_symbol(self):
        assert _resolve_yf_symbol("^NSEI") == "^NSEI"


# =============================================================================
# Integration tests — run_outcome_tracking() with mocked dependencies
# =============================================================================

def _make_mock_row(
    rec_id: str = "test-rec-id",
    symbol: str = "RELIANCE",
    action: str = "BUY",
    entry_price: float = 2800.0,
    nifty_entry: float = 22000.0,
    rec_date: date = None,
    outcome_t90: str = "PENDING",
    outcome_t180: str = "PENDING",
    outcome_t365: str = "PENDING",
) -> dict:
    if rec_date is None:
        rec_date = date.today() - timedelta(days=95)
    return {
        "id":           "outcome-row-id",
        "rec_id":       rec_id,
        "symbol":       symbol,
        "action":       action,
        "entry_price":  entry_price,
        "nifty_entry":  nifty_entry,
        "rec_date":     str(rec_date),
        "outcome_t90":  outcome_t90,
        "outcome_t180": outcome_t180,
        "outcome_t365": outcome_t365,
    }


class TestRunOutcomeTracking:

    @patch("agents.outcome_tracker._supabase")
    @patch("agents.outcome_tracker._fetch_price_on_date")
    def test_buy_hit_resolved_at_90d(self, mock_price, mock_sb):
        """A BUY rec 95 days old should be resolved at t90."""
        mock_sb.return_value = FakeClient({"recommendation_outcomes": [_make_mock_row(action="BUY", entry_price=2800.0, nifty_entry=22000.0)]})

        # Stock gained 20%, NIFTY gained 10% → alpha = +10%
        def price_side_effect(symbol, target_date, window=4):
            if symbol == "^NSEI":
                return 24200.0  # nifty +10%
            return 3360.0       # stock +20%

        mock_price.side_effect = price_side_effect

        result = run_outcome_tracking(dry_run=False)

        assert result["tracked"] >= 1
        assert result["hits"] >= 1
        assert result["avg_alpha_90d"] is not None
        assert result["avg_alpha_90d"] > 0

    @patch("agents.outcome_tracker._supabase")
    @patch("agents.outcome_tracker._fetch_price_on_date")
    def test_buy_miss_resolved_at_90d(self, mock_price, mock_sb):
        """A BUY rec that lost >10% should be MISS."""
        mock_sb.return_value = FakeClient({"recommendation_outcomes": [_make_mock_row(action="BUY", entry_price=2800.0, nifty_entry=22000.0)]})

        def price_side_effect(symbol, target_date, window=4):
            if symbol == "^NSEI":
                return 22200.0  # nifty +0.9%
            return 2380.0       # stock -15%

        mock_price.side_effect = price_side_effect

        result = run_outcome_tracking(dry_run=False)

        assert result["misses"] >= 1

    @patch("agents.outcome_tracker._supabase")
    @patch("agents.outcome_tracker._fetch_price_on_date")
    def test_horizon_not_yet_reached_is_skipped(self, mock_price, mock_sb):
        """A rec only 30 days old should not be evaluated at t90."""
        # rec_date = 30 days ago — too early for t90
        row = _make_mock_row(rec_date=date.today() - timedelta(days=30))
        mock_sb.return_value = FakeClient({"recommendation_outcomes": [row]})

        mock_price.return_value = 3000.0

        result = run_outcome_tracking(dry_run=False)

        assert result["tracked"] == 0
        mock_price.assert_not_called()

    @patch("agents.outcome_tracker._supabase")
    def test_empty_table_returns_zero_stats(self, mock_sb):
        """Empty recommendation_outcomes table — no work done."""
        mock_sb.return_value = FakeClient({"recommendation_outcomes": []})

        result = run_outcome_tracking(dry_run=False)

        assert result["tracked"] == 0
        assert result["updated"] == 0
        assert result["avg_alpha_90d"] is None

    @patch("agents.outcome_tracker._supabase")
    @patch("agents.outcome_tracker._fetch_price_on_date")
    def test_dry_run_does_not_write_to_db(self, mock_price, mock_sb):
        """Dry run should not call client.update()."""
        mock_sb.return_value = FakeClient({"recommendation_outcomes": [_make_mock_row()]})
        mock_price.return_value = 3000.0

        run_outcome_tracking(dry_run=True)

        assert mock_sb.return_value.writes == []

    @patch("agents.outcome_tracker._supabase")
    @patch("agents.outcome_tracker._fetch_price_on_date")
    def test_already_resolved_outcome_not_overwritten(self, mock_price, mock_sb):
        """A row where outcome_t90 is already HIT should not be re-evaluated."""
        row = _make_mock_row(outcome_t90="HIT")
        mock_sb.return_value = FakeClient({"recommendation_outcomes": [row]})

        mock_price.return_value = 3000.0

        result = run_outcome_tracking(dry_run=False)

        # t90 already resolved — should not re-evaluate t90
        assert result["hits"] == 0   # no new hits in this run
        # price should not have been fetched for t90 (already resolved)
        # May still be fetched for t180 / t365 if those horizons are reached


# =============================================================================
# Unit test — seed_pending_outcome
# =============================================================================

class TestSeedPendingOutcome:

    @patch("agents.outcome_tracker._fetch_price_on_date")
    def test_seed_creates_row(self, mock_price):
        """seed_pending_outcome should insert a row with PENDING outcomes."""
        mock_price.return_value = 22000.0  # mocked nifty entry

        mock_client = MagicMock()
        mock_client.table.return_value.insert.return_value.execute.return_value.data = [{}]

        result = seed_pending_outcome(
            client          = mock_client,
            rec_id          = "test-rec-123",
            symbol          = "HDFC",
            action          = "BUY",
            entry_price     = 1650.0,
            rec_date        = date.today(),
            composite_score = 72.5,
        )
        assert result is True
        mock_client.table.assert_called_once_with("recommendation_outcomes")

    @patch("agents.outcome_tracker._fetch_price_on_date")
    def test_seed_handles_exception_gracefully(self, mock_price):
        """seed_pending_outcome should return False on DB error, not raise."""
        mock_price.return_value = 22000.0

        mock_client = MagicMock()
        mock_client.table.return_value.insert.return_value.execute.side_effect = Exception("DB down")

        result = seed_pending_outcome(
            client      = mock_client,
            rec_id      = "x",
            symbol      = "BADSTOCK",
            action      = "BUY",
            entry_price = 100.0,
            rec_date    = date.today(),
        )
        assert result is False


class TestSeedPendingOutcomeStoresScores:
    """WP-004: the inserted row carries composite_score and validation_kappa."""

    @patch("agents.outcome_tracker._fetch_price_on_date", return_value=22000.0)
    def test_row_has_score_and_kappa(self, _mock_price):
        mock_client = MagicMock()
        seed_pending_outcome(
            client=mock_client, rec_id="r", symbol="TITAN", action="HOLD",
            entry_price=3025.0, rec_date=date.today(),
            composite_score=63.4, validation_kappa=0.519,
        )
        row = mock_client.table.return_value.insert.call_args.args[0]
        assert row["composite_score"] == 63.4
        assert row["validation_kappa"] == 0.519


# ─────────────────────────────────────────────────────────────────────────────
# WP-034: returns on a split-adjusted entry
# ─────────────────────────────────────────────────────────────────────────────

class TestSplitAdjustedOutcomes:
    """Entry stored at 2800, 2-for-1 split later, adjusted price flat at 1400."""

    def _run(self, job, monkeypatch, row, stock=1400.0, nifty=22000.0):
        client = FakeClient({"recommendation_outcomes": [row]})
        prices = {"^NSEI": nifty, "RELIANCE.NS": stock}
        monkeypatch.setattr(ot, "_supabase", lambda: client)
        monkeypatch.setattr(ot, "_fetch_price_on_date", lambda s, d, window=4: prices[s])
        monkeypatch.setattr(ot, "_batch_current_prices", lambda syms: prices)
        result = job(dry_run=False)
        return result, [values for _op, _table, values, _ids in client.writes]

    def test_t90_flat_split_is_zero_not_minus_fifty(self, monkeypatch, splits):
        splits["RELIANCE.NS"] = 2.0
        result, (w,) = self._run(run_outcome_tracking, monkeypatch, _make_mock_row())
        assert w["alpha_t90"] == 0.0 and w["outcome_t90"] == "PARTIAL"
        assert w["price_t90"] == 1400.0
        assert "entry_price" not in w                     # the stored entry is never rewritten
        assert result["misses"] == 0 and result["split_lookup_failed"] == 0

    def test_nifty_is_not_adjusted_and_alpha_is_a_fraction(self, monkeypatch, splits):
        splits["RELIANCE.NS"] = 2.0
        _, (w,) = self._run(run_outcome_tracking, monkeypatch, _make_mock_row(),
                            stock=1680.0, nifty=24200.0)
        assert w["alpha_t90"] == pytest.approx(0.10)      # +20% vs +10%

    def test_t90_stays_pending_when_the_lookup_fails(self, monkeypatch, splits):
        splits["RELIANCE.NS"] = None
        result, writes = self._run(run_outcome_tracking, monkeypatch, _make_mock_row())
        assert writes == []
        assert result["split_lookup_failed"] == 1 and result["updated"] == 0
        assert "split adjustment unknown" in result["errors"][0]

    def test_poller_live_and_t30_flat_split_is_zero(self, monkeypatch, splits):
        splits["RELIANCE.NS"] = 2.0
        row = _make_mock_row(rec_date=date.today() - timedelta(days=40))
        result, (w,) = self._run(ot.run_forward_polling, monkeypatch, row)
        assert w["return_live"] == w["alpha_live"] == w["alpha_t30"] == 0.0
        assert w["outcome_t30"] == "PARTIAL" and "entry_price" not in w
        assert result["live_updated"] == result["t30_resolved"] == 1

    def test_poller_writes_nothing_when_the_lookup_fails(self, monkeypatch, splits):
        splits["RELIANCE.NS"] = None
        row = _make_mock_row(rec_date=date.today() - timedelta(days=40))
        result, writes = self._run(ot.run_forward_polling, monkeypatch, row)
        assert writes == []
        assert result["polled"] == 1 and result["split_lookup_failed"] == 1
        assert result["live_updated"] == result["t30_resolved"] == 0

    def test_poller_prefetches_from_the_earliest_call(self, monkeypatch, splits):
        seen = []
        monkeypatch.setattr(ot.corporate_actions, "prefetch", seen.append)
        d = date.today() - timedelta(days=40)
        self._run(ot.run_forward_polling, monkeypatch, _make_mock_row(rec_date=d))
        assert seen == [{"RELIANCE.NS": d}]


def test_retired_code_measures_from_the_real_price_and_keeps_the_stored_entry(monkeypatch, splits):
    """WP-040: entries stored under a dead code are its last price, repeated."""
    row = {**_make_mock_row(symbol="522275.BO", entry_price=200.0), "outcome_t30": "PENDING"}
    for job in (run_outcome_tracking, ot.run_forward_polling):
        client = FakeClient({"recommendation_outcomes": [row]})
        monkeypatch.setattr(ot, "_supabase", lambda: client)
        monkeypatch.setattr(ot, "_fetch_price_on_date",
                            lambda s, d, window=4: 100.0 if s == "GVT&D.NS" else 22000.0)
        monkeypatch.setattr(ot, "_batch_current_prices",
                            lambda syms: {"GVT&D.NS": 100.0, ot.NIFTY_SYMBOL: 22000.0})
        job()
        writes = [values for _op, _table, values, _ids in client.writes]
        assert writes and not any("entry_price" in w for w in writes)
        w = writes[-1]
        got = w.get("price_t90", w.get("price_live"))
        assert got == 100.0
        nifty_ret = 22000.0 / row["nifty_entry"] - 1
        assert w.get("alpha_t90", w.get("alpha_live")) == pytest.approx(-nifty_ret, abs=1e-5)


def test_retired_code_without_a_price_stays_unresolved(monkeypatch):
    monkeypatch.setattr(ot, "_fetch_price_on_date", lambda *a, **k: None)
    assert ot._entry_for_returns("522275.BO", "GVT&D.NS", date(2026, 12, 1), 200.0) is None
    assert ot._entry_for_returns("TCS.NS", "TCS.NS", date(2026, 12, 1), 200.0) == 200.0


# ─────────────────────────────────────────────────────────────────────────────
# WP-032: reads past the 1,000-row cap, and nothing written on a partial read
# ─────────────────────────────────────────────────────────────────────────────

OUTCOMES = "recommendation_outcomes"


def _rows(n, **kw):
    """n calls with different entry prices, so each needs its own update."""
    return [{**_make_mock_row(rec_id=f"r{i}", entry_price=1000.0 + i, **kw), "id": f"{i:06d}"}
            for i in range(n)]


def _wire(monkeypatch, client, price=1500.0):
    """No network; returns the list of (symbol, date) price lookups."""
    calls = []

    def fetch(sym, d, window=4):
        calls.append((sym, d))
        return 22000.0 if sym == ot.NIFTY_SYMBOL else price
    monkeypatch.setattr(ot, "_supabase", lambda: client)
    monkeypatch.setattr(ot, "_fetch_price_on_date", fetch)
    monkeypatch.setattr(ot, "_batch_current_prices",
                        lambda syms: {s: 22000.0 if s == ot.NIFTY_SYMBOL else price for s in syms})
    return calls


def test_tracker_resolves_every_row_past_the_cap(monkeypatch):
    client = FakeClient({OUTCOMES: _rows(2500)})
    calls = _wire(monkeypatch, client)
    result = run_outcome_tracking(dry_run=False)
    assert result["tracked"] == result["updated"] == 2500 and result["errors"] == []
    assert not [r for r in client.tables[OUTCOMES] if r["outcome_t90"] == "PENDING"]
    assert len(calls) == 2              # one stock price, one Nifty price for the shared date


def test_poller_updates_every_pending_row_past_the_cap(monkeypatch):
    rows = _rows(2500, rec_date=date.today() - timedelta(days=40))
    client = FakeClient({OUTCOMES: rows + [{**_make_mock_row(outcome_t90="HIT"), "id": "x"}]})
    calls = _wire(monkeypatch, client)
    result = ot.run_forward_polling(dry_run=False)
    assert result["polled"] == result["live_updated"] == result["t30_resolved"] == 2500
    *pending, resolved = client.tables[OUTCOMES]
    assert all(r["price_live"] == 1500.0 and r["outcome_t30"] for r in pending)
    assert "price_live" not in resolved
    assert len(calls) == 2


@pytest.mark.parametrize("job", [run_outcome_tracking, ot.run_forward_polling])
def test_a_failed_page_writes_nothing(monkeypatch, job):
    client = FakeClient({OUTCOMES: _rows(2500)})
    client.fail[OUTCOMES] = 2
    _wire(monkeypatch, client)
    result = job(dry_run=False)
    assert client.writes == [] and "connection reset" in result["errors"][0]


def test_poller_writes_copies_of_a_call_in_one_request(monkeypatch):
    """22 copies used to be 22 updates and 44 price lookups."""
    row = {**_make_mock_row(rec_date=date.today() - timedelta(days=40)), "entry_price": None}
    client = FakeClient({OUTCOMES: [{**row, "id": f"{i:03d}"} for i in range(22)]})
    calls = _wire(monkeypatch, client)
    result = ot.run_forward_polling(dry_run=False)
    assert result["live_updated"] == 22
    backfill, live = client.writes
    assert backfill[2] == {"entry_price": 1500.0} and len(backfill[3]) == 22
    assert live[2]["return_live"] == 0.0 and len(live[3]) == 22
    assert len(calls) == 3              # entry date, t+30, Nifty at t+30


def test_poller_splits_large_writes_and_counts_only_what_was_written(monkeypatch):
    row = _make_mock_row(rec_date=date.today() - timedelta(days=5))
    client = FakeClient({OUTCOMES: [{**row, "id": f"{i:03d}"} for i in range(250)]})
    _wire(monkeypatch, client)
    assert ot.run_forward_polling(dry_run=False)["live_updated"] == 250
    assert [len(ids) for *_, ids in client.writes] == [100, 100, 50]

    client.fail_writes = True
    result = ot.run_forward_polling(dry_run=False)
    assert result["live_updated"] == 0 and len(result["errors"]) == 3
    assert "update of 100 rows failed" in result["errors"][0]


def test_readers_behind_the_dashboard_see_every_row(monkeypatch):
    votes = {"technical": {"signal": "BUY", "score": 60}}
    extra = {"agent_signals": votes, "alpha_t90": 0.01, "alpha_live": 0.02, "return_live": 0.02,
             "days_live": 95}
    client = FakeClient({OUTCOMES: [{**r, **extra} for r in _rows(1500, outcome_t90="HIT")]
                         + [{**r, **extra, "id": f"p{i:05d}"} for i, r in enumerate(_rows(1200))]})
    monkeypatch.setattr(ot, "_supabase", lambda: client)
    assert ot.run_attribution_analysis()[0]["signal_count"] == 1500       # resolved only
    assert ot.run_live_attribution()[0]["signal_count"] == 2700
    summary = ot.get_live_performance_summary()
    assert (summary["total_open"], summary["total_resolved"]) == (1200, 1500)


def test_scorecard_counts_every_row(monkeypatch, capsys):
    monkeypatch.setattr(ot, "_supabase", lambda: FakeClient({OUTCOMES: _rows(2500)}))
    ot._print_accuracy_report()
    assert "Total tracked recommendations: 2500" in capsys.readouterr().out
