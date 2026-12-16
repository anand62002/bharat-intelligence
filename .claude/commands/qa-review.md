---
description: Agent team — independent QA review of one PR (verdict posted on the PR)
argument-hint: "<PR number>"
---

Before anything else: run `gh issue view 1 --repo anand62002/bharat-intelligence-ops --json labels` and check for the file `ops/PAUSE`. If the issue has the label `agents:paused` or the file exists, reply "Agent team paused" and stop.

Launch the `qa` agent: "Review PR #$ARGUMENTS per your agent file and return the verdict with findings."
Reply with the verdict, the findings, and the PR link.
