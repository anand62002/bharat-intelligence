# Bharat Intelligence — Investment-Grade Execution Plan
### Target: 6.0 → 8.8 / 10 System Robustness
*Last updated: 2026-11-21 — superseded as a tracker by `docs/architecture/STATUS.md`*

> **Standing rules (apply after every build):**
> 1. Update `CLAUDE.md` — new files, tables, endpoints, env vars, resolved issues
> 2. Update this file — mark completed items ✅, update status column, add date completed

---

## 🗂️ VISUAL PROGRESS TRACKER

| # | Item | Phase | Status | Completed |
|---|---|---|---|---|
| Pre-1 | Run `earnings_calendar` SQL migration | Pre-work | ✅ **DONE** | 2026-05-04 |
| Pre-2 | Seed 150 historical RAG events | Pre-work | ✅ **DONE** | 2026-05-04 |
| 9 | Railway + Vercel log analysis | Step 9 | ✅ **DONE** | 2026-05-09 |
| P0-A | Sector-specific WACC (valuation_scenarios + warren_bot) | Phase 0 | ✅ **DONE** | 2026-05-04 |
| P0-B | Stock-specific macro sensitivities | Phase 0 | ✅ **DONE** | 2026-05-04 |
| P0-C | warren_bot notes column bug | Phase 0 | ✅ **DONE** (already fixed) | 2026-05-04 |
| P0-D | DCF owner earnings maintenance capex (0.6×) | Phase 0 | ✅ **DONE** | 2026-05-04 |
| P0-E | Discovery CRITICAL tier data quality gate | Phase 0 | ✅ **DONE** | 2026-05-04 |
| P0-F | Replace index-level FII filter → institutional_holding_pct | Phase 0 | ✅ **DONE** | 2026-05-04 |
| P1-A | Historical backtest framework | Phase 1 | ✅ **DONE** | 2026-05-09 |
| P1-B | Options real data feed (ICICI Breeze Connect) | Phase 1 | ✅ **DONE** | 2026-05-11 |
| P1-C | GPT-4o-mini as independent 3rd validation judge | Phase 1 | ✅ **DONE** | 2026-05-11 |
| P1-D | Calibrate composite score thresholds (75/58/30) | Phase 1 | ✅ **DONE** | 2026-05-04 |
| BF-1 | yfinance 1.2.0 progress=False silent failure (all prices stuck) | Bug Fix | ✅ **DONE** | 2026-05-12 |
| BF-2 | Discovery screener: NaN close, wrong FII field, threshold 3/5 | Bug Fix | ✅ **DONE** | 2026-05-12 |
| BF-3 | FII stale-zero filter (institutional.py) | Bug Fix | ✅ **DONE** | 2026-05-12 |
| BF-4 | India macro news monitoring (macro.py) | Enhancement | ✅ **DONE** | 2026-05-12 |
| BF-5 | Historical events embeddings backfill (98→150/150) | Data | ✅ **DONE** | 2026-05-12 |
| BF-6 | ARIA partial sell support + backend field-clobber fix | Enhancement | ✅ **DONE** | 2026-05-12 |
| BF-7 | Symbol resolution: SHAKTIPUMPS, GEVERNOVA, ELFORGE | Bug Fix | ✅ **DONE** | 2026-05-12 |
| P2-A | Data provider diversification (yfinance fallback) | Phase 2 | ✅ **DONE** | 2026-05-12 |
| P2-B | RAG corpus auto-refresh monthly job | Phase 2 | ✅ **DONE** | 2026-05-12 |
| P2-C | Portfolio-level concentration alerts | Phase 2 | ✅ **DONE** | 2026-05-12 |
| P2-D | Earnings calendar auto-population job | Phase 2 | ⬜ TODO | — |
| P3-A | Position sizing output in recommendations | Phase 3 | ✅ **DONE** | 2026-05-13 |
| P3-B | Correlation-aware portfolio alerts | Phase 3 | ✅ **DONE** | 2026-05-14 |
| P3-C-BE | Trendlyne analyst targets scraper — consensus target, buy/hold/sell dist, EPS (Pillar B+E) | Phase 3 | ✅ **DONE** | 2026-05-15 |
| P3-C-P1 | Trendlyne Pillar 1 — fundamentals 10-yr series (screener.in fallback tier-2) | Phase 3 | ✅ **DONE** | 2026-05-16 |
| P3-C-P2 | Trendlyne Pillar 2 — corporate actions → earnings_calendar daily refresh | Phase 3 | ✅ **DONE** | 2026-05-16 |
| P3-C-P3 | Trendlyne Pillar 3 — DVM scores in discovery pre-screen | Phase 3 | ✅ **DONE** | 2026-05-16 |
| P3-C-P5 | Trendlyne Pillar 5 — BSE filings + insider sentiment in sentiment agent | Phase 3 | ✅ **DONE** | 2026-05-16 |
| P3-C-P6 | Trendlyne Pillar 6 — Insider/SAST signal in institutional agent | Phase 3 | ✅ **DONE** | 2026-05-16 |
| P3-D | Screener.in consolidated preference + Sales+/quarterly fix | Phase 3 | ✅ **DONE** | 2026-05-15 |
| P3-E | Trendlyne F&O memory cleanup (compile→compact dict, gc.collect) | Phase 3 | ✅ **DONE** | 2026-05-15 |
| DB-1 | Discovery tab blank (valid_till filter removed from 7→14d fallback) | Dashboard | ✅ **DONE** | 2026-05-15 |
| DB-2 | Governance stoploss dedup (holding_id + WebSocket broadcaster fix) | Dashboard | ✅ **DONE** | 2026-05-16 |
| DB-3 | Data source health panel in Governance tab (/api/system/health) | Dashboard | ✅ **DONE** | 2026-05-15 |
| DB-4 | Stale recs notice on Discovery tab when ideas are from prior day | Dashboard | ✅ **DONE** | 2026-05-15 |
| DB-5 | Recs tab empty state → link to health panel | Dashboard | ✅ **DONE** | 2026-05-15 |
| DB-6 | Performance tab — needs recommendation_outcomes seeding | Dashboard | ✅ **DONE** | (already built — PerformanceTab component + /api/performance/* endpoints existed) |
| DB-7 | Market tab — live news feed integration (Google News RSS per symbol) | Dashboard | ✅ **DONE** | 2026-05-17 |
| DB-8 | Portfolio recs tab — filter by portfolio holdings (only show recs for held stocks) | Dashboard | ✅ **DONE** | 2026-05-17 |
| DB-9 | ARIA — "What ran today?" button + daily_run context type | Dashboard | ✅ **DONE** | 2026-05-17 |
| DB-10 | Screener Export-to-Excel fallback — `_parse_screener_excel()` rewrites `Data Sheet` parser; POST to `/user/company/export/{id}/`; OPM% + EPS computed from raw fields; 31 tests; RELIANCE 10yr verified | Backend | ✅ **DONE** | 2026-05-17 |
| P4-A | Warren bot commentary grounding fix | Phase 4 | ✅ **DONE** | 2026-05-16 |
| P4-B | Symbol resolution cache persistence (DB-backed) | Phase 4 | ✅ **DONE** | (already built) |
| P4-C | Governance numerical grounding check | Phase 4 | ✅ **DONE** | 2026-05-16 |
| P4-D | Replace Breeze with Angel One SmartAPI — live options chain (lowest priority) | Phase 4 | ⏸ **DEFERRED** (ADR-008: no paid/new data feed until the candidate ledger shows what a feed would change). Breeze itself removed 2026-11-21 (WP-024) | — |
| BF-8 | Discovery save silent failure — missing required DB columns + discoveries.append gate | Bug Fix | ✅ **DONE** | 2026-05-16 |
| BF-9 | Health panel daily_runs.status + agents_run column errors | Bug Fix | ✅ **DONE** | 2026-05-16 |
| BF-10 | Governance WebSocket broadcaster pushing all 107 raw alerts (bypassing dedup) | Bug Fix | ✅ **DONE** | 2026-05-16 |
| BF-11 | Synthesis 529 Overloaded — 3-attempt retry with 15s/45s backoff | Enhancement | ✅ **DONE** | 2026-05-16 |
| BF-12 | ARIA "What ran today?" shows 0/0/0 — snake_case vs camelCase mismatch in daily_run ARIA intro | Bug Fix | ✅ **DONE** | 2026-05-17 |
| BF-13 | Market pulse cards all showing "—" — yfinance 1.2.x `(Price,Ticker)` MultiIndex + deprecated `group_by`/`progress` params | Bug Fix | ✅ **DONE** | 2026-05-18 |
| BF-14 | All 24 symbols SUPPRESSED silently — added DATA_DEGRADATION status to daily_runs + governance panel diagnosis | Enhancement | ✅ **DONE** | 2026-05-18 |
| BF-15 | Railway IP blocked by screener.in Cloudflare + Trendlyne WAF — `data/proxy_session.py` proxy abstraction; SCRAPERAPI_KEY / FIXIE_URL env vars; `/api/debug/scraper-health` endpoint; test script | Enhancement | ✅ **DONE** | 2026-05-18 |
| BF-15b | ScraperAPI SSL cert error in Railway container — `session.verify=False` for ScraperAPI CONNECT tunnel; fixed misleading test summary | Bug Fix | ✅ **DONE** | 2026-05-18 |
| BF-16 | Consensus gate — single-agent BUY prevention: `_apply_consensus_gate()` in orchestrator; 0 bulls→HOLD−20, 1 bull+2 bears→HOLD−15, 1 bull neutral→BUY−10 caveat; discovery CRITICAL tier also gated. Hallucination false-positives: `fact_check.txt` metric-specific tolerances (PE±15%, rev±20%, ROCE±10%); remove unverifiable derived claims (upside_pct, danger_drop_pct) from Haiku check | Enhancement | ✅ **DONE** | 2026-05-22 |
| BF-17 | Discovery pre-screen Filter 2 — replace flat `PE < 50` with sector-relative three-tier logic. `_get_sector_pe()` upgraded to three-layer lookup: (1) live rolling median from `sector_pe_snapshots` via `compute_rolling_longrun_pe()` — auto-activates at ≥90 data points; (2) `SECTOR_LONGRUN_PE` (sector_valuation.py, 5-yr structural median); (3) `DEFAULT_SECTOR_PE` 22x. Two-static-map architecture documented: `SECTOR_PE_MAP` (fundamental.py) = current-year forward scoring; `SECTOR_LONGRUN_PE` = structural median for regime classification + discovery. | Enhancement | ✅ **DONE** | 2026-05-23 |
| ⏳ **OPS-1** | **ScraperAPI subscription** — currently on free tier. Monitor 2026-05-18 + 2026-05-19 full pipeline runs. If screener.in / Trendlyne reach directly (no 405/Errno101), proxy is background insurance only. **Buy $29/month plan if direct gets blocked again.** URL: https://www.scraperapi.com/ → Residential plan | Ops | 🔔 **REVIEW BY 2026-05-20** | — |
| P5-A | Enhanced outcome tracker + agent attribution | Phase 5 | ✅ **DONE** | 2026-05-18 |
| P5-B | Paper portfolio simulation mode | Phase 5 | ✅ **DONE** | 2026-05-18 |
| P5-C | Recommendation outcome seeder — backfill open recs into recommendation_outcomes table | Phase 5 | ✅ **DONE** | 2026-05-17 |
| P5-D | Forward outcome poller — batch live price snapshot daily at 16:30 IST + t+30 milestone; `run_forward_polling()` in outcome_tracker.py; new DB columns (price_live/alpha_live/return_live/days_live + price_t30/outcome_t30) | Phase 5 | ✅ **DONE** | 2026-05-20 |
| P5-E | Attribution dashboard — `LivePerformancePanel` (live open positions table, avg alpha, by-action tiles); `AgentAttributionPanel` upgraded to show live attribution before 90d data; 2 new API endpoints (`/api/performance/live`, `/api/attribution/live`) | Phase 5 | ✅ **DONE** | 2026-05-20 |
| P6-A | System performance dashboard — `ConfidenceCalibrationChart` (5 confidence tiers, expected vs actual hit rate); `TopCallsPanel` (top 5 best/worst calls by t90 alpha); new `/api/performance/calibration` endpoint; all empty-state-safe | Phase 6 | ✅ **DONE** | 2026-05-23 |
| P6-B | Backtest results panel — `BacktestPanel` in PerformanceTab; TRAIN/TEST/FULL split selector; summary tiles (avg hit rate/alpha/Sharpe/max DD); monthly runs table; wires to `/api/backtest/summary`; empty-state: "runs on 1st of month" | Phase 6 | ✅ **DONE** | 2026-05-23 |
| GOV-1 | Data leakage audit — `governance/performance_tracker.py`: `LeakageViolation` + `DataLeakageReport` dataclasses; `_check_technical_temporal_integrity()` (BLOCKING: ohlcv_last_date > signal_ts+1d; WARNING: stale >7d); `_check_fundamental_temporal_integrity()` (WARNING: data_as_of > signal_ts); `_check_rag_temporal_integrity()` (BLOCKING: matched_event.event_date > signal_ts); `audit_data_leakage()` called pre-consensus-gate in `synthesise_node()`; violations stored in `synthesis_data.metadata.leakage_violations`; `ohlcv_last_date` added to technical.py; `data_as_of` added to fundamental.py; 43 tests | Governance | ✅ **DONE** | 2026-05-24 |
| P6-C | Market tab: daily Morning Brief + Closing Digest — `agents/market_digest.py`; single Haiku call → `{market_mood, summary, key_events, top_themes, sectors_in_focus, nifty_signal}`; keyword fallback; `db/migrations/create_market_digests.sql`; worker 08:45 IST (MORNING) + 16:20 IST (CLOSING); `GET /api/market/digest`; `MarketDigestPanel` React component with mood colour coding + impact badges | Phase 6 | ✅ **DONE** | 2026-05-24 |
| P6-D | Elite News Intelligence Engine — D-1: `get_bse_announcements()` BSE corporate filings feed; D-2: `_batch_classify_headlines()` Janus-Q batch event classifier (8 classes, 0.5–3.0× multipliers); D-3: `_temporal_weight()` temporal decay (event-specific half-lives 2–48h); D-4: `_call_finbert_hf()` FinBERT HF Inference API ensemble (0.6×FinBERT+0.4×Haiku on top-5); `HF_API_TOKEN` optional; all in `agents/sentiment.py` | Phase 6 | ✅ **DONE** (D-1/2/3/4) | 2026-05-24 |

| BF-18 | **Model ID deprecation** — `claude-sonnet-4-5` + `claude-opus-4-5` retired same wave as ARIA's `claude-sonnet-4-20250514` (June 15 2026). Caused silent synthesis fallback for ALL symbols daily — `_fallback_synthesis()` ran instead of Claude, making fundamental agent the sole driver of all entry/target/stoploss values. Fixed: `CLAUDE_MODEL` → `claude-sonnet-4-6` in orchestrator.py; `JUDGE_MODEL_SONNET` → `claude-sonnet-4-6`, `JUDGE_MODEL_OPUS` → `claude-opus-4-8` in synthesis_validator.py. Also note: SUPPRESSED entries in the errors list are **not errors** — they are the quality gate working; the `errors` list name is misleading. | Bug Fix | ✅ **DONE** | 2026-06-16 |
| P7-A | **Fable 5 Synthesis Upgrade** — Replace `claude-sonnet-4-6` with `claude-fable-5` as synthesis model. Add `thinking={type:"adaptive"}` to synthesis API call (adaptive thinking self-allocates reasoning depth to hard financial cases). Expected gains: better contradiction detection across 7 agent signals, calibrated confidence (stops inflating to 70–75% when evidence is mixed), deeper causal reasoning ("PE at 42x with 5% growth — premium unjustified"). Remove `temperature` param (not supported on Fable 5 with adaptive thinking). Update `CLAUDE_MODEL` default in orchestrator.py. Cost: ~3–4× synthesis cost per run (offset by fewer false BUYs reaching paper portfolio). Await Fable 5 account availability. | Phase 7 | ✅ DONE 2026-10-02 — synthesis moved to `claude-opus-5-5` (not Fable 5: a live `client.models.list()` showed the project was working from a May-2026 model list that topped out at Opus 4.8 and had missed six releases). `CLAUDE_MAX_TOKENS` 2048 → 4096 — on adaptive-thinking models the thinking tokens share that ceiling, and truncation here is silent and total (JSON fails to parse, symbol dropped). Both env-overridable. **Observation window open — watch kappa/suppression before recalibrating.** | — |
| P7-B | **Fable 5 Lead Validation Judge** — Replace `claude-opus-4-8` judge with `claude-fable-5` + adaptive thinking as the "opus" judge in synthesis_validator.py. Current judges (GPT-4o-mini + Sonnet + Opus) reach κ≈0.25–0.40 because three heterogeneous LLMs disagree on subjective rubric interpretation. Fable 5's deeper reasoning produces more grounded scores for `data_provenance` and `logic_coherence`. Also update kappa threshold calibration — current 0.40 may need recalibration once Fable 5 changes the distribution. Add `"fable": "claude-fable-5"` to JUDGE_MODELS, remove `"opus"`. | Phase 7 | ✅ DONE 2026-10-02 — opus judge moved to `claude-opus-5-5`, and `JUDGE_MAX_TOKENS` 150 → 500. The token ceiling was the bigger defect: 25 truncated Opus replies in a single 8-minute log window, i.e. effectively EVERY opus judge call was failing `json.loads`, being dropped, and leaving kappa computed from 2 raters instead of 3. That alone plausibly explains the chronically low aggregate kappa (0.359 vs a 0.30 threshold). **Kappa recalibration pending the observation window.** | — |
| P7-C | **Data Density Firewall — No Silent Degradation** — Root cause: when screener.in returns 3yr history instead of 10yr, all fields are present (not None) so DataCompletenessValidator passes, but DCF/CAGR computed on 3 data points is hallucination-quality. Fix: (1) Add `data_years_available` field to fundamental result dict (count of non-null annual revenue rows). (2) If `data_years_available < 5` → emit INSUFFICIENT_DATA (not partial). (3) Do NOT compute intrinsic_value, eps_cagr, revenue_cagr on < 5yr data — set these fields to None and flag as `data_quality = "ESTIMATED"`. (4) Add `data_years` to synthesis prompt agent block so Claude/Fable 5 sees "fundamental: BUY score=72, data_years=3 ← low confidence". (5) `_format_agent_outputs()` renders `data_years < 5` as explicit data-gap warning same as INSUFFICIENT_DATA. (6) Screener HTML-parse fallback: if parsed revenue array has < 3 valid years AND Excel export fails → return NO_DATA, never fabricate. | Phase 7 | ✅ DONE 2026-08-04 — `valuation_scenarios` blocks DCF/CAGR under 5yr history (INSUFFICIENT_DATA); `{data_years}` + `{data_quality_label}` injected into synthesis prompt | — |
| P7-D | **Signal Independence Architecture** — Structural fix for fundamental agent dominance. Currently: (a) fundamental is only agent with entry_low/entry_high/target/stoploss — all other agents contribute signal+score only; (b) synthesis fallback pulls 100% of price levels from fundamental; (c) no check that technical confirms fundamental's entry level. Fix: (1) Make technical agent produce binding entry/stoploss levels from ATR-based zones (already in detail.targets — promote to top-level rec fields). (2) Synthesis prompt: explicitly instruct "entry zone must reconcile fundamental fair value with technical support level — do not use fundamental entry if price is far above technical support". (3) `_build_recommendation()`: when synthesis unavailable, average fundamental + technical targets instead of fundamental-only. (4) Add `signal_diversity_score` to rec metadata: count of agents with BUY vs neutral vs AVOID — dashboard shows this so user can see if BUY was unanimous or fundamental-only. | Phase 7 | ✅ DONE 2026-08-04 — ATR entry floor (price − 1×ATR) injected as `{atr_entry_zone}`; prompt requires entry_low ≥ floor and flags technical/fundamental divergence; ATR fields persisted to rec metadata | — |
| P7-E | **Fable 5 Structured Adversarial Debate** — Replace current single-pass synthesis (all agents → one Claude call → JSON) with a two-pass structure: **Pass 1 (Devil's Advocate)**: Fable 5 is instructed to find the strongest bear case FIRST, assuming it will recommend SELL. Forced to mine all bearish signals before seeing the synthesis output. **Pass 2 (Synthesis)**: Given Pass 1 bear case, Fable 5 now weighs bull vs bear objectively. This prevents the current "narrative lock-in" where Claude reaches a BUY conclusion in the first paragraph and then cherry-picks supporting evidence. Requires ~2× Claude calls per symbol. Expected: fewer unjustified BUY promotions, better-calibrated confidence on marginal cases, more honest bear cases in recommendations. | Phase 7 | ⬜ TODO (await Fable 5 access) | — |
| P7-F | **Partial/Degraded Data Alerting** — Add a `data_quality_summary` to each daily run: (1) per-symbol flag for which data source was used (screener full / screener partial / trendlyne fallback / yfinance only / NO_DATA). (2) Alert via portfolio_alerts when > 30% of symbols in a run used degraded data. (3) Dashboard Governance tab: "Data Source Quality" panel showing per-run data source breakdown. (4) Synthesis prompt: inject explicit data quality preamble — "WARNING: 3 of 7 agents used partial data for this symbol. Treat specific numerical claims with appropriate uncertainty." This ensures Fable 5/Sonnet sees data quality context before reasoning. | Phase 7 | ✅ DONE 2026-08-04 — FULL/FALLBACK/ESTIMATED/UNKNOWN counted per run; DATA_QUALITY_DEGRADED alert above 30%; stored in `daily_runs.agents_run`; `GET /api/governance/data-quality` + `DataSourceQualityPanel` in Governance tab | — |
| P7-H | **Fundamentals Cache — Phase 1: intra-run memoisation** — `fundamental`, `warren_bot`, `mgmt_quality`, `governance_screener` and `insider_signal` (called twice: once by sentiment, once by institutional) each independently call `get_screener_data`/`get_screener_history` for the *same* symbol inside a single run — roughly 9 remote fetches per stock where 2 would do. Fix: a request/run-scoped memo cache in `data/fetchers.py` keyed by (symbol, fn), cleared at run start. Zero staleness risk — it returns exactly the data the same run would otherwise have refetched seconds later. Expected: ~640 → ~150 remote fetches/day, and a matching drop in the 403/rate-limit pressure that pushes the fundamental agent onto degraded yfinance data. No migration, no schema change. | Phase 7 | ✅ DONE 2026-08-04 — `data/run_cache.py`: per-key-locked memoisation with double-checked reads (concurrent duplicates collapse to one fetch, which matters because fundamental/warren_bot/mgmt_quality run in the same `asyncio.gather`); applied to `get_screener_data` + `get_screener_history`; scoped per run in `run_pipeline` and `run_discovery`; saving surfaced on `/api/system/health`. Measured 9 → 2 fetches per symbol (77.8% avoided). 17 tests. | — |
| P7-I | **Fundamentals Cache — Phase 2: persistent cache with decay** — Fundamentals change quarterly; we refetch them daily. Add a `fundamentals_cache` table (symbol, payload JSONB, fetched_at, source, ttl_class) with TTL driven by what the field actually is rather than one flat number: snapshot ratios/PE ~7d, 10-yr annual history ~30d, promoter holding ~30d (quarterly filings). Force a refresh when a symbol's `earnings_calendar` date passes — the one event that genuinely invalidates fundamentals. On a source outage, serve stale-but-flagged data (`data_quality="CACHED_STALE"`, age surfaced in the agent rationale) instead of silently degrading to yfinance, which *improves* quality on blocked days. Precondition for P7-G: Trendlyne MCP allows 2,000 calls/month vs our current ~19,000 — the cache is what makes the MCP option viable at all. | Phase 7 | ✅ DONE 2026-09-09 — `data/fundamentals_cache.py` + `db/migrations/create_fundamentals_cache.sql`. Per-kind TTL (snapshot 7d, history 30d), early invalidation when `earnings_calendar` shows results since the fetch, and a quality rank (screener 3 / trendlyne 2 / yfinance 1) so a degraded fetch can never overwrite a good cached row **and** an outage serves last-known-good real fundamentals instead of thin yfinance data. Layered beneath the P7-H memo. Never raises. 25 tests. **Migration must be run in Supabase.** | — |

**2026-12-13:** Stage 5 (WP-025…WP-031, methods from public trading skills; ADR-009 exposure gate) added to `docs/architecture/workplan.yaml`.

**- ✅ 2026-12-13 WP-025 residual alpha (merged, #239): no edge, and no factor exposure posing as one. WP-026 post-mortem labels (PR #240): 177 resolved calls — WORKED 66, NO_EDGE 76, MARKET_DRAG 16, TIMING 15, STOPPED_THEN_RECOVERED 3, THESIS_BROKE 1. CI workflows fixed (PR-comment 403; deploy/rollback YAML invalid since creation).

- ✅ 2026-12-13 WP-027 exposure gate in SHADOW mode (merged): market state + per-BUY PASS/BLOCK recorded, nothing enforced; promotion only via ADR-009's pre-registered test (≥300 labelled rows, ≥8 weeks). Also fixed: portfolio-risk snapshots unsaved since 18 Sep, impact-cost model ~25× too high, discovery calls dropped by a NameError since 30 Nov.
- ✅ 2026-12-13 WP-028 testable thesis claims (merged): 2–4 rule-built claims saved at entry (BUY + new discovery calls); holdings reviewed against them (BROKEN ≥ half fail, WEAKENED one); WP-021 rule kept as the fallback.
- ✅ 2026-12-13 WP-029 results note (merged): when a holding reports, a ≤150-word note on YoY/QoQ/margin and its thesis claims, numbers computed in code, Haiku wording rejected if it cites any other number. Also fixed: Fixie proxy password was being written to the logs.
- ✅ 2026-12-13 WP-030 discovery Filters 8 (relative strength, top fifth over 6 months) and 9 (post-results drift) (merged); raw values in every candidate-ledger row so ADR-002's walk-forward can judge them.
- ✅ 2026-12-16 WP-031 project skills for Claude Code (portfolio-review, pre-trade-check, trade-postmortem, market-brief) over a read-only `scripts/skill_api.py`; new `GET /api/exposure`; fixed `/api/portfolio/alerts` returning an arbitrary 1,000 of 9,850 unresolved alerts (merged).

Progress is no longer counted here.** "78 / 90 items (87%)" counted features shipped, not outcomes achieved (Fable review, REVIEW.md §4). Since 2026-11-12 the plan is `docs/architecture/workplan.yaml` and progress is `docs/architecture/STATUS.md`; outcomes are measured in the evidence pack (`scripts/build_architect_pack.py`). This file is kept as history.

> **Next up — fundamentals caching, in this order:** P7-H (intra-run memoisation) then P7-I (persistent cache with decay).
> Motivation, from call-site analysis: ~640 remote screener.in/Trendlyne fetches per day (~19,000/month) for data that changes quarterly.
> Orchestrator ≈ 24 symbols × ~9 fetches ≈ 215/day; discovery ≈ 200 pre-screen + 25 deep × ~9 ≈ 425/day. There is no cache at any layer today
> (`screener_snapshot` in the codebase is only a source *label*, not a table). This volume from a single Railway IP is the likely driver of the
> fundamental agent's DEGRADING trend, and it puts us ~10× over the Trendlyne MCP Pro allowance of 2,000 calls/month.

### Session 2026-07-22 additions
| ID | Item | Status | Date |
|---|---|---|---|
| P8-A | **ATR-14 Volatility Stoploss** — `agents/technical.py` computes `atr_14/atr_stoploss/atr_stoploss_pct`; synthesis prompt enforces 2×ATR floor via `{atr_stoploss}` placeholder; orchestrator injects from technical result. Replaces arbitrary 15% flat stoploss. 6 tests added. | ✅ DONE | 2026-07-22 |
| P8-B | **ARIA On-Demand Analyse Command** — `POST /api/analyse` endpoint runs full 10-agent pipeline (dry_run=True, 180s timeout) for any symbol on demand. ARIA detects "analyse SYMBOL" intent → confirmation flow → `<run_analyse>` tag → dashboard calls endpoint + shows result inline. 10 tests added. | ✅ DONE | 2026-07-22 |
| OPS-3 | **Weekly Health Audit** — `scripts/weekly_audit.py` with 9 checks (kappa, daily_runs, alpha_live, trendlyne, discovery, RAG, agent_performance, forward_poller, outcome_seeder). Sunday 07:45 IST worker job (`job_weekly_audit()`). 14 tests added. Exit code 1 on FAIL. | ✅ DONE | 2026-07-22 |

### Session 2026-11-15 — Dashboard redesign (Editorial Research)
| ID | Item | Status | Date |
|---|---|---|---|
| UX-1 | **Design direction** — Claude Design canvas with three working prototypes (Terminal Pro / Modern Fintech / Editorial Research) across Discovery, Recs, Portfolio, Market, desktop + phone. Editorial Research chosen. | ✅ DONE | 2026-11-11 |
| UX-2 | **Design system** — light paper palette, Source Serif 4 / Inter / JetBrains Mono, line icons instead of emoji, readable type scale (was 7–9px), shared primitives in `App.jsx`. | ✅ DONE | 2026-11-11 |
| UX-3 | **Discovery rebuilt** — list + sticky detail, status/sector filters, search, sort, paging, levels bar, agent signals with reasons, loading/empty/no-match states. | ✅ DONE | 2026-11-15 |
| UX-4 | **Portfolio Recs rebuilt** — My holdings filter fixed (never matched before), source filter, summary warnings as notes, upside only with a target. | ✅ DONE | 2026-11-15 |
| UX-5 | **Portfolio rebuilt** — real Add-holding form (averages into held positions), Needs-attention area, sortable table with expandable rows, below-stop wording fix, sector allocation. | ✅ DONE | 2026-11-15 |
| UX-6 | **Market rebuilt** — price tiles, regime strip, Morning/Closing brief with weekend fallback, news topics with loading/error states. Backend: `/api/market/digest` 500 on any parameter fixed (`Optional` import). | ✅ DONE | 2026-11-15 |
| UX-7 | **Phone layout** — bottom tab bar + More sheet, ticker row, full-screen ARIA; every tab and expanded panel verified at 375px and 320px with no clipping. | ✅ DONE | 2026-11-15 |
| UX-8 | **Editorial pass on Performance / Gov Research / Governance** — restyled atoms, serif headings, wrapping grids, scrollable tables, keyboard-operable collapsible headers. | ✅ DONE | 2026-11-15 |
| UX-9 | **Follow-up:** `/api/portfolio` should return each holding's `yfSymbol` so the dashboard can drop its copy of the brand-name aliases (`HOLDING_TICKER_ALIASES`). | ⬜ PENDING | — |
| UX-10 | **Follow-up:** deeper rebuild of Performance / Gov Research / Governance (currently restyled, not redesigned); price-history sparklines on Market need an API that returns intraday/daily series. | ⬜ PENDING | — |

### Session 2026-11-10 (part 2) — Discovery freshness, calibrated confidence, scroll
| ID | Item | Status | Date |
|---|---|---|---|
| BF-31 | **Discovery tab frozen on May calls** — 233 overlapping "valid" rows + top-50-by-upside query crowded out every new find. One live call per symbol, newest first; same fix for `/api/recommendations`. | ✅ DONE | 2026-11-10 |
| CAL-1 | **Calibrated confidence** — `agents/call_calibration.py`: confidence = band's historical P(beat Nifty at 90d). The old number (raw quality score) ran inversely to outcomes. CRITICAL also needs ≥60% calibrated. | ✅ DONE | 2026-11-10 |
| CAL-2 | **Daily re-check** — `agents/discovery_rescorer.py` at 16:45 IST: supersede duplicates, stop/target closes anchored to the call price, thesis re-check (ACTIVE/WEAKENED), confidence refreshed. 90-day calls. Applied to prod: 81 live symbols (42 active / 22 weakened / 13 stopped / 4 target). | ✅ DONE | 2026-11-10 |
| DB-11 | **Scroll everywhere** — visible 9px scrollbars, no nested scroll boxes, clipped tables now scroll both axes with sticky headers. | ✅ DONE | 2026-11-10 |
| BF-32 | **Target extension never ran** — wrong warren_bot key (`intrinsic_value` vs `intrinsic_value_per_share`). Fixed + contract test. | ✅ DONE | 2026-11-11 |
| P8-D | **Exit marker + trailing stop** — EXIT / BOOK PARTIAL / REVIEW / TRAIL / HOLD per holding on the Portfolio tab; stop trails 15% below price above +40% gain. | ✅ DONE | 2026-11-11 |
| P8-E | **Long-horizon multibagger track** — `agents/multibagger_screener.py` + `agents/long_horizon_book.py`, `GET /api/long_horizon`, Portfolio-tab panel (`dashboard/src/LongHorizonPanel.jsx`). ₹10k/pick; ₹50k conviction tier locked until ≥20 one-year outcomes with ≥60% beating Nifty. Migration `create_long_horizon.sql` applied. | ✅ DONE | 2026-11-11 |
| BF-34 | **Portfolio pipeline published nothing since Sept** — `danger_drop_pct` missing in prod killed every rec insert; judges saw 300-char synthesis + truncated Opus votes; run log never written. Tolerant insert + 2 migrations + judge/synthesis fixes + `data/run_log.py`. | ✅ DONE (migrations pending) | 2026-11-12 |
| BF-33 | **Paper P&L % hid realised losses** — total_pnl_pct = (realised+unrealised)/all capital deployed; alpha vs the same trades in Nifty; 179 snapshots recomputed. | ✅ DONE | 2026-11-12 |
| P8-C | **Paper portfolio conviction sizing** — every position is ₹5k HALF; `total_pnl_pct` excludes realised losses. Awaiting decision on a high-conviction tier (see session notes). | ⬜ PENDING | — |

### Session 2026-11-10 — Model deprecation sweep
| ID | Item | Status | Date |
|---|---|---|---|
| OPS-4 | **`gpt-4o-mini` → `gpt-6-luna`** — OpenAI deprecated gpt-4o-mini 2026-10-14, shutdown **2027-01-14**. Migrated the GPT validation judge and the RAG classifier; request shape changed to `max_completion_tokens`, `temperature` removed (both 400 on gpt-6-luna). | ✅ DONE | 2026-11-10 |
| OPS-5 | **`claude-haiku-4-5` → `claude-haiku-5-5`** — Haiku 4.5 past its guaranteed-until date (2026-10-15). All Haiku calls send `thinking: {"type": "disabled"}` (Haiku 5.5 thinks by default and would spend the small token budgets); raw-HTTP sites no longer assume `content[0]` is text. | ✅ DONE | 2026-11-10 |
| OPS-6 | **Single model registry `data/model_config.py`** — no model env vars on Railway, so code defaults are production; every model ID now lives in one file (plus `aria.js`'s mirrored ARIA constant, test-enforced). ARIA model chosen server-side, not by the browser. | ✅ DONE | 2026-11-10 |
| OPS-7 | **GPT judge → Haiku fallback actually implemented** — previously claimed in a docstring but absent; an OpenAI failure dropped the vote and depressed kappa. | ✅ DONE | 2026-11-10 |

> Next deprecations to watch: `claude-sonnet-4-6` (judge + research agent) guaranteed until 2027-02-17; `claude-opus-5-5` until 2027-09-22. Re-check https://platform.claude.com/docs/en/about-claude/model-deprecations and https://developers.openai.com/api/docs/deprecations during the weekly OPS-2 audit.

### Session 2026-08-14 — ARIA /analyse failure (two root causes)
| ID | Item | Status | Date |
|---|---|---|---|
| BF-23 | **`float(None)` on Claude's JSON nulls killed the symbol** — Railway 2026-08-13: `[TATASTEEL.NS] synthesis failed: float() argument must be a string or a real number, not 'NoneType'`. Claude emits explicit nulls for numeric fields that don't apply to its call (`"target": null`, `"upside_pct": null` on a HOLD); `float(synthesis_data.get(key, default))` does not substitute the default when the key exists with a None value. New `_num()` helper in `scheduler/orchestrator.py`; applied to `_build_recommendation`, `_apply_consensus_gate`, both P7-C confidence caps and the earnings-guard downgrade. `upside_pct` now derived from `target` when Claude leaves it null. | ✅ DONE | 2026-08-14 |
| BF-24 | **Technical agent returned INSUFFICIENT_DATA for every symbol** — yfinance 1.2.x appends a partial current-session bar (Volume present, OHLC NaN), so `close.iloc[-1]` was NaN and `DataCompletenessValidator` failed on "Current close price" (`completeness=88%` in the logs). `data/fetchers.py::get_ohlcv` now drops NaN-Close rows for all callers; same guard added to `regime_detector._fetch_ohlcv`, `outcome_tracker._price_on_date`, `paper_portfolio._price_on_date`, `target_updater._quick_technicals`. TATASTEEL technical: INSUFFICIENT_DATA → BUY(62). | ✅ DONE | 2026-08-14 |
| BF-25 | **`/api/analyse` reported every failure as "suppressed"** — the NO_RECOMMENDATION branch ignored `state["errors"]`, so a hard crash and a genuine validation suppression were indistinguishable on the dashboard. Errors are now returned in `detail` + `errors`. | ✅ DONE | 2026-08-14 |
| BF-26 | **Suppressed recs never persisted** — `action='SUPPRESSED'` violates `recommendations_action_check` (error 23514, logged 19:14:53). `db/migrations/allow_suppressed_action.sql` widens the constraint; orchestrator now names the migration in its warning. | ✅ DONE (migration applied in Supabase) | 2026-08-14 |

| BF-27 | **tz-aware index NULLed every `nifty_entry`** — yfinance returns a tz-AWARE index (Asia/Kolkata) for NSE symbols; `_fetch_price_on_date` built tz-naive Timestamps from `rec_date`, so the subtraction raised `TypeError` which the except clause swallowed into a silent `None` **at DEBUG level**. Both the outcome tracker and the forward poller skip rows on `if not entry_price or not nifty_entry: continue`, so all 148 rows were skipped and the entire Performance tab sat empty for ~3 months. Fixed in `outcome_tracker.py` + `paper_portfolio.py`; failures now log at WARNING. | ✅ DONE | 2026-08-15 |
| BF-28 | **Second, masked bug in `paper_portfolio._fetch_price_on_date`** — `index - Timestamp` yields a `TimedeltaIndex`, which has no `.abs()` in this pandas version, so the lookup returned None on every call. Invisible until BF-27's log-level change surfaced it. Built as a Series instead. | ✅ DONE | 2026-08-15 |
| BF-29 | **Health panel crashed only on success** — `get_system_health` assigns `check_fn = _ok | _warn` then calls it with a hint argument, but `_ok` took 2 args. The success path raised, and the try/except reported it as "Could not read daily_runs — Verify Supabase schema", pointing at a non-existent schema fault. `_ok` now takes an optional action. | ✅ DONE | 2026-08-15 |
| BF-30 | **148 stranded outcome rows backfilled** — `scripts/backfill_nifty_entry.py` (62 NIFTY lookups for 148 rows). Poller: `polled=148 live_updated=148 t30_resolved=119 errors=0`; `outcome_t30` 148 PENDING → 40 HIT / 66 PARTIAL / 13 MISS / 29 not-yet-due. t+90 correctly empty until ~2026-08-16. | ✅ DONE | 2026-08-15 |
| GOV-1 | **Governance loop closed** — `approve_proposal()` had no automated caller (CLI only; `research.js` wrote a status field under a comment claiming it triggered the Python function, which nothing watches), so 20 proposals and 160 debate entries accumulated with a unanimous 8-FOR proposal still `pending`. New supermajority gate (≥75% FOR, ≤1 AGAINST, ≥5 votes, zero cost impact, no paid data, 3 PRs/run) runs after the 07:30 scan. Preview: `python governance/research_agent.py --auto-approve --dry`. | ✅ DONE | 2026-08-15 |
| GOV-2 | **Auto-merge** — unanimous vote + fully green CI, opt-in via `GOVERNANCE_AUTO_MERGE=true`, 2 merges/run. New `github_manager.get_pr_checks()` reads the check-runs API (GitHub Actions does not populate the legacy commit-status API, so a combined-status query returns empty and reads as "nothing failed") and treats zero checks as not-green, so an untested PR fails closed. Merges land on the run *after* the PR, since CI needs minutes. | ✅ DONE | 2026-08-15 |
| OPS-3 | **`scripts/diagnose_performance.py`** — verifies the key is `service_role` before reading, since an anon key returns 0 rows under RLS and is indistinguishable from an empty database. Reports NULL-field skips, poller status and what is genuinely due. | ✅ DONE | 2026-08-15 |

> 25 regression tests in `tests/test_synthesis_null_fields.py`. Verified end-to-end with a local dry-run pipeline on TATASTEEL / GAIL / INFY — all three produce a full recommendation with `errors=[]`.

### Dashboard holes identified (2026-05-15)
| Issue | Root cause | Fix status |
|---|---|---|
| Discovery tab: "13 passed, 2 promoted" but blank recs | `valid_till < today` filter in 7d fallback excluded all recs | ✅ Fixed: 14d window, no valid_till filter |
| Portfolio recs tab always empty | Orchestrator generates recs for screener universe, not portfolio-specific | ✅ Fixed: DB-8 toggle "All / My Holdings" in recs tab |
| Governance: duplicate STOPLOSS_HIT per stock | API used wrong field (portfolio_id→holding_id); WebSocket broadcaster pushed all raw rows every 30s overriding dedup | ✅ Fixed: dedup by holding_id/symbol in both REST + WebSocket; SQL to bulk-resolve 107 stale DB rows |
| Performance tab no data | recommendation_outcomes table empty (recs < 90 days old) | ✅ DB-6: PerformanceTab already built; awaiting first 90-day recs |
| Market tab: empty news | No RSS-per-stock feed integrated in dashboard | ✅ Fixed: DB-7 Google News RSS panel with topic filter buttons |
| Screener returning standalone figures instead of consolidated | URL order was standalone-first; Reliance PE was 42x instead of 22.8x | ✅ Fixed: consolidated/ tried first |
| No visibility into data source failures without checking logs | No health endpoint or UI panel | ✅ Fixed: /api/system/health + Governance panel |

---

## ✅ COMPLETED — Pre-work

### ✅ Pre-1: `earnings_calendar` DB Migration
**Status:** Done 2026-05-04  
**What was done:** Created `db/migrations/create_earnings_calendar.sql` and ran it in Supabase. Fixed partial index error (removed `WHERE earnings_date >= CURRENT_DATE` — `CURRENT_DATE` is volatile, not IMMUTABLE). Table created with `idx_ec_symbol` and `idx_ec_date` indexes.

### ✅ Pre-2: Seed 150 Historical RAG Events
**Status:** Done 2026-05-04  
**What was done:** Fixed RLS violation on `historical_events` table (disabled RLS entirely — static public reference table has no user-specific rows). Ran `python -m db.seed_historical_events_comprehensive --append` successfully. 150 events seeded.  
**Key fix recorded in:** `db/migrations/grant_service_role_rls.sql` → Section 6 now uses `ALTER TABLE historical_events DISABLE ROW LEVEL SECURITY`.

---

## ✅ COMPLETED — Phase 0 (All 6 items done 2026-05-04)

> All Phase 0 changes improve the **next production run** (06:00 IST daily). No manual steps needed.

### ✅ P0-A: Sector-Specific WACC
**Files changed:** `agents/valuation_scenarios.py`, `agents/warren_bot.py`  
**What changed:**
- Added `_SECTOR_WACC` dict in `valuation_scenarios.py` (FMCG/Healthcare 10% → Aviation 15%)
- Added `_get_sector_wacc(sector)` function — sector from `raw.get("sector")` via screener
- Added `_SECTOR_DISCOUNT_RATES` + `_get_sector_discount_rate(sector)` in `warren_bot.py`
- `_dcf_valuation()` now accepts optional `discount_rate` param; `analyse()` passes sector WACC from yfinance `info["sector"]`
- Hardcoded `DISCOUNT_RATE = 0.12` now only a fallback for unknown sectors

**Impact:** FMCG/Pharma intrinsic values increase (lower discount rate → higher NPV). Aviation/Metals values decrease (higher WACC → more conservative). Systematic, not arbitrary.

### ✅ P0-B: Stock-Specific Macro Sensitivities
**Files changed:** `agents/macro.py`, `scheduler/orchestrator.py`, `agents/discovery_screener.py`  
**What changed:**
- Added `get_sector_adjusted_macro_score(macro_result, sector)` at bottom of `agents/macro.py`
- Adjusts raw macro score ±8 pts based on `sector_impacts` already in macro result (IT+8 under weak INR, Oil&Gas -8, etc.)
- Returns `sector_adjusted=True` flag — prevents double-adjustment on repeat calls
- `orchestrator.py` `_run_agents_for_symbol()` calls this after Phase 1 fundamental result returns sector
- `discovery_screener.py` `_run_all_agents()` calls this after fundamental result

**Impact:** Every stock in a pipeline run now gets a different macro score reflecting its own sector's sensitivity. Before: all stocks identical.

### ✅ P0-C: warren_bot Notes Column Bug
**Files changed:** None  
**What found:** Already correct in current code. `_log_to_supabase()` only inserts `agent_name` + `audit_date`. No notes column attempted. Issue was already resolved prior to this session.

### ✅ P0-D: DCF Owner Earnings — Maintenance CapEx Adjustment
**File changed:** `agents/valuation_scenarios.py`  
**What changed:** `oe_list.append(pat + dep - capex)` → `oe_list.append(pat + dep - 0.6 * capex)`  
**Impact:** Owner earnings increase for capital-heavy businesses (only 60% of capex is treated as maintenance, 40% is growth investment that creates future value). Warren_bot already used this methodology — now both DCF engines are aligned.

### ✅ P0-E: Discovery CRITICAL Tier — Data Quality Gate + New Threshold
**File changed:** `agents/discovery_screener.py`  
**What changed:**
- `_CRITICAL_UPSIDE` changed from `100.0` → `40.0` (see P0-E rationale below)
- `_CRITICAL_CONF` changed from `70.0` → `75.0`
- Classification block now checks `fund_data_quality` before assigning CRITICAL tier
- If `data_quality` is ESTIMATED / NO_DATA / PARTIAL → demoted to STANDARD (not dropped)

**CRITICAL threshold rationale (why 40%, not 100%):**
> The old 100% upside threshold was a broken signal. On NSE, genuine 100% upside opportunities that pass multi-agent validation are vanishingly rare — the threshold was hit almost exclusively by screener data artefacts (stale earnings data for micro-caps, incorrect market cap fields). The new threshold `≥40% upside + ≥75% confidence + real data` is:
> - **Achievable for real stocks** — a Nifty 500 stock trading at a 30% discount to fair value with 10% expected earnings growth shows ~40% upside
> - **Meaningfully distinct from STANDARD** — 2× the upside bar (40 vs 20%) AND tighter confidence (75 vs 65%)
> - **Actionable signal** — 40%+ upside with high conviction warrants immediate attention; it's not a data error
> - **Protected by data gate** — only fires on real PAT data, not FCF proxy estimates

**What CRITICAL now means:** "This stock has been analysed with real fundamental data, shows ≥40% upside to fair value at ≥75% agent confidence — act on this at priority."

### ✅ P0-F: Replace Index-Level FII Filter in Discovery Pre-Screen
**File changed:** `agents/discovery_screener.py`  
**What changed:**
- Filter 3 in `prescreen()` replaced: was `_fii_net_buying(fii_data)` (NSE aggregate FII net flow — same value for all 200 symbols screened)
- Now: `institutional_holding_pct ≥ 5%` from screener data (stock-specific)
- Threshold simplified to 4-of-5 always (no more 3-of-4 relaxed path)
- `_fii_net_buying()` kept for API compatibility with a deprecation note

**Impact:** Filter 3 now measures whether smart money is actually present in this specific stock. Before, a day where FII sold ₹3,000cr of index futures would disqualify all 200 stocks regardless of whether they individually had FII ownership.

### ✅ P1-D: Confidence Calibration — Tighten Fallback Thresholds
**File changed:** `scheduler/orchestrator.py`  
**What changed:** `_fallback_synthesis()` thresholds:
- `≥72 = BUY` → `≥75 = BUY`  
- `≥55 = HOLD` → `≥58 = HOLD`
- `≤35 = AVOID` → `≤30 = AVOID`

**Impact:** Fewer BUY signals from the score-based fallback path (when Claude synthesis is unavailable). More conservative, reduces false positives.

---

## ⬜ STEP 9: Log Analysis (Do This Before Next Build)

### Railway Logs
1. Go to Railway dashboard → your `web` service → **Logs** tab
2. Copy the last 200 lines of logs
3. Repeat for the `worker` service
4. Paste into Claude with this prompt:

```
You are a senior backend engineer reviewing production logs for Bharat Intelligence 
(FastAPI + APScheduler Python system on Railway). Analyse these logs and:
1. List all ERROR and WARNING entries with their root cause
2. Identify any recurring patterns (failing agents, timeout loops, DB errors)
3. Flag any silent failures (jobs running but producing wrong output)
4. List the top 3 issues to fix ordered by severity
5. For each issue, provide the exact file + line number and a specific code fix

Logs:
[PASTE LOGS HERE]
```

### Vercel Logs
1. Go to Vercel dashboard → your project → **Functions** tab → click `aria.js` and `research.js`
2. Check **Runtime Logs** for errors
3. Also check **Build Logs** for any env var or dependency issues
4. Paste into Claude with this prompt:

```
You are a senior frontend/serverless engineer reviewing Vercel function logs for 
Bharat Intelligence (React SPA + 2 serverless functions: aria.js and research.js).
Analyse these logs and:
1. List all errors with root cause
2. Identify any missing env vars or auth failures  
3. Flag any CORS or API routing issues
4. Provide specific fixes for each issue found

Logs:
[PASTE LOGS HERE]
```

---

## ⬜ PHASE 1 — Core Infrastructure Gaps

---

### ✅ P1-A: Historical Backtest Framework
**Status:** Done 2026-05-09  
**New files:** `agents/backtester.py`, `db/migrations/create_backtest_results.sql`  
**Modified:** `api/main.py` (`GET /api/backtest/summary`), `worker.py` (monthly job)  
**New DB table:** `backtest_results`

**What was built:**

#### `agents/backtester.py` — full walk-forward engine
1. **Quality Universe** — downloads NIFTY 500 constituent list from NSE archives CSV; falls back to YF_SYMBOL_MAP if NSE is unreachable. Filters: market cap > ₹500 Cr via yfinance `fast_info`.
2. **Indicators** — RSI(14) via Wilder EMA smoothing, EMA(200), MACD(12,26,9) + bullish crossover detection.
3. **Signal logic** — BUY: RSI 40–65 AND price > EMA200 AND MACD bullish crossover. EXIT: RSI > 75 OR price < entry × 0.85 (15% SL) OR 90 days elapsed.
4. **Alpha measurement** — each trade's 90d and 180d return vs NIFTY 50 (^NSEI) over the same holding period.
5. **Walk-forward split** — TRAIN 2020–2022 (in-sample) | TEST 2023–2024 (out-of-sample). TEST is the meaningful metric.
6. **Metrics** — `hit_rate_90d` (% signals beating NIFTY), `avg_alpha_90d/180d`, `sharpe_ratio` (mean/std of alpha across trades), `max_drawdown` (worst single trade), `win_loss_ratio`.
7. **DB persistence** — inserts 3 rows per run (TRAIN, TEST, FULL) into `backtest_results`.

#### CLI
```powershell
python -m agents.backtester                          # default: 80 symbols, 2020–2024
python -m agents.backtester --max-symbols 30 --dry-run  # quick test
python -m agents.backtester --start 2021-01-01 --end 2024-12-31
```

#### API endpoint
```
GET /api/backtest/summary?split=TEST&limit=5
```
Returns last 5 monthly run summaries for the requested split.

#### Worker schedule
Monthly on 1st of month at 07:45 IST. Takes ~20–30 min for 80 symbols.

#### ⚠️ MANUAL STEP REQUIRED
**Run in Supabase SQL Editor:**
```sql
-- db/migrations/create_backtest_results.sql
```
The table must exist before the first backtest run or job save will fail silently.

---

### ✅ P1-B: Options Real Data Feed — ICICI Breeze Connect
**Status:** Done 2026-05-11  
**Provider chosen:** ICICI Breeze Connect (free — user has ICICI Direct demat account)  
**New files:** `data/breeze_auth.py`  
**Modified:** `data/options_fetcher.py`, `worker.py`, `requirements.txt`

**What was built:**

#### `data/breeze_auth.py` — Session manager
- `get_breeze_client()` — returns a configured `BreezeConnect` instance with 23-hour in-memory cache
- `refresh_session()` — supports two modes:
  - **Auto**: Uses `ICICI_USER_ID + ICICI_PASSWORD + BREEZE_TOTP_SECRET` to POST to ICICI login, parse redirect URL for session token — fully hands-off
  - **Manual**: Validates `BREEZE_SESSION_TOKEN` env var, logs hours remaining + reminder when expiring
- CLI: `python data/breeze_auth.py` / `--dry-run`

#### `data/options_fetcher.py` — Breeze as primary source (priority 1 of 3)
New functions added:
- `_get_near_expiry_date()` — computes next Thursday as Breeze-format expiry (`YYYY-MM-DDT06:00:00.000Z`)
- `_get_underlying_price(symbol)` — fast yfinance spot price lookup
- `_build_strike_range(spot, step, pct=0.08)` — generates ±8% strike range aligned to step
- `_fetch_breeze_option_chain(symbol)` — two-strategy fetch:
  1. **Bulk**: `get_option_chain_quotes(strike_price="")` for full chain in 2 calls (CE + PE)
  2. **Parallel**: Individual strikes via `ThreadPoolExecutor(10)` as fallback (~10s for 40 strikes)
  - 15-minute in-process cache per symbol
- `_parse_breeze_chain(rows, spot)` — converts Breeze rows → PCR, max pain, ATM IV, IV skew
- Source priority in `get_option_metrics()`: **breeze → nse → fallback** (was nse → fallback)
- Breeze result enriched with India VIX + HV20 from yfinance (for iv_hv_ratio)

#### `worker.py` — Daily token refresh job
- `job_breeze_token_refresh()` added
- Scheduled at **08:30 IST** (after earnings calendar 08:00, before first options snapshot 09:15)
- Auto-refreshes if `ICICI_USER_ID/PASSWORD/BREEZE_TOTP_SECRET` set; else logs manual reminder

#### `agents/options_sentiment.py` — No changes needed
Existing scoring logic (PCR, max pain, VIX, IV skew, IV/HV) works unchanged with any source.

**What improves when Breeze is active:**
- `source` changes from `"fallback"` → `"breeze"` in all `options_snapshot` logs
- PCR: real strike-level OI ratios instead of VIX-linear estimate
- Max pain: exact computation from actual OI vs heuristic σ estimate
- ATM IV: real implied vol from live option quote vs India VIX proxy
- IV skew: real put/call IV differential vs `None` (previously always missing)

**⚠️ Manual setup required on Railway:**

**Minimum (manual token, daily rotation):**
```
BREEZE_API_KEY=<from ICICI Direct API portal>
BREEZE_API_SECRET=<from ICICI Direct API portal>
BREEZE_SESSION_TOKEN=<fresh token, see steps below>
```

**How to get BREEZE_SESSION_TOKEN daily:**
1. Visit: `https://api.icicidirect.com/apiuser/login?api_key=<BREEZE_API_KEY>`
2. Login with ICICI Direct credentials + TOTP from your authenticator app
3. Copy the `code=` value from the redirect URL
4. Set `BREEZE_SESSION_TOKEN=<code>` in Railway worker + web env vars

**Optional (fully automated daily refresh — recommended):**
```
ICICI_USER_ID=<your ICICI login ID>
ICICI_PASSWORD=<your ICICI password>
BREEZE_TOTP_SECRET=<base32 secret from 2FA setup>
```
To find your TOTP secret: scan the QR code in your ICICI 2FA setup with a TOTP secret extractor app (or your authenticator app's export feature).

**Install dependency:**
```powershell
pip install breeze-connect pyotp
```
(Already added to `requirements.txt` — Railway deploys automatically)

---

### ✅ P1-C: GPT-4o-mini as Independent 3rd Validation Judge
**Status:** Done 2026-05-11  
**Files changed:** `scheduler/synthesis_validator.py`

**What was built:**
- Replaced 3rd judge (was `claude-haiku`) with `gpt-4o-mini` (genuine model diversity)
- Added lazy-init to `_call_anthropic_judge`: if `ant_client=None` at startup, reads `ANTHROPIC_API_KEY` from env and constructs its own Anthropic client on demand. Prevents auth failures when client is passed as None from the orchestrator.
- All 3 judges now have self-healing lazy-init: GPT-4o-mini, Claude Sonnet, Claude Opus all initialise their own clients if the passed-in client is None.

**Cost:** ~₹40-80/month (negligible — OpenAI key already in stack for embeddings)

---

---

## ✅ SESSION: Bug Fixes + Enhancements (2026-05-12)

> These were not in the original execution plan but were diagnosed and fixed in response to live system observations.

### ✅ BF-1: yfinance 1.2.0 — All Portfolio Prices Stuck at Upload Price
**Root cause:** yfinance 1.2.0 removed the `progress=` parameter from `history()`. All calls used `progress=False` which raised `TypeError`, silently caught by `except Exception: return None`. Every price refresh returned None for weeks.

**Additional yfinance 1.x issue:** yfinance now appends today's incomplete candle as `NaN` as the last row. `float(df["Close"].iloc[-1])` returned `float(NaN)` — broke discovery screener DataCompletenessValidator (every stock failed price>0 check).

**Files fixed:** `api/main.py`, `data/options_fetcher.py`, `agents/backtester.py`, `agents/discovery_screener.py`
- Removed `progress=False` from all `yf.history()` / `yf.download()` calls
- Added `.dropna()` before `iloc[-1]` in all price extractions
- `api/main.py _fetch_current_price`: added period fallback loop (1d → 5d → 1mo) — needed for BSE-only stocks (e.g. GE Vernova `522275.BO` returns empty on `period='1d'`)

---

### ✅ BF-2: Discovery Screener — 0 Pre-Screen Passes
Three bugs combined to produce 0 discoveries every day:

1. **NaN close price** (yfinance 1.x trailing row) — DataCompletenessValidator failed every stock. Fixed with `.dropna()`.
2. **Wrong screener field name** — code used `raw.get("fii_holding")` but screener.in returns `fii_holding_pct` + `dii_holding_pct`. HDFCBANK's 84% institutional holding was invisible → filter 3 always 0 < 5%. Fixed with correct field names + legacy fallback.
3. **Threshold 4/5 impossible** — `revenue_growth` almost always `None` from screener.in (multi-year data, no single figure), so max achievable was 4 filters. Lowered `_MIN_PRESCREEN_PASS` from 4 → 3.

**Verified:** HDFCBANK PASS (RSI 45.7 ✓, PE 15.7 ✓, institutional 84.2% ✓), BAJFINANCE PASS (4/5), DIXON correctly skipped (earnings guard).

---

### ✅ BF-3: FII Stale-Zero Data Masking NO_DATA State
**Root cause:** `institutional_flows` table had rows with `fii_net=0.0, dii_net=0.0` since April 22 (stored when NSE API was blocked and no live data available). `_fetch_historical_flows` returned these zero rows, which `_build_flow_history` included — making `data_quality="PARTIAL"` when it should be `"NO_DATA"`. Score of 50 (neutral) was being produced for the wrong reasons.

**Fix:** `_fetch_historical_flows` now filters out rows where both `fii_net=0.0` AND `dii_net=0.0` (treated as missing-data placeholders). Over-fetches 3× rows to survive filtering. Logs a warning when all DB rows are zero.

---

### ✅ BF-4: India Macro News Monitoring (PM Modi / RBI / Budget Announcements)
**Problem:** Macro agent only read FRED + RBI repo rate + VIX/INR. Major political/policy announcements (PM Modi speech, budget surprise, geopolitical event) were completely invisible until they showed up in price action.

**Fix added to `agents/macro.py`:**
- `_fetch_india_macro_news()`: fetches Google News RSS for 4 India macro query terms. Also uses NewsAPI if `NEWSAPI_KEY` set. No API key required for RSS path.
- `_score_macro_news()`: keyword-matches positive events (rate cut, trade deal, GST record) and negative shocks (war, tariff hike, capital flight). Returns ±10 score adjustment.
- `analyse()` now calls this as Step 1c. Adds `macro_news_signal` + `macro_news_events` to top-level output for synthesiser. Score adjustment applied to base indicator total.

---

### ✅ BF-5: Historical Events Embeddings Backfill
**Problem:** 150 events in `historical_events` table, only 52 had OpenAI embeddings, 98 were NULL. RAG agent was falling back to keyword-TF-IDF for 65% of the corpus.

**Fix:** Created `db/backfill_embeddings.py` — generates `text-embedding-3-small` (1536-dim) vectors for rows missing embeddings. **All 98 generated and stored.** Table is now 150/150 complete.

**Cost:** ~$0.0002 (98 rows × ~80 tokens at $0.02/1M).

---

### ✅ BF-6: ARIA Partial Sell Support + Backend Field-Clobber Fix
**Problem:** Selling 125 of 140 Voltas shares deleted the entire position (should leave 15 shares).

Three bugs:
1. **ARIA system prompt** had no `qty` field in exit JSON → ARIA couldn't express partial quantity
2. **`handlePortfolioUpdate`** always marked the full holding as "exited" regardless of qty
3. **`upsert_portfolio` backend** rebuilt the entire row from defaults on every update — `{symbol, status:"CLOSED"}` would set `qty=1`, `avg_buy=0`, etc. before closing

**Fix:**
- ARIA system prompt: added `qty` (required), explicit partial sell instructions
- `handlePortfolioUpdate`: checks `soldQty < holding.qty` → partial (reduce qty, keep status=holding) vs full exit
- `upsert_portfolio` backend: UPDATE path now only touches fields explicitly present in payload; INSERT path unchanged

---

### ✅ BF-7: Symbol Resolution — SHAKTIPUMPS, GEVERNOVA, ELFORGE
- `SHAKTIPUMPS` → `SHAKTIPUMP.NS` (NSE ticker drops trailing S)
- `GEVERNOVA` / `GE VERNOVA` / `GETDINDIA` → `522275.BO` (GE Vernova T&D India — only on BSE in Yahoo Finance, quoteType=MUTUALFUND)
- `ELFORGE` → `ELFORGE.BO` (BSE-listed only)

Added to both `data/symbol_map.py::YF_SYMBOL_MAP` and `api/main.py::_NSE_OVERRIDES`.

---

## ⬜ PHASE 2 — Signal Quality Improvements

---

### ✅ P2-A: Data Provider Diversification — yfinance Fallback
**Status:** Done 2026-05-12  
**Files changed:** `data/fetchers.py`, `agents/fundamental.py`, `agents/discovery_screener.py`

**What was built:**

#### `data/fetchers.py` — `_get_yfinance_fundamentals()`
New function extracts fundamentals from `yfinance Ticker.info` — completely free, no API key, already in stack. Maps to the same output schema as `get_screener_data()`:
- `pe` (trailingPE), `revenue_growth` (revenueGrowth ×100), `ebitda_margin` (operatingMargins ×100)
- `debt_equity` (debtToEquity ÷100), `roce` (returnOnAssets ×100 as proxy), `roe` (returnOnEquity ×100)
- `fii_holding_pct` + `dii_holding_pct` estimated from `heldPercentInstitutions` (60/40 split)
- `ocf_margin` (operatingCashflow ÷ totalRevenue ×100), `sector`, `market_cap`
- Returns `data_source: "yfinance_fallback"` so agents know which path was taken

`get_screener_data()`: when all screener.in URL variants fail (IP block on Railway), calls yfinance fallback. Returns None only if both fail.

#### `agents/fundamental.py` — data quality tracking
- Detects fallback via `raw.get("data_source") == "yfinance_fallback"`
- `data_sources` gets `"yfinance_fundamentals"` instead of `"screener_in"`
- Result now includes `data_quality` key: `"FULL"` for screener.in, `"FALLBACK"` for yfinance
- `data_quality` was previously missing entirely — discovery screener gate never fired

#### `agents/discovery_screener.py` — FALLBACK ≠ ESTIMATED
- `"FALLBACK"` is NOT in the `is_estimated` blocked list — CRITICAL tier still allowed
- yfinance data is real market data, just less complete (no CAGR, no promoter pledging split)
- Logs when CRITICAL promotion uses fallback data

**Decision: yfinance over Trendlyne (₹999/month)**
yfinance provides the most critical fields (P/E, ROE, operating margin, revenue growth, D/E, institutional %) and is already in the stack with zero cost. Trendlyne would add CAGR series and promoter pledging but requires manual API signup + monthly cost. Can add Trendlyne as a second fallback later if needed.

**Fields NOT available in yfinance fallback (returned as None):**
`revenue_cagr_3y`, `revenue_cagr_5y`, `eps_cagr_5y`, `promoter_pledging`, `interest_coverage`, exact FII/DII split

**Verified:** RELIANCE.NS → pe=23.3, roe=9.1, revg=12.5%, ebitda=9.98%, de=0.37

---

### ✅ P2-B: Historical RAG Corpus Auto-Refresh
**Status:** Done 2026-05-12  
**Files:** `db/auto_seed_rag.py` (new), `worker.py` (monthly job added), `tests/test_auto_seed_rag.py` (74 tests, all passing)

**What was built:**

#### `db/auto_seed_rag.py` — monthly RAG event seeder
- Fetches India macro/market news from **8 Google News RSS queries** (no API key needed) for the last 35 days
- **Keyword relevance pre-filter** (`_is_relevant`) — 40+ keywords gate articles before any LLM call; eliminates company-specific micro news and irrelevant articles
- **Classification** — two-tier:
  - *Primary*: `gpt-4o-mini` structured JSON with enum-constrained output (event_type + market_impact + sectors + outcome + is_significant) — used when `OPENAI_API_KEY` set
  - *Fallback*: Pure keyword-rule classifier (`_classify_keyword_fallback`) — always available, zero cost; covers 18 event types, uses `re.search` word-boundary matching to avoid substring false positives (e.g. "flows" ≠ "low")
- **Deduplication** (`_deduplicate_articles`) — fetches existing events from DB, skips any article whose `event_type` already has an entry within ±7 days (prevents duplicate RBI / Budget / FII entries for same real event)
- **Embedding generation** — `text-embedding-3-small` when OpenAI key available; otherwise inserts with `embedding=NULL` for `backfill_embeddings.py` to handle later
- **Cap** — max 30 new events per run (configurable via `--max`)
- **Returns** `{added, skipped_duplicate, skipped_irrelevant, errors, articles_checked, dry_run}`

#### CLI
```powershell
python -m db.auto_seed_rag                  # dry-run: show what would be added
python -m db.auto_seed_rag --run            # actually insert + embed
python -m db.auto_seed_rag --run --days 60  # look back 60 days
python -m db.auto_seed_rag --run --max 20   # cap at 20 events
```

#### `worker.py` — monthly job
- `job_rag_refresh()` added
- Scheduled at **08:15 IST on 1st of each month** (after backtest 07:45 + earnings calendar 08:00)
- Logs: `added / skipped_dup / skipped_irrel / errors / articles_checked`

#### Bug caught during testing
- Python substring trap: `"low" in "flows"` is `True` — "capital flows" was triggering CURRENCY_CRISIS. Fixed with `re.search(r"\b(fall|fallen|low|weak|...)\b", text)` word-boundary matching in `_classify_keyword_fallback`.

---

### ✅ P2-C: Portfolio-Level Concentration Alerts *(completed 2026-05-12)*
**Problem:** Individual holdings monitored but no portfolio-level concentration flagging.  
**Fix:** Alerts when >40% portfolio value in one sector, or 3+ holdings with same macro sensitivity.  
**Files:** `scheduler/portfolio_monitor.py` (`_check_concentration()`, `_get_macro_sensitivity()`, `_portfolio_alert_exists()`)  
**Tests:** `tests/test_portfolio_concentration.py` — 54 tests, all passing  
**Key details:**
- `_MACRO_SENSITIVITY_MAP` — 5 macro categories (Rate-Sensitive, USD-Sensitive, Domestic Demand, Commodity-Linked, Infra/Capex) with word-boundary regex matching
- SECTOR_CONCENTRATION: severity=WARNING, alert_type fires when any known sector > 40% of portfolio value; "Other"/uncategorised excluded
- MACRO_CLUSTER: severity=WARNING fires when ≥ 3 holdings share same macro sensitivity category
- `_portfolio_alert_exists()` deduplicates by alert_type + symbol (not holding_id) with 24h window
- `holding_id=None` on portfolio-level alerts (no specific holding); enriched holdings with fresh prices fed in from `run()`

---

### ⬜ P2-D: Earnings Calendar Auto-Population
**Current state:** `earnings_calendar` table exists but is empty after initial seed — no ongoing refresh.  
**Fix:** `data/earnings_fetcher.py` populates from NSE bulletin + yfinance for portfolio + watchlist symbols. Daily at 08:30 IST.  
**Files:** `data/earnings_fetcher.py`, `worker.py`

> ⚠️ **Note:** P2-D will be superseded by P3-C Pillar 2 (Trendlyne corporate actions → earnings_calendar). Implement P2-D only if P3-C is not prioritised first — avoid duplicating the earnings calendar pipeline.

---

## ⬜ PHASE 3 — Portfolio Intelligence

---

### ✅ P3-A: Position Sizing Output in Recommendations *(completed 2026-05-13)*
**What it is:** `suggested_position_pct` field on every recommendation — how much % of portfolio to allocate.

| Condition | Suggested Size |
|---|---|
| MOS > 40% AND warren_score ≥ 70 AND confidence ≥ 75% | Full position (5% of portfolio) |
| MOS > 20% AND confidence ≥ 65% | Half position (2.5%) |
| MOS > 0% AND confidence ≥ 55% | Quarter position (1.25%) |
| MOS < 0% or confidence < 55% | Avoid (0%) |

**Files:** `agents/position_sizer.py` (new), `scheduler/orchestrator.py`, `agents/discovery_screener.py`, `api/main.py`, `dashboard/src/App.jsx`  
**DB migration:** `db/migrations/add_position_size_to_recommendations.sql` — adds `suggested_position_pct NUMERIC(5,2)` + `position_label TEXT`  
**Tests:** `tests/test_position_sizer.py` — 45 tests, all passing  
**Key details:**
- MOS source priority: warren_bot DCF `margin_of_safety_pct` → `upside_pct` proxy fallback
- FULL tier (5%) requires DCF-backed MOS — proxy cannot qualify (quality gate prevents false positives)
- AVOID/SELL actions always return 0% regardless of scores
- Wired into orchestrator after warren_bot attachment; also applied to discovery screener saves
- API: `suggestedPositionPct` + `positionLabel` in `_transform_recommendation()`
- Dashboard: 📐 position badge on both recommendation cards and discovery cards

---

### ✅ P3-B: Correlation-Aware Portfolio Alerts — DONE (2026-05-14)
**Implemented:** 60-day Pearson return correlation across all OPEN holdings.
Fires `CORR_CLUSTER` WARNING alert when ≥2 pairs exceed r=0.75, with 7-day dedup.
**Files:** `scheduler/portfolio_monitor.py` (`_compute_correlation_pairs`, `_check_correlation`)
**Tests:** `tests/test_portfolio_correlation.py` — 26 tests, all passing.

---

### ⬜ P3-C: Comprehensive Trendlyne Integration
**Status:** TODO  
**Why:** Trendlyne is not just a data fallback — it is a complete India equity intelligence platform offering signals not available anywhere else for free. Six distinct integration pillars make this the highest-ROI paid subscription in the stack.

---

#### What Trendlyne offers (evaluation summary)

| Module | What it provides | Current gap it fills |
|---|---|---|
| **DVM scores** | Pre-computed Durability (0–100) + Valuation (0–100) + Momentum (0–100) composite per stock | Discovery pre-screen has no quality-vs-price composite signal |
| **Fundamentals** | Full 10-yr annual series: revenue, PAT, EPS, CAGR, ROCE, promoter pledging, debt | warren_bot + discovery severely limited when screener.in blocked |
| **Analyst consensus** | Price target, EPS estimate, revenue estimate from 2–15 brokers per stock | No independent cross-check on our upside_pct |
| **Corporate filings / news** | BSE XML filings feed + earnings call transcripts + management commentary | Sentiment agent uses only Google News RSS — misses filings |
| **Insider/SAST trades** | Promoter buying/selling + SAST acquirer disclosures | No insider signal anywhere in current stack |
| **Corporate actions** | Dividends, splits, rights, bonus — calendar with dates | earnings_calendar auto-population (P2-D becomes part of this) |

---

#### Recommended subscription tier

| Tier | Price | Key unlocks |
|---|---|---|
| GuruQ | ₹310/month | 1,758 screener params, 75 alerts |
| **StratQ** *(recommended)* | **₹492/month** *(₹5,900/year)* | 3,500+ params, 300 real-time alerts, **unlimited data downloads**, full historical series |

> StratQ annual = ₹492/month ≈ $6/month. One alpha trade pays for multiple years.

---

#### Access method (no official API)
Trendlyne has **no public API**. Access via JSON endpoint scraping with session cookies — same pattern as `get_screener_data()` in `data/fetchers.py`.

```python
# Pattern (same as screener.in):
import requests
session = requests.Session()
session.cookies.set("sessionid", TRENDLYNE_SESSION_COOKIE)
session.cookies.set("csrftoken",  TRENDLYNE_CSRF_TOKEN)

# DVM scores:
r = session.get(f"https://trendlyne.com/equity/dvm-score/{symbol}/")
# Fundamental data:
r = session.get(f"https://trendlyne.com/equity/fundamental/{symbol}/ajax/")
# Analyst estimates:
r = session.get(f"https://trendlyne.com/equity/analyst-estimate/{symbol}/ajax/")
# Insider trades:
r = session.get(f"https://trendlyne.com/equity/insider-trades/{symbol}/ajax/")
# Corporate filings (BSE XML):
r = session.get(f"https://trendlyne.com/equity/bse-filings/{symbol}/ajax/")
```

Session cookie obtained from browser DevTools after manual login. Set as `TRENDLYNE_SESSION_COOKIE` + `TRENDLYNE_CSRF_TOKEN` env vars on Railway.

---

#### Integration architecture — 6 pillars in priority order

**Pillar 1 — Fundamental data (primary extension, not just fallback)**  
`data/trendlyne_fetcher.py` → `get_trendlyne_fundamentals(symbol)`:
- 10-yr annual revenue/PAT/EPS/CAGR series (replaces screener.in as primary for warren_bot historical series)
- Promoter pledging % (actual figure, not scraper estimate)
- ROCE consistency over 10 years (needed for moat_score)
- Returns `data_source: "trendlyne"`, `data_quality: "FULL"`

Integration: `data/fetchers.py::get_screener_data()` fallback chain becomes:
`screener.in → trendlyne → yfinance → None`

**Pillar 2 — Corporate actions → earnings_calendar (supersedes P2-D)**  
`data/trendlyne_fetcher.py` → `get_corporate_actions(symbols)`:
- Earnings result dates + board meeting dates from Trendlyne's BSE feed
- Daily refresh at 08:00 IST in `worker.py`
- Upserts to `earnings_calendar` table (already exists)
- Replaces P2-D (NSE bulletin + yfinance approach) — this is cleaner + richer

> **Note:** P2-D should be implemented as part of P3-C, not separately.

**Pillar 3 — DVM scores in discovery pre-screen**  
`agents/discovery_screener.py::prescreen()`:
- Add Filter 6 (optional, bonus): `dvm_momentum_score ≥ 45` (momentum not overheated)
- Add `valuation_score` to metadata — surfaced in discovery card on dashboard
- DVM Durability score enriches `data_quality` assessment

DVM score thresholds (Trendlyne's own scale):
- Durability: ≥ 60 = quality business, ≥ 80 = exceptional
- Valuation: 40–70 = reasonably priced, < 40 = cheap/deep-value, > 80 = expensive
- Momentum: 45–70 = constructive, > 80 = overheated/overbought

**Pillar 4 — Analyst consensus cross-validation**  
`agents/fundamental.py` enrichment (post-analysis):
- If `analyst_target_price` available AND our `intrinsic_value` differs by >30% → flag `valuation_divergence: true` in result
- Add `analyst_consensus_target` + `analyst_count` to recommendation metadata
- Synthesiser uses divergence flag as a confidence moderator (reduces confidence if analysts disagree by >30%)

**Pillar 5 — News + BSE filings in sentiment agent**  
`agents/sentiment.py`:
- Replace / augment current Google News RSS call with Trendlyne BSE filings feed
- Earnings call transcript NLP: extract management tone (capex guidance, revenue outlook, margin commentary) as structured sentiment signals
- Insider trades signal: `promoter_buying_3m` > 0 → +5 sentiment pts; `promoter_selling_3m > 2%` → -10 pts

**Pillar 6 — Insider/SAST signal in institutional agent**  
`agents/institutional.py`:
- New function `_get_insider_signal(symbol)` — fetches Trendlyne SAST disclosures
- SAST acquisition (bulk deal, open market buy by promoter) → `smart_money_signal: ACCUMULATING`
- Weighted +8 pts to institutional score when active promoter buying detected

---

#### New files / changes required

| File | Change |
|---|---|
| `data/trendlyne_fetcher.py` | New module — all 6 fetch functions + session management |
| `data/fetchers.py` | Add trendlyne to fallback chain in `get_screener_data()` |
| `agents/fundamental.py` | Analyst consensus cross-check + valuation_divergence flag |
| `agents/sentiment.py` | BSE filings feed + transcript NLP + insider sentiment signal |
| `agents/institutional.py` | `_get_insider_signal()` from Trendlyne SAST |
| `agents/discovery_screener.py` | DVM Momentum filter + valuation_score to metadata |
| `agents/warren_bot.py` | Use trendlyne 10-yr series when screener.in unavailable |
| `scheduler/worker.py` | Daily corporate actions job at 08:00 IST |
| `db/migrations/` | No new tables needed — `earnings_calendar` already exists |

---

#### New environment variables

| Variable | Description |
|---|---|
| `TRENDLYNE_SESSION_COOKIE` | Browser session cookie (rotate every ~30 days) |
| `TRENDLYNE_CSRF_TOKEN` | CSRF token paired with session cookie |

Add both to Railway `worker` + `web` services.

---

#### What this supersedes / absorbs

| Existing item | Disposition after P3-C |
|---|---|
| P2-A yfinance fallback | Remains as tier-3 fallback (screener.in → trendlyne → yfinance) |
| P2-D earnings calendar auto-populate | Absorbed into P3-C Pillar 2 — do not implement P2-D separately |
| Google News RSS in macro.py (BF-4) | Augmented — macro agent keeps RSS, sentiment agent gets Trendlyne filings |

---

#### Implementation order (within P3-C)

1. Set up `data/trendlyne_fetcher.py` with session management + test DVM endpoint
2. Wire Pillar 1 (fundamentals) into fallback chain — highest immediate ROI
3. Wire Pillar 2 (corporate actions → earnings_calendar) to replace P2-D
4. Wire Pillar 3 (DVM scores) into discovery pre-screen
5. Wire Pillar 4 (analyst consensus) into fundamental.py
6. Wire Pillar 5 (filings/transcripts) into sentiment.py
7. Wire Pillar 6 (insider/SAST) into institutional.py

**Effort estimate:** L-XL (8–16 hours). Can be done in pillars independently — Pillar 1 alone is a partial win.

---

## ⬜ PHASE 4 — Production Robustness

---

### ✅ P4-A: Warren Bot Commentary Grounding *(completed 2026-05-16)*
**Problem:** Claude Haiku commentary could say anything — free-form text with no constraint to cite actual numbers, making it possible to generate commentary that silently contradicted the real ROCE / EPS CAGR / MoS values computed by the scoring engine.

**Fix:**
1. **`_validate_commentary(text, anchor_values)`** — checks that ≥2 pre-formatted numeric strings (e.g. `"25.3"`, `"18.2"`) appear as substrings in the generated text. Returns `False` if fewer anchors found.
2. **`_build_grounded_commentary(symbol, score, signal, moat_type, roce_avg, eps_cagr, mos_pct)`** — deterministic template fallback that always embeds actual numbers. Tone calibrated to `signal`: AVOID=rejection language, QUALITY_BUY=cautiously positive, WATCHLIST=price-conditional.
3. **`_generate_commentary` rewritten** — asks Haiku for structured JSON `{"why_like": "...", "why_pass": "..."}` with an explicit prompt listing all data points and requiring ≥2 to be cited. After JSON parse, runs `_validate_commentary`; falls back to `_build_grounded_commentary` if validation fails or JSON is malformed.
4. **`signal` parameter added** — `analyse()` now passes `signal=signal` so commentary tone is consistent with the actual recommendation.

**Fallback chain (commentary always grounded):**
- No API key → `_build_grounded_commentary`
- API error → `_build_grounded_commentary`
- Non-JSON response → `_build_grounded_commentary`
- Valid JSON but validation fails (no real numbers cited) → `_build_grounded_commentary`
- Valid JSON + validation passes → LLM text used as-is

**Files changed:** `agents/warren_bot.py`  
**Tests:** `tests/test_warren_bot.py` — added 3 new test classes (27 tests): `TestValidateCommentary`, `TestBuildGroundedCommentary`, `TestGenerateCommentary`, `TestCommentaryGroundingIntegration`. All 62 warren_bot tests pass.

---

### ⬜ P4-B: Symbol Resolution Cache Persistence
**Current state:** `_symbol_cache` is process-memory only — cleared on every Railway redeploy.  
**Fix:** Use `symbol_resolutions` Supabase table (already exists) as persistent backing. Warm process cache from DB at startup.  
**Files:** `api/main.py` (`_resolve_yf_symbol()`)

---

### ✅ P4-C: Governance Numerical Grounding Check *(completed 2026-05-16)*
**Problem:** `fact_checker.py` passed every claim to Claude Haiku — including simple numeric comparisons where "PE is 40.0" vs actual PE=22.5 could be verified deterministically without an LLM. Haiku could silently agree with wrong numbers or produce false negatives.

**Fix — deterministic pre-LLM pass:**

1. **`_NUMERIC_TOLERANCES`** dict — per-metric tolerance config:
   - Relative tolerances (fraction of actual): `pe` ±15%, `revenue_growth` ±20%, `ebitda_margin/debt_equity` ±10–15%, `roce/roe` ±10%, `ema50/ema20` ±2%
   - Absolute tolerances (units): `promoter_holding` ±2pp, `promoter_pledging` ±2pp, `rsi` ±5 points

2. **`_extract_numeric_from_source(metric_key, source_name, cached_data)`** — extracts actual value from already-fetched source cache:
   - Screener.in dict → direct key lookup
   - OHLCV DataFrame → computes RSI (Wilder EMA), EMA20, EMA50

3. **`_numerical_grounding_check(claims, source_cache, symbol)`** — pre-LLM pass:
   - For each claim in `_NUMERIC_TOLERANCES`: extract actual, compare, set `claim.status`:
     - Within tolerance → `"VERIFIED"` (Haiku skipped)
     - Outside tolerance → `"CONTRADICTED"` + `corrected_claim` set (Haiku skipped)
     - Unavailable → status unchanged → Haiku handles it
   - Returns count of deterministically resolved claims (logged)

4. **`_verify_claim` updated** — skips Haiku entirely if `claim.status` already set

5. **`_check_one` updated** — calls `_numerical_grounding_check` before the Haiku loop; logs how many claims were resolved deterministically

**Impact:**
- PE, ROCE, promoter holding, EBITDA margin, RSI, EMA claims verified/contradicted without LLM calls
- Eliminates false negatives where Haiku "agrees" with a wrong number
- Produces exact corrected values: *"Actual ROCE is 8.2%, not 30.0%"*
- Reduces Haiku API calls for numeric-heavy recommendations (typically 3–5 of 7 claims)

**Files changed:** `governance/fact_checker.py`  
**New file:** `tests/test_fact_checker.py` — 40 tests covering `_extract_numeric_from_source`, `_numerical_grounding_check`, `_verify_claim` skip behaviour, and integration with `_check_one`

---

### ⏸ P4-D: Replace Breeze Connect with Angel One SmartAPI (Live Options) — DEFERRED per ADR-008

> Breeze was removed on 2026-11-21 (WP-024). Angel One is deferred until ledger evidence shows a live options feed would change decisions (ADR-008).
**Priority:** Lowest — Trendlyne F&O already works well as primary options source.  
**What changes:**
- Remove `data/breeze_auth.py` (deprecated per CLAUDE.md P4-D note)
- Remove Breeze plumbing from `data/options_fetcher.py`
- Add `data/angel_one_fetcher.py` — Angel One SmartAPI client for live option chain
- New options source priority: **Angel One → Trendlyne F&O → NSE → VIX proxy**

**Why Angel One over Breeze:**
- Free with any Angel One demat account (no separate API portal fee)
- SmartAPI is well-documented (`pip install smartapi-python`)
- Real strike-level OI, IV, bid/ask — same quality as Breeze
- Supports automated daily session refresh via Client ID + Password + TOTP

**Angel One SmartAPI — what it provides:**
- `get_option_chain(symbol, expiry)` → full strike table with OI, volume, IV, bid/ask
- Real PCR, max pain, ATM IV, IV skew — all computable from live OI data
- Historical OHLCV as bonus (can supplement yfinance)

**New env vars needed (add to Railway worker + web):**
| Variable | Description |
|---|---|
| `ANGEL_ONE_API_KEY` | From smartapi.angelbroking.com → Apps |
| `ANGEL_ONE_CLIENT_ID` | Your Angel One login ID |
| `ANGEL_ONE_PASSWORD` | Your Angel One login password |
| `ANGEL_ONE_TOTP_SECRET` | Base32 TOTP secret (from 2FA setup) — enables automated daily token refresh |

**Current credential status:** Client ID + Password available. TOTP secret TBD (scan QR from Angel One 2FA settings).

**Files to change:**
- `data/angel_one_fetcher.py` — NEW: session manager + `get_option_chain()` + `_parse_chain()`
- `data/options_fetcher.py` — replace Breeze tier with Angel One tier; keep rest of fallback chain
- `data/breeze_auth.py` — DELETE
- `worker.py` — replace `job_breeze_token_refresh()` with `job_angel_one_token_refresh()` at 08:30 IST
- `requirements.txt` — swap `breeze-connect` → `smartapi-python`

**Effort:** M (3–6 hrs)

---

## ⬜ PHASE 5 — Forward Paper Portfolio Tracker

*Build after Phase 0–4 complete.*

---

### ⬜ P5-A: Enhanced Outcome Tracker + Attribution
**Gaps in current `outcome_tracker.py`:**
1. No confidence calibration (does 80% confidence actually win 80%?)
2. No agent-level attribution (which agent's signal was most predictive?)
3. No portfolio-level Sharpe from recommendation set

**New file:** `agents/performance_analyzer.py`  
**Worker job:** Weekly Sundays 08:00 IST  

---

### ⬜ P5-B: Paper Portfolio Simulation Mode
**What it does:** Simulates ₹10,000 per BUY rec from start date → tracks portfolio value vs NIFTY50.  
**Files:** `agents/paper_portfolio.py`, `GET /api/performance/paper-portfolio`

---

## ⬜ PHASE 6 — Dashboard & Reporting

*Data won't be meaningful until Aug 2025+. Build last.*

---

### ⬜ P6-A: System Performance Dashboard Tab
Shows: hit rate %, avg alpha at 90/180d, confidence calibration chart, top 5 best/worst calls, agent accuracy leaderboard.  
**Files:** `dashboard/src/App.jsx` (add `PerformanceTab`)

### ⬜ P6-B: Backtest Results Dashboard Panel
Walk-forward backtest summary — hit rate, avg alpha, Sharpe.  
**Files:** `dashboard/src/App.jsx` (add to PerformanceTab)

---

## OPTIONS DATA DECISION FLOWCHART

```
Do you already have a demat account with Upstox?
  YES → Use Upstox API (free) — see P1-B Upstox setup steps
  NO  → Open free Upstox account (15 min)
        OR sign up for Quantsapp Pro (₹2,499/month — simpler integration)

Quantsapp: Pre-computed PCR/max pain/IV skew — 1 API call per symbol
Upstox:    Free but needs daily token refresh job + our own PCR/max pain computation
```

---

## COMPLETE PRIORITY LADDER

| Priority | Item | Type | New Service / Cost | Effort | Status |
|---|---|---|---|---|---|
| **Pre-work** | Run `earnings_calendar` migration | Manual SQL | None | 2 min | ✅ Done |
| **Pre-work** | Seed 150 RAG events | CLI command | None | 5 min | ✅ Done |
| **Step 9** | Railway + Vercel log analysis | Manual + AI review | None | 15 min | ✅ Done |
| **P0-A** | Sector-specific WACC | Code | None | M | ✅ Done |
| **P0-B** | Stock-specific macro sensitivities | Code | None | M | ✅ Done |
| **P0-C** | warren_bot notes column fix | Code | None | XS | ✅ Done |
| **P0-D** | DCF owner earnings maintenance capex | Code | None | XS | ✅ Done |
| **P0-E** | Discovery CRITICAL tier + new threshold | Code | None | S | ✅ Done |
| **P0-F** | Replace FII filter with institutional_holding_pct | Code | None | S | ✅ Done |
| **P1-A** | Historical backtest framework | Code + SQL | None | XL | ✅ Done |
| **P1-B** | Options real data feed (ICICI Breeze) | Code + Service | ₹0 | L | ✅ Done |
| **P1-C** | GPT-4o-mini as 3rd validation judge + Anthropic lazy-init | Code | OpenAI API (existing) | S | ✅ Done |
| **P1-D** | Calibrate composite score thresholds | Code | None | XS | ✅ Done |
| **P2-A** | Data provider diversification (yfinance fallback) | Code | ₹0 | L | ✅ Done |
| **P2-B** | RAG corpus auto-refresh monthly job | Code | None (OpenAI existing) | M | ✅ Done |
| **P2-C** | Portfolio-level concentration alerts | Code | None | M | ✅ Done |
| **P2-D** | Earnings calendar auto-population | Code | None | M | ⬜ TODO |
| **P3-A** | Position sizing output in recs | Code | None | S | ✅ Done |
| **P3-B** | Correlation-aware portfolio alerts | Code | None | M | ✅ Done |
| **P3-C** | Comprehensive Trendlyne integration (6 pillars) | Code + Service | ₹492/mo (StratQ annual) | L–XL | ✅ Done |
| **P4-A** | Warren bot commentary grounding | Code | None | S | ✅ Done |
| **P4-B** | Symbol resolution cache persistence | Code | None | S | ✅ Done (already built) |
| **P4-C** | Governance numerical grounding check | Code | None | M | ✅ Done |
| **P4-D** | Replace Breeze with Angel One SmartAPI (live options) | Code | ₹0 (free with demat) | M | ⏸ DEFERRED (ADR-008) |
| **P5-A** | Enhanced outcome tracker + attribution | Code | None | L | ✅ Done |
| **P5-B** | Paper portfolio simulation mode | Code | None | L | ✅ Done |
| **P5-C** | Rec outcome seeder (backfill open recs into recommendation_outcomes) | Code | None | S | ✅ Done |
| **P5-D** | Forward outcome poller — daily t+30/60/90 alpha vs NIFTY | Code | None | M | ✅ Done |
| **P5-E** | Attribution dashboard — per-agent hit rate + alpha over rolling 90d | Code | None | M | ✅ Done |
| **P6-A** | System performance dashboard tab — calibration chart + top/worst calls + calibration API | Code | None | M | ✅ Done |
| **P6-B** | Backtest results dashboard panel — TRAIN/TEST/FULL splits, monthly runs table | Code | None | S | ✅ Done |
| **P6-C** | Market tab daily news digest (Morning Brief + Closing Digest, single Haiku call) | Code | None (existing Anthropic key) | L | ✅ Done |
| **P7-A** | Fable 5 synthesis — replace claude-sonnet-4-6 with claude-fable-5 + adaptive thinking; better contradiction detection, calibrated confidence, causal reasoning | Code | None (existing key) | M | ✅ Done 2026-10-02 |
| **P7-B** | Fable 5 lead validation judge — replace claude-opus-4-8 judge; kappa threshold recalibration post-Fable-5 distribution shift | Code | None | S | ✅ Done 2026-10-02 |
| **P7-C** | Data density firewall — data_years_available field; block DCF/CAGR on <5yr data; emit INSUFFICIENT_DATA; inject data_years into synthesis prompt | Code | None | M | ✅ Done 2026-08-04 |
| **P7-D** | Signal independence — promote ATR entry zones to top-level rec fields; synthesis must reconcile technical support with fundamental fair value | Code | None | S | ✅ Done 2026-08-04 |
| **P7-E** | Adversarial 2-pass debate — Pass 1 devil's advocate (forced bear case), Pass 2 synthesis; prevents narrative lock-in. Requires Fable 5 | Code | None | L | ⬜ TODO |
| **P7-F** | Partial/degraded data alerting — per-symbol data source flag; alert when >30% of run used degraded data; Governance tab "Data Source Quality" panel | Code | None | S | ✅ Done 2026-08-04 |
| **P7-G** | Trendlyne MCP connector — replace HTML scraping with MCP API for fundamentals, DVM, shareholding, insider trades, quarterly results; frugal caching (Supabase 24h TTL) to stay within 2,000–5,000 calls/month limit. Requires TRENDLYNE_MCP_KEY. Individual plan only — confirm with Trendlyne if automated server-side use is permitted | Code + Service | ₹2,990–₹4,990/yr (Pro or Max annual MCP plan) | M | ⬜ TODO |
| **OBS-1** | **Observation window — model upgrade (opened 2026-10-02).** Synthesis and the opus judge both moved to `claude-opus-5-5`, and two token ceilings were raised (`JUDGE_MAX_TOKENS` 150→500, `CLAUDE_MAX_TOKENS` 2048→4096). Three things to watch over the next several runs, in order of likelihood of surprise: (1) **suppression rate** — kappa gates publishing at `KAPPA_SUPPRESS=0.30`, and a stronger judge plus three working raters instead of two will move the distribution; recalibrate the threshold only after seeing real numbers, not preemptively. (2) **aggregate kappa by rubric** — `data_provenance` and `logic_coherence` were the two truncation victims and should improve most. (3) **cost** — Opus on both synthesis and judging is the largest per-run cost change this project has made. Everything is env-overridable (`CLAUDE_MODEL`, `JUDGE_MODEL_OPUS`, `CLAUDE_MAX_TOKENS`, `JUDGE_MAX_TOKENS`), so a revert is a Railway variable change with no deploy. | Observe | Opus pricing | S | 🔄 OPEN | **First evidence (2026-10-02, pre-production):** the new judge is measurably STRICTER. On an identical prompt opus-5-5 scored 2 where sonnet-4-6 scored 4. In `test_discovery_screener` — which was making live judge calls — CRITICAL discoveries were demoted to STANDARD at κ=0.333/0.338 against the discovery threshold `KAPPA_SUPPRESS_DISCOVERY=0.35`. Since κ = quality × agreement, a stricter judge that disagrees with the other two can DRAG KAPPA DOWN even while being more correct — the opposite of the intended effect. Caveat: that run used deliberately extreme mocked inputs (120% upside), where `logic_coherence=0.000` is arguably the judges doing their job rather than miscalibration. On a realistic payload aggregate κ measured 0.475 (vs 0.359 previously) with all three judges contributing. **Do not move either threshold until real 06:00 runs land** — watch the CRITICAL→STANDARD demotion rate in discovery and the SUPPRESSED rate in synthesis. |
| **GOV-3** | **Research-PR consumption strategy — the queue does not converge.** As of 2026-09-09 the gate reported `checked=381 approved=3 skipped=378`. The research agent creates ~17 proposals/day; auto-approval opens at most 3 PRs/run, so the backlog *grows* ~14/day and 99% of what the gate evaluates is stale. Decide: (a) where PRs land and who/what reviews them — GitHub review, a dashboard queue, or ARIA; (b) raise the per-run cap and/or run the gate more often; (c) tighten the relevance bar at *creation* so fewer proposals are minted; (d) bulk-reject or expire proposals older than N days; (e) dedupe — many are near-identical papers re-proposed. Must be settled BEFORE enabling `GOVERNANCE_AUTO_MERGE`, otherwise merges are drawn from a queue that is almost entirely backlog. | Code + Decision | None | M | ⬜ TODO |
| **P7-H** | Fundamentals cache Phase 1 — intra-run memoisation; per-key locking so the concurrent fundamental/warren_bot/mgmt_quality gather collapses to one fetch; 9 → 2 fetches per symbol | Code | None | S | ✅ Done 2026-08-14 |
| **P7-I** | Fundamentals cache Phase 2 — persistent cache with per-field decay (ratios ~7d, annual history ~30d, promoter ~30d); earnings-date invalidation; serve stale-but-flagged on source outage. Precondition for P7-G | Code | None | M | ✅ Done 2026-09-09 |
| **P8-A** | Live trading agent — signal + Telegram alert engine | Code | None (Telegram free) | L | ⬜ TODO |
| **P8-B** | Paper-to-live promotion gate — 60d paper validation before live signals | Code | None | M | ⬜ TODO |
| **P8-C** | Kite Connect / Zerodha demat API integration (optional) | Code + Service | ₹0 Kite (free with demat) | XL | ⬜ TODO |
| **P9-A** | Architecture audit — map all agents + tools to MCP servers | Design | None | M | ⬜ TODO |
| **P9-B** | Supervisor agent (Claude Agent SDK) — replaces LangGraph orchestrator | Code | None | XL | ⬜ TODO |
| **P9-C** | MCP server suite — Supabase, Kite, Telegram, Firecrawl, yfinance | Code | None | XL | ⬜ TODO |
| **P9-D** | Specialist sub-agents — 10 analysis agents rewritten as Agent SDK tools | Code | None | XL | ⬜ TODO |
| **P9-E** | Migration + parallel-run validation — v1 vs v2 signal comparison | Code | None | L | ⬜ TODO |
| **OPS-3** | Alert resolution — `scheduler/alert_resolver.py` daily 19:45 IST resolves stale `portfolio_alerts` (closed holding / superseded / escalated / condition cleared / event TTL). 9,850 open rows; dry run would resolve 9,806 | Code | None | S | ✅ 2026-12-16, `ALERT_RESOLVER_APPLY=True` (owner-approved) |
| **OPS-4** | Agent team — six subagents (ops, quant, pm, ceo, engineer, qa) + playbooks + private ops repo; owner approves WPs and merges (`docs/agent_team/PLAN.md`) | Ops | None | M | 🔄 Phase 0 built 2026-12-17; phase 1 dry runs next |
| **OPS-2** | Weekly interface + DB audit — run checklist every Sunday 09:00 IST (routes vs dashboard, column names vs code writes, worker imports vs exports, yfinance/Supabase API patterns). Last run 2026-11-10: 1 gap (research metadata + tag/type placeholders not transformed) — fixed same day; dashboard Jest smoke tests added | Ops | None | XS | 🔄 Recurring |
| **Always** | CLAUDE.md + EXECUTION_PLAN.md update | Doc | None | XS | 🔄 Recurring |

*Effort: XS=<1hr · S=1-3hr · M=3-6hr · L=6-12hr · XL=12-24hr*

---

## TOTAL ESTIMATED NEW COSTS

| Service | Monthly Cost | Required For |
|---|---|---|
| Quantsapp Pro (options) | ₹2,499 (~$30) | ⏸ DEFERRED (ADR-008) — no paid data feed yet |
| Upstox API (options) | ₹0 | P1-B — if opening free demat |
| Trendlyne StratQ (annual) | ₹492/mo (~$6) | P3-C — DVM scores, fundamentals, filings, insider, analyst estimates |
| ~~Trendlyne GuruQ (monthly)~~ | ~~₹310/mo~~ | *(not recommended — limited downloads, no historical series)* |
| OpenAI API (GPT-4o-mini judges + embeddings) | ~₹40-80/mo | P1-C + RAG (key already in stack) |
| **Total new monthly (Breeze + Trendlyne + OpenAI)** | **₹532–3,071** | |
| **Total new monthly (Breeze + Trendlyne + Quantsapp + OpenAI)** | **₹3,031–3,071** | *(if Quantsapp instead of ICICI Breeze)* |

---

## RULE: End-of-Build Checklist (Every Session)

After every build session, before closing:

- [ ] CLAUDE.md updated — new files, tables, endpoints, env vars, resolved issues
- [ ] EXECUTION_PLAN.md updated — items marked ✅ with date, progress tracker refreshed
- [ ] `git commit` with descriptive message summarising the phase
- [ ] Deploy to Railway (auto via git push to main) and confirm health check passes

---

*Document version: 4.7 — 2026-05-24 (P6-C morning/closing digest ✅; P6-D D-1/2/3/4 elite news engine ✅; 70 new tests + 4 sentiment fixes; GOV-1 data leakage audit ✅; P6-A/B ✅)*  
*Next milestone: P6-D D-5/6 (spaCy NER, Hindi RSS) optional → P7-A live trading agent*

---

## ⭐ P6-D: Elite News Intelligence Engine — Full Design

> **Objective:** Upgrade `agents/sentiment.py` and `agents/macro.py` from keyword-matching prototypes to an industry-grade, multi-layer news intelligence system. Target: beat passive NIFTY 50 alpha from news signal alone, measurably via P5-D outcome tracker.

### Current State Audit (2026-05-17)

| Layer | Current | Gap |
|---|---|---|
| **Data sources** | ET Markets, Moneycontrol, Google News RSS (5 feeds), NewsAPI | Missing: Hindi/regional news, BSE XML filings, earnings transcripts, options flow |
| **Sentiment NLP** | Claude Haiku (10-call cap) → keyword fallback dictionary | No semantic understanding, rate-capped, keyword misses nuanced language |
| **Macro news** | Pure keyword match (±10pt) — no LLM | Budget announcement ≡ routine inflation data to the model |
| **Deduplication** | MD5 fingerprint (same-text only) | Cross-domain same-story → counted 3× |
| **Temporal weighting** | None — 48h window, flat weight | 12h-old article = 2s-old article |
| **Entity resolution** | Symbol string match only | "Reliance" in headline about Reliance Jio ≠ RELIANCE.NS |
| **Backtesting** | None — sentiment signal never validated vs actual returns | Signal improvement cycle impossible |
| **India-specific** | Partially — some Hindi sources attempted but blocked | SEBI filings, BSE corporate announcements, Trendlyne events not used |

**Verdict: Functional but shallow.** The system is news-aware but not news-intelligent. It registers headlines exist; it cannot distinguish market-moving events from noise.

---

### Target Architecture (Research-Backed)

Based on: **Janus-Q** (Feb 2026, +17.5% direction accuracy via event-centric RL scoring), **Adaptive NIFTY Sentiment** (Dec 2025, instruction-tuned LLaMA for NSE), **LabelFusion** (Dec 2025, Claude+FinBERT 96% F1 ensemble), **MASFIN** multi-agent bias mitigation (Dec 2024), **CN-Buzz2Portfolio** (Mar 2026, news→sector rotation).

#### Layer 1 — Data Enrichment
```
Current: 5 RSS feeds + NewsAPI
Target:
  + BSE corporate announcements XML (free, real-time)    → event-level alerts
  + NSE circular feed (free)                             → regulatory signals  
  + Trendlyne BSE filings (already integrated, P3-C-P5)  → insider events
  + Screener.in concall notes (HTML scrape, authenticated)→ management guidance
  + Google News Hindi RSS (Navbharat Times, ABP Live)     → retail sentiment
  + Reddit r/IndiaInvestments RSS                         → retail sentiment
```

#### Layer 2 — Event Classification (Janus-Q pattern)
```
BEFORE sentiment scoring, classify each headline into:
  EARNINGS_SURPRISE     — beat/miss vs consensus
  REGULATORY_SHOCK      — SEBI order, RBI circular, ED/IT raid
  M&A_SIGNAL            — acquisition, merger, stake sale
  MACRO_CATALYST        — budget, rate decision, PMI, CPI
  ANALYST_ACTION        — upgrade/downgrade/target change
  MANAGEMENT_SIGNAL     — concall guidance, promoter buy/sell
  SECTOR_CATALYST       — PLI scheme, import duty, price hike
  ROUTINE               — earnings in-line, dividend, AGM date

Event class drives amplification multiplier (REGULATORY_SHOCK ×3, ROUTINE ×0.5)
```
**Implementation:** Claude Haiku batch classify (single prompt, all headlines → JSONL output) — replaces per-headline calls, removes 10-call cap bottleneck.

#### Layer 3 — Semantic Scoring (LabelFusion / FinBERT ensemble)
```
Signal = 0.6 × FinBERT_score + 0.4 × Claude_Haiku_score

FinBERT (ProsusAI/finbert, HuggingFace, open-source, no API cost):
  - 3-class: positive/negative/neutral + probability
  - Runs locally via transformers library or via HF Inference API (free tier)
  - Trained on Financial PhraseBank — 97% accuracy on financial text

Claude Haiku (existing):
  - Context-aware reasoning ("this headline is positive because Reliance 
    beat PAT by 15% vs analyst estimate of 8%")
  - Zero-shot generalisation for novel event types
```

#### Layer 4 — Temporal Decay
```
weight(article) = exp(-λ × age_hours)
  where λ = ln(2) / half_life_hours

half_life:
  EARNINGS_SURPRISE  → 6h  (impact absorbed fast)
  REGULATORY_SHOCK   → 48h (lingers, uncertain resolution)
  MACRO_CATALYST     → 12h (market digests during session)
  ROUTINE            → 2h  (stale immediately)

Replaces flat 48h window; recent news dominates composite score naturally.
```

#### Layer 5 — Entity-Centric Aggregation (NER)
```
Current: headline contains "RELIANCE" → attributed to RELIANCE.NS
Problem: "Reliance Jio tariff hike" ≠ RELIANCE.NS earnings news

Solution: spaCy NER (free, local) → extract ORG entities → 
  map via company_aliases dict (Reliance Jio → RELIANCE.NS, 
  Jio Platforms → RELIANCE.NS, Tata Sons → TATAMOTORS.NS + TATASTEEL.NS)
  
Also enables: sector-level aggregation (news hitting 3+ companies in 
  same sector → sector catalyst signal, not individual signal)
```

#### Layer 6 — Cross-Lingual Hindi Sentiment
```
Hindi Google News RSS → Google Translate API (free tier: 500K chars/month)
  or deep-translator library (free, no API key) → translated headline →
  into FinBERT + event classifier pipeline

Rationale: Hindi business news (Nav Bharat Times, Amar Ujala, Zee Business 
  Hindi) often breaks retail-sentiment-moving stories 2-4h before English 
  media picks them up. Retail investors in India primary consume Hindi media.
```

#### Layer 7 — Signal Validation Loop (closes the feedback cycle)
```
Daily at 18:30 IST (alongside outcome_tracker):
  1. For each recommendation_outcomes row resolved today (t+90 HIT/MISS)
  2. Fetch the sentiment.py signal recorded on rec_date  
  3. Compute correlation: sentiment_score vs actual alpha_t90
  4. Write to new table: sentiment_accuracy (date, symbol, sentiment_score,
     actual_alpha, correct_direction)
  5. If rolling-30d accuracy < 52% direction: auto-flag agent_performance 
     row as DEGRADING → surfaces in Governance tab

This creates the reinforcement loop from Adaptive NIFTY paper.
```

---

### Implementation Phases

| Sub-phase | Work | Effort | Cost |
|---|---|---|---|
| P6-D-1 | BSE/NSE XML feeds + Trendlyne filing events → Layer 1 | S | ₹0 |
| P6-D-2 | Event classifier (batch Haiku) replaces per-headline calls | M | ₹0 (existing Anthropic key) |
| P6-D-3 | Temporal decay implementation (sentiment.py) | S | ₹0 |
| P6-D-4 | FinBERT local integration (transformers pip package) | M | ₹0 (open-source) |
| P6-D-5 | spaCy NER entity-centric aggregation | M | ₹0 (open-source) |
| P6-D-6 | Hindi RSS + deep-translator pipeline | S | ₹0 (free tier) |
| P6-D-7 | GIFT Nifty pre-market signal layer (see below) | S | ₹0 (public data) |
| P6-D-8 | Signal validation loop (sentiment_accuracy table) | M | ₹0 |

**Total additional cost: ₹0** — FinBERT + spaCy + deep-translator are all open-source. The batch Haiku approach actually reduces Anthropic API cost vs current per-headline calls.

**New pip dependencies:**
```
transformers>=4.40.0      # FinBERT (HuggingFace)
torch>=2.1.0              # FinBERT inference (CPU ok for our batch size)
spacy>=3.7.0              # NER entity extraction
deep-translator>=1.11.0   # Hindi → English (no API key needed)
```

**New Supabase table:**
```sql
CREATE TABLE sentiment_accuracy (
  id          UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  symbol      TEXT NOT NULL,
  rec_date    DATE NOT NULL,
  sentiment_score     NUMERIC,
  sentiment_signal    TEXT,
  event_class         TEXT,
  actual_alpha_t90    NUMERIC,
  correct_direction   BOOLEAN,
  created_at  TIMESTAMPTZ DEFAULT now()
);
```

### Research References
| Paper | Technique Borrowed |
|---|---|
| Janus-Q (Li et al., arXiv Feb 2026) | Event-centric classification; RL-based event importance scoring |
| Adaptive NIFTY Sentiment (Chaithra et al., Dec 2025) | India-native LLM fine-tuning; RL feedback loop closing |
| LabelFusion (Dec 2025, 96% F1) | Claude + FinBERT ensemble; hybrid scoring formula |
| MASFIN multi-agent bias mitigation (Dec 2024) | Cross-agent news fact verification; bias detection |
| CN-Buzz2Portfolio (Chen et al., Mar 2026) | News-to-sector-rotation signals |
| Transformer CoVaR (Chen et al., Feb 2026) | News + price + KG cross-modal fusion |

> **Expected improvement:** Direction accuracy of news-based signal: current ~52% (near random) → target 62-67% (matching Janus-Q benchmark) after P6-D-1 through P6-D-4. Measurable via P6-D-8 sentiment_accuracy table within 90 days of deployment.

---

### P6-D-7: GIFT Nifty Pre-Market Signal Layer

#### What is GIFT Nifty?
GIFT Nifty (formerly SGX Nifty, rebranded July 3 2023) is the **NIFTY 50 futures contract** traded on NSE IFSC (International Financial Services Centre) at GIFT City, Gujarat. It trades on an extended session: **Monday–Friday 6:30 AM – 11:30 PM IST**, giving ~3 hours of pre-market price discovery before the NSE cash market opens at 09:15 IST.

**Why it matters:**
- GIFT Nifty reflects **overnight US & Asian market sentiment** before domestic trading starts
- FII futures activity in GIFT city creates directional bias that propagates to NSE open
- Premium vs previous NIFTY 50 close = market consensus on gap-up / gap-down
- Historically: GIFT ±0.5% at 08:30 IST correctly predicts NSE open direction ~72% of sessions (vs 52% for random)
- Portfolio monitor can fire pre-open alerts if large negative signal detected (e.g., −1.5% = pause new entries)

#### Data Sources (in priority order)
| Source | URL / Method | Auth needed? | Notes |
|---|---|---|---|
| NSE IFSC official | `https://www.nseindia.com/api/GiftNifty` | None (public JSON) | Official, but NSE blocks server-side requests (bot detection) |
| Investing.com RSS / API | `https://api.investing.com/api/financialdata/assets/quotes?pairs=17425` | None / rate-limited | Reliable, but scraping risk |
| Moneycontrol scrape | `https://www.moneycontrol.com/mc/widget/sgxnifty/nifty-futures.html` | None | DOM scraping, fragile |
| Google Finance scrape | `https://www.google.com/finance/quote/NIFTY50:NSE` | None | Proxy via yfinance `^NSEI` for previous close |
| **yfinance `GC=F` proxy** | `yf.download("NIFTY50.NS", period="1d")` for prev close | None | **Primary approach**: fetch GIFT Nifty via NSE IFSC + compute delta vs yfinance prev close |

**Recommended implementation:** NSE IFSC JSON (attempt with rotation of User-Agent headers) → Moneycontrol HTML fallback → Investing.com fallback. Previous NIFTY 50 close always from yfinance `^NSEI`.

#### Signal Computation
```python
# data/gift_nifty_fetcher.py

def get_gift_nifty_signal() -> dict:
    """
    Returns pre-market GIFT Nifty directional signal.
    
    Output:
    {
        "gift_price": 24350.0,       # Current GIFT Nifty futures price
        "prev_nifty_close": 24180.0, # Previous NSE NIFTY 50 close
        "premium_pts": 170.0,        # gift_price - prev_close
        "premium_pct": 0.70,         # premium as % of prev close
        "signal": "POSITIVE_OPEN",   # POSITIVE_OPEN | NEGATIVE_OPEN | FLAT
        "signal_strength": "STRONG", # STRONG (>1%) | MODERATE (0.5–1%) | WEAK (<0.5%)
        "source": "nseindia",        # data source used
        "fetched_at": "2026-05-17T08:31:00+05:30",
        "market_note": "GIFT Nifty +0.70% → bullish gap-up expected at open"
    }
    """
```

**Signal thresholds:**
| Condition | Signal | Strength | Interpretation |
|---|---|---|---|
| premium_pct ≥ +1.0% | POSITIVE_OPEN | STRONG | Significant gap-up; FII/global buying overnight |
| premium_pct +0.5% to +1.0% | POSITIVE_OPEN | MODERATE | Mild positive bias |
| premium_pct -0.5% to +0.5% | FLAT | WEAK | No directional edge |
| premium_pct -0.5% to -1.0% | NEGATIVE_OPEN | MODERATE | Mild selling pressure expected |
| premium_pct ≤ -1.0% | NEGATIVE_OPEN | STRONG | Gap-down; consider pre-open alerts |

#### Integration Points

**1. `agents/macro.py` — pre-market enrichment**
```python
# In macro.analyse() — add GIFT Nifty as a sub-signal
from data.gift_nifty_fetcher import get_gift_nifty_signal

gift = get_gift_nifty_signal()
# Adjust macro score by ±3 pts based on GIFT signal (morning runs only)
if gift["signal"] == "POSITIVE_OPEN" and gift["signal_strength"] == "STRONG":
    score += 3
elif gift["signal"] == "NEGATIVE_OPEN" and gift["signal_strength"] == "STRONG":
    score -= 3

result["gift_nifty"] = gift  # exposed at top level of macro result
```

**2. `scheduler/portfolio_monitor.py` — pre-open alert**
```python
# In portfolio_monitor.py — fire WARNING alert when GIFT Nifty is strongly negative
gift = get_gift_nifty_signal()
if gift["signal"] == "NEGATIVE_OPEN" and gift["premium_pct"] <= -1.0:
    _create_alert(client, severity="WARNING", alert_type="GIFT_NIFTY_GAP_DOWN",
                  title=f"GIFT Nifty signals {gift['premium_pct']:.1f}% gap-down",
                  detail=gift["market_note"])
```

**3. `worker.py` — 08:30 IST fetch job**
```python
# New job: fetch GIFT Nifty at 08:30 IST (45 min before market open)
# Cache result in Supabase market_regime table or new gift_nifty_snapshots table
# Used by Morning Brief (P6-C) + portfolio monitor pre-open check
scheduler.add_job(job_gift_nifty_fetch, CronTrigger(hour=8, minute=30, timezone=IST))
```

**4. `api/main.py` — `/api/market/pulse` enrichment**
```python
# Add gift_nifty sub-key to existing market pulse response
# dashboard Markets tab can show "GIFT Nifty: +0.7% ▲" in the ticker bar
```

**5. `P6-C Morning Brief` — natural language context**
The Morning Brief LLM prompt will receive `gift_nifty` dict and include it in the opening line:
> *"GIFT Nifty is trading at +0.7% premium over yesterday's close, suggesting a positive gap-up open. US markets closed mixed overnight (S&P 500 +0.3%, Nasdaq -0.1%)..."*

**6. ARIA chat context**
```python
# In ARIA system prompt context builder
if gift_nifty and gift_nifty.get("signal") != "FLAT":
    context += f"\nGIFT Nifty pre-market: {gift_nifty['market_note']}"
```

#### New File: `data/gift_nifty_fetcher.py`
```
data/
└── gift_nifty_fetcher.py    # P6-D-7: GIFT Nifty pre-market signal
    # get_gift_nifty_signal() → {gift_price, prev_close, premium_pct, signal, signal_strength, source, fetched_at, market_note}
    # Sources: NSE IFSC JSON (primary) → Moneycontrol scrape → Investing.com fallback
    # Prev close: yfinance ^NSEI (always)
    # 30-min in-memory cache (relevant only during pre-market window)
    # Returns signal="FLAT" with note if outside GIFT trading hours or all sources fail
```

#### Fetch Schedule
| Time (IST) | Job | Purpose |
|---|---|---|
| 07:00 | `job_gift_nifty_fetch()` | Early signal for research agent + macro context |
| 08:30 | `job_gift_nifty_fetch()` | Morning Brief input + portfolio pre-open alert check |
| 09:00 | `job_gift_nifty_fetch()` | Final pre-open reading (15 min before NSE open) |

#### Supabase Storage (optional — for backtesting signal accuracy)
```sql
-- Lightweight append-only log (can be in existing market_regime table)
ALTER TABLE market_regime ADD COLUMN IF NOT EXISTS gift_nifty_premium_pct NUMERIC;
ALTER TABLE market_regime ADD COLUMN IF NOT EXISTS gift_nifty_signal TEXT;
-- Or as separate lightweight table:
CREATE TABLE gift_nifty_snapshots (
  snapshot_at   TIMESTAMPTZ PRIMARY KEY,
  gift_price    NUMERIC,
  prev_close    NUMERIC,
  premium_pct   NUMERIC,
  signal        TEXT,
  source        TEXT
);
```

#### Accuracy Expectation
| Horizon | Expected accuracy | Basis |
|---|---|---|
| Predicts open direction (first 15 min) | ~72% | Historical SGX→NSE correlation studies |
| Predicts intraday direction (full session) | ~58% | Decays as domestic factors dominate |
| Useful for portfolio pre-open alerts (≥1% gap) | High precision | Large moves usually sustained at open |

> **Implementation effort:** Small (S) — 1 new file (`data/gift_nifty_fetcher.py`), 4 minor integration edits (macro.py, portfolio_monitor.py, worker.py, api/main.py). All data is public — zero additional cost.

---

## Dashboard & UX Fixes — Session 2026-08-03/04

> Items identified from 14-screenshot dashboard audit. Fixed items applied same session; pending items tracked below.

### ✅ Fixed (2026-08-03/04 session)

| Fix | File(s) | Detail |
|---|---|---|
| `daily_runs.status` column missing → health panel error | `api/main.py` | Removed `status` from SELECT — column doesn't exist in prod schema; infer from `errors` count |
| Market pulse all-dashes after weekends / holidays | `api/main.py` | Changed batch yfinance download `period="2d"` → `period="5d"` |
| Discovery deep-dive title "INFY.NS — INFY.NS" | `api/main.py`, `App.jsx` | `_transform_recommendation()` strips .NS/.BO from name fallback; JSX strips suffix in title too |
| CRITICAL banner showing phantom 763% recs (SPARC.NS) | `App.jsx` | Threshold updated: uses backend `opportunityTier=CRITICAL` flag OR `upsidePct≥40 && upsideConf≥75 && dataQuality≠ESTIMATED` |
| Duplicate cards in CRITICAL banner + main list | `App.jsx` | Dedup by symbol added to both `criticalStocks` and main `sorted` list |
| LOW LIQ shown for liquid large-caps (INFY, etc.) | `data/impact_cost.py` | When 5-min OHLCV empty, fall back to daily bars for volume-based tier; large-caps correctly show HIGH/MEDIUM |
| "UNKNOWN" company name on discovery cards | `api/main.py` | `_transform_recommendation()` `name` field now strips .NS/.BO suffix from fallback |
| `dataQuality` not surfaced to frontend | `api/main.py` | Added `dataQuality` field to `_transform_recommendation()` (reads from agent_signals → metadata → "FULL") |
| Build failure: `React.useState` in `DiscoveryRecsTable` | `App.jsx` | Replaced `React.useState` with `useState` (file uses destructured hooks) |
| Trendlyne fallback for fundamental agent | `data/fetchers.py` | Already wired (screener.in → Trendlyne → yfinance chain). Operational: refresh TRENDLYNE_SESSION/CSRF on Railway |

### ⬜ Pending

| ID | Issue | File(s) | Detail | Effort |
|---|---|---|---|---|
| **BF-19** | Duplicate STOPLOSS_HIT governance alerts | `scheduler/portfolio_monitor.py` | Same symbol fires multiple alerts per day — likely multiple OPEN holdings rows for same symbol. Add portfolio-level dedup by symbol+date (not just holding_id+type) | S |
| **BF-20** | ARIA "What ran today?" showing 0/0/0 | `App.jsx` | Daily run context handler reads `discoverySymbols`/`passedSymbols` from run data but display shows zeros — check field name mapping between API response and JS handler (around line 2002) | S |
| **BF-21** | Position sizing always 2.5% (QUARTER) on discovery | `agents/position_sizer.py`, `agents/discovery_screener.py` | FULL tier requires warren_bot DCF MOS — warren_bot never runs during discovery pipeline. Options: (a) run warren_bot in discovery for high-confidence stocks, or (b) allow HALF tier without DCF MOS for discovery | M |
| **BF-22** | "0 ideas today" despite promoted stock | `api/main.py` | `GET /api/discovery` `valid_till` filter may be excluding recs that still have valid data. Investigate `.gte("valid_till", today)` — check if `valid_till` is being set correctly by `_save_discovery()` in discovery_screener.py | S |
| **BF-23** | Stale news articles in Market tab | `api/main.py` | Google News RSS feed may be cached too aggressively — check `GET /api/news/{symbol}` cache TTL and whether RSS feed itself is stale | S |
| **BF-24** | Trendlyne MCP connector (replaces HTML scraping) | `data/trendlyne_mcp_fetcher.py` (new) | Trendlyne AI Connector is an MCP server (not REST API) — adds a connector URL to Claude/Railway. Provides structured fundamentals, DVM, shareholding, insider trades, quarterly results. **Manual steps:** (1) subscribe at trendlyne.com/subscription/mcp/plans — Pro ₹2,990/yr or Max ₹4,990/yr; (2) confirm automated server-side use is permitted (plans say "individual use only"); (3) set `TRENDLYNE_MCP_KEY` on Railway. See P7-G for full implementation plan | L |

---

## Phase 7 — Fable 5 (Mythos) Intelligence Upgrade + Data Integrity Hardening

> **Status:** Planned — awaiting Fable 5 account availability
> **Estimated uplift:** Recommendation quality 7.2 to 8.5/10 | False BUY rate -40% | Data hallucination blocked

### Context: Why Fable 5 changes everything

The current synthesis architecture (Sonnet 4.6) uses a single-pass LLM call to reconcile 7 agent signals into one JSON recommendation. Sonnet pattern-matches well but does not deeply reason about WHY signals conflict or WHETHER specific numbers are credible given data density. Fable 5 adaptive thinking self-allocates deep reasoning to cases where evidence is ambiguous — exactly the scenario that produces false BUYs.

### BF-18: Model ID Deprecation Fix (Done 2026-06-16)

- `claude-sonnet-4-5` to `claude-sonnet-4-6` in orchestrator.py
- `claude-opus-4-5` to `claude-opus-4-8` in synthesis_validator.py
- Impact: synthesis was silently falling back to score-only mode for ALL symbols every day since June 15 2026 when models were retired.
- Also clarified: SUPPRESSED entries in the errors list are NOT errors — they are the quality gate working. The `errors` list name is misleading; SUPPRESSED is a designed outcome.

### P7-A: Fable 5 Synthesis Engine

**Files:** `scheduler/orchestrator.py`

**Changes:**
- Set `CLAUDE_MODEL = "claude-fable-5"` as default (keep env var override)
- Add `thinking={"type": "adaptive"}` to `ant_client.messages.create()` call
- Remove any `temperature` param on synthesis call (not supported with adaptive thinking on Fable 5)
- Increase `CLAUDE_MAX_TOKENS` from 2048 to 4096 (adaptive thinking uses hidden tokens; response itself is richer)

**Expected improvement:** Fable 5 spends more reasoning on symbols where agents disagree (RSI bullish but institutional bearish) rather than defaulting to highest-score agent. Confidence calibration improves — currently clustered 65-75%, expect wider range 40-85% that better reflects actual signal quality.

**Cost:** 3-4x synthesis cost per run (15 symbols x 3-4x = manageable). Offset by fewer false BUY recs reaching paper portfolio.

### P7-B: Fable 5 Lead Validation Judge

**Files:** `scheduler/synthesis_validator.py`

**Changes:**
- Replace `"opus": "claude-opus-4-8"` with `"fable": "claude-fable-5"` in JUDGE_MODELS
- Add `thinking={"type": "adaptive"}` to Anthropic judge calls in `_call_anthropic_judge()`
- Recalibrate `KAPPA_SUPPRESS` threshold after first 100 runs with Fable 5 (currently 0.40; expect to raise to 0.45-0.50 as Fable 5 produces higher kappa on genuine syntheses)
- Add post-validation logging: which judge gave lowest score per dimension (diagnostic)

**Why this matters:** Current judges reach kappa 0.25-0.40 on `data_provenance` due to subjective disagreements on rubric interpretation. Fable 5 with adaptive thinking produces more grounded, consistent data-traceability scores — the rubric "does this number appear in the agent data?" benefits most from explicit reasoning chains.

### P7-C: Data Density Firewall (No Fable 5 needed — execute now)

**Files:** `agents/fundamental.py`, `agents/base.py`, `scheduler/orchestrator.py`

**Problem:** When screener.in returns 3yr history instead of 10yr (partial HTML parse, Excel fallback returning fewer rows), all fields are present (not None). DataCompletenessValidator passes. But DCF CAGR computed on 3 data points is statistically meaningless.

**Changes:**
1. Add `data_years_available: int` to fundamental result (count of non-null annual revenue rows)
2. If `data_years_available < 5`: set `intrinsic_value = None`, `eps_cagr = None`, `revenue_cagr = None`, `data_quality = "ESTIMATED"` — never compute CAGRs on thin data
3. If `data_years_available < 3`: return INSUFFICIENT_DATA signal (hard stop)
4. Add `data_years` to `_format_agent_outputs()`: "fundamental: BUY score=72 [data_years=3 -- LOW -- CAGR excluded]"
5. Synthesis prompt instruction: "If data_years < 5 for fundamental, do NOT cite specific CAGR figures — use directional language only. Do not invent numbers."
6. Screener HTML fallback: if parsed revenue array has < 3 valid rows AND Excel export fails, return NO_DATA signal

### P7-D: Signal Independence Architecture (No Fable 5 needed — execute now)

**Files:** `scheduler/orchestrator.py`, `agents/technical.py`, `prompts/orchestrator_synthesis.txt`

**Problem:** Fundamental is the only agent with price-level outputs (entry_low/entry_high/target/stoploss). When synthesis falls back or Claude follows fundamental price anchor, all price levels come from one source.

**Changes:**
1. Technical agent: promote `detail.targets` (ATR-based stoploss, EMA200 target) to top-level fields `tech_entry`, `tech_target`, `tech_stoploss`
2. `_build_recommendation()` fallback: when synthesis unavailable, average fundamental + technical targets where both exist
3. Synthesis prompt: "Entry zone must reconcile fundamental fair value with technical support. If price is >15% above fundamental entry_low, note this as execution risk. Stoploss must be at technical support, not just below fundamental entry."
4. Add `signal_diversity_score = n_bull / (n_bull + n_bear + n_neutral)` to agent_signals metadata
5. Dashboard rec card: 7 coloured signal dots (green=BUY, grey=NEUTRAL, red=AVOID) — visible at a glance

### P7-E: Fable 5 Structured Adversarial Debate (requires P7-A first)

**Files:** `scheduler/orchestrator.py`, `prompts/orchestrator_bear_advocate.txt` (new)

**Problem:** Single-pass synthesis has "narrative lock-in" — Claude encounters the strongest signal early (fundamental BUY at 75/100) and assembles a narrative that confirms it. Bear case is an afterthought.

**Two-pass architecture:**
- Pass 1 (Devil Advocate): Call Fable 5 — "Find every reason NOT to buy this stock. Assume the thesis is wrong. Find data contradictions, valuation risks, data quality issues." Returns structured bear_case JSON.
- Pass 2 (Synthesis): Call Fable 5 with agent data AND Pass 1 bear case — "Here is the strongest bear case. Now weigh bull vs bear objectively." Returns final recommendation.

Mirrors serious hedge fund research process where a short analyst challenges every long thesis before publication. Cost: 2x Claude calls per symbol.

### P7-F: Partial Data Alerting System (No Fable 5 needed — execute now)

**Files:** `scheduler/orchestrator.py`, `api/main.py`, `dashboard/src/App.jsx`

**Changes:**
1. Add `data_quality_summary` to daily_runs JSONB: {symbol: {source, years_available, completeness_pct}} for every symbol
2. When > 30% of symbols used degraded data, insert WARNING portfolio_alert: "Data quality degraded for today run — 8 of 15 symbols used partial data"
3. Dashboard Governance tab: add "Data Source Quality" section showing per-run data source breakdown
4. Synthesis prompt preamble: inject `FUNDAMENTAL DATA QUALITY: data_years=N, source=screener|trendlyne|yfinance, completeness=X%` before agent output block

**Note:** Paper portfolio poor trending may be directly caused by recs built on thin data. This gives visibility to audit it.

### Execution Order

P7-C, P7-D, P7-F have no Fable 5 dependency — execute immediately.
P7-A, P7-B, P7-E require Fable 5 account access.

1. P7-C (Data density firewall) — immediate protection against thin-data hallucination
2. P7-D (Signal independence) — reduces fundamental dominance, better entry/stoploss
3. P7-F (Data quality alerting) — visibility into paper portfolio degradation root causes
4. P7-A (Fable 5 synthesis) — needs Fable 5 access
5. P7-B (Fable 5 judge) — needs Fable 5 access
6. P7-E (Adversarial debate) — needs P7-A working first

---
