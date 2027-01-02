"""
tests/test_paper_portfolio.py — Unit tests for Paper Portfolio (P5-B)
"""
import pytest
from datetime import date, timedelta
from unittest.mock import MagicMock, patch


# ─── Import helpers ──────────────────────────────────────────────────────────

from agents.paper_portfolio import (
    _get_allocation_inr,
    _entry_price_from_rec,
    _is_stoploss_hit,
    _is_target_hit,
    _is_horizon_reached,
    _safe_float,
    DEFAULT_ALLOCATION_INR,
    DEFAULT_STOPLOSS_PCT,
    DEFAULT_TARGET_PCT,
    HORIZON_DAYS,
)
from tests.fake_postgrest import FakeClient


# ─── _get_allocation_inr ─────────────────────────────────────────────────────

class TestGetAllocationInr:
    def test_full_tier(self):
        assert _get_allocation_inr("Full position (5%)") == 10_000

    def test_half_tier(self):
        assert _get_allocation_inr("Half position (2.5%)") == 5_000

    def test_quarter_tier(self):
        assert _get_allocation_inr("Quarter position (1.25%)") == 2_500

    def test_avoid_tier(self):
        assert _get_allocation_inr("Avoid (0%)") == 0

    def test_case_insensitive(self):
        assert _get_allocation_inr("FULL POSITION (5%)") == 10_000
        assert _get_allocation_inr("half position") == 5_000

    def test_none_returns_default(self):
        assert _get_allocation_inr(None) == DEFAULT_ALLOCATION_INR

    def test_empty_returns_default(self):
        assert _get_allocation_inr("") == DEFAULT_ALLOCATION_INR

    def test_unknown_returns_default(self):
        assert _get_allocation_inr("custom sizing") == DEFAULT_ALLOCATION_INR


# ─── _entry_price_from_rec ───────────────────────────────────────────────────

class TestEntryPriceFromRec:
    def test_midpoint_when_both_present(self):
        rec = {"entry_low": 1000, "entry_high": 1100}
        assert _entry_price_from_rec(rec) == pytest.approx(1050.0)

    def test_uses_entry_low_alone(self):
        rec = {"entry_low": 950}
        assert _entry_price_from_rec(rec) == pytest.approx(950.0)

    def test_uses_entry_high_alone(self):
        rec = {"entry_high": 1200}
        assert _entry_price_from_rec(rec) == pytest.approx(1200.0)

    def test_falls_back_to_metadata_price(self):
        rec = {"metadata": {"price": 777.5}}
        assert _entry_price_from_rec(rec) == pytest.approx(777.5)

    def test_returns_none_when_no_price(self):
        rec = {}
        assert _entry_price_from_rec(rec) is None

    def test_returns_none_when_metadata_no_price(self):
        rec = {"metadata": {"volume": 100}}
        assert _entry_price_from_rec(rec) is None

    def test_string_prices_convert(self):
        rec = {"entry_low": "500", "entry_high": "600"}
        assert _entry_price_from_rec(rec) == pytest.approx(550.0)


# ─── _is_stoploss_hit ────────────────────────────────────────────────────────

class TestIsStoplossHit:
    def test_hit_when_below_stoploss_price(self):
        assert _is_stoploss_hit(current=800, entry=1000, stoploss_price=850) is True

    def test_not_hit_when_above_stoploss_price(self):
        assert _is_stoploss_hit(current=900, entry=1000, stoploss_price=850) is False

    def test_exactly_at_stoploss_is_hit(self):
        assert _is_stoploss_hit(current=850, entry=1000, stoploss_price=850) is True

    def test_default_15pct_stoploss_when_no_price(self):
        entry = 1000
        # 15% below = 850
        assert _is_stoploss_hit(current=849, entry=entry, stoploss_price=None) is True
        assert _is_stoploss_hit(current=851, entry=entry, stoploss_price=None) is False

    def test_default_stoploss_pct_constant(self):
        entry = 2000
        threshold = entry * (1 - DEFAULT_STOPLOSS_PCT)
        assert _is_stoploss_hit(threshold - 1, entry, None) is True
        assert _is_stoploss_hit(threshold + 1, entry, None) is False


# ─── _is_target_hit ──────────────────────────────────────────────────────────

class TestIsTargetHit:
    def test_hit_when_above_target_price(self):
        assert _is_target_hit(current=1500, entry=1000, target_price=1400) is True

    def test_not_hit_when_below_target_price(self):
        assert _is_target_hit(current=1300, entry=1000, target_price=1400) is False

    def test_exactly_at_target_is_hit(self):
        assert _is_target_hit(current=1400, entry=1000, target_price=1400) is True

    def test_default_40pct_target_when_no_price(self):
        entry = 1000
        # 40% above = 1400
        assert _is_target_hit(current=1401, entry=entry, target_price=None) is True
        assert _is_target_hit(current=1399, entry=entry, target_price=None) is False

    def test_default_target_pct_constant(self):
        entry = 500
        threshold = entry * (1 + DEFAULT_TARGET_PCT)
        assert _is_target_hit(threshold + 1, entry, None) is True
        assert _is_target_hit(threshold - 1, entry, None) is False


# ─── _is_horizon_reached ─────────────────────────────────────────────────────

class TestIsHorizonReached:
    def test_not_reached_before_horizon(self):
        entry = date.today() - timedelta(days=HORIZON_DAYS - 10)
        assert _is_horizon_reached(entry) is False

    def test_reached_on_horizon_date(self):
        entry = date.today() - timedelta(days=HORIZON_DAYS)
        assert _is_horizon_reached(entry) is True

    def test_reached_after_horizon(self):
        entry = date.today() - timedelta(days=HORIZON_DAYS + 20)
        assert _is_horizon_reached(entry) is True

    def test_not_reached_today_entry(self):
        assert _is_horizon_reached(date.today()) is False

    def test_custom_today(self):
        entry = date(2025, 1, 1)
        today = date(2025, 4, 3)  # 91 days later
        assert _is_horizon_reached(entry, today) is True

    def test_custom_today_not_reached(self):
        entry = date(2025, 1, 1)
        today = date(2025, 2, 1)  # 31 days later
        assert _is_horizon_reached(entry, today) is False


# ─── _safe_float ─────────────────────────────────────────────────────────────

class TestSafeFloat:
    def test_normal_value(self):
        assert _safe_float(123.45) == pytest.approx(123.45)

    def test_string_value(self):
        assert _safe_float("99.9") == pytest.approx(99.9)

    def test_none_returns_none(self):
        assert _safe_float(None) is None

    def test_nan_returns_none(self):
        import math
        assert _safe_float(math.nan) is None

    def test_inf_returns_none(self):
        import math
        assert _safe_float(math.inf) is None

    def test_non_numeric_returns_none(self):
        assert _safe_float("not_a_number") is None


# ─── Exit condition integration ──────────────────────────────────────────────

class TestExitConditions:
    """Integration: verify exit logic is mutually exclusive for a normal position."""

    def setup_method(self):
        self.entry    = 1000.0
        self.stoploss = 850.0
        self.target   = 1400.0
        self.today    = date.today()
        self.entry_date = self.today - timedelta(days=30)   # 30 days in

    def _check(self, current):
        sl = _is_stoploss_hit(current, self.entry, self.stoploss)
        tgt = _is_target_hit(current, self.entry, self.target)
        hor = _is_horizon_reached(self.entry_date, self.today)
        return sl, tgt, hor

    def test_no_exit_triggered_at_normal_price(self):
        sl, tgt, hor = self._check(1050)
        assert not sl
        assert not tgt
        assert not hor

    def test_stoploss_triggered(self):
        sl, tgt, hor = self._check(840)
        assert sl
        assert not tgt

    def test_target_triggered(self):
        sl, tgt, hor = self._check(1450)
        assert not sl
        assert tgt

    def test_horizon_triggered(self):
        entry_date = self.today - timedelta(days=HORIZON_DAYS + 1)
        hor = _is_horizon_reached(entry_date, self.today)
        assert hor


# ─── open_new_positions (mocked DB) ──────────────────────────────────────────

class TestOpenNewPositions:

    def _make_rec(self, rec_id="rec1", symbol="RELIANCE", action="BUY",
                   entry_low=2500, entry_high=2600,
                   position_label="Half position (2.5%)",
                   age=0):
        return {
            "id": rec_id, "symbol": symbol, "action": action,
            "entry_low": entry_low, "entry_high": entry_high,
            "position_label": position_label,
            "created_at": f"{date.today() - timedelta(days=age)}T01:35:00+00:00",
            "stoploss": 2200.0, "target": 3200.0,
            "metadata": {},
        }

    def _open(self, client, **kw):
        from agents.paper_portfolio import open_new_positions
        with patch("agents.paper_portfolio._fetch_price_on_date", return_value=25000.0):
            return open_new_positions(client, **{"dry_run": False, **kw})

    def test_dry_run_does_not_call_insert(self):
        client = _book([self._make_rec()])
        assert self._open(client, dry_run=True)["opened"] == 1
        assert client.writes == []

    def test_skips_avoid_tier(self):
        result = self._open(_book([self._make_rec(position_label="Avoid (0%)")]))
        assert (result["opened"], result["skipped"]) == (0, 1)

    def test_skips_already_tracked_rec(self):
        result = self._open(_book([self._make_rec(rec_id="a")], [{"rec_id": "a", "status": "CLOSED"}]))
        assert (result["opened"], result["skipped"]) == (0, 1)

    # WP-032: complete reads, and no position for an old call

    def test_existing_positions_past_the_cap_are_seen(self):
        recs = [self._make_rec(rec_id=f"r{i}", symbol=f"S{i}") for i in range(1500)]
        have = [{"rec_id": r["id"], "symbol": r["symbol"], "status": "CLOSED"} for r in recs]
        assert self._open(_book(recs, have))["opened"] == 0
        assert self._open(_book(recs, have[:-3]))["opened"] == 3

    @pytest.mark.parametrize("table,nth", [("recommendations", 2), ("paper_portfolio_positions", 1),
                                           ("paper_portfolio_positions", 2)])
    def test_a_failed_read_opens_nothing(self, table, nth):
        recs = [self._make_rec(rec_id=f"r{i}", symbol=f"S{i}") for i in range(1500)]
        client = _book(recs, [{"rec_id": r["id"], "status": "CLOSED"} for r in recs[:-5]])
        client.fail[table] = nth
        result = self._open(client)
        assert client.writes == [] and result["opened"] == 0
        assert "connection reset" in result["errors"][0]

    def test_only_recent_recs_are_opened(self):
        from agents.paper_portfolio import MAX_ENTRY_AGE_DAYS
        recs = [self._make_rec(rec_id=f"d{age}", symbol=f"S{age}", age=age)
                for age in (0, 1, MAX_ENTRY_AGE_DAYS, MAX_ENTRY_AGE_DAYS + 1, 20, 89, 200)]
        client = _book(recs)
        assert self._open(client)["opened"] == 3
        assert {w[2]["rec_id"] for w in client.writes} == {"d0", "d1", f"d{MAX_ENTRY_AGE_DAYS}"}
        assert self._open(client, backfill=True)["opened"] == 4      # CLI --backfill: any age

    def test_old_call_is_not_reopened_when_the_stock_leaves_the_book(self):
        """A second call was skipped while the first was open; the first then closed."""
        client = _book([self._make_rec(rec_id="second", age=40)],
                       [{"rec_id": "first", "symbol": "RELIANCE", "status": "CLOSED"}])
        assert self._open(client)["opened"] == 0

    def test_the_oldest_recent_call_wins_the_symbol(self):
        # ids in the opposite order to the dates: pages come back in id order
        client = _book([self._make_rec(rec_id="a", age=1), self._make_rec(rec_id="b", age=3)])
        assert self._open(client)["opened"] == 1
        assert client.writes[0][2]["rec_id"] == "b"


def _book(recs, positions=()):
    return FakeClient({"recommendations": recs, "paper_portfolio_positions": list(positions)})


# ─── P5-A: compute_agent_attribution ─────────────────────────────────────────

class TestComputeAgentAttribution:

    def test_empty_rows_returns_empty(self):
        from agents.outcome_tracker import compute_agent_attribution
        assert compute_agent_attribution([]) == []

    def test_pending_rows_excluded(self):
        from agents.outcome_tracker import compute_agent_attribution
        rows = [{
            "outcome_t90": "PENDING",
            "alpha_t90": None,
            "agent_signals": {"technical": {"signal": "BULLISH", "score": 70}},
        }]
        assert compute_agent_attribution(rows) == []

    def test_basic_attribution_computed(self):
        from agents.outcome_tracker import compute_agent_attribution
        rows = [
            {
                "outcome_t90": "HIT",
                "alpha_t90": 0.05,
                "agent_signals": {
                    "technical":  {"signal": "BULLISH", "score": 72},
                    "fundamental":{"signal": "NEUTRAL",  "score": 55},
                },
            },
            {
                "outcome_t90": "HIT",
                "alpha_t90": 0.03,
                "agent_signals": {
                    "technical":  {"signal": "BULLISH", "score": 68},
                    "fundamental":{"signal": "BULLISH",  "score": 62},
                },
            },
            {
                "outcome_t90": "MISS",
                "alpha_t90": -0.08,
                "agent_signals": {
                    "technical":  {"signal": "BULLISH", "score": 55},
                    "fundamental":{"signal": "NEUTRAL",  "score": 48},
                },
            },
        ]
        result = compute_agent_attribution(rows)
        assert len(result) > 0

        agents_dict = {a["agent_name"]: a for a in result}

        # Technical: voted BULLISH 3 times, HIT 2 → hit_rate = 66.7%
        tech = agents_dict["technical"]
        assert tech["bullish_count"] == 3
        assert tech["signal_count"] == 3
        assert tech["hit_rate_90d"] == pytest.approx(66.7, abs=0.2)

        # Fundamental: voted BULLISH 1 time, HIT 1 → hit_rate = 100%
        fund = agents_dict["fundamental"]
        assert fund["bullish_count"] == 1

    def test_sorted_by_contribution_score(self):
        from agents.outcome_tracker import compute_agent_attribution
        rows = [
            {
                "outcome_t90": "HIT",
                "alpha_t90": 0.10,
                "agent_signals": {
                    "good_agent": {"signal": "BULLISH", "score": 80},
                    "bad_agent":  {"signal": "BULLISH", "score": 30},
                },
            },
            {
                "outcome_t90": "MISS",
                "alpha_t90": -0.12,
                "agent_signals": {
                    "good_agent": {"signal": "NEUTRAL",  "score": 50},
                    "bad_agent":  {"signal": "BULLISH",  "score": 30},
                },
            },
        ]
        result = compute_agent_attribution(rows)
        # good_agent had 1 BULLISH vote and it was a HIT (100% hit rate)
        # bad_agent had 2 BULLISH votes, 1 HIT + 1 MISS (50% hit rate)
        agents_dict = {a["agent_name"]: a for a in result}
        assert agents_dict["good_agent"]["hit_rate_90d"] == pytest.approx(100.0)
        assert agents_dict["bad_agent"]["hit_rate_90d"] == pytest.approx(50.0)
        # Good agent should rank higher (first in sorted list)
        assert result[0]["agent_name"] == "good_agent"

    def test_non_bullish_signals_not_counted_in_bullish(self):
        from agents.outcome_tracker import compute_agent_attribution
        rows = [
            {
                "outcome_t90": "HIT",
                "alpha_t90": 0.05,
                "agent_signals": {
                    "technical": {"signal": "BEARISH", "score": 40},
                },
            },
        ]
        result = compute_agent_attribution(rows)
        if result:
            tech = next((a for a in result if a["agent_name"] == "technical"), None)
            if tech:
                assert tech["bullish_count"] == 0


# ── compute_pnl_metrics (2026-11-12) ─────────────────────────────────────────
# total_pnl_pct used to be UNREALISED P&L / open capital, so it left out every
# realised loss (+5.42% displayed while total P&L was −₹31,899).
from agents.paper_portfolio import compute_pnl_metrics  # noqa: E402


def _pos(status, cost, pnl, entry="2026-06-01", exit_=None, n0=20000.0, n1=None):
    p = {"status": status, "entry_price": cost / 10, "quantity": 10, "entry_date": entry,
         "nifty_entry": n0}
    if status == "OPEN":
        p["unrealized_pnl"] = pnl
    else:
        p.update(realized_pnl=pnl, exit_date=exit_, nifty_exit=n1)
    return p


def test_total_pnl_includes_realised_losses():
    positions = [
        _pos("CLOSED", 10_000, -3_000, exit_="2026-08-01", n1=20000.0),
        _pos("OPEN", 10_000, 1_000),
    ]
    m = compute_pnl_metrics(positions, nifty_now=20000.0)
    assert m["total_pnl"] == -2_000
    assert m["total_pnl_pct"] == -10.0          # −2,000 / 20,000 deployed
    assert m["unrealized_pnl_pct"] == 10.0      # open book alone
    assert m["deployed_capital"] == 20_000


def test_alpha_is_against_the_same_trades_in_nifty():
    # Position made +10% while the Nifty rose 5% over the same window.
    positions = [_pos("CLOSED", 10_000, 1_000, exit_="2026-09-01", n0=20000.0, n1=21000.0)]
    m = compute_pnl_metrics(positions, nifty_now=25000.0)   # later Nifty moves don't count
    assert m["nifty_return_pct"] == 5.0
    assert m["alpha_pct"] == 5.0


def test_as_of_ignores_future_entries_and_treats_later_exits_as_open():
    positions = [
        _pos("CLOSED", 10_000, -1_000, entry="2026-06-01", exit_="2026-09-01", n1=20000.0),
        _pos("OPEN", 10_000, 500, entry="2026-10-01"),
    ]
    from datetime import date
    m = compute_pnl_metrics(positions, nifty_now=20000.0, as_of=date(2026, 7, 1))
    assert m["deployed_capital"] == 10_000      # second position not entered yet
    assert m["realized_pnl"] == 0               # exit is after as_of → still open then


def test_skipped_positions_and_missing_nifty_are_excluded():
    positions = [_pos("OPEN", 10_000, 100, n0=None), {"status": "SKIPPED", "allocation_inr": 5000}]
    m = compute_pnl_metrics(positions, nifty_now=20000.0)
    assert m["deployed_capital"] == 10_000
    assert m["nifty_return_pct"] is None and m["alpha_pct"] is None
