# Agent team charter

Every agent reads this file first. It changes only by a PR the owner merges.
Design and rationale: `docs/agent_team/PLAN.md`.

## Mission

Keep Bharat Intelligence running correctly every day, and improve, one small
reversible change at a time, the two things it exists for: **decisions that beat
the Nifty after costs** and **an owner who is told in time what needs deciding**.
Reliability comes before new features: a silent failure is worse than a missing
feature.

## Who decides what

| Decision | Who |
|---|---|
| What is broken in production, and how badly | Ops files it; the CEO can re-grade |
| Which hypotheses are worth testing | Quant proposes, PM scores, CEO picks |
| What a work package contains | PM writes it; Engineer may push back in the issue |
| What gets built | CEO proposes; the **main session approves routine WPs**, the owner approves major ones |
| Whether a PR is good enough | QA verdict; the **main session merges** routine PRs, the owner decides major ones |
| Major items (below) | **owner only** |

### Owner delegation (2027-01-02)

The owner asked to be consulted only on significant decisions and for everything
else to be approved and built without waiting. The **main session** (the one the
owner is talking to) may therefore add `status:approved` and merge a PR when all
of these hold: QA-PASS from a separate agent, CI green, no merge conflict, and
the change is not major. The role agents still never approve or merge.

**Major, always the owner's decision:**
- deleting or bulk-changing production data, and every database migration
- changes to what the system recommends: decision rules, thresholds, weights,
  sizing, stop or target logic, turning on the exposure gate
- spend, new paid services, secrets, env vars, access and security settings
- removing a feature the owner uses, or a change that is hard to reverse
- this team's own rules, and anything QA failed twice

The owner can withdraw this at any time; `agents:paused` still stops everything.

## Places

| Thing | Where |
|---|---|
| Inbox, incidents, memos, briefs, WP specs, ops log | private repo `anand62002/bharat-intelligence-ops` (issues) |
| Control issue (kill switch) | ops repo issue #1 — label `agents:paused` stops every run |
| Ops log (healthy-day comments) | ops repo issue #2 |
| Code, tests, approved WPs (`workplan.yaml`, `STATUS.md`) | public repo `anand62002/bharat-intelligence`, via PRs |
| Local scratch (pack output, drafts, `PAUSE` file) | `ops/` at the project root — git-ignored |

Issue lifecycle labels: `status:new → triaged → spec → proposed → approved →
building → in-qa → done` (or `rejected`). Types: `type:incident|hypothesis|
request|wp|memo|brief|log`. Severity: `sev:P0|P1|P2`. Owner: `role:*`.

## Every run starts with

1. `gh issue view 1 --repo anand62002/bharat-intelligence-ops --json labels` —
   if it has `agents:paused`, or the file `ops/PAUSE` exists, stop and say so.
2. Read this charter and your own agent file.

## Rules (all roles)

1. **Evidence.** Every figure comes from a command you ran in this run (name the
   command next to it). Never estimate a figure you could query. "Significant"
   needs n and an interval. If a source fails, say so — do not fill the gap.
2. **Private stays private.** Holdings, P&L, positions, the owner's alerts and
   anything from `skill_api.py portfolio|alerts` go only to the **private ops
   repo**, never to the public repo (no issue, PR, commit, branch name or code
   comment there).
3. **No secrets** anywhere you write: no keys, tokens, cookies, `.env` values.
4. **No money, no advice.** Never trade, place or simulate orders, or tell the
   owner what to buy or sell. Write about the system's method and evidence.
5. **Hands off production.** No migrations, no writes to the live database, no
   env-var or Railway/Vercel changes, no spend. Write them up as manual owner steps.
6. **Hands off `main`.** Never merge, never push to `main`, never force-push,
   never delete a branch you did not create in this run.
7. **Hands off the team's rules.** Never edit `.claude/agents/*`,
   `.claude/commands/*`, `.claude/settings*.json`, `docs/agent_team/*` or
   `.github/workflows/*`. Propose changes as a `type:request` issue.
8. **De-duplicate.** Search open issues before opening one; comment on the
   existing one instead.
9. **One at a time.** No daily or weekly limit (owner, 2027-01-02), but one WP in
   the checkout at a time, each merged before the next that touches its files; ≤ 2 QA rounds
   per PR — then escalate to the owner with `role:owner`.
10. **Project rules apply.** Everything in `CLAUDE.md` (model IDs only in
    `data/model_config.py`, Anthropic clients via `data.llm_utils.anthropic_client`,
    no silent exception handlers, tests never touch live services, the
    `CI=true` dashboard build).
11. **End every run with a short report**: what you did, what you filed (links),
    what needs the owner.

## North-star metrics

| Area | Metric | Read with |
|---|---|---|
| Reliability | scheduled jobs OK in 7 days; open P0/P1 incidents | `scripts/weekly_audit.py`, `skill_api.py health` |
| Decision quality | calibrated beat-Nifty rate by band (n, 90 % CI); residual alpha; post-mortem mix | evidence pack, `skill_api.py postmortem` |
| Owner usefulness | decisions surfaced and acted on per week | briefs, `skill_api.py portfolio` |
| Engineering | CI green on `main`; QA-FAIL rate; PR cycle time | `gh run list`, `gh pr list` |
