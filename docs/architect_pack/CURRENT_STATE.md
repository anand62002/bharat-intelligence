# Bharat Intelligence — Current State Evidence Pack

> Generated 2026-12-13 by `scripts/build_architect_pack.py` from the code and the live database. Facts only — no recommendations. Aggregates only, no personal holdings.

## Findings (computed)

1. Portfolio pipeline, last 7 days: 192 published rows (192 holding reviews), 6 suppressed — publishing.
2. **Validation evidence disagrees with live evidence.** The technical-only backtest beats Nifty ~62–66% of the time; live discovery calls beat it ~46–50% (see the measured-outcomes section, with intervals). The backtest is survivorship-biased and tests a different strategy (WP-022).

## Models in production

| Role | Model |
|---|---|
| Synthesis | `claude-opus-5-5` |
| Validation judges | `gpt-6-luna` · `claude-sonnet-4-6` · `claude-opus-5-5` |
| Research agent | `claude-sonnet-4-6` |
| Haiku tier (sentiment, digest, fact-check, ARIA) | `claude-haiku-5-5` |

## Measured outcomes — 90-day discovery calls

- Tracked discovery calls: **249** (outcome rows) — non-discovery: 775
- Resolved at 90 days: **177**, beat Nifty **48.0% [41.9–54.2] (n=177)**, median alpha -0.69%
- Live (unresolved) alpha median -1.94% over 243 calls
- Calibration (1 call/symbol/30d, Beta-shrunk): n=109, overall beat-Nifty 44.0%
  - by raw signal band: 0–70: 40.0% (n=21), 70–80: 54.8% (n=40), 80–90: 39.6% (n=34), 90–101: 35.0% (n=14)
  - Note: the raw score was published as 'confidence' until 2026-11-10 and ran INVERSELY to outcomes.
- Live discovery calls by status: {'WEAKENED': 30, 'ACTIVE': 30}

## Paper portfolios

- 90-day paper book (auto-follows discovery BUYs): deployed ₹1,837,936, total P&L ₹-25,075 (**-1.36%**), same-trades Nifty -0.54%, alpha **-0.82%**
- Exits {'HORIZON': 154, 'STOPLOSS': 40, 'TARGET': 6}

| Rec source | Positions | Open | Closed | Closed win rate | Closed beat-Nifty rate | Median closed alpha |
|---|---|---|---|---|---|---|
| discovery | 360 | 41 | 319 | 34.8% [30.6–39.3] (n=319) | 42.4% [37.1–47.9] (n=224) | -2.79% |

- Position sizes: {'Half position (2.5%)': 354, 'Base position (2.5%)': 6} (WP-019: BASE until a band's 90% lower bound clears 55%)
- Long-horizon multibagger track (started 2026-11-11): 47 active picks, 47 open paper positions, total P&L 0.88%. Conviction sizing LOCKED (0/20 resolved).

## Walk-forward backtest (latest run per split)

Technical rule only (RSI 40-65 + price > EMA200 + MACD cross), not the live multi-agent system. Survivorship-biased: today's NIFTY 500 applied back to 2020. 'worstTrade' is the worst single trade, not a portfolio drawdown; 'alphaMeanOverStd' is mean/std of per-trade 90d alpha, not an annualised Sharpe. Fixed 2020–24 window → monthly reruns are near-identical.

| Split | Period | Signals | Hit (beat Nifty 90d) | Avg alpha | Sharpe* | Worst trade |
|---|---|---|---|---|---|---|
| TRAIN | 2020-01-01→2023-01-01 | 1006 | 58.55% | +2.98% | 0.188 | -0.2989 |
| TEST | 2023-01-01→2024-12-31 | 835 | 65.75% | +4.21% | 0.294 | -0.2932 |
| FULL | 2020-01-01→2024-12-31 | 1841 | 61.81% | +3.54% | 0.233 | -0.2989 |

*Sharpe here = mean/std of per-trade alpha, not annualised.

## Pipeline runs by pipeline

Runs per pipeline, all time (`select pipeline, count(*) from daily_runs group by 1`):

- orchestrator runs: 31
- discovery runs: 310
- other pipelines: backtest 1, breeze_token_refresh 7, discovery_rescorer 28, earnings_calendar 29, forward_poller 28, gift_nifty_fetch 29, job_watchdog 28, long_horizon_book 28, market_digest_closing 28, market_digest_morning 29, multibagger_review 5, multibagger_screen 28, nse_archives 9, options_snapshot 28, outcome_tracker 28, paper_portfolio_open 29, paper_portfolio_update 28, performance_tracker 29, portfolio_monitor 115, portfolio_risk 21, rag_refresh 1, rec_outcome_seeder 29, regime_detector 29, research_agent 29, target_updater 28, weekly_audit 5

- orchestrator, last 30 days: 31 runs, status {'WARNING': 19, 'OK': 12}, median duration 813s
- discovery, last 30 days: 31 runs, status {'OK': 31}, median duration 798s
- Symbols analysed by the orchestrator: 744 over 31 runs; per reason, share of symbols analysed: agent_run_failed 0.0% [0.0–0.4] (n=744); suppressed_by_judges 1.2% [0.7–2.1] (n=744); synthesis_failed 0.0% [0.0–0.4] (n=744); synthesis_fallback 17.3% [15.2–19.7] (n=744)
- Portfolio-pipeline rows (30d) by kind and action: HOLDING_REVIEW/HOLD 328, HOLDING_REVIEW/SELL 200, recommendation/AVOID 17, recommendation/HOLD 187, recommendation/SELL 12, recommendation/SUPPRESSED 9

## Job ledger

- Coverage since 2026-11-29 (ledger started 2026-11-29): 99.4% [98.2–99.8] (n=324) of scheduled job runs left a `daily_runs` row

| Day | Jobs due | Logged | Missing |
|---|---|---|---|
| 2026-11-29 | 24 | 24 | — |
| 2026-11-30 | 23 | 21 | multibagger_screen, nse_archives |
| 2026-12-01 | 25 | 25 | — |
| 2026-12-02 | 23 | 23 | — |
| 2026-12-03 | 23 | 23 | — |
| 2026-12-04 | 23 | 23 | — |
| 2026-12-05 | 22 | 22 | — |
| 2026-12-06 | 24 | 24 | — |
| 2026-12-07 | 23 | 23 | — |
| 2026-12-08 | 23 | 23 | — |
| 2026-12-09 | 23 | 23 | — |
| 2026-12-10 | 23 | 23 | — |
| 2026-12-11 | 23 | 23 | — |
| 2026-12-12 | 22 | 22 | — |

- Invariant breaches (JOB_INVARIANT alerts), last 30 days: 0
- Exception allowlist (silent broad handlers still allowed, WP-009): 125
- Schema contract (WP-007): production has every column the code writes
- LLM tokens per run (Anthropic, from details.llm_usage):
  - market_digest_closing: median 2,256 tokens/run over 13 runs
  - market_digest_morning: median 2,347 tokens/run over 13 runs
  - multibagger_review: median 27,022 tokens/run over 2 runs
  - multibagger_screen: median 8,793 tokens/run over 13 runs
  - research_agent: median 104,699 tokens/run over 13 runs
  - target_updater: median 3,507 tokens/run over 13 runs

## Candidate ledger

- Rows: 6302 — by source {'portfolio': 672, 'discovery': 5600, 'multibagger': 30}; by stage {'PROMOTED': 731, 'SCREENED': 5368, 'DEEP': 203}
- Labelled: t+30 0, t+90 0
- Data quality (rows that reached deep analysis): FULL 99.8% [99.3–100.0] (n=618), FALLBACK 0.2% [0.0–0.7] (n=618)

**Pre-screen pass vs fail — beat Nifty at 30 days (provisional)**

- passed: — (n=0)
- failed: — (n=0)

**Gate score top vs bottom half — beat Nifty at 30 days (provisional)**

- 0 labelled rows with a gate score — not enough to split

### Shadow model — t+30d

insufficient data: 0 rows, 0 weeks (needs ≥300 labelled rows across ≥8 distinct weeks, ADR-006)


## Residual alpha

**Resolved portfolio/discovery calls (recommendation_outcomes, alpha at 90 days)** — 177 rows, 109 after one call per symbol per 30 days.

Rows without complete characteristics: no_market_cap 2.

Fitted on n = 107 calls over 18 entry weeks. Mean raw alpha -0.17 pts [-2.80, +2.47] (90 %, weekly clusters). The intercept refers to beta 1, no momentum tilt, a ₹126,411 Cr market cap and ₹259.8 Cr/day turnover (the sample medians).

| Term | Estimate, pts of alpha [90 % interval] |
|---|---|
| **Residual alpha (intercept)** | **+0.24 [-1.82, +2.29]** |
| beta to Nifty (per 1.0 above 1) | +0.02 [-3.69, +3.74] |
| 6-month return vs Nifty (per 10 pts) | -0.88 [-1.96, +0.20] |
| market cap (per 10× larger) | -6.79 [-17.08, +3.50] |
| daily turnover (per 10× larger) | +9.28 [-2.38, +20.94] |
| sector: IT - Software | +2.65 [-3.65, +8.96] |

R² = 0.076. Verdict: residual alpha is not distinguishable from zero (the 90 % interval includes 0).

**Closed paper-book positions (alpha over each position's holding period)** — 224 rows, 110 after one call per symbol per 30 days.

Rows without complete characteristics: no_market_cap 2.

Fitted on n = 108 calls over 21 entry weeks. Mean raw alpha -0.31 pts [-2.35, +1.73] (90 %, weekly clusters). The intercept refers to beta 1, no momentum tilt, a ₹125,253 Cr market cap and ₹263.3 Cr/day turnover (the sample medians).

| Term | Estimate, pts of alpha [90 % interval] |
|---|---|
| **Residual alpha (intercept)** | **-0.20 [-1.81, +1.42]** |
| beta to Nifty (per 1.0 above 1) | +1.97 [-1.84, +5.79] |
| 6-month return vs Nifty (per 10 pts) | -0.30 [-1.14, +0.53] |
| market cap (per 10× larger) | -5.67 [-12.79, +1.46] |
| daily turnover (per 10× larger) | +6.72 [-1.82, +15.26] |
| sector: IT - Software | -1.41 [-9.58, +6.77] |

R² = 0.040. Verdict: residual alpha is not distinguishable from zero (the 90 % interval includes 0).

**Candidate ledger (alpha at 30 days, provisional)** — 0 rows, 0 after one call per symbol per 30 days.

_Not fitted — insufficient data: 0 complete rows over 0 weeks (need >= 60 rows and >= 6 weeks)._

_OLS of each call's alpha on characteristics known before entry. The intercept is the expected alpha for a stock with beta 1, no 6-month momentum tilt vs the Nifty, the sample's median market cap and turnover, and its average sector mix; a small-cap tilt shows as a negative market-cap slope. Alpha is in percentage points. Errors are clustered by entry week. Market cap at entry = cached screener market cap × price(entry)/price(snapshot). Source: `agents/residual_alpha.py` (WP-025)._

## Post-mortem

177 resolved 90-day calls, every one labelled (first matching rule wins).

| Label | Meaning | n | discovery | Mean alpha |
|---|---|---|---|---|
| WORKED | beat the Nifty | 66 | 66 | +13.1 pts |
| MARKET_DRAG | beat the Nifty but lost money: the market fell | 16 | 16 | +2.7 pts |
| STOPPED_THEN_RECOVERED | stop touched, price above entry at the horizon | 3 | 3 | +9.9 pts |
| THESIS_BROKE | lost to the Nifty after a re-check found the thesis broken | 1 | 1 | -19.2 pts |
| TIMING | lost to the Nifty after being up >= 10 % | 15 | 15 | -7.0 pts |
| NO_EDGE | lost to the Nifty, no other cause found | 76 | 76 | -9.1 pts |
| **Total** | | **177** | 177 | |

_Stop = the call's stoploss, else 15 % below entry. Excursions use adjusted daily highs/lows after the call date. Source: `agents/postmortem.py` (WP-026)._

## Exposure gate (shadow)

- Mode: `shadow` (data/decision_config.py EXPOSURE_GATE_MODE). Shadow changes nothing.
- No gate verdicts recorded yet (first runs after WP-027 deploys).

## Worker schedule

- Daily Orchestrator
- Performance Tracker
- Research Agent
- GIFT Nifty Pre-Market Signal (08:30 IST)
- Market Digest Morning Brief (05:30 IST)
- Market Digest Closing Digest (16:20 IST)
- Earnings Calendar
- Regime Detector
- Paper Portfolio Open (07:05 IST)
- Paper Portfolio Update (16:15 IST)
- Forward Outcome Poller (16:30 IST)
- Multibagger Screen (12:30 IST)
- Long-Horizon Book (16:50 IST)
- Multibagger Review (Sunday 08:00 IST)
- Discovery Re-check (16:45 IST)
- Rec Outcome Seeder
- Dynamic Target & Stoploss Updater (17:00 IST)
- NSE archives: bulk/block deals + delivery (18:45 IST)
- Outcome Tracker
- Discovery Screener — Live Prices (10:30 IST)
- Portfolio Risk
- Options Market Snapshot
- Weekly Health Audit (Sunday 07:45 IST)
- Monthly Backtest (07:45 IST, 1st)
- Monthly RAG Corpus Refresh (08:15 IST, 1st)
- Job Invariant Watchdog (19:00 IST)

26 scheduled jobs (APScheduler, single worker process).

## Recent defect patterns

These were found and fixed in Nov 2026 sessions. Each is a *pattern* the architecture let happen — the review should ask what structural change prevents the next one:

1. **Silent failure by default.** tz-naive/aware subtraction swallowed at DEBUG froze outcome tracking for ~3 months; a wrong dict key (`intrinsic_value` vs `intrinsic_value_per_share`) disabled target extension for months; tests mocked the same wrong key.
2. **Docstring-only features.** The GPT judge's "falls back to Haiku" and the governance "approve via note" path existed only in comments.
3. **Uncalibrated numbers shown as probabilities.** "Confidence" was a quality score; stated 90%+ beat Nifty 40% of the time.
4. **Unbounded state growth.** 233 overlapping "valid" discovery rows (INFY ×12) + top-N-by-upside queries froze the dashboard on May data.
5. **Mutable history.** Re-confirmations rewrote a call's entry/stoploss, so stops slid down behind falling stocks.
6. **Metric mislabels.** Paper "total P&L %" excluded realised losses (+6.4% shown vs −1.8% actual); backtest "Max DD" is the worst single trade.
7. **Model churn.** Deprecations (gpt-4o-mini, Haiku 4.5, Sonnet 4.5) and API-shape changes (thinking blocks first, max_completion_tokens) broke call sites spread across ~10 files until a single registry (`data/model_config.py`) was added.
8. **Parallel edits.** A concurrent dashboard redesign was swept into a commit and broke the Vercel build.

## Code map

| Module | Lines | Purpose (docstring) |
|---|---|---|
| `agents/backtester.py` | 694 | agents/backtester.py — Walk-Forward Historical Backtest Framework |
| `agents/base.py` | 540 | agents/base.py — Bharat Intelligence: Data Completeness Validator |
| `agents/call_calibration.py` | 293 | agents/call_calibration.py — turn a discovery signal score into an honest, |
| `agents/commodities.py` | 625 | agents/commodities.py — Commodities Agent |
| `agents/contracts.py` | 298 | agents/contracts.py — what other modules read from each agent's result (WP-016, ADR-005). |
| `agents/discovery_rescorer.py` | 361 | agents/discovery_rescorer.py — daily re-check of every live discovery call. |
| `agents/discovery_screener.py` | 2260 | agents/discovery_screener.py — Proactive Discovery Screener |
| `agents/earnings_guard.py` | 116 | agents/earnings_guard.py — Pre-Earnings Risk Guard |
| `agents/exposure_gate.py` | 606 | agents/exposure_gate.py — portfolio exposure gate, shadow first (WP-027, ADR-009) |
| `agents/fundamental.py` | 1855 | agents/fundamental.py — Fundamental Analysis Agent |
| `agents/governance_screener.py` | 286 | agents/governance_screener.py — Corporate Governance Red Flag Screener |
| `agents/historical_rag.py` | 420 | agents/historical_rag.py — Historical RAG Agent |
| `agents/institutional.py` | 611 | agents/institutional.py — stock-level institutional activity. |
| `agents/long_horizon_book.py` | 306 | agents/long_horizon_book.py — paper book for the long-horizon multibagger track (P8-E). |
| `agents/macro.py` | 815 | agents/macro.py — Macro Environment Agent |
| `agents/market_digest.py` | 558 | agents/market_digest.py — Daily Market Digest Generator (P6-C) |
| `agents/mgmt_quality.py` | 465 | agents/mgmt_quality.py — Management Quality Scoring Agent |
| `agents/multibagger_screener.py` | 375 | agents/multibagger_screener.py — long-horizon "multibagger" screen (P8-E). |
| `agents/options_sentiment.py` | 281 | agents/options_sentiment.py — Options Market Sentiment Agent |
| `agents/outcome_tracker.py` | 1292 | agents/outcome_tracker.py — Recommendation Outcome Tracker |
| `agents/paper_portfolio.py` | 995 | agents/paper_portfolio.py — Paper Portfolio Simulation (P5-B) |
| `agents/portfolio_risk.py` | 525 | agents/portfolio_risk.py — Portfolio-Level Risk Framework |
| `agents/position_sizer.py` | 272 | agents/position_sizer.py — Position Sizing Output for Recommendations |
| `agents/postmortem.py` | 386 | agents/postmortem.py — why each closed call won or lost (WP-026, ADR-006) |
| `agents/rationale.py` | 456 | agents/rationale.py — Human-readable "why did this agent vote that way?" text |
| `agents/rec_outcome_seeder.py` | 375 | agents/rec_outcome_seeder.py — Recommendation Outcome Seeder (P5-C) |
| `agents/regime_detector.py` | 661 | agents/regime_detector.py — Market Regime Detection Engine |
| `agents/residual_alpha.py` | 568 | agents/residual_alpha.py — is our alpha skill, or exposure in disguise? (WP-025, ADR-006) |
| `agents/sector_valuation.py` | 586 | agents/sector_valuation.py — Live Sector Valuation Regime |
| `agents/sentiment.py` | 1208 | agents/sentiment.py — Sentiment Analysis Agent |
| `agents/shadow_model.py` | 498 | agents/shadow_model.py — shadow probability model on the candidate ledger (WP-017, ADR-006). |
| `agents/target_updater.py` | 761 | agents/target_updater.py — Dynamic Target & Stoploss Manager (P7-A) |
| `agents/technical.py` | 856 | agents/technical.py — Technical Analysis Agent |
| `agents/valuation_scenarios.py` | 576 | agents/valuation_scenarios.py — Valuation Sensitivity Analysis |
| `agents/warren_bot.py` | 1221 | agents/warren_bot.py — Business Quality Assessment Agent |
| `scheduler/decision.py` | 464 | scheduler/decision.py — the portfolio decision is computed in code (WP-018, ADR-001). |
| `scheduler/invariants.py` | 348 | scheduler/invariants.py — what a healthy day looks like, per job (WP-006, ADR-005). |
| `scheduler/orchestrator.py` | 2589 | scheduler/orchestrator.py — Bharat Intelligence Daily Orchestrator |
| `scheduler/performance_tracker.py` | 655 | scheduler/performance_tracker.py — Bharat Intelligence: Daily Performance Tracker |
| `scheduler/portfolio_monitor.py` | 1324 | scheduler/portfolio_monitor.py — Bharat Intelligence Portfolio Monitor |
| `scheduler/sector_pe_tracker.py` | 566 | scheduler/sector_pe_tracker.py — Daily Sector PE Snapshot Tracker |
| `scheduler/synthesis_validator.py` | 911 | scheduler/synthesis_validator.py — Pre-publication Agreement-Gated Validation |
| `governance/fact_checker.py` | 1021 | governance/fact_checker.py — Bharat Intelligence Governance: Fact Checker |
| `governance/github_manager.py` | 644 | governance/github_manager.py — Bharat Intelligence: GitHub Automation Manager |
| `governance/hallucination_detector.py` | 1594 | governance/hallucination_detector.py — Bharat Intelligence Governance: Hallucination Detector |
| `governance/performance_tracker.py` | 1165 | governance/performance_tracker.py — Bharat Intelligence: Weekly Outcome Tracker |
| `governance/proposal_tags.py` | 80 | governance/proposal_tags.py |
| `governance/research_agent.py` | 1979 | governance/research_agent.py -- Bharat Intelligence: Daily AI Research Scanner |
| `data/candidate_ledger.py` | 282 | data/candidate_ledger.py — writes to the `candidates` table (WP-013, ADR-002). |
| `data/decision_config.py` | 193 | Decision configuration — the ONLY place agent weights are defined. |
| `data/earnings_fetcher.py` | 309 | data/earnings_fetcher.py — Earnings Calendar Data Fetcher |
| `data/fetchers.py` | 2479 | data/fetchers.py — Bharat Intelligence India Market Data Fetchers |
| `data/forward_estimates.py` | 342 | data/forward_estimates.py — Forward Earnings Estimates |
| `data/fundamentals_cache.py` | 361 | data/fundamentals_cache.py — P7-I: persistent fundamentals cache with decay |
| `data/gift_nifty_fetcher.py` | 354 | data/gift_nifty_fetcher.py — P6-D-7: GIFT Nifty Pre-Market Signal Layer |
| `data/impact_cost.py` | 226 | data/impact_cost.py — Market Impact Cost Estimator |
| `data/insider_signal.py` | 201 | data/insider_signal.py — Promoter / Insider Signal Module |
| `data/llm_utils.py` | 216 | data/llm_utils.py — safe extraction of text from an Anthropic response. |
| `data/model_config.py` | 68 | data/model_config.py — the single source of truth for every LLM model ID. |
| `data/nse_archives.py` | 422 | data/nse_archives.py — stock-level institutional activity from NSE's archive files. |
| `data/nse_mcp.py` | 198 | data/nse_mcp.py — NSE's official MCP servers, called directly over HTTPS. |
| `data/options_fetcher.py` | 396 | data/options_fetcher.py — Option Chain Fetcher (Trendlyne + NSE + Fallback) |
| `data/proxy_session.py` | 162 | data/proxy_session.py — Outbound HTTP proxy abstraction |
| `data/run_cache.py` | 354 | data/run_cache.py — P7-H: intra-run memoisation for expensive remote fetches |
| `data/run_log.py` | 270 | data/run_log.py — one writer for the daily_runs table. |
| `data/source_health.py` | 109 | data/source_health.py — per-run call/failure counts for external data sources. |
| `data/symbol_map.py` | 367 | data/symbol_map.py — NSE Symbol Resolution & Normalisation |
| `data/trendlyne_analyst_fetcher.py` | 1005 | data/trendlyne_analyst_fetcher.py |
| `data/trendlyne_fetcher.py` | 1033 | data/trendlyne_fetcher.py |
| `data/trendlyne_fno_fetcher.py` | 563 | data/trendlyne_fno_fetcher.py |
| `api/main.py` | 3626 | api/main.py — Bharat Intelligence FastAPI Backend |

Dashboard: `dashboard/src/App.jsx` 4731 lines (single-file SPA) + `LongHorizonPanel.jsx`. Tests: 98 files.
