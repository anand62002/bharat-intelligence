"""
Decision configuration — the ONLY place agent weights are defined.

Why this file exists (ADR-003, docs/architecture/ADR-003-equal-agent-weights.md):
  The composite score used to weight each agent by its latest
  agent_performance.accuracy_90d. In production that table held six stale rows,
  so the technical agent carried ~0.2% of the composite and institutional ~22%.
  "Accuracy" was absolute-return direction (not alpha), written by three
  modules with different definitions, one of them as a fraction. Per-agent
  accuracy cannot be estimated from the few independent outcomes we have, so
  adaptive weights were noise with a learning-loop label.

Decision: weights are EQUAL across agents. agent_performance is for reporting
only and no longer influences any decision. Regime multipliers are switched off
too — they multiplied weights that were never validated.

Changing this: any move away from equal weights (or turning regime multipliers
back on) is a pull request that edits this file and cites ledger evidence that
clears the promotion rule in ADR-006 (docs/architecture/ADR-006-evaluation-protocol.md).

tests/test_decision_config.py fails if any other runtime module defines an
agent-weight table.

Rollback: set AGENT_WEIGHTS_MODE = "accuracy" to restore the old
agent_performance-driven weights in the portfolio pipeline (discovery then falls
back to its legacy fixed table, LEGACY_DISCOVERY_WEIGHTS).
"""
from __future__ import annotations

from typing import Any

# The seven scored agents that feed the composite (warren_bot / mgmt_quality are
# advisory and not part of the composite).
AGENT_NAMES: tuple[str, ...] = (
    "technical", "fundamental", "sentiment",
    "institutional", "macro", "historical_rag", "commodities",
)

# "equal"    → every agent gets 1/len(AGENT_NAMES)   (ADR-003, default)
# "accuracy" → legacy: portfolio pipeline weights from agent_performance.accuracy_90d,
#              discovery uses LEGACY_DISCOVERY_WEIGHTS. Rollback only.
AGENT_WEIGHTS_MODE: str = "equal"

# Regime-specific weight multipliers (agents/regime_detector.py). Off until tested.
REGIME_MULTIPLIERS_ENABLED: bool = False

# Pre-ADR-003 fixed discovery weights, kept only so the rollback is a one-line change.
LEGACY_DISCOVERY_WEIGHTS: dict[str, float] = {
    "technical":      0.20,
    "fundamental":    0.25,
    "sentiment":      0.10,
    "institutional":  0.20,
    "macro":          0.10,
    "historical_rag": 0.10,
    "commodities":    0.05,
}


def equal_weights() -> dict[str, float]:
    """1/N for every agent in AGENT_NAMES."""
    w = 1.0 / len(AGENT_NAMES)
    return {a: w for a in AGENT_NAMES}


def weights_are_equal() -> bool:
    return AGENT_WEIGHTS_MODE == "equal"


def discovery_weights() -> dict[str, float]:
    """Weights used by the discovery screener's composite."""
    return equal_weights() if weights_are_equal() else dict(LEGACY_DISCOVERY_WEIGHTS)


def describe_weights() -> str:
    """Log line for every run, e.g. 'Agent weights: equal (7 × 0.1429)'."""
    if weights_are_equal():
        n = len(AGENT_NAMES)
        return f"Agent weights: equal ({n} × {1.0 / n:.4f})"
    return f"Agent weights: {AGENT_WEIGHTS_MODE}"


# ─────────────────────────────────────────────────────────────────────────────
# Portfolio decision (WP-018, ADR-001): numbers come from code, narrative from the LLM
# ─────────────────────────────────────────────────────────────────────────────
# "code" → scheduler/decision.py computes action, confidence, entry, target, stop,
#          upside, horizon and danger; the LLM writes only bull/bear case, synthesis,
#          headline and an optional veto (BUY → HOLD only).          (default)
# "llm"  → legacy: the LLM returns every number (prompts/orchestrator_synthesis_llm.txt).
#          Rollback only.
DECISION_SOURCE: str = "code"

# Action rule on the equal-weight composite. PROVISIONAL (owner decision 2026-11-16).
# The P1-D thresholds (75 / 58 / 30) were set for the old accuracy-weighted
# composite. On the equal-weight composite (ADR-003), scores cluster between 44
# and 64, so 75/58 would have made 22–23 of 24 holdings SELL every day (replay of
# the 2026-11-15/16 runs). Re-centred to the new scale: the same replay gives
# HOLD 22 / SELL 2 and HOLD 24. These are NOT validated. Revisit under ADR-006
# once the candidates ledger has ≥300 labelled rows across ≥8 weeks.
BUY_MIN_COMPOSITE: float = 65.0
HOLD_MIN_COMPOSITE: float = 45.0
AVOID_MAX_COMPOSITE: float = 30.0     # at or below → AVOID; between this and HOLD_MIN → SELL

# Composite bands for the calibrated confidence (agents/call_calibration.py). The
# edges are the action thresholds above, so a band never straddles two actions.
# Bands are [lo, hi); the first ends just above AVOID_MAX so "≤ 30" is exactly the AVOID band.
_AVOID_EDGE = __import__("math").nextafter(AVOID_MAX_COMPOSITE, 101.0)
COMPOSITE_BANDS: list[tuple[float, float]] = [
    (0.0, _AVOID_EDGE), (_AVOID_EDGE, HOLD_MIN_COMPOSITE),
    (HOLD_MIN_COMPOSITE, BUY_MIN_COMPOSITE), (BUY_MIN_COMPOSITE, 101.0),
]

# First run date on the equal-weight composite (WP-003 merged). Calibration ignores
# older outcomes: their composite_score is on the accuracy-weighted scale.
EQUAL_WEIGHTS_SINCE: str = "2026-11-15"

# CRITICAL DANGER on a holding (scheduler/portfolio_monitor.py alert + Telegram,
# GET /api/portfolio sort, dashboard isCriticalDanger — the JS mirrors these two
# numbers). Both must hold. Read from the holding's live HOLDING_REVIEW row
# (recommendations.danger_drop_pct / danger_confidence, 0–100), never from the
# portfolio_holdings.danger_* columns, which nothing writes.
# 55 (owner decision 2026-11-30; was 70): agents/fundamental.py _DANGER_DROP tops
# out at 55 % / 0.82 for its "CRITICAL" level (≥3 primary distress triggers), so
# 70 could never be reached. 55/65 fires on exactly that level; WARNING (30 / 0.55)
# does not. If _DANGER_DROP changes, revisit this.
CRITICAL_DANGER_DROP_PCT: float = 55.0
CRITICAL_DANGER_CONF: float = 65.0


def is_critical_danger(drop_pct: Any, confidence: Any) -> bool:
    try:
        return (float(drop_pct or 0) >= CRITICAL_DANGER_DROP_PCT
                and float(confidence or 0) >= CRITICAL_DANGER_CONF)
    except (TypeError, ValueError):
        return False


UPSIDE_CAP_PCT: float = 100.0         # same cap discovery applies (_UPSIDE_CAP)
DECISION_HORIZON_DAYS: int = 90       # the only horizon with outcome data (CALL_HORIZON_DAYS)
ENTRY_ATR_MULTIPLE: float = 1.0       # entry_low = price − 1×ATR14; stop = technical atr_stoploss (2×ATR)


# ─────────────────────────────────────────────────────────────────────────────
# Position sizing (WP-019, ADR-006): size from calibrated probability, locked by default
# ─────────────────────────────────────────────────────────────────────────────
# Every call gets BASE size until its band PROVES an edge: the band's 90 % Wilson
# lower bound on the beat-Nifty rate must exceed SIZING_UNLOCK_LOWER_BOUND with at
# least SIZING_UNLOCK_MIN_N resolved, independent calls. Only then does CONVICTION
# size unlock — and only for that band. Same discipline as the long-horizon book.
SIZING_UNLOCK_LOWER_BOUND: float = 55.0   # percent
SIZING_UNLOCK_MIN_N: int = 30
SIZING_Z: float = 1.6449                  # two-sided 90 %
BASE_POSITION_PCT: float = 2.5            # % of portfolio (what every paper position has been)
CONVICTION_POSITION_PCT: float = 5.0


# ─────────────────────────────────────────────────────────────────────────────
# Exposure gate (WP-027, ADR-009): portfolio-level checks between "the signal
# says buy" and "size it". Thresholds pre-registered in ADR-009 — change only by
# a PR that cites candidate-ledger evidence, never to fit a result.
# ─────────────────────────────────────────────────────────────────────────────
# "off"     — not computed at all
# "shadow"  — computed and stored (recommendations.metadata.exposure_gate, candidate
#             ledger features, daily_runs.details.market_state); changes nothing
# "enforce" — BLOCK → no paper position, COOLDOWN → BASE only, HALTED → no new
#             positions. Not implemented yet: needs the ADR-009 evidence first.
EXPOSURE_GATE_MODE: str = "shadow"

# Exposure ceiling (% of capital that may be deployed)
EXPOSURE_CEILING_BASE_PCT: float = 100.0
EXPOSURE_CEILING_FLOOR_PCT: float = 20.0
EXPOSURE_REGIME_STEP_PCT: float = 20.0     # per regime step below neutral
EXPOSURE_REGIME_STEPS: dict[str, int] = {  # regime_detector regimes; SIDEWAYS is neutral
    "BULL": 0, "SIDEWAYS": 0, "HIGH_VOLATILITY": 1, "BEAR": 2,
}
DISTRIBUTION_WINDOW_SESSIONS: int = 25
DISTRIBUTION_MIN_SESSIONS: int = 20        # fewer usable sessions → count unknown
DISTRIBUTION_DROP_PCT: float = 0.2         # Nifty down ≥ 0.2 % ...
DISTRIBUTION_FREE_DAYS: int = 4            # ... on higher market turnover; above 4 days
DISTRIBUTION_STEP_PCT: float = 10.0        # ... each costs 10 points of ceiling

# Drawdown state (worse of the paper book and the real holdings, peak to now)
DRAWDOWN_COOLDOWN_PCT: float = 8.0
DRAWDOWN_HALT_PCT: float = 15.0
DRAWDOWN_LOOKBACK_DAYS: int = 365

# Pre-trade checks (any FAIL → BLOCK; UNKNOWN is reported, never passed silently)
GATE_EARNINGS_DAYS: int = 7
GATE_ILLIQUID_TIERS: tuple[str, ...] = ("LOW", "ILLIQUID")
GATE_MAX_SECTOR_PCT: float = 30.0          # sector weight after the trade
GATE_CORR_THRESHOLD: float = 0.75
GATE_CORR_MIN_HOLDINGS: int = 2            # ≥ 2 holdings above the threshold → FAIL
GATE_CORR_SESSIONS: int = 60
GATE_MAX_POSITION_PCT: float = 10.0        # single position after the trade

# ─────────────────────────────────────────────────────────────────────────────
# Alert resolution (scheduler/alert_resolver.py, daily 19:45 IST). Nothing used to
# set portfolio_alerts.resolved: 9,850 unresolved rows by Dec 2026. False = the job
# only logs what it would resolve (daily_runs.details.output); True = it writes.
# Flip only with the owner's approval — the first run resolves most of the backlog.
# ─────────────────────────────────────────────────────────────────────────────
ALERT_RESOLVER_APPLY: bool = False
