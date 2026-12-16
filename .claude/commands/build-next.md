---
description: Agent team — build the oldest owner-approved work package (Engineer), then review it (QA); up to 2 fix rounds
argument-hint: "[WP-NNN — optional; default the oldest approved]"
---

Before anything else: run `gh issue view 1 --repo anand62002/bharat-intelligence-ops --json labels` and check for the file `ops/PAUSE`. If the issue has the label `agents:paused` or the file exists, reply "Agent team paused" and stop.

1. Launch the `engineer` agent: "Build $ARGUMENTS per your agent file (if empty: the oldest ops-repo WP issue labelled status:approved). Return the PR number, or why there is none."
   No PR (nothing approved, manual WP, or a failure) → reply with its report and stop.
2. Launch the `qa` agent in a fresh context: "Review PR #<n> per your agent file and return the verdict with findings."
3. QA-FAIL → launch `engineer` again: "Fix QA's findings on PR #<n>: <findings>". Then `qa` again. At most 2 fix rounds; after that leave it for the owner.
4. Make sure the checkout ends on `main` with no tracked changes (`git status --porcelain`).

Reply with: the WP, the PR link, the final QA verdict, NEEDS-PROD checks, and whether it is ready for the owner to merge.
