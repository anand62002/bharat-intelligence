# Bharat Intelligence — the agent team

> A small "company" of Claude agents that runs and maintains the app, finds
> enhancements worth building, builds them, and tests them, with the owner
> (you) as the board: you approve what gets built and you merge.
>
> Status: **plan, 2026-12-17.** Execution phases at the end.

---

## 1. Design principles

1. **Build on what already works.** The repo already has the parts of an
   engineering loop: `docs/architecture/workplan.yaml` (work packages with
   acceptance criteria, autonomy, rollback), `/execute-wp` (one WP → one branch →
   one PR, never merges), `STATUS.md`, the evidence pack
   (`scripts/build_architect_pack.py`), `scripts/weekly_audit.py`,
   `scripts/check_schema.py`, the read-only `scripts/skill_api.py`, post-mortems,
   residual alpha and calibration. The agents are a management layer on top of
   these, not a rewrite.
2. **Evidence before opinion.** Every proposal cites a number from a tool
   (a query, an API response, a test run). No agent invents figures. This is the
   same rule as ADR-001 (numbers from code, narrative from the LLM).
3. **Separation of duties.** The agent that writes code is never the agent that
   approves it. The tester runs in a fresh context and has no edit rights.
4. **The owner keeps the keys.** Agents never merge, never push to `main`, never
   apply migrations, never change production data, never spend money, never
   trade or give investment advice. Autonomy can widen later, by track record.
5. **Private stays private.** The code repo is **public**. Anything that
   mentions holdings, P&L, positions or alerts about the owner's book goes to a
   private place (§5), never to a public issue, PR or commit.
6. **Small and reversible.** One WP ≤ ~400 changed lines, a rollback line, and a
   kill switch for the whole team.

---

## 2. The team

Six roles. You proposed five (CEO, PM, financial expert, coder, tester); I added
an **Ops/SRE** role, because "run and maintain" is a daily job of its own and
most of this project's worst bugs were silent production failures (pipeline
never published, alerts never resolved, `nifty_entry` null for 3 months), not
missing features.

| Role | Agent file | Cadence | Job | Can | Cannot |
|---|---|---|---|---|---|
| **Owner (you)** — the board | — | weekly, ~15 min | Approve the week's plan, merge PRs, apply migrations, spend | everything | — |
| **CEO** — chief of staff | `.claude/agents/ceo.md` | weekly (Sat) | Runs the weekly "board meeting": reads Ops, Quant and PM output, scores against the north-star metrics, picks ≤ 3 WPs for the week inside the budget, writes the owner brief, kills or defers ideas | read everything, write the brief, label issues | edit code, approve its own picks for build |
| **Ops / SRE** — keeps it running | `.claude/agents/ops.md` | daily Mon–Fri 20:00 IST (after the 19:45 alert resolver) | Health check of every worker job (`daily_runs`, `JOB_INVARIANT` alerts, schema drift, data-source health, CI on `main`), files **incidents** with severity and evidence, de-duplicates against open ones, closes them when they clear | read-only API + scripts, open/close incidents | edit code, touch production |
| **Quant** — the financial expert | `.claude/agents/quant.md` | weekly (Sat, before PM) | Reads the evidence pack, calibration, post-mortems, residual alpha, paper book, exposure-gate shadow log and the research agent's proposals; writes the **research memo**: what is working, what is not, 1–3 testable hypotheses with the metric, the expected effect and the evaluation protocol (ADR-006) | read-only data, write memos and hypothesis tickets | give investment advice, change thresholds itself, call a result significant without n + interval |
| **Product Manager** | `.claude/agents/pm.md` | weekly (Sat, after Quant) | Triage of the inbox (incidents, hypotheses, owner requests, UX friction): scores each (impact × confidence ÷ effort, with a reliability bonus), merges duplicates, and turns the top ones into **WP specs** in the `workplan.yaml` format (why, steps, acceptance, tests, rollback, autonomy, touches) | write specs and scores | write code, set priority over the CEO |
| **Engineer** — the coder | `.claude/agents/engineer.md` | daily 21:00 IST, only if an approved WP is waiting | Implements one approved WP via the `/execute-wp` rules: branch, code, tests, PR with the acceptance table. Fixes what QA sends back (≤ 2 rounds) | edit code on a branch, run tests, push branch, open PR | merge, push `main`, migrate, touch prod data, edit `.claude/agents/*` |
| **QA** — the tester | `.claude/agents/qa.md` | right after the Engineer, same run | Independent review of the PR: full test suite, the acceptance table re-checked, a correctness review (`/code-review`), the CLAUDE.md rules (model IDs, no silent excepts, no live clients in tests, `CI=true` dashboard build when `App.jsx` is touched, browser check for UI), the guardrail checklist (§6). Verdict on the PR: **QA-PASS** or **QA-FAIL** with reasons | read code, run tests, comment on PRs, label | edit code (so it cannot "fix" what it is judging) |

**Not added, on purpose:** a separate compliance officer (its checklist lives in
QA and in the charter), a designer (the Editorial design system is already
written down in CLAUDE.md; the PM cites it), a data engineer (Ops covers data
health). Add them later if the backlog shows a need.

**The existing research agent** (`governance/research_agent.py`, 07:30 daily)
stays as the Quant's scout: its `research_proposals` are one input to the Quant
memo. Its own auto-approve → PR path should be switched off once the team runs
(one road to code, not two) — a decision for you in phase 3.

---

## 3. North-star metrics (what the CEO scores against)

| Area | Metric | Source |
|---|---|---|
| **Reliability** | % of scheduled jobs OK in the last 7 days; open CRITICAL/DANGER incidents; days since a silent failure was found | `daily_runs`, invariants, Ops incidents |
| **Decision quality** | calibrated beat-Nifty rate by band (n + 90 % interval); residual alpha; post-mortem mix (WORKED vs NO_EDGE vs MARKET_DRAG) | evidence pack, `agents/postmortem.py`, `agents/residual_alpha.py` |
| **Owner usefulness** | decisions surfaced per week that the owner acted on; stale alerts on the dashboard | portfolio review, alerts |
| **Engineering health** | CI green on `main`; PR cycle time; QA-FAIL rate; tests added per WP | GitHub, STATUS.md |

Every WP the PM writes names which metric it moves and how we will know.

---

## 4. The operating loop

```mermaid
flowchart LR
  subgraph Daily
    OPS[Ops 20:00<br/>health check] -->|incident| INBOX
    ENG[Engineer 21:00<br/>builds 1 approved WP] --> PR[PR]
    PR --> QA[QA review]
    QA -->|QA-FAIL, max 2 rounds| ENG
    QA -->|QA-PASS| OWNERM[Owner merges]
  end
  subgraph Weekly - Saturday board meeting
    QUANT[Quant memo] -->|hypotheses| INBOX[(Inbox)]
    RES[research agent proposals] --> QUANT
    OWNERREQ[Owner requests] --> INBOX
    INBOX --> PM[PM triage + WP specs]
    PM --> CEO[CEO picks <=3, writes brief]
    CEO --> OWNERA[Owner approves]
    OWNERA -->|approved WP| ENG
  end
```

**One week, concretely**

| When | Who | Output |
|---|---|---|
| Mon–Fri 20:00 | Ops | one line in the ops log if healthy; an incident per new problem (dedup by job + symptom); closes cleared incidents |
| Mon–Fri 21:00 | Engineer → QA | if an approved WP is waiting: one PR, then a QA verdict on it. A P0 incident can be built the same day if you approve it |
| Sat 10:00 | Quant → PM → CEO (one chained run) | research memo; triaged inbox with scores; ≤ 3 WP specs; the **owner brief**: last week (merged, failed, metrics), this week's proposed WPs with cost/risk, decisions needed |
| Sat/Sun, you | Owner | approve / reject each proposed WP (one label or one word); merge QA-PASS PRs; do anything marked manual (migrations, env vars, spend) |

**Severity for incidents:** P0 = money-affecting or data-corrupting (wrong prices,
stop-losses not firing, pipeline publishing nothing) → may jump the queue, still
needs your approval; P1 = a job failing or degraded; P2 = cosmetic / docs.

**Budget caps** (so the team cannot run away with usage): ≤ 1 WP built per day,
≤ 3 WPs approved per week, ≤ 2 QA rounds per PR (then it is escalated to you),
each run has a turn limit, Quant/PM/CEO share one Saturday run.

---

## 5. Where the state lives

The code repo is public, so the team's memory is split:

| What | Where | Why |
|---|---|---|
| Charter, agent definitions, playbooks (commands) | public repo: `docs/agent_team/`, `.claude/agents/`, `.claude/commands/` | they are code-like and reviewed by PR |
| WP specs once approved | public repo: `docs/architecture/workplan.yaml` + `STATUS.md` (added in the Engineer's PR) | keeps the existing `/execute-wp` contract |
| Code changes | PRs on the public repo (code only, no portfolio data) | normal review |
| **Inbox / backlog, incidents, owner briefs, Quant memos, ops log** | **private GitHub repo `bharat-intelligence-ops`** (issues + labels) — recommended. Fallback: a git-ignored local folder `ops/` | they mention P&L, holdings, alerts; issues work on your phone, have labels for approval, and cloud agents can reach them |

Labels in the ops repo: `type:incident|hypothesis|request|wp|brief`,
`sev:P0|P1|P2`, `status:new|triaged|spec|proposed|approved|building|in-qa|done|rejected`,
`role:ops|quant|pm|ceo`. **You approve a WP by adding `status:approved`** (or
replying "approve"). The kill switch is one label on a pinned issue,
`agents:paused`, plus a local `ops/PAUSE` file — every playbook checks both
first and stops.

---

## 6. Guardrails (in every agent file; QA checks them on every PR)

- No merge, no push to `main`, no force-push, no branch deletion.
- No migrations, no production writes, no env-var changes, no spend — these are
  listed for the owner as manual steps.
- No trading, no orders, no investment advice. The Quant writes about **the
  system's** method and evidence, not about what the owner should buy.
- No portfolio data (holdings, P&L, alert text about holdings) in anything public.
- No secrets in issues, PRs, logs or commits.
- Model IDs only in `data/model_config.py`; Anthropic clients via
  `data.llm_utils.anthropic_client`; no silent exception handlers; tests never
  touch live APIs or the live DB (all CLAUDE.md rules).
- Agents cannot edit `.claude/agents/*`, `.claude/settings*.json`,
  `docs/agent_team/CHARTER.md` or CI workflows — changes to the team's own rules
  go through you.
- Every number cites its source; every "significant" carries n and an interval.

---

## 7. Data access for the agents

| Agent | Needs | How |
|---|---|---|
| Ops | job runs, invariants, schema, CI | existing read-only scripts (`weekly_audit.py --days 1 --json`, `verify_pipeline_publish.py`, `check_schema.py`), new `skill_api.py health` (`/api/system/health`), `gh run list` for CI |
| Quant | evidence pack, outcomes, calibration | `build_architect_pack.py --out ops/pack/…` (aggregates only, keeps the tracked copy clean), `skill_api.py postmortem\|regime` |
| PM, CEO | inbox, memos, STATUS, workplan | `gh issue …` on the ops repo, Read |
| Engineer, QA | the code, tests | git, pytest, `gh pr …` |

Today the evidence pack reads Supabase with the **service** key (full write).
For agents running in the cloud, phase 3 adds a **read-only Postgres role** for
them (SQL you run once); until then the cloud runs use only the API.

---

## 8. Where the agents run

| Option | Pros | Cons |
|---|---|---|
| **A. Local scheduled tasks** (Claude desktop app, this PC) — recommended to start | already has `.env`, `gh` login, Python env; zero new secrets; fastest to bring up | runs only when the PC is on and the app open |
| B. Cloud scheduled routines (Claude Code on the web) | runs 24×7, independent of the PC | needs an environment with `DASHBOARD_API_KEY`, `gh` access to the private ops repo; read-only DB role first |
| C. GitHub Actions + Claude Code action | fully headless, secrets in GitHub | billed per API token, more YAML, the repo is public (logs too) |

Plan: **A for phases 1–2, B in phase 3** once two supervised weeks look right.

---

## 9. Execution phases

**Phase 0 — foundations ✅ built 2026-12-17 (branch `ops/agent-team`)**
- `docs/agent_team/CHARTER.md` (mission, metrics, guardrails, decision rights)
- six agent files in `.claude/agents/` with tool limits (QA has no edit tools)
- playbooks: `/ops-daily`, `/board-weekly` (Quant → PM → CEO), `/build-next`
  (Engineer → QA), `/qa-review <PR>`, `/ops-request "<idea>"` (owner drops an idea in the inbox)
- `skill_api.py health` (read-only) + test; `build_architect_pack.py --out`
- private repo `anand62002/bharat-intelligence-ops`: labels, #1 control (kill switch), #2 ops log
- **Owner step:** the API skills need `BI_API_URL` (the live Railway URL — the
  default one returns "Application not found") and `DASHBOARD_API_KEY` in `.env`.
  Until then Ops and Quant work from the database scripts and report the API as down.
- Known limit: Bash rules are prompt-level (agent files + charter + QA), not
  enforced by the harness. Phase 2 adds a GitHub ruleset on `main`
  (PR required) once your own merge flow is settled.

**Phase 1 — dry runs with you watching (2–3 days)**
- run `/ops-daily` → check the incidents it files are real and deduped
- run `/board-weekly` → read the brief, approve one small WP
- run `/build-next` → one PR + QA verdict; you merge or reject
- tune prompts from what went wrong

**Phase 2 — scheduled, supervised (2 weeks)**
- local scheduled tasks: Ops Mon–Fri 20:00, Build Mon–Fri 21:00, Board Sat 10:00
- you read the Saturday brief and the PRs; we track QA-FAIL rate, false incidents,
  and how many briefs led to a decision

**Phase 3 — graduate (by track record)**
- move to cloud routines; read-only DB role for agents
- switch the research agent's own auto-PR path off (one road to code)
- optional: auto-merge for docs-only / tests-only PRs after QA-PASS, if
  10 consecutive PRs needed no owner changes; Telegram ping for P0 incidents
