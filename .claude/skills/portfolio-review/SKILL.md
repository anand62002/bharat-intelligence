---
name: portfolio-review
description: Weekly review of the real portfolio from the Bharat Intelligence API — exit signals, holdings review and thesis claims failing, concentration, exposure vs the ceiling, open alerts — ending with a list of decisions for the owner. Use when the owner says "portfolio review", "review my book", "weekly review", "how are my holdings", or runs /portfolio-review.
allowed-tools: Bash(python scripts/skill_api.py *), Read
---

# Portfolio review (WP-031)

Read-only. You review; the owner decides. Never place, suggest placing through a
broker, or simulate an order. This is not investment advice.

## Steps

1. Run `python scripts/skill_api.py portfolio` and `python scripts/skill_api.py alerts`.
   If either prints `{"error": ...}`, report the error (a 401 means
   `DASHBOARD_API_KEY` is missing from `.env`) and stop.
2. Write the review in this order, each section short:
   - **Book** — `totals`: holdings, value, P&L (₹ and %). Market line from `market`:
     regime, drawdown state, exposure vs ceiling (say "above the ceiling" only when
     `above_ceiling` is true). If `market` is null, say the market state is unavailable.
   - **Exit signals** — every holding whose `exit_signal` is EXIT, BOOK_PARTIAL,
     REVIEW or TRAIL, most urgent first, with `exit_reason`.
   - **Thesis** — holdings with `thesis` BROKEN or WEAKENED; for each, the
     `claims_failing` (claim, at entry → today vs threshold) and `review_reason`.
     Holdings with `claims_total` 0 were judged by the fallback rule; say so.
   - **Danger** — any holding with `danger_drop_pct` set (estimate and confidence).
   - **Concentration** — `sectors_over_limit` and `positions_over_limit` against
     the `limits`; the top three sector weights.
   - **Alerts** — CRITICAL/DANGER/WARNING alerts (count by severity, then titles).
     Leave INFO out unless it is a RESULTS_NOTE for a holding (summarise its title).
     The list covers the last 14 days; mention `older_unresolved` as a count only.
3. End with **Decisions for you** — a numbered list, one line each, phrased as a
   question the owner answers (e.g. "BOOK_PARTIAL on X (+64 %, stop trailing at
   ₹…): book part, trail, or hold?"). Only holdings that need a decision.

## Rules

- Every number you write must appear in the script output. Do not compute new
  figures (no new averages, no projected returns, no price targets of your own).
  You may round or restate a figure.
- Do not fetch prices or news from anywhere else.
- If a field is null, say it is not available; never fill it in.
