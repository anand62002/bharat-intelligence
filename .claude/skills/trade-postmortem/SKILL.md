---
name: trade-postmortem
description: Summarises why recent closed 90-day calls won or lost, using the WP-026 post-mortem labels (MARKET_DRAG, STOPPED_THEN_RECOVERED, THESIS_BROKE, TIMING, WORKED, NO_EDGE), and what the pattern implies for the system's rules. Use when the owner says "postmortem", "why did the calls lose", "review closed calls", "what went wrong", or runs /trade-postmortem.
allowed-tools: Bash(python scripts/skill_api.py *), Read
---

# Trade post-mortem (WP-031)

Read-only analysis of resolved calls. Not investment advice.

## Steps

1. `python scripts/skill_api.py postmortem` (add `--days N` if the owner names a
   window; default 365). On `{"error": ...}` report it and stop.
2. If `unlabelled_note` is set, say labels are still being computed and offer to
   re-run in a few minutes; summarise what is labelled.
3. Output:
   - **Headline** — `resolved` calls, how many beat the Nifty (`beat_nifty`).
   - **Labels** — table: label, n, average alpha at 90 days, in the order given.
   - **What each label points at** (only for labels present):
     - MARKET_DRAG → market exposure, not stock selection (exposure ceiling, ADR-009)
     - STOPPED_THEN_RECOVERED → the stop rule (width, ATR multiple)
     - THESIS_BROKE → entry quality / thesis claims (WP-028)
     - TIMING → exits (target, trailing stop, horizon)
     - NO_EDGE → the signal itself (selection rules, discovery filters)
     - WORKED → nothing to fix
   - **Examples** — up to five recent losing calls from `calls`: symbol, date,
     alpha, label, `reason`.
   - **For the owner** — at most three rule questions the counts support, each
     naming the label count behind it. With fewer than 30 resolved calls, say the
     sample is too small to change a rule.

## Rules

- Only figures from the script output; no new statistics (no p-values, no
  recomputed averages).
- Rule changes go through an ADR and a work package — do not edit code or config
  from this skill.
