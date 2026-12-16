---
description: Agent team — Ops daily health check (files/updates/closes incidents in the private ops repo)
---

Before anything else: run `gh issue view 1 --repo anand62002/bharat-intelligence-ops --json labels` and check for the file `ops/PAUSE`. If the issue has the label `agents:paused` or the file exists, reply "Agent team paused" and stop.

Launch the `ops` agent (Agent tool, subagent_type `ops`) with this task:
"Run today's daily health check per your agent file and the charter. Date: today (IST)."

When it returns, reply with its report: checks run, incidents opened / updated / closed (links), anything for the owner.
