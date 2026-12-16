---
name: pre-trade-check
description: Pre-trade discipline check for one NSE/BSE symbol before the owner buys it — runs the on-demand analysis and the exposure gate (earnings, liquidity, sector, correlation, position size) and prints PASS or BLOCK with every failed check. Use when the owner says "pre-trade check SYMBOL", "can I buy SYMBOL", "check SYMBOL before I buy", or runs /pre-trade-check SYMBOL.
allowed-tools: Bash(python scripts/skill_api.py *), Read
---

# Pre-trade check (WP-031)

Read-only. This checks a trade the owner is considering; it places no order and
is not investment advice. Say both in the output.

## Input

A symbol (`$ARGUMENTS`), optionally a position size in % of the book. If no
symbol was given, ask for one and stop.

## Steps

1. `python scripts/skill_api.py gate SYMBOL` (add `--position-pct N` if the owner
   gave a size; otherwise the gate uses the BASE size it reports in `position_pct`).
2. `python scripts/skill_api.py analyse SYMBOL` — takes one to four minutes; tell
   the owner it is running. If it errors or times out, report that and continue
   with the gate result alone.
3. Output:
   - First line: **PASS** or **BLOCK** (the gate's `verdict`), then
     "— not investment advice; no order placed."
   - If `gate_mode` is `off` or `verdict` is null, say the gate did not run and why
     (`detail`), and do not print PASS.
   - Each check: name, PASS/FAIL/UNKNOWN, its `detail`. List every FAIL, then every
     UNKNOWN (an UNKNOWN is not a pass — say it could not be checked).
   - Market: ceiling, exposure, drawdown state, distribution days from `market`.
     If `drawdown_state` is COOLDOWN or HALTED, say so prominently.
   - Analysis: action, confidence, entry range, stop, target, upside, horizon,
     headline, then the agents' signals in one line; bull and bear case as bullets.
   - Note the gate mode: in `shadow` the pipeline only records verdicts; it does
     not block its own trades yet.

## Rules

- Only figures from the script output. Do not compute a position size in rupees,
  a share count, or any figure the script did not print.
- Never offer to place, schedule or route an order.
