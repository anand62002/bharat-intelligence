# Work package status

Updated by `/execute-wp` (see `docs/FABLE_ARCHITECT_REVIEW.md`, Stage C).
States: TODO · IN_PROGRESS · PR_OPEN · MERGED · MERGED · VERIFIED (production check confirmed) · BLOCKED (reason) · NEEDS_HUMAN (action).

Plan: `workplan.yaml` · Review: `REVIEW.md` · Target: `TARGET_ARCHITECTURE.md` (2026-11-12)

| WP | State | PR | Date | Note |
|---|---|---|---|---|
| WP-001 | MERGED | — (merged directly to main by owner; no PR) | 2026-11-15 | `scripts/verify_pipeline_publish.py` added. 2026-11-13 and 2026-11-14 → PUBLISHED, 24/24 holdings each, 0 suppressed, 0 errors (output below) |
| WP-002 | MERGED | — | 2026-11-15 | Verified by read: `recommendations.danger_drop_pct` exists in production (written 2026-11-14) and `daily_runs.pipeline/details` exist; no SCHEMA_DRIFT in run errors |
| WP-003 | MERGED | — (merged directly to main by owner; no PR) | 2026-11-15 | Equal weights via `data/decision_config.py`; regime multipliers off; discovery weights routed through config; outcome_tracker writes %. NEEDS-PROD: worker log shows `Agent weights: equal (7 × 0.1429)`; watch discovery pass counts for a week |
| WP-004 | MERGED · VERIFIED | — (merged directly to main by owner; no PR) | 2026-11-15 | Code merged. Backfill run by owner 2026-11-15 02:28 (plain `--run`, backup `logs/outcome_scores_backup_20261115_022824.json`); verified: composite_score non-null 283/300, resolved t90 rows with a score 153/155, re-run finds 0 to update. VERIFIED IN PROD 2026-11-22: portfolio outcome rows 16–22 Nov carry composite_score 24/24 every day and validation_kappa 21–24/24 (the gaps are holdings whose narrative fell back to the template and skipped the judges). Root cause also included the fact-checker overwriting `gov_check.validation` (kappa lost on every published rec). Dry-run backfill on prod: 235 rows fillable (183 with possibly post-call scores). NEEDS_HUMAN after merge: run `python scripts/backfill_outcome_scores.py --run` (or `--run --exclude-reconfirmed`, 52 rows; see `pr/WP-004.md`), then check `count(*) where composite_score is not null` ≥ 150 |
| WP-005 | MERGED · VERIFIED | — (merged directly to main by owner; no PR) | 2026-11-15 | `tracked_job` wraps all 26 worker jobs (OK/WARNING/FAILED rows + output + LLM tokens); orchestrator/discovery log only crashes. 22 daily jobs scheduled. VERIFIED IN PROD 2026-11-22: 22 distinct pipelines logged on every day 16–21 Nov (target ≥ 18). portfolio_risk was the one gap (NaN in its output) — fixed in WP-023 |
| WP-006 | MERGED | — (merged directly to main by owner; no PR) | 2026-11-15 | `scheduler/invariants.py` (7 jobs) + 19:00 `job_watchdog` → CRITICAL `JOB_INVARIANT` alerts, deduped per job/day; on `/api/system/health` and the weekly audit. NEEDS-PROD: live drill |
| WP-007 | MERGED | — (merged directly to main by owner; no PR) | 2026-11-15 | `db/contract.py` + `scripts/check_schema.py` (worker start-up + weekly audit). First prod run found 3 writes to columns that never existed (target-updater alerts, data-quality alert, sentiment flag) — fixed; check now exits 0 |
| WP-008 | MERGED | — (merged directly to main by owner; no PR) | 2026-11-15 | CI uses dummy keys + `-m "not integration"`; conftest guard fails any test building a live Supabase/Anthropic/OpenAI client; 80 offending tests fixed. Suite passes with keys unset (3612). NEEDS-HUMAN: delete repo secrets `SUPABASE_SERVICE_KEY`, `ANTHROPIC_API_KEY`, `SUPABASE_URL`; optionally delete 3 test rows from `forward_estimates_cache` |
| WP-009 | MERGED | — (merged directly to main by owner; no PR) | 2026-11-15 | AST policy test + allowlist of 173 silent broad handlers (only shrinks); new silent handlers fail CI. Test-only |
| WP-010 | MERGED | — (merged directly to main by owner; no PR) | 2026-11-15 | 29 silent handlers → WARNING (orchestrator, discovery, target updater, outcome tracker, paper book, portfolio monitor); synthesis failures reach the run ledger; allowlist 173 → 144 |
| WP-011 | MERGED | — (merged directly to main by owner; no PR) | 2026-11-16 | Regime detector 06:30 → 05:45 IST so the 06:00 orchestrator reads today's regime; schedule-order test added. NEEDS-PROD: today's market_regime row exists at the 06:00 run |
| WP-012 | MERGED | — (merged directly to main by owner; no PR) | 2026-11-16 | `candidates` table: migration applied by owner 2026-11-16 (count 0); mirrored in schema.sql; added to db/contract.py — check_schema exits 0 |
| WP-013 | MERGED | — (merged directly to main by owner; no PR) | 2026-11-16 | `data/candidate_ledger.py`; discovery writes one row per screened symbol (features from the pre-screen) and updates deep-analysed rows; multibagger picks recorded. NEEDS-PROD: ≥150 discovery rows after the next 10:30 run |
| WP-014 | MERGED | — (merged directly to main by owner; no PR) | 2026-11-16 | `label_candidates()` at 18:30: t30/t90 alpha (same formula as recommendation_outcomes), one batch download per run date via a shared price-on-date helper; no-price rows counted failed. NEEDS-PROD: details.output.candidates_labelled; ≥100 labelled from ~2026-12-17 |
| WP-015 | MERGED | — (merged directly to main by owner; no PR) | 2026-11-16 | `gate_score` (= aggregate_kappa, quality × agreement) in to_dict + API `gateScore`; every gated holding gets a portfolio candidates row, published or suppressed; discovery gate score on deep rows; thresholds unchanged. NEEDS-PROD: portfolio rows with gate_score = holdings analysed |
| WP-016 | MERGED · VERIFIED | — (merged directly to main by owner; no PR) | 2026-11-16 | `agents/contracts.py` + real recorded agent outputs; contract test found 8 consumer reads of keys no agent emits — all fixed (prompt price was ₹N/A for every holding, P7-C cap never fired, warren failures looked valid, metadata ATR/years never saved, sentiment event class NULL). KNOWN_MISSING empty. VERIFIED IN PROD 2026-11-22: 0 of 72 portfolio rows (20–22 Nov) say "₹N/A"; ATR saved on 69/72, data years on 59/72 |
| WP-017 | MERGED | — (merged directly to main by owner; no PR) | 2026-11-16 | `agents/shadow_model.py` (numpy logistic + isotonic, weekly walk-forward with no label leakage, weekly-cluster 90% intervals, incumbents compared) + read-only `scripts/evaluate_shadow_model.py`. Today: insufficient data: 0 rows, 0 weeks — first real t+30 report ~Feb 2027 |
| WP-018 | MERGED | — (merged directly to main by owner; no PR) | 2026-11-16 | Code computes every number (`scheduler/decision.py`); LLM writes narrative + BUY→HOLD veto only; any synthesis/judge failure publishes the decision with a templated narrative; rollback `DECISION_SOURCE='llm'`. Thresholds 65/45/30 (owner, provisional). Fable review: REQUEST CHANGES → all 10 findings fixed with tests. NEEDS-PROD: 20 runs with synthesis_failed = 0 |
| WP-019 | MERGED | — (merged directly to main by owner; no PR) | 2026-11-16 | `size_from_probability`: BASE for every call until a band's 90% Wilson lower bound > 55% with n ≥ 30, then CONVICTION for that band; discovery + portfolio pipeline sized from calibrated bands. Today: every band BASE (LB 15–39%). NEEDS-PROD: new paper positions labelled BASE |
| WP-020 | TODO | — | — | Cut the judge panel to grounding plus one shadow judge (evidence precondition) |
| WP-021 | MERGED | — (merged directly to main by owner; no PR) | 2026-11-21 | 06:00 pipeline saves one HOLDING_REVIEW per open holding (exit_signal + thesis INTACT/WEAKENED/BROKEN, stop/target read from holdings, never BUY), supersedes yesterday's; /api/portfolio adds reviewAction/thesisStatus; reviews excluded from /api/recommendations; invariant live reviews = open holdings. NEEDS-PROD: counts after next run |
| WP-022 | MERGED | — (merged directly to main by owner; no PR) | 2026-11-21 | `/api/backtest/summary` returns strategy=technical_rule_only, survivorship_bias, caveat, worstTrade, alphaMeanOverStd (old keys kept); backtester docstrings corrected; dashboard panel relabelled + caveat shown |
| WP-023 | MERGED | — (merged directly to main by owner; no PR) | 2026-11-21 | Pack reads runs by pipeline (orchestrator 9 / discovery 288, matches group-by), suppression per symbol analysed, Job ledger + Candidate ledger sections, paper book by source, n + 90% interval on every rate. Found + fixed: portfolio_risk never logged (NaN in output broke the ledger insert) |
| WP-024 | MERGED | — (merged directly to main by owner; no PR) | 2026-11-21 | Breeze job, branch, module and deps removed; run_discovery_node deleted; CLAUDE.md corrected per REVIEW §4 + architecture-review section; EXECUTION_PLAN points to STATUS; ARCHITECTURE.md is a pointer; 2 stale docs deleted. Found: options run on VIX fallback daily (Trendlyne cookie) — needs owner |
| WP-025 | MERGED | #239 | 2026-12-13 | `agents/residual_alpha.py` + report + pack section. First read: residual alpha +0.24 pts [−1.82, +2.29] (107 resolved calls) and −0.20 [−1.81, +1.42] (108 paper positions); raw alpha ~0. Fixed: alpha_t90/t30 are fractions, market_cap in rupees; 9 WP-008 guard errors in tests. NEEDS-PROD: candidate-ledger fit once ≥60 t+30 labels (~Jan 2027) |
| WP-026 | MERGED | #240 | 2026-12-13 | `agents/postmortem.py`: every resolved call labelled, computed on read. 177 resolved: WORKED 66, NO_EDGE 76, MARKET_DRAG 16, TIMING 15, STOPPED_THEN_RECOVERED 3, THESIS_BROKE 1, NO_DATA 0. Evidence pack 'Post-mortem' + `postmortem` on /api/performance/outcomes (background-cached, never blocks) |
| WP-027 | MERGED | #241 | 2026-12-13 | `agents/exposure_gate.py`, SHADOW (changes nothing): market_state once per run + per-BUY PASS/BLOCK on metadata, ledger and daily_runs. First live state: ceiling 100%, drawdown COOLDOWN (holdings 12.2%, paper 7.1%), 0 distribution days. Fixed on the way: portfolio_risk snapshots unsaved since 09-18 (NaN), impact cost ~25× too high, discovery NameError dropping non-BUY-technical calls since 11-30. NEEDS-PROD: exposure_gate count = BUY count after 06:00 + 10:30 |
| WP-028 | MERGED | #242 | 2026-12-13 | 2–4 rule-built thesis claims saved at entry (BUY + new discovery calls); HOLDING_REVIEW tests them (BROKEN ≥ half fail, WEAKENED one), WP-021 rule as fallback; /api/portfolio thesisClaims. NEEDS-PROD: live reviews carry claims or thesis_rule=fallback |
| WP-029 | PR_OPEN | #243 | 2026-12-13 | Results note: 19:15 IST job writes a ≤150-word portfolio_alerts INFO RESULTS_NOTE per holding that reported (YoY/QoQ/margin + thesis claims re-tested in code; Haiku wording rejected if it cites any other number → template). Also: Fixie proxy password no longer logged. NEEDS-PROD: a note per reporting holding next results season |
| WP-030 | TODO | — | — | Discovery Filters 8 (relative strength) and 9 (post-results drift) |
| WP-031 | TODO | — | — | Project skills in .claude/skills for interactive review |

## WP-001 — production check output

`python scripts/verify_pipeline_publish.py --date 2026-11-14` (exit 0):

```
daily_runs (orchestrator): status=OK symbols_processed=24 errors=0
  details.reasons = {'agent_run_failed': 0, 'synthesis_failed': 0, 'synthesis_fallback': 0, 'suppressed_by_judges': 0}
  details.errors  = []
recommendations (is_discovery=false): 24 rows
  AVOID        6
  HOLD         16
  SELL         2
VERDICT: PUBLISHED
```

2026-11-13: same shape: 24 rows (AVOID 3, HOLD 17, SELL 4), PUBLISHED, exit 0.
`daily_runs where pipeline='orchestrator'` = 2 rows; non-discovery non-SUPPRESSED recommendations = 48.
