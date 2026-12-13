# ADR-009 — A portfolio exposure gate, shadow first

**Status:** Accepted — shadow mode implemented in WP-027 · 2026-12-13

## Context

Every BUY is decided one symbol at a time (`scheduler/decision.py::decide()`), then sized from its
calibrated band (`agents/position_sizer.py::size_from_probability`). Nothing asks the portfolio-level
questions a trader asks before adding a position: how much should be deployed in this market, is the
book in a drawdown that calls for a pause, and does this order break a concentration, liquidity or
earnings rule?

The pieces exist but are scattered or switched off: `agents/regime_detector.py` (regime multipliers
off under ADR-003), NSE breadth, `agents/earnings_guard.py`, `data/impact_cost.py`,
`agents/portfolio_risk.py` (sector HHI, correlation, VaR), the paper book's snapshots. Community trading
skills reviewed on 2026-12-13 (tradermonty/claude-trading-skills: Exposure Coach, Drawdown Circuit
Breaker, Pre-Trade Discipline Gate, Market Top Detector; Jakeschincariol/trader-skill: trader-risk
PASS/BLOCK) converge on one pattern: a fail-closed gate between "the signal says buy" and "size it".

## Options considered

1. **Turn the regime multipliers back on.** Rejected in ADR-003 for lack of evidence; nothing has changed.
2. **Add a gate that acts immediately.** Unmeasured rules would cut sizes on a hunch, which is what ADR-003 and ADR-006 exist to prevent.
3. **Add the gate in shadow mode, record its verdict on every candidate, and promote it only through
   the ADR-006 rule.**

## Decision

Option 3. `agents/exposure_gate.py` computes, once per run:
- an **exposure ceiling** (share of capital that may be deployed) from regime, breadth and Nifty distribution days;
- a **drawdown state** `TRADING_ALLOWED | COOLDOWN | HALTED` from the paper book's and real holdings' drawdown;

and, per BUY, a **pre-trade verdict** `PASS | BLOCK` with the list of failed checks (earnings within 7 days,
liquidity tier, sector weight, correlation cluster, per-stock cap). A check that cannot be evaluated is
reported as `UNKNOWN`, never silently passed.

`EXPOSURE_GATE_MODE` in `data/decision_config.py` is `"shadow"`: the verdict is stored on the
recommendation and the candidate ledger row, and changes nothing. `"enforce"` (BLOCK → no paper position,
COOLDOWN → BASE only, HALTED → no new positions) needs a pull request citing ledger evidence.

## Consequences

- No user-visible change until promotion; one extra function call per run, no LLM calls.
- The candidate ledger gains a gate verdict, so "did blocked calls do worse?" becomes a query.
- Thresholds are written down before data arrives (below), so they cannot be tuned to the result.

## How we will know it was right

Pre-registered: on ≥300 labelled discovery ledger rows spanning ≥8 weeks, PASS rows beat BLOCK rows on
the 90-day beat-Nifty rate with the 90% interval of the difference above zero, and rows opened in
`COOLDOWN`/`HALTED` or above the exposure ceiling show a lower median 90-day alpha than the rest.
If not, the gate stays in shadow or is removed.
