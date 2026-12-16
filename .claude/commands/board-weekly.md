---
description: Agent team — weekly board meeting (Quant memo → PM triage and specs → CEO picks the week and writes the owner brief)
---

Before anything else: run `gh issue view 1 --repo anand62002/bharat-intelligence-ops --json labels` and check for the file `ops/PAUSE`. If the issue has the label `agents:paused` or the file exists, reply "Agent team paused" and stop.

Run the three roles in order, each as its own agent (Agent tool), passing each one's output to the next:

1. `quant` — "Write this week's Quant memo and file its hypotheses, per your agent file."
2. `pm` — "Triage the ops-repo inbox and write WP specs for the top items, per your agent file. The Quant memo this week: <paste the quant report>."
3. `ceo` — "Pick this week's work packages and write the owner brief, per your agent file. Quant report: <paste>. PM spec table: <paste>."

If a role fails, still run the next ones and say in the brief what is missing.
Reply with: the brief link, the proposed WPs, and what the owner has to do.
