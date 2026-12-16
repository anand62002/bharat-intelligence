---
name: market-brief
description: Today's market brief from the Bharat Intelligence API — the morning/closing digest, market regime, breadth, Nifty distribution days and the exposure ceiling. Use when the owner says "market brief", "how is the market today", "what's the market doing", "morning brief", or runs /market-brief.
allowed-tools: Bash(python scripts/skill_api.py *), Read
---

# Market brief (WP-031)

Read-only. Not investment advice.

## Steps

1. `python scripts/skill_api.py digest` and `python scripts/skill_api.py regime`.
2. If `digests` is empty, today has no digest yet: re-run
   `python scripts/skill_api.py digest --date YYYY-MM-DD` for each of the previous
   days (at most 7) until one is found, and label it with its date.
3. Output, short:
   - **Mood** — each digest's type, mood and Nifty signal, then its summary.
   - **Key events** — up to five, from `keyEvents`.
   - **Themes and sectors** — `topThemes`, `sectorsInFocus`.
   - **Regime** — `current`: regime and confidence, Nifty trend, VIX state, FII
     trend, breadth, momentum; one line on how the regime changed across `history`.
   - **Exposure** — from `exposure`: ceiling %, current exposure %, drawdown state,
     distribution days (state that more than 4 in 25 sessions lowers the ceiling).
     If null, say the market state is unavailable.

## Rules

- Only figures and facts from the script output. No outside news, no forecasts.
