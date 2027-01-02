# Bharat Intelligence — Claude Project Brief

> This file is read automatically by Claude Code at the start of every session.
> It is the canonical reference for codebase structure, architecture, conventions,
> and deployment. Update it whenever significant changes are made.

---

## What this project is

A multi-agent Indian stock/commodity market intelligence platform.
- **10 AI agents** analyse fundamentals, technicals, sentiment, macro, institutional flows, sector PE, commodities, historical patterns, long-term quality (warren_bot), and proactively discover new opportunities.
- **Governance layer** audits agent accuracy, detects hallucinations, scans AI research papers, and proposes improvements via GitHub PRs.
- **Scheduler** (`worker.py`) runs everything daily via APScheduler — two Railway services: web (uvicorn) + worker (python worker.py).
- **FastAPI backend** (`api/main.py`) serves live data to a React dashboard.
- **React dashboard** (`dashboard/src/App.jsx`) — single-file SPA with ARIA AI chat, portfolio tracker, discovery engine, governance tab.

---

## Repo layout

```
Stock analysis/
├── agents/                     # 10 analysis agents (all extend a common pattern)
│   ├── technical.py            # TA indicators via yfinance
│   │                           # Result includes ohlcv_last_date: ISO date of last OHLCV bar
│   │                           #   used by audit_data_leakage() for temporal integrity checks
│   │                           # ATR-14 stoploss fields (added 2026-07-22):
│   │                           #   atr_14: float — 14-day EWM Average True Range (₹)
│   │                           #   atr_stoploss: float — current_price - 2×ATR14 (floor for synthesis)
│   │                           #   atr_stoploss_pct: float — atr_stoploss as % of price
│   │                           # Synthesis prompt constraint: stoploss MUST be ≤ atr_stoploss
│   │                           #   (injected via {atr_stoploss} placeholder in orchestrator_synthesis.txt)
│   ├── fundamental.py          # Valuation, ratios, screeners
│   │                           # Result includes data_as_of: date.today().isoformat() — snapshot
│   │                           #   fetch time; used by audit_data_leakage() for leakage detection
│   ├── sentiment.py            # News + social sentiment NLP
│   │                           # P6-D D-1: get_bse_announcements() feeds corporate filings into pipeline
│   │                           # P6-D D-2: _batch_classify_headlines() — single Haiku batch call (Janus-Q);
│   │                           #   event taxonomy: EARNINGS_SURPRISE/REGULATORY_SHOCK/M_A_SIGNAL/MACRO_CATALYST/
│   │                           #   ANALYST_ACTION/MANAGEMENT_SIGNAL/SECTOR_CATALYST/ROUTINE; multipliers 0.5–3.0×
│   │                           # P6-D D-3: _temporal_weight() — exp(-ln(2)/half_life × age_hours);
│   │                           #   event-specific half-lives 2–48h; applied before multiplier
│   │                           # P6-D D-4: _call_finbert_hf() — ProsusAI/finbert via HF Inference API;
│   │                           #   ensemble 0.6×FinBERT + 0.4×Haiku on top-5 headlines by decay weight;
│   │                           #   requires optional HF_API_TOKEN; falls back gracefully on rate-limit
│   ├── macro.py                # RBI, inflation, currency, global macro
│   ├── institutional.py        # STOCK-level institutional activity (rewritten 2026-11-30): score =
│   │                           #   50 + ownership trend ±20 (screener quarterly FII%+DII% change, 1q & 4q)
│   │                           #   + bulk/block deals ±12.5 (institutional, round trips excluded, in days of
│   │                           #   turnover) + delivery ±10 (20d vs 90d delivery %, signed by price)
│   │                           #   + promoter ±7.5. Market-wide FII/DII = detail.market_flows, context only
│   │                           #   (was ±30 of the score: 24/24 holdings scored 85). FULL/PARTIAL/NO_DATA.
│   ├── sector_valuation.py     # Live sector PE regime vs 5-yr average
│   │                           # SECTOR_LONGRUN_PE: 5-yr structural median (Dec 2019–Dec 2024)
│   │                           # — used for regime classification AND as tier-2 fallback in
│   │                           #   discovery _get_sector_pe() lookup
│   │                           # SECTOR_PE_MAP (in fundamental.py): current-year forward benchmarks
│   │                           # — different from SECTOR_LONGRUN_PE by design (see fundamental.py header)
│   │                           # Live pipeline: NSE allIndices API → sector_pe_snapshots table (daily)
│   │                           # compute_rolling_longrun_pe() → 365-day median; auto-activates as tier-1
│   │                           #   in _get_sector_pe() once ≥90 data points accumulate (~3 months)
│   ├── commodities.py          # Gold, crude, silver MCX
│   ├── historical_rag.py       # pgvector semantic similarity on past events
│   ├── discovery_screener.py   # Proactive stock discovery — full NSE EQ universe
│   │                           # daily slice rotation (200/day → 9-day full cycle)
│   │                           # Runs standalone at 10:30 IST via worker.py (no longer in the
│   │                           #   orchestrator LangGraph pipeline — see P6 schedule redesign)
│   │                           # Filter 2 (PE): sector-relative three-tier filter
│   │                           #   Tier A: PE ≤ sector_median → undervalued vs peers (strong)
│   │                           #   Tier B: PE ≤ sector×1.2 AND PE≤80 → fair value vs peers
│   │                           #   Tier C: PE ≤ sector×2.0 AND PE≤80 AND revGrowth>30% → growth premium
│   │                           #   Hard cap: PE > 80 always fails regardless of sector/growth
│   │                           #   Sector median source: _get_sector_pe() three-layer lookup:
│   │                           #     1. compute_rolling_longrun_pe() — live 365-day DB median (≥90 pts)
│   │                           #     2. SECTOR_LONGRUN_PE in sector_valuation.py (5-yr structural median)
│   │                           #     3. DEFAULT_SECTOR_PE 22x fallback
│   │                           # CRITICAL tier: upside≥40%/signal≥75/data_quality!=ESTIMATED/≥2 bull agents
│   │                           #   AND calibrated hit rate ≥60% (_CRITICAL_CALIBRATED_MIN) — none qualify today
│   │                           # confidence = CALIBRATED hit rate (agents/call_calibration.py); raw score kept
│   │                           #   as metadata.signal_score and still gates selection + position sizing
│   │                           # upside capped at _UPSIDE_CAP=100 (raw gap in metadata.valuation_gap_pct + risk line)
│   │                           # 90-day calls (CALL_HORIZON_DAYS); re-discovery MERGES into the active call and
│   │                           #   never rewrites its entry/target/stoploss
│   │                           # _derive_catalysts_and_risks() (added this session) — builds
│   │                           #   metadata.catalysts (= screen_triggers) and metadata.risks
│   │                           #   (bearish agents + illiquidity flag) for the dashboard's
│   │                           #   Discovery-tab Risks/Catalysts panel, refreshed on every
│   │                           #   re-confirmation within the 10-day cooldown window
│   ├── governance_screener.py  # 7 corporate-governance red flags → risk_score adjustment
│   ├── mgmt_quality.py         # Management quality scoring (5 dims, non-blocking, runs alongside warren_bot)
│   ├── valuation_scenarios.py  # Bull/base/bear DCF scenarios + sensitivity tornado
│   ├── regime_detector.py      # Market regime classification (5 indicators) → market_regime table
│   │                           # Breadth = NSE advance share over 10 sessions (get_market_breadth, ≥55 %
│   │                           #   advance / ≤45 % decline); the Midcap-50 proxy is the fallback — its
│   │                           #   yfinance series was too short, so breadth read MIXED on every day to
│   │                           #   30 Nov 2026. NSE's previous-session Nifty/VIX close is appended when
│   │                           #   yfinance's history stops short (it ended at 27 Nov on 30 Nov evening).
│   │                           # Runs 05:45 IST, before the 06:00 orchestrator. Regime weight multipliers are OFF
│   │                           #   (data/decision_config.py REGIME_MULTIPLIERS_ENABLED=False, ADR-003); logged only
│   ├── earnings_guard.py       # Pre-earnings risk guard — blocks new entries near binary earnings events
│   ├── options_sentiment.py    # PCR/max-pain/IV-skew/VIX → directional options sentiment signal
│   ├── portfolio_risk.py       # Portfolio-level correlation matrix, sector concentration, VaR (95%/99%)
│   ├── target_updater.py       # P7-A: dynamic stoploss ratchet + target extension + laggard review
│   │                           # (2026-11-11) above +40% the stop TRAILS 15% below price (one-way;
│   │                           #   alerts only on level change) — was capped at a +20% lock
│   │                           # exit_signal(holding, fair_value) → EXIT|BOOK_PARTIAL|TRAIL|REVIEW|HOLD
│   │                           #   + reason; advisory only; GET /api/portfolio adds exitSignal/
│   │                           #   exitReason/fairValue (fair value from warren_bot_cache ≤7 days old,
│   │                           #   written back by this job)
│   │                           # warren_bot returns intrinsic_value_per_share — read it via _intrinsic().
│   │                           #   Reading "intrinsic_value" silently disabled target extension for months
│   │                           # Runs 17:00 IST; writes original_target/target_updated_at/
│   │                           #   target_update_count/protect_gains_flag/stoploss_ratchet_level/
│   │                           #   last_review_at columns on portfolio_holdings
│   ├── call_calibration.py     # (2026-11-10) signal score → calibrated P(beat Nifty at 90d) by band,
│   │                           #   from resolved recommendation_outcomes; 1 call/symbol/30d; Beta shrinkage;
│   │                           #   <30 resolved → neutral 50% (has_track_record=False). Never raises.
│   ├── discovery_rescorer.py   # (2026-11-10) daily 16:45 IST re-check of live discovery calls:
│   │                           #   collapse duplicates (SUPERSEDED), close STOPPED_OUT / TARGET_HIT with
│   │                           #   levels anchored to the CALL price (stop ≥ −15%, target ≤ +100%), re-run
│   │                           #   fundamental+technical → ACTIVE (extend 90d) or WEAKENED (not extended),
│   │                           #   recompute calibrated confidence + tier. Reversible (metadata.prev_*).
│   │                           #   CLI: python -m agents.discovery_rescorer [--run] [--no-agents]
│   ├── multibagger_screener.py # P8-E long-horizon screen (12:30 IST) on today's discovery slice
│   │                           #   (cached fundamentals). prefilter(): ₹300–15,000 Cr, ROCE≥15,
│   │                           #   growth≥12, D/E≤1, pledge≤10, promoter≥35, 0<PE≤60. deep_check():
│   │                           #   warren 10y ROCE≥12 & 10y EPS CAGR≥10 — warren's BUY/AVOID verdict is
│   │                           #   IGNORED (DCF-driven; calls most compounders AVOID). score() 0–100:
│   │                           #   runway 20/quality 25/growth 25/valuation(PEG) 15/ownership 15; pick ≥80
│   │                           #   (EPS growth capped at 40% for scoring). Dry run 11-10 slice: 200→18→15→2 picks.
│   │                           #   review_picks(): Sunday 08:00 durability re-check → THESIS_BROKEN
│   ├── long_horizon_book.py    # P8-E paper book (16:50 IST): BASE ₹10k/pick; CONVICTION ₹50k LOCKED
│   │                           #   until ≥20 picks resolved at 1y with ≥60% beating Nifty. Stop −35%;
│   │                           #   after peak ≥2× entry, trail 30% below peak; THESIS_BROKEN exits.
│   │                           #   Outcomes t+180/365/730. get_summary() → GET /api/long_horizon
│   ├── residual_alpha.py       # WP-025: OLS of 90d alpha on entry beta/momentum/size/liquidity/sector,
│   │                           #   week-clustered SEs → is our alpha skill or exposure? (evidence pack +
│   │                           #   scripts/residual_alpha_report.py). 13 Dec: raw −0.2, residual +0.2 pts — no edge
│   ├── exposure_gate.py        # WP-027 (ADR-009), SHADOW: market_state once per run (ceiling 100 −20/regime
│   │                           #   step −10/distribution day >4, floor 20; drawdown TRADING_ALLOWED/COOLDOWN 8%/
│   │                           #   HALTED 15% = worse of paper book & real holdings) + per-BUY pretrade PASS|BLOCK
│   │                           #   (earnings 7d, liquidity LOW/ILLIQUID, sector >30%, ≥2 holdings corr >0.75,
│   │                           #   position >10%; UNKNOWN reported). Stored on metadata.exposure_gate, ledger
│   │                           #   features, daily_runs.details.market_state. Changes NOTHING until
│   │                           #   EXPOSURE_GATE_MODE='enforce' (data/decision_config.py) — needs ADR-009 evidence.
│   │                           #   Unit tests run it 'off' (tests/conftest.py); tests of the gate opt in.
│   ├── postmortem.py           # WP-026: why each resolved 90d call won/lost, deterministic, computed on read:
│   │                           #   MARKET_DRAG > STOPPED_THEN_RECOVERED > THESIS_BROKE > TIMING > WORKED > NO_EDGE
│   │                           #   (NO_DATA without a path). Evidence pack table + `postmortem` on
│   │                           #   /api/performance/outcomes (6h background cache, never blocks)
│   ├── results_note.py         # WP-029: ≤150-word note when a holding reports (worker 19:15 IST Mon–Fri):
│   │                           #   holdings with earnings_calendar date in the last 2 days → screener
│   │                           #   quarterly_results (last 5 qtrs) → YoY/QoQ/margin + WP-028 claims re-tested,
│   │                           #   all in code; one Haiku call, rejected for any number not in its input →
│   │                           #   template. portfolio_alerts INFO RESULTS_NOTE, quarter in the title (dedup key)
│   ├── rec_outcome_seeder.py   # P5-C: seeds PENDING recommendation_outcomes rows for new recs (06:55 IST)
│   ├── backtester.py           # Walk-forward backtest on NIFTY 500 quality universe (monthly)
│   ├── base.py                 # DataCompletenessValidator — pre-signal data-quality gate shared by agents
│   ├── market_digest.py        # P6-C: Morning Brief + Closing Digest agent
│   │                           # Entry: generate_digest(digest_type) → dict; save_digest(digest, client, dry_run)
│   │                           # digest_type: MORNING | CLOSING
│   │                           # RSS sources: ET Markets, Moneycontrol, Hindu BizLine, BS + 3 Google News feeds
│   │                           # Single Claude Haiku call → JSON {market_mood, summary, key_events,
│   │                           #   top_themes, sectors_in_focus, nifty_signal}
│   │                           # Keyword fallback when no ANTHROPIC_API_KEY
│   │                           # Stores in market_digests table (upsert on digest_type+digest_date)
│   │                           # VALID_MOODS: BULLISH|BEARISH|NEUTRAL|VOLATILE|MIXED
│   │                           # Prompt carries NSE's figures (closing bell / previous-session summary via
│   │                           #   NSE MCP); the keyword fallback states them; absent when NSE MCP is down.
│   ├── warren_bot.py           # Long-term business quality (Buffett+Jhunjhunwala)
│   ├── position_sizer.py       # P3-A: 4-tier Kelly position sizing (FULL 5%/HALF 2.5%/QUARTER 1.25%/AVOID 0%)
│   ├── paper_portfolio.py      # P5-B: Paper portfolio simulation — auto-follows BUY signals, tracks P&L vs Nifty 50
│   │                           # open_new_positions() seeds paper positions for every new BUY rec (07:05 IST daily)
│   │                           #   only recs ≤ MAX_ENTRY_AGE_DAYS (5) old; a failed read opens nothing (WP-032)
│   │                           # update_open_positions() refreshes prices + checks SL/target/horizon exits (16:15 IST)
│   │                           # save_daily_snapshot() persists portfolio-level P&L metrics for charting
│   │                           # compute_pnl_metrics() (2026-11-12) — ONE P&L definition for snapshot,
│   │                           #   API and backfill: total_pnl_pct = (realised+unrealised)/ALL capital
│   │                           #   deployed; unrealized_pnl_pct = open P&L/open cost; alpha = vs the same
│   │                           #   rupees in Nifty over each position's own entry→exit window.
│   │                           #   Was unrealised/open capital (+5.42% shown while total was −₹31,899)
│   │                           # Allocation: FULL=₹10k, HALF=₹5k, QUARTER=₹2.5k; exit: SL 15%, target 40%, horizon 90d
│   │                           # CLI: python -m agents.paper_portfolio [--run] [--backfill] [--report]
│   └── outcome_tracker.py      # P5-A/D/E: outcome resolution + live poller + attribution
│   #   run_outcome_tracking()  — daily 18:30 IST, resolves t+90/180/365 horizons (HIT/MISS/PARTIAL)
│   #   run_forward_polling()   — P5-D: daily 16:30 IST, batch live prices → alpha_live/return_live/days_live
│   #                             + resolves t+30 milestone (price_t30/outcome_t30)
│   #   get_live_performance_summary() — P5-E: portfolio-level live stats for /api/performance/live
│   #   run_live_attribution()  — P5-E: per-agent live alpha before 90d data exists
│   #   compute_agent_attribution() + run_attribution_analysis() — P5-A resolved 90d attribution
│   #                             calc_position_size(upside_pct, confidence, action, mos_pct, warren_score)
│   #                             MOS source: warren_bot DCF (primary) → upside_pct proxy (fallback)
│   #                             FULL tier requires DCF MOS — proxy cannot qualify (quality gate)
│
├── governance/                 # Agent oversight & self-improvement
│   ├── fact_checker.py         # Cross-agent claim verification
│   ├── hallucination_detector.py
│   ├── performance_tracker.py  # Accuracy/hallucination rate logging
│   │                           # + audit_data_leakage() — temporal leakage audit
│   │                           #   LeakageViolation / DataLeakageReport dataclasses
│   │                           #   _check_technical_temporal_integrity() — flags ohlcv_last_date > signal_ts+1d (BLOCKING)
│   │                           #     or > 7d stale (WARNING)
│   │                           #   _check_fundamental_temporal_integrity() — flags data_as_of > signal_ts (WARNING)
│   │                           #   _check_rag_temporal_integrity() — flags matched_event.event_date > signal_ts (BLOCKING)
│   │                           #   Called from orchestrator synthesise_node() before _apply_consensus_gate()
│   │                           #   block_on_leak=False by default — logs only; set True for strict backtest mode
│   ├── research_agent.py       # Daily AI paper scanner (arXiv, SS, HuggingFace)
│   ├── proposal_tags.py        # Rule-based (no LLM) tag + type for research proposals:
│   │                           #   classify_tag() → Architecture|Signal Quality|Governance|Performance
│   │                           #   classify_type() → whitepaper|article (from source/url)
│   │                           # Written into metadata by _save_proposal(); _transform_research()
│   │                           #   reuses it for rows saved before the fields existed
│   └── github_manager.py       # Opens GitHub PRs for approved research proposals
│
├── scheduler/                  # APScheduler daily pipeline
│   ├── orchestrator.py         # Master LangGraph pipeline — all agents + governance
│   │                           # Pipeline: sector_pe_snapshot → load_symbols → load_weights
│   │                           # → run_agents → synthesise → fact_check → save_recs
│   │                           # → monitor → log_run → END
│   │                           # (discovery is NOT in this graph — see discovery_screener.py note)
│   ├── portfolio_monitor.py    # Monitors open holdings, fires portfolio_alerts
│   │                           # CRITICAL_DANGER (+Telegram) reads danger from the holding's live
│   │                           #   HOLDING_REVIEW rec (scheduler/decision.py::holding_danger), thresholds
│   │                           #   data/decision_config.py CRITICAL_DANGER_DROP_PCT 55 / _CONF 65 (2026-11-30; was 70,
│   │                           #   unreachable — fundamental's CRITICAL level is 55 % / 0.82)
│   │                           # STALE_PRICE (DANGER, WP-041): no fresh price in this run nor in any run of the last
│   │                           #   session (≥2 runs checked it, none since priced it), only when the Nifty has a bar today.
│   │                           #   Fresh = NSE answered, or the yfinance bar is not older than the Nifty's latest; the undated
│   │                           #   info-dict price is not. Each run's return value carries price_check {checked, unpriced,
│   │                           #   yfinance (holding ids), nifty_bar} → daily_runs.details.output, which later runs read back;
│   │                           #   a yfinance price clears a session only if nifty_bar had reached it. Nifty or daily_runs
│   │                           #   read fails → no alert, run WARNING. yf_symbol is tried only when symbol has no price,
│   │                           #   and used only when fresh.
│   ├── alert_resolver.py       # (2026-12-16) daily 19:45 IST: resolves portfolio_alerts that no
│   │                           #   longer describe anything live (nothing set resolved=true before —
│   │                           #   9,850 open rows). First match: HOLDING_CLOSED > SUPERSEDED (newer
│   │                           #   alert, same type+holding / type+symbol / JOB_INVARIANT job) >
│   │                           #   ESCALATED (PROXIMITY → newer HIT) > CONDITION_CLEARED (monitor alert
│   │                           #   not re-fired in window+72 h; only if portfolio_monitor ran OK in 2 days)
│   │                           #   > EXPIRED (one-off events: INFO 14 d, else 30 d). Writes only `resolved`.
│   │                           #   Writes since 2026-12-16 (ALERT_RESOLVER_APPLY=True, owner-approved; False = dry run).
│   │                           #   CLI: python -m scheduler.alert_resolver [--apply]
│   ├── sector_pe_tracker.py    # Daily sector_pe_snapshots writes
│   ├── synthesis_validator.py  # P1-C: 3-judge (GPT gpt-6-luna + Claude Sonnet + Claude Opus) GATE SCORE =
│   │                           #   mean rubric quality × agreement — NOT a kappa statistic (WP-015; the code's
│   │                           #   "aggregate_kappa" key = gate_score). Judges grade the NARRATIVE: since WP-018
│   │                           #   a SUPPRESSED narrative is replaced by a template and the code decision still publishes
│   │                           # GPT judge falls back to Haiku on ANY OpenAI failure
│   │                           # before a synthesised recommendation is published
│   └── performance_tracker.py  # Writes agent_performance rows daily
│
├── worker.py                   # Unified background worker (runs on Railway worker dyno)
│   #  Schedule (IST) — as of 2026-08-03:
│   #    05:30 — market digest MORNING (P6-C, moved before orchestrator so mood/nifty_signal
│   #            can be injected into every synthesis prompt)
│   #    05:45 — regime detector (market_regime table; before the orchestrator reads it — WP-011)
│   #    06:00 — orchestrator (7 core agents + synthesis + governance; discovery NOT included)
│   #    06:55 — rec outcome seeder (P5-C, seeds PENDING recommendation_outcomes rows)
│   #    07:00 — performance tracker
│   #    07:05 — paper portfolio open (P5-B, opens positions for today's new BUY recs)
│   #    07:30 — research agent
│   #    08:00 — earnings calendar refresh
│   #    08:15 (1st of month) — RAG corpus auto-refresh (db/auto_seed_rag.py)
│   #    08:30 — GIFT Nifty pre-market signal (P6-D-7)
│   #    09:15, 11:30, 13:30, 15:15 — portfolio monitor
│   #    10:30 — discovery screener (moved out of orchestrator pipeline — live intraday prices)
│   #    15:45 — options market snapshot
│   #    16:00 — portfolio risk (correlation/VaR/HHI)
│   #    16:15 — paper portfolio update (P5-B, exit checks + daily snapshot)
│   #    16:20 — market digest CLOSING (P6-C)
│   #    16:30 — forward outcome poller (P5-D, live alpha_live + t+30 milestone)
│   #    16:45 — discovery re-check (agents/discovery_rescorer.py)
│   #    12:30 — multibagger screen (P8-E); 16:50 — long-horizon book; Sun 08:00 — multibagger review
│   #    17:00 — target updater (P7-A, stoploss ratchet + target extension + laggard review)
│   #    18:30 — outcome tracker (t+90/180/365 resolution + sentiment validation)
#    18:45 (Mon–Fri) — NSE archives: bulk/block deals + delivery % (data/nse_archives.py)
#    19:15 (Mon–Fri) — results notes for holdings that just reported (agents/results_note.py, WP-029)
#    19:45 — alert resolver (scheduler/alert_resolver.py; writes — ALERT_RESOLVER_APPLY=True)
│   #    07:45 (Sunday) — weekly health audit (scripts/weekly_audit.py)
│   #    07:45 (1st of month) — historical backtest (agents/backtester.py)
│
├── data/
│   ├── fetchers.py             # India market data fetchers (NSE, BSE, RBI, SEBI)
│   │                           # get_ohlcv(): drops NaN partial bars, then _fill_from_nse() appends
│   │                           #   sessions yfinance has not filled yet from NSE's sec_bhavdata_full
│   │                           #   (nse_archives.missing_bars; 5 holdings were a session stale on 9
│   │                           #   weekday 06:00 runs in Nov 2026). Not for indices (no NSE stock rows).
│   │                           # get_screener_data() also returns quarterly_results (last 5 quarters of
│   │                           #   sales/operating profit/net profit/EPS; banks: Revenue, no operating line) — WP-029
│   │                           # + get_bse_announcements(symbol, hours) — P6-D D-1: BSE corporate
│   │                           #   announcements API (api.bseindia.com); pre-tags event_hint="BSE_FILING";
│   │                           #   consumed by sentiment.py; strips .NS/.BO suffix before querying
│   │                           # + get_screener_history() — 10yr annual time series
│   │                           # + _parse_screener_excel() — DB-10: parses 'Data Sheet' tab from
│   │                           #   screener.in Excel export (POST /user/company/export/{id}/).
│   │                           #   Visual sheets (P&L, Balance Sheet) use merged cells → unusable.
│   │                           #   Data Sheet: datetime Report Date row → years; computes OPM% &
│   │                           #   EPS from raw fields. ROCE/ROE/Promoter not in export (→ []).
│   │                           #   Export triggered when HTML parsing gives < 5 years of data.
│   ├── symbol_map.py           # NSE → yfinance symbol resolution (YF_SYMBOL_MAP)
│   │                           # Single source of truth for all agents.
│   │                           # Also has SCREENER_SLUG_MAP for screener.in slugs.
│   ├── options_fetcher.py      # Option chain: Trendlyne F&O → NSE → VIX fallback
│   │                           # get_option_metrics(symbol) → pcr, max_pain, atm_iv, iv_skew
│   ├── trendlyne_fno_fetcher.py # Trendlyne F&O Excel download (primary options source)
│   │                           # get_option_metrics(), get_fno_universe(), get_buildup_signals()
│   │                           # Memory design: compile→compact dict at download time, gc.collect()
│   ├── trendlyne_analyst_fetcher.py  # Trendlyne analyst targets scraper (P3-C-BE)
│   │                           # get_analyst_targets(symbol) → consensus_target, buy_pct,
│   │                           # consensus_rating, upside_to_consensus, eps_current_yr, eps_next_yr
│   │                           # interpret_analyst_targets(targets, our_upside_pct) → signal+summary
│   │                           # Per-symbol 6h cache; auto-cookie-refresh via TRENDLYNE_USER+PASS
│   ├── trendlyne_fetcher.py    # Trendlyne equity page scraper — tier-2 fallback for screener.in (P3-C-P1)
│   │                           # get_trendlyne_fundamentals(symbol) → same schema as get_screener_data()
│   │                           # get_trendlyne_dvm(symbol) → {durability,valuation,momentum,composite_dvm}
│   │                           # get_upcoming_earnings(symbol) → {date,source,confirmed,raw_text} (P3-C-P2)
│   │                           # Shares page cache (6h TTL) across all three functions per symbol
│   ├── insider_signal.py       # Promoter/insider holding trend signal (P3-C-P5/P3-C-P6)
│   │                           # get_promoter_signal(symbol) → {signal,current_holding,change_1y,change_3y,source,note}
│   │                           # signal: ACCUMULATING | DISTRIBUTING | NEUTRAL
│   │                           # Data: screener_history (trend) → screener_snapshot → trendlyne_snapshot
│   │                           # Used by: sentiment.py (+5/-10 pts) + institutional.py (+8 pts ACCUMULATING)
│   ├── forward_estimates.py    # yfinance forward EPS/PE estimates (24h Supabase cache)
│   ├── gift_nifty_fetcher.py   # P6-D-7: GIFT Nifty pre-market futures premium signal
│   │                           # get_gift_nifty_signal() — 06:30–09:15 IST pre-market window
│   ├── impact_cost.py          # Market impact-cost (slippage) estimator from intraday OHLCV
│   │                           # estimate_impact_cost(symbol, trade_value_inr) → liquidity_tier + impact_cost_pct
│   ├── fundamentals_cache.py   # P7-I: PERSISTENT fundamentals cache (Supabase, days)
│   │                           # @persist_cache(kind="snapshot"|"history") sits BENEATH
│   │                           #   the P7-H memo, above the network
│   │                           # TTL: snapshot 7d, history 30d (env-overridable)
│   │                           # Early invalidation when earnings_calendar shows results
│   │                           #   reported between fetched_at and now
│   │                           # Quality rank: screener_in 3 / trendlyne 2 / yfinance 1.
│   │                           #   A successful screener fetch leaves data_source UNSET —
│   │                           #   that absence is what identifies it as tier-1
│   │                           # Two rules this exists for:
│   │                           #   (a) a degraded fetch never overwrites a better cached row
│   │                           #   (b) on a 403 outage, returns last-known-good REAL
│   │                           #       fundamentals (flagged served_from_cache +
│   │                           #       cache_age_days) instead of thin yfinance data
│   │                           # STALE_FLOOR_DAYS=90 — beyond that, live data wins
│   │                           # Never raises: any cache failure falls through to live fetch
│   │                           # Requires db/migrations/create_fundamentals_cache.sql
│   ├── model_config.py         # SINGLE SOURCE OF TRUTH for every LLM model ID (2026-11-10)
│   │                           # SYNTHESIS_MODEL, JUDGE_MODEL_SONNET/OPUS, RESEARCH_MODEL,
│   │                           #   HAIKU_MODEL (claude-haiku-5-5), OPENAI_CHAT_MODEL (gpt-6-luna)
│   │                           # HAIKU_THINKING={"type":"disabled"} — pass on EVERY Haiku call:
│   │                           #   Haiku 5.5 thinks by default (thinking block first, eats max_tokens)
│   │                           # No model env vars are set on Railway — these defaults ARE prod.
│   │                           # Only other model literal allowed: dashboard/api/aria.js ARIA_MODEL
│   │                           #   (mirrors HAIKU_MODEL; enforced by tests/test_model_ids.py)
│   ├── corporate_actions.py    # WP-034: stored price → today's split/bonus-adjusted basis.
│   │                           #   factor(yf_symbol, entry_date, stored_entry) = number to DIVIDE entry/stop/
│   │                           #   target by (quantity: multiply); 1.0 = nothing to do; None = unknown → leave
│   │                           #   the value unresolved, never compute unadjusted. Compares the stored price with
│   │                           #   today's adjusted close on the entry date, so entries back-filled from adjusted
│   │                           #   history are not adjusted twice. prefetch({sym: date}) batches; 30-min cache.
│   │                           #   Used by outcome_tracker (t+30/90/180/365, live) and candidate_ledger labels.
│   ├── nse_archives.py         # (2026-11-30) NSE archive files, no cookie: bulk.csv/block.csv (named
│   │                           #   clients, LATEST DAY only) + sec_bhavdata_full_DDMMYYYY (delivery %, any
│   │                           #   date) → bulk_block_deals / stock_delivery_daily. classify_client():
│   │                           #   FII|MF|INSURANCE|BANK|PROP|OTHER; round_trip = same client bought AND sold
│   │                           #   (HFT churn, ~half the bulk rows). Job 18:45 IST Mon–Fri.
│   │                           #   CLI: python -m data.nse_archives [--dry-run] [--backfill-delivery N]
│   ├── db_paging.py            # WP-032: fetch_all(build_query) — every row of a Supabase select, paged by
│   │                           #   key (id > last seen); raises if any page fails, never a partial list
│   ├── nse_mcp.py              # (2026-11-30) NSE's official MCP servers over plain JSON-RPC
│   │                           #   (no key/cookie; free; informational use; no SLA → always a fallback).
│   │                           #   call_tool(server, tool, args); index_pes() → index P/E (2nd sector-P/E
│   │                           #   source after allIndices). Prices are UNADJUSTED — no indicators on them.
│   │                           #   live_price()/checked_price(): holding prices = NSE quote first, yfinance
│   │                           #   fallback, >1 % gaps → source_health "price_crosscheck" (portfolio monitor
│   │                           #   + /api/portfolio). yfinance left 30 Nov 2026's close NaN for every holding.
│   ├── run_cache.py            # P7-H: intra-run memoisation for remote fundamentals
│   │                           # @memoise_run() wraps get_screener_data + get_screener_history
│   │                           # Per-KEY locking + double-checked reads: fundamental, warren_bot
│   │                           #   and mgmt_quality run in ONE asyncio.gather (orchestrator:624),
│   │                           #   so concurrent duplicate calls must collapse into one fetch —
│   │                           #   a plain memo dict would miss in all three threads
│   │                           # Returns deepcopies (caller mutation can't poison the entry)
│   │                           # Caches None (a source that just failed will fail again);
│   │                           #   never caches exceptions
│   │                           # TTL 1800s default, RUN_CACHE_TTL_S to override
│   │                           # scope()/scoped() clear at run start + log the saving;
│   │                           #   wired into run_pipeline() and run_discovery()
│   │                           # stats() → hits/collapsed/misses/saved_pct; shown on
│   │                           #   /api/system/health. Measured: 9 → 2 fetches per symbol
│   ├── proxy_session.py        # BF-15/15b: Outbound proxy abstraction for Railway IP blocks
│   │                           # apply_proxy_to_session(session) — routes via SCRAPERAPI_KEY
│   │                           # (rotating residential, $29/mo) or FIXIE_URL (static, $25/mo)
│   │                           # ScraperAPI: sets session.verify=False (SSL CONNECT cert not trusted
│   │                           #   by Railway CA bundle — safe for read-only public market data)
│   │                           # Used by: fetchers.py (screener.in) + trendlyne_analyst_fetcher.py
│   │                           # proxy_configured() → bool; get_proxy_dict() → dict|None
│   (breeze_auth.py removed 2026-11-21, WP-024 / ADR-008 — Trendlyne F&O is the options source)
│
├── api/
│   ├── __init__.py
│   └── main.py                 # FastAPI backend (37 endpoints + WebSocket)
│   #                             _NSE_OVERRIDES: brand-name → yfinance ticker aliases
│   #                             _symbol_cache: process-lifetime resolution cache
│
├── dashboard/
│   ├── src/App.jsx             # Entire React SPA (~4700 lines, single file) — Editorial Research design (2026-11-15)
│   ├── src/LongHorizonPanel.jsx # P8-E long-horizon panel (self-contained; gets C + apiFetch as props)
│   ├── src/index.js
│   ├── api/
│   │   ├── aria.js             # Vercel serverless fn — proxies to Anthropic API
│   │   └── research.js         # Vercel serverless fn — proxies to Supabase research_proposals
│   ├── vercel.json             # Vercel build config (root dir must be set to dashboard/ in Vercel UI)
│   └── package.json            # React 18, CRA
│
├── db/
│   ├── schema.sql              # Full Supabase schema (run once to create all tables)
│   ├── backfill_embeddings.py  # One-time: generate OpenAI embeddings for historical_events rows
│   │                           # python -m db.backfill_embeddings [--run] [--batch N] [--limit N]
│   │                           # All 150/150 rows now have embeddings (run 2026-05-12)
│   ├── auto_seed_rag.py        # Monthly: fetch India macro news → classify → embed → insert
│   │                           # Sources: Google News RSS (8 queries, 35-day window)
│   │                           # Classification: OPENAI_CHAT_MODEL (gpt-6-luna) or keyword fallback (no key)
│   │                           # Deduplication: ±7-day window per event_type vs existing DB rows
│   │                           # CLI: python -m db.auto_seed_rag [--run] [--days N] [--max N]
│   └── migrations/
│       ├── grant_service_role_rls.sql          # RLS policies for service_role
│       ├── create_research_proposals.sql
│       ├── enhancement_proposals.sql
│       ├── fix_rls_permissions.sql
│       ├── sector_pe_snapshots.sql
│       ├── create_warren_bot_cache.sql         # warren_bot 24-hr result cache
│       ├── create_discovery_runs.sql           # daily screened-symbol log
│       ├── create_earnings_calendar.sql        # earnings dates for earnings_guard
│       ├── create_portfolio_risk_snapshots.sql # portfolio risk snapshot table
│       ├── create_backtest_results.sql         # walk-forward backtest results (P1-A)
│       └── create_paper_portfolio.sql          # ← NEW: paper_portfolio_positions + paper_portfolio_snapshots (P5-B)
│
├── tests/                      # pytest — one test file per module
├── requirements.txt
├── Procfile                    # web: uvicorn ...  worker: python worker.py
├── railway.toml                # Railway deployment config
└── vercel.json                 # Root placeholder (actual config in dashboard/vercel.json)
```

---

## Supabase database schema

| Table | Purpose | Key columns |
|---|---|---|
| `recommendations` | Agent-generated buy/sell recs | `symbol, action, confidence, risk_score, entry_low, entry_high, target, stoploss, upside_pct, upside_confidence, is_discovery, agent_signals (jsonb), gov_check (jsonb), suggested_position_pct, position_label, metadata (jsonb)`. For `is_discovery=True` rows, `metadata` additionally carries `risks`/`catalysts` (added this session — see `agents/discovery_screener.py::_derive_catalysts_and_risks()`), `screen_triggers`, `discovery_score/count/dates`, `liquidity_tier`, `impact_cost_pct`, `forward_pe`, `peg_ratio_fwd`, `eps_growth_pct`. Note: `bull_case`/`bear_case` computed by synthesis are NOT persisted here (filtered out by `save_recs_node`'s `_DB_COLUMNS` allow-list) — they only reach the dashboard via the on-demand `/api/analyse` response. |
| `portfolio_holdings` | User's open positions | `symbol, yf_symbol, name, sector, qty, avg_buy, current_price, target_price, stoploss_price, status (OPEN/CLOSED/PARTIAL), linked_rec_id`. The `danger_drop_pct / danger_confidence / danger_trigger / danger_window / danger_sources` columns are **legacy and unwritten** (all null in production, 2026-11-30) — nothing reads them any more; a holding's danger comes from its live HOLDING_REVIEW rec. P7-A dynamic target tracking: `original_target, target_updated_at, target_update_count, protect_gains_flag, stoploss_ratchet_level, last_review_at` (written by `agents/target_updater.py`, 17:00 IST) |
| `portfolio_alerts` | Risk/danger alerts | `severity (INFO/WARNING/DANGER/CRITICAL), alert_type, title, detail, resolved, holding_id, symbol, created_at` (no `portfolio_id`). `resolved` is set only by `scheduler/alert_resolver.py` |
| `agent_performance` | Daily agent accuracy log | `agent_name, accuracy_90d, hallucination_rate, trend (IMPROVING/STABLE/DEGRADING), audit_date` |
| `historical_events` | RAG knowledge base | `event_type, description, embedding (vector), outcome, relevance_score` |
| `institutional_flows` | FII/DII daily data | `fii_net, dii_net, fii_buy, fii_sell, session_date` |
| `daily_runs` | Scheduler run log | `run_date, status, agents_run (jsonb — includes discovery coverage stats), errors` |
| `research_proposals` | AI paper proposals | `title, source, url, relevance, status, proposed_change, impacted_agents, debate_log (jsonb), pr_url, metadata (jsonb)` |
| `sector_pe_snapshots` | Daily sector PE | `sector, pe_ratio, avg_5yr_pe, regime, snapshot_date` |
| `enhancement_proposals` | User-requested enhancements | `title, description, cost_usd, status, is_paid` |
| `warren_bot_cache` | 24-hr on-demand cache | `symbol (PK), result (jsonb), cached_at` |
| `discovery_runs` | Daily screened-symbol log | `run_date (unique), slice_symbols, passed_symbols, discovery_symbols, coverage_stats, total_screened, total_passed, total_discoveries` |
| `recommendation_outcomes` | Forward outcome tracker | `rec_id, symbol, action, entry_price, rec_date, price_t90/t180/t365, nifty_t90/t180/t365, alpha_t90/t180/t365, outcome_t90/t180/t365, nifty_entry, composite_score, validation_kappa` |
| `market_regime` | Daily market regime | `regime_date (unique), regime, confidence, nifty_trend, vix_state, fii_trend, breadth_state, momentum_state, raw_signals (jsonb)` |
| `earnings_calendar` | Earnings dates for pre-earnings guard | `symbol, earnings_date, quarter, source, confirmed` |
| `backtest_results` | Walk-forward backtest runs | `run_date, universe, period_start/end, split_type (TRAIN/TEST/FULL), hit_rate_90d, avg_alpha_90d/180d, sharpe_ratio, max_drawdown, win_loss_ratio, signal_details (jsonb)` |
| `paper_portfolio_positions` | P5-B paper trade log | `rec_id, symbol, yf_symbol, entry_date, entry_price, quantity, allocation_inr, position_label, stoploss_price, target_price, nifty_entry, current_price, current_value, unrealized_pnl, unrealized_pnl_pct, status (OPEN/CLOSED/SKIPPED), exit_date, exit_price, nifty_exit, realized_pnl, realized_pnl_pct, alpha_pct, exit_reason` |
| `paper_portfolio_snapshots` | P5-B daily portfolio P&L | `snapshot_date (unique), total_invested, total_current_value, unrealized_pnl, realized_pnl, total_pnl, total_pnl_pct, open_positions, closed_positions, nifty_value, nifty_return_pct, alpha_pct` |
| `long_horizon_picks` | P8-E multibagger picks | `symbol, pick_date, score, components (jsonb), thesis, entry_price, market_cap_cr, nifty_entry, status (ACTIVE/THESIS_BROKEN/EXITED), status_reason, price/nifty/alpha_t180/t365/t730` — one ACTIVE per symbol (partial unique index) |
| `long_horizon_positions` | P8-E paper positions | `pick_id, symbol, entry_price, quantity, allocation_inr, tier (BASE/CONVICTION), peak_price, stop_price, status, exit_reason (HARD_STOP/TRAILING_STOP/THESIS_BROKEN), realized_pnl_pct, alpha_pct` |
| `bulk_block_deals` | NSE bulk/block deals (2026-11-30) | `deal_date, kind (BULK/BLOCK), symbol, client_name, client_type (FII/MF/INSURANCE/BANK/PROP/OTHER), side, quantity, price, value_cr, round_trip` — history from first job run only |
| `stock_delivery_daily` | NSE delivery % per stock per day | `trade_date, symbol, series, close, traded_qty, deliv_qty, deliv_pct, turnover_lacs` — PK (trade_date, symbol, series); backfillable |
| `market_digests` | P6-C daily market briefs | `id (UUID PK), digest_type (MORNING/CLOSING), digest_date (DATE), headline_count, top_themes (jsonb), summary, key_events (jsonb), market_mood, nifty_signal, sectors_in_focus (jsonb), raw_headlines (jsonb), created_at` — unique on (digest_type, digest_date) |

> **All migrations applied ✅** (warren_bot_cache, sector_pe_snapshots, discovery_runs, symbol_resolutions, add_yf_symbol_danger_sources, enhancement_proposals, recommendation_outcomes, market_regime, earnings_calendar, portfolio_risk_snapshots, backtest_results, create_paper_portfolio, p5d_live_performance_columns, create_market_digests, allow_suppressed_action)
>
> `create_long_horizon.sql` (P8-E) ✅ applied 2026-11-11.
>
> `add_danger_drop_pct_column.sql` and `add_daily_runs_pipeline.sql` ✅ applied (verified 2026-11-15, WP-002). `create_candidates.sql` ✅ applied 2026-11-16 (WP-012). `scripts/check_schema.py` (run at worker start-up and in the Sunday audit) compares production with `db/contract.py`.
>
> `create_fundamentals_cache.sql` (P7-I) ✅ applied 2026-09-09 (RLS disabled on the table — it holds public market data only). Verified live: a second run with the in-process memo cleared served 1/1 from the persistent cache with zero live fetches.
>
> `allow_suppressed_action.sql` ✅ applied 2026-08-14 — `recommendations_action_check` now accepts `action='SUPPRESSED'`, so `_log_suppressed_synthesis()` persists suppressed recs for human review instead of failing with error 23514.

---

## API endpoints (`api/main.py`)

Base URL (Railway): `https://bharat-intelligence-two-production.up.railway.app` *(confirm current URL)*

| Method | Path | Description |
|---|---|---|
| GET | `/health` | Health check — no auth needed. Returns `{"status":"ok","db":true}` |
| GET | `/api/recommendations` | Newest rec per symbol (CRITICAL first); closed discovery calls excluded. Was top-N by upside across all history — stale forever. |
| GET | `/api/discovery` | One live call per symbol (valid_till ≥ today, not STOPPED_OUT/TARGET_HIT/SUPERSEDED), CRITICAL first then most recently confirmed. Batch live-price refresh; 60s response cache. Adds callStatus/statusReason/callDate/returnSinceCallPct/daysActive/signalScore/calibrationN. |
| GET | `/api/long_horizon` | P8-E long-horizon track: picks, paper positions, summary (total P&L incl. realised), rules, track record + conviction unlock status. `migration_needed:true` instead of 500 before `create_long_horizon.sql`. |
| GET | `/api/discovery/runs` | Last N days of screener run logs (slice/passed/discovery symbols + coverage stats). Powers dashboard "Daily Screened Stocks" panel. |
| GET | `/api/portfolio` | Open holdings, refreshes current_price from yfinance |
| POST | `/api/portfolio` | Add/update holding — auto-resolves yfinance symbol, fetches live price |
| GET | `/api/portfolio/broken` | Holdings whose live price fetch is failing (symbol resolution issues) |
| GET | `/api/portfolio/alerts` | Unresolved portfolio alerts |
| GET | `/api/portfolio/risk` | Correlation matrix, sector concentration, VaR 95/99% from `agents/portfolio_risk.py` |
| GET | `/api/symbol/resolve?q=RELIANCE` | Resolves any input to yfinance ticker + live price |
| GET | `/api/symbol/liquidity` | Impact-cost / liquidity tier lookup (`data/impact_cost.py`) |
| POST | `/api/symbol/override` | Manually pin a symbol's yfinance resolution (persists to `_symbol_cache`) |
| GET | `/api/governance/alerts` | Aggregated from portfolio_alerts + degrading agent_performance |
| GET | `/api/governance/research` | Research proposals with debate status computed |
| GET | `/api/system/health` | Governance/system health rollup (used by dashboard health widget) |
| GET | `/api/debug/screener` | Diagnostic — raw screener.in fetch status for a symbol |
| GET | `/api/debug/scraper-health` | Diagnostic — proxy/direct connectivity status (BF-15) |
| GET | `/api/market/pulse` | Live yfinance prices (NIFTY, SENSEX, GOLD, CRUDE, VIX, FII) — 60s cache |
| GET | `/api/market/digest` | P6-C: today's market digests — `?digest_type=MORNING\|CLOSING&digest_date=YYYY-MM-DD` — returns `{digests, date, count}` with camelCase keys | Before 2026-11-15 any call *with* a parameter returned HTTP 500 (`Optional` used in the signature but never imported).
| GET | `/api/market/regime` | Latest `market_regime` row(s) — `?days=N` |
| GET | `/api/exposure` | WP-031: exposure-gate market state from the latest orchestrator `daily_runs` row; `?symbol=X[&position_pct=N]` also builds the gate live (~15 s) and returns the PASS/BLOCK pre-trade check. Read-only. Used by the project skills. |
| GET | `/api/earnings/upcoming` | Upcoming earnings dates for portfolio + recently-screened symbols |
| GET | `/api/news/{symbol}` | Google News RSS headlines for a symbol/topic (DB-7 live news panel) |
| GET | `/api/performance/outcomes` | Resolved `recommendation_outcomes` rows — `?days=180` |
| GET | `/api/performance/accuracy` | Aggregate agent accuracy from `agent_performance` |
| GET | `/api/performance/calibration` | P6-A: confidence calibration — buckets composite_score into 5 tiers (50–60, 60–70, 70–80, 80–90, 90+), returns expected vs actual hit rate per tier |
| GET | `/api/performance/alpha_chart` | Weekly avg alpha time series — `?weeks=26` |
| GET | `/api/estimates/{symbol}` | Forward EPS/PE/PEG estimates (`data/forward_estimates.py`) |
| GET | `/api/backtest/summary` | Walk-forward backtest summary from `backtest_results` — `?split=TEST\|TRAIN\|FULL&limit=5` — powers P6-B BacktestPanel |
| GET | `/api/warren_bot/{symbol}` | On-demand Buffett/Jhunjhunwala quality score — 24h Supabase cache |
| POST | `/api/analyse` | On-demand full 10-agent analysis for any symbol. Body: `{"symbol": "RELIANCE"}`. Runs full pipeline (dry_run=True — does NOT save to DB). Returns `{symbol, yf_symbol, status, analysis: {action/confidence/synthesis/...}, agents: {...}}`. Server-side 180s timeout. Status = "OK" (rec produced) or "NO_RECOMMENDATION" (suppressed). Powers ARIA /analyse command. |
| GET | `/api/options/{symbol}` | Option-chain metrics (PCR, max pain, ATM IV) |
| GET | `/api/valuation/{symbol}` | Bull/base/bear DCF scenarios (`agents/valuation_scenarios.py`) |
| GET | `/api/paper/portfolio` | P5-B: paper portfolio — open positions, recent closed, summary stats, win rate, avg alpha |
| GET | `/api/paper/history` | P5-B: daily `paper_portfolio_snapshots` for P&L vs Nifty chart — `?days=180` |
| GET | `/api/attribution/agents` | P5-A: per-agent hit rate + avg alpha derived from resolved recommendation_outcomes |
| GET | `/api/performance/live` | P5-D/E: live snapshot of all open (PENDING) recs — avg return/alpha, by-action tiles, per-rec table sorted by alpha_live |
| GET | `/api/attribution/live` | P5-E: per-agent live alpha attribution (before 90d data exists) — avg_bull_alpha_live, positive_rate_live |
| WS | `/ws/alerts` | WebSocket — broadcasts DANGER/CRITICAL alerts every 30s |

**Auth:** `x-api-key: <DASHBOARD_API_KEY>` header on all HTTP. `?api_key=<key>` on WebSocket.
**Open in local dev** when `DASHBOARD_API_KEY` env var is unset.

### Symbol auto-resolution order (`_resolve_yf_symbol`)
1. `_NSE_OVERRIDES` dict in `api/main.py` — indices, ETFs, brand-name aliases (IHCL→INDHOTEL.NS, BHARATSEAT→BHARATSE.NS, etc.)
2. Already has suffix (.NS/.BO/=X/=F) or starts with ^
3. Live probe SYMBOL.NS via yfinance 1-day history
4. Live probe SYMBOL.BO
5. Default: SYMBOL.NS

Results cached in `_symbol_cache` dict for process lifetime.

**Canonical symbol map:** `data/symbol_map.py` → `YF_SYMBOL_MAP` is the source of truth used by all agents. `_NSE_OVERRIDES` in `api/main.py` must mirror the same aliases for the portfolio API layer.

**Known brand→ticker aliases (must exist in both maps):**

| User input | yfinance ticker | Note |
|---|---|---|
| `IHCL` | `INDHOTEL.NS` | Indian Hotels Co. (IHCL brand, NSE = INDHOTEL) |
| `BHARATSEAT` | `BHARATSE.NS` | Bharat Seats Ltd (NSE drops last 3 chars) |
| `HITACHIENERGYINDIA` | `POWERINDIA.NS` | Hitachi Energy India (NSE legacy = POWERINDIA) |
| `ZOMATO` | `ETERNAL.NS` | Zomato rebranded → Eternal (2025) |
| `MUTHOOT` | `MUTHOOTFIN.NS` | Short alias |
| `L&T` / `LNT` | `LT.NS` | Larsen & Toubro |
| `SHAKTIPUMPS` | `SHAKTIPUMP.NS` | NSE ticker drops trailing S |
| `GEVERNOVA` / `GE VERNOVA` / `GETDINDIA` / `522275` | `GVT&D.NS` | GE Vernova T&D India — `522275.BO` retired (WP-040: no price source). Use `symbol_map.url_ticker()` for the `&` in URLs and `canonical_ticker()` to compare stored symbols |
| `ELFORGE` | `ELFORGE.BO` | El Forge Ltd — BSE-listed only |

---

## Discovery screener (`agents/discovery_screener.py`)

### Universe & rotation
- **Extended universe:** `fetch_all_nse_equity_symbols()` downloads NSE `EQUITY_L.csv` (~1 700 EQ-series tickers). Falls back to NIFTY 500 on failure.
- **Daily slice rotation:** `_daily_slice(universe, slice_size=200, run_date)` — stable shuffle (seed `0x6272617274`) + date-window. Every symbol visited once per ~9-day cycle (~3× monthly).
- **Coverage stats:** `_coverage_stats()` — returns `cycle_length_days`, `today_position`, `cycle_pct_complete`, `est_full_coverage`, `monthly_passes`.

### Pipeline
1. Load full NSE EQ universe → exclude portfolio holdings → take today's 200-symbol slice
2. Pre-screen **all 200** (no early break) — ≥ 3 of (`_MIN_PRESCREEN_PASS`; this line said 4 until 2026-12-13): RSI 40–65, sector-relative PE, institutional holding ≥ 5 %, revGrowth>15%, price>EMA200, Trendlyne DVM ≥ 45 (when the session is set), and **Filter 7 — institutions accumulating** (2026-12-01): 20-day delivery % ≥ 3 pts above its 90-day level with price up and ≥ ₹1 Cr/day turnover, or net FII/MF/insurance/bank bulk-block buying in 30 days (round trips excluded). Read from our own tables in ~25 queries per slice (`_load_institutional_signals`); fires for ~5–9 of 200 per day. **Filter 8 — relative strength** (WP-030): 126-session return ≥ 80th percentile of every listed NSE equity (`stock_delivery_daily`, all equity series, EQ preferred; returns ≤ −45 % dropped as likely unadjusted bonus/split) — ~43 of 200. **Filter 9 — post-results drift**: results ≤ 60 days ago (`earnings_calendar`, `heuristic_estimate` rows ignored), results-session return ≥ +4 % on ≥ 2× its 50-session median turnover, close still above the pre-results close — limited by the calendar's coverage (~187 symbols). Raw `rs_pct`/`pead_*` go into every ledger row; `daily_runs.details.new_filters` counts fired / passes / decisive. ~14 queries per slice (`_load_momentum_signals`)
3. Run full 7-agent analysis on up to 25 symbols that passed pre-screen
4. Classify CRITICAL (upside≥40%, raw signal≥75, data_quality != ESTIMATED, ≥2 bullish agents — P0-E/BF-16 consensus gate — **and calibrated hit rate ≥60%**) or STANDARD (upside≥20%, signal≥65). Upside is capped at 100% first. CRITICAL candidates failing any gate are demoted to STANDARD rather than discarded.
5. Derive `metadata.catalysts` (= `screen_triggers`) and `metadata.risks` (any agent voting SELL/AVOID + illiquidity flag) from data already computed in step 3 — no extra calls (`_derive_catalysts_and_risks()`, added this session; powers the Discovery tab's Risks/Catalysts deep-dive panel)
6. Save to `recommendations` (is_discovery=True): `confidence` = calibrated hit rate, `metadata.signal_score` = raw score, valid_till = today+90. If the symbol already has an ACTIVE call, merge into it (refresh signals/confidence/valid_till, keep the original call levels)
7. Upsert to `discovery_runs` with full symbol lists for dashboard audit trail

### CLI
```powershell
python -m agents.discovery_screener                          # default: 200 slice, 25 deep
python -m agents.discovery_screener --max-prescreen 300 --max 40
python -m agents.discovery_screener --nifty500               # restrict to NIFTY 500
python -m agents.discovery_screener --no-save                # dry run
python -m agents.discovery_screener --coverage-only          # print stats and exit
```

### Orchestrator integration
Discovery is **no longer part of the LangGraph pipeline** (moved out in the P6 schedule redesign). It now runs as a standalone `worker.py` job at **10:30 IST** (`job_discovery_screener` → `run_discovery`), ~75 min after NSE open, so it screens on live intraday prices/RSI/EMA instead of yesterday's close. The dead `run_discovery_node` was deleted from `scheduler/orchestrator.py` on 2026-11-21 (WP-024).

---

## React dashboard (`dashboard/src/App.jsx`)

**Single file ~4700 lines.** Key sections:

| Lines (approx) | Section |
|---|---|
| 1–60 | `C` palette (Editorial Research), `SERIF`/`SANS`/`MONO`, global CSS (`FONT_STYLE`) |
| 60–440 | API config (`IS_LIVE`, `apiFetch`), mock fallbacks, `EXIT_META`, `computePortfolioAlerts`, atoms (`Tag`, `Bar`, `EmptyState`) |
| 440–745 | `ValuationScenariosPanel`, `WarrenBotPanel` |
| 745–900 | Editorial primitives: `ICON_PATHS`/`Icon`, `EdTag`, `edBtn`, `edChip`, `edSelect`, `edH3`, `edBox`, `useNarrow`, formatters (`inr`, `signedPct`, `fmtDate`, `cleanSym`) |
| 900–1070 | Shared detail sections (`AgentSignals`, `CatalystsRisks`, `DetailNote`, `LevelsBar`), `DiscoveryCard`, `DiscoveryDetail` |
| 1070–1370 | Portfolio Recs: `HOLDING_TICKER_ALIASES`, `holdingsByTicker`, `splitSummary`, `RecCard`, `RecDetail`, `RecsTab` |
| 1370–1770 | `ResearchDiscoveryTab`, `DiscoveryRecsTable`, `DiscoveryRunsPanel` |
| 1770–2010 | `GovernanceResearchTab` |
| 2010–2575 | `OptionsSignalPanel`, `PortfolioRiskPanel`, Portfolio: `BrokenSymbolsBanner`, `DangerCard`, `AddHoldingForm`, `HoldingDetail`, `PortfolioTab` |
| 2575–3025 | `ARIAPanel`, `DataSourceQualityPanel`, `SystemHealthPanel` |
| 3025–3440 | `PaperPortfolioPanel`, `MarketTab` |
| 3440–4075 | Performance panels (calibration, top calls, backtest, attribution, live) + `PerformanceTab` |
| 4075–end | `App()` — state, data loading, `addOrAverageHolding`, app shell (masthead, tabs / phone bottom bar, ARIA) |

**Design system — Editorial Research (2026-11-15).** Chosen from a Claude Design canvas (directions A Terminal / B Fintech / C Editorial; C picked).
- **Colour:** only via `C` (light paper ground, ink text, one saffron-rust accent `#b4441a`; green/red darkened for 4.5:1 contrast). Every value is a 6-digit hex because call sites append alpha (`C.green+"14"`). Text on solid fills uses `C.onFill`. Don't add new hex literals.
- **Type:** `SERIF` (Source Serif 4) for page titles, stock symbols, theses; `SANS` (Inter) for UI; `MONO` (JetBrains Mono) for numbers. Minimum text ~10.5px.
- **No emoji in UI.** Use `Icon` (line icons from `ICON_PATHS`) and text tags (`EdTag` tone = buy/sell/hold/warn/info/mute/crit). `✦` stays as ARIA's mark; ✓/⚠ are allowed as text symbols.
- **Meaning never by colour alone:** ▲/▼/■ on changes, words on tags.
- **Breakpoints (`useNarrow`):** < 900px → Discovery / Recs / Gov Research become list → detail → Back; < 760px → phone shell (compact masthead, ticker on its own row, **bottom bar** Discover/Recs/Portfolio/Market/More, full-screen ARIA) and Portfolio's 3-column table.
- **Phone verification:** screenshots from the in-app browser pane crop the right edge of an emulated phone. Verify layout by measuring element right edges at 375px and 320px (ignoring elements inside an `overflow-x:auto` scroller) — the shell root is `overflow:hidden`, so overflow is clipped silently, not scrolled.
- **Collapsible headers** are real buttons or `role="button"` + `tabIndex` + Enter/Space handler. Fixed multi-column grids must wrap (`auto-fit`) or sit in an `overflowX:auto` box with a `minWidth`.
- **Build gate:** `CI=true npx react-scripts build` treats lint warnings as errors — keep it compiling (unused components/vars fail it).

**Tab behaviour worth knowing:**
- Discovery/Recs detail panels are `position:sticky` inside the main scroller (no nested scroll box).
- Recs "My holdings" matches rec symbols (`.NS`/`.BO`) to holdings via `holdingsByTicker()` + `HOLDING_TICKER_ALIASES` — a third copy of the brand aliases. `/api/portfolio` returns `yfSymbol` since 2026-11-30, so the alias map is only a fallback for holdings with an empty `yf_symbol`; remove it once none are left.
- Recs: upside is shown only when the call has a target; "⚠ …" lines in the synthesis summary render as notes.
- Portfolio "Add holding" form → `addOrAverageHolding()`: new symbol → `handlePortfolioUpdate({action:"add"})`; held symbol → averaged in (qty + weighted avg) and `current_price` is sent too, because the backend update path otherwise resets it to the new average.
- Market brief: if today has no digest, `MarketTab` walks back ≤7 days via `?digest_date=` and labels it. The search is guarded by a ref (a state guard re-ran the effect and cancelled it; the mounted flag is re-armed for StrictMode).

**IS_LIVE pattern:**
```javascript
const IS_LIVE = Boolean(API_URL);
// When IS_LIVE: states init empty [], live data fills them after mount
// When not IS_LIVE: states init from mock constants (local dev / no backend)
const [discoveryUniverse, setDiscoveryUniverse] = useState(IS_LIVE ? [] : DISCOVERY_UNIVERSE);
```

**apiLoaded flag:**
```javascript
const [apiLoaded, setApiLoaded] = useState(!IS_LIVE);
// Set to true after Promise.allSettled() completes — distinguishes loading vs loaded+empty
```

**Mock data removed:** All mock constants (`LIVE_PRICES`, `NEWS_FEED`, `AGENT_DEBATE_LOG`, `ENHANCEMENT_PROPOSALS`, `AGENT_PERF`) deleted. Components show `EmptyState` when data is absent.

**Discovery tab — Daily Screened Stocks panel (`DiscoveryRunsPanel`):**
- Collapsible panel at bottom of Discovery tab
- Fetches `GET /api/discovery/runs`
- Shows per-day accordion: total screened / passed / promoted
- Expanded day: symbol pills colour-coded (⚡ promoted, ✓ passed, dim = screened only); header is keyboard-toggleable
- Coverage stats mini-bar: universe size, cycle day, monthly passes

**ARIA portfolio action flow:**
1. User says: *"I bought Reliance 15 shares at 2850"*
2. ARIA outputs `<portfolio_action>{"action":"add","symbol":"RELIANCE","qty":15,"avgBuy":2850}</portfolio_action>` at end of response
3. `handlePortfolioUpdate()` in App() parses it → calls `POST /api/portfolio`
4. Backend auto-resolves RELIANCE→RELIANCE.NS, fetches live price, saves to Supabase

**ARIA sell / partial sell:**
- Full exit: `{"action":"exit","symbol":"VOLTAS","exitPrice":1650,"qty":140,"notes":"..."}`
  → marks holding as "exited", POSTs `status: "CLOSED"` to backend
- Partial sell: `{"action":"exit","symbol":"VOLTAS","exitPrice":1650,"qty":125,"notes":"..."}`
  → reduces holding qty from 140 → 15, keeps `status: "holding"`, POSTs `{qty: 15, notes: ...}` (no status change)
- Backend UPDATE path only updates fields explicitly in payload (no field-clobber)

**ARIA endpoint:** `POST /api/aria` → Vercel serverless function (`dashboard/api/aria.js`) → Anthropic Messages API.
Uses `ANTHROPIC_API_KEY` env var server-side (never exposed to browser).

---

## Environment variables

### Railway (backend — two services: web + worker)
| Variable | Description |
|---|---|
| `SUPABASE_URL` | Supabase project URL |
| `SUPABASE_SERVICE_KEY` | service_role key (bypasses RLS) |
| `DASHBOARD_API_KEY` | Secret shared with Vercel frontend |
| `VERCEL_DASHBOARD_URL` | Exact Vercel URL for CORS (e.g. `https://bharat-intelligence-two.vercel.app`) |
| *(Breeze / ICICI)* | **Removed 2026-11-21 (WP-024).** `BREEZE_API_KEY`, `BREEZE_API_SECRET`, `BREEZE_SESSION_TOKEN`, `BREEZE_TOTP_SECRET`, `ICICI_USER_ID`, `ICICI_PASSWORD` are no longer read by any code and can be deleted from Railway. |
| *(model IDs)* | **Not env vars — set in `data/model_config.py`.** No model env vars are set on Railway, so the code defaults are what production runs; change models by editing that file. The optional overrides it reads (`CLAUDE_MODEL`, `JUDGE_MODEL_SONNET`, `JUDGE_MODEL_OPUS`, `JUDGE_MODEL_GPT`, `RESEARCH_AGENT_MODEL`, `CLAUDE_HAIKU_MODEL`) are for local experiments only — leave them unset in production. Current: synthesis `claude-opus-5-5`, judges `gpt-6-luna` / `claude-sonnet-4-6` / `claude-opus-5-5`, research `claude-sonnet-4-6`, Haiku tier + ARIA `claude-haiku-5-5`. |
| `CLAUDE_MAX_TOKENS` | *(Optional)* Synthesis ceiling. Default **16000** (`scheduler/orchestrator.py`) — adaptive-thinking tokens share this budget. |
| `JUDGE_MAX_TOKENS` | *(Optional)* Per-judge ceiling. Default **2000** (`scheduler/synthesis_validator.py`) — 500 truncated ~every Opus reply and dropped that judge's vote. |
| `TRENDLYNE_SESSION` | `.trendlyne` cookie value — required for F&O Excel download + analyst targets scraper |
| `TRENDLYNE_CSRF` | `csrftoken` cookie value — required alongside TRENDLYNE_SESSION |
| `TRENDLYNE_USER` | *(Optional)* Trendlyne login email — auto-cookie-refresh for the **analyst-targets** scraper only; the F&O Excel download uses `TRENDLYNE_SESSION`/`TRENDLYNE_CSRF` and needs them refreshed by hand (DevTools → Application → Cookies → trendlyne.com) |
| `SCREENER_SESSION` | *(Optional)* screener.in `sessionid` cookie — enables Excel export fallback in `get_screener_history` (DB-10). Get it: log in at screener.in via Google → DevTools → Application → Cookies → screener.in → copy `sessionid` value. Refreshed manually when it expires. |
| `TRENDLYNE_PASS` | *(Optional)* Trendlyne login password — enables auto-cookie-refresh |
| `SCRAPERAPI_KEY` | **Recommended for Railway** — ScraperAPI rotating residential proxy ($29/month, 250k req). Bypasses screener.in + Trendlyne IP blocks. Get key at scraperapi.com. Applied automatically to all screener.in + Trendlyne requests via `data/proxy_session.py`. |
| `FIXIE_URL` | *(Optional, free Railway add-on)* Fixie HTTP proxy URL — alternative to ScraperAPI. Static residential IP. Format: `http://user:pass@proxy.usefixie.com:80`. Business plan ($25/month) needed for 25k req/month. |

### Vercel (frontend)
| Variable | Description |
|---|---|
| `REACT_APP_API_URL` | Railway backend URL (no trailing slash) |
| `REACT_APP_API_KEY` | Must match `DASHBOARD_API_KEY` on Railway |
| `ANTHROPIC_API_KEY` | For `dashboard/api/aria.js` serverless function |
| `SUPABASE_URL` | For `dashboard/api/research.js` serverless function |
| `SUPABASE_SERVICE_KEY` | For `dashboard/api/research.js` serverless function |

### Local dev (`.env` at project root)
Same as Railway vars above. `.env` is gitignored.

---

## Deployment

### Railway — two services
| Service | Start command | Health check |
|---|---|---|
| web | `uvicorn api.main:app --host 0.0.0.0 --port $PORT` | `GET /health` |
| worker | `python worker.py` | none |

- Both auto-deploy on push to `main`
- `railway.toml` sets `restartPolicyType = "on_failure"` — worker restarts on crash
- `Procfile` defines both roles; per-service start commands set in Railway dashboard

### Vercel (React frontend)
- Auto-deploys on push to `main`
- **Root Directory must be set to `dashboard/`** in Vercel project Settings → General
- Build config in `dashboard/vercel.json` (framework: create-react-app)
- Serverless functions auto-discovered from `dashboard/api/`
- `REACT_APP_*` vars baked at build time — must redeploy after changing them

### Run locally
```powershell
# Backend
pip install -r requirements.txt
uvicorn api.main:app --reload --port 8000

# Worker (optional — runs scheduled jobs)
python worker.py --now   # fire all jobs once immediately

# Frontend
cd dashboard
npm install
npm start          # CRA dev server on port 3000
```

---

## Key design decisions & conventions

- **A Supabase select returns at most 1,000 rows and does not say it was cut.** For any read that can grow past that, use `data.db_paging.fetch_all(lambda: client.table(...).select("id,..."))` (WP-032). Don't page by offset on a non-unique or missing order, and treat a failed read as "unknown", never as "empty".
- **Snake_case in DB, camelCase in React.** Transformers in `api/main.py` handle the conversion: `_transform_holding()`, `_transform_recommendation()`, `_transform_research()`.
- **IS_LIVE / mock data as fallback.** `IS_LIVE = Boolean(API_URL)`. When live, states init empty and fill from API. When no backend (local dev), mock constants are used. No mock data shown in production.
- **yf_symbol stored separately.** `portfolio_holdings` has both `symbol` (display, e.g. `RELIANCE`) and `yf_symbol` (e.g. `RELIANCE.NS`). GET /api/portfolio uses `yf_symbol` to refresh prices.
- **60s market cache.** `_market_cache` + `_market_cache_ts` globals in `api/main.py` prevent hammering yfinance on every dashboard render.
- **Fundamentals are cached across days (P7-I), not just within a run.** `data/fundamentals_cache.py` wraps the same two fetchers beneath the P7-H memo with a Supabase-backed cache: snapshot 7d TTL, history 30d, invalidated early when the symbol reports results. It ranks payload origin (screener 3 / trendlyne 2 / yfinance 1) so **a degraded fetch can never overwrite a good cached row**, and on a source outage it returns last-known-good real fundamentals — flagged `served_from_cache` / `cache_age_days` — rather than letting agents score on thin yfinance data. Requires `db/migrations/create_fundamentals_cache.sql`; without the table it logs a warning on `/api/system/health` and every call falls through to a live fetch.
- **Fundamentals are fetched once per symbol per run (P7-H).** `get_screener_data` / `get_screener_history` are wrapped in `@memoise_run()` (`data/run_cache.py`). Five consumers — fundamental, warren_bot, mgmt_quality, governance_screener, and insider_signal (called twice, by sentiment and institutional) — used to issue ~9 identical requests per symbol. **When adding a new consumer of fundamentals, call the fetcher directly; do not add your own caching or thread a result through.** The cache is per-key-locked precisely because the first three run concurrently in one `asyncio.gather`. New pipeline entry points should wrap themselves in `run_cache.scope(...)` / `@run_cache.scoped(...)` so each run starts cold and logs its saving.
- **Discovery valid_till, not created_at.** `GET /api/discovery` filters on `valid_till >= today`. Re-confirmations UPDATE the symbol's active call and refresh `valid_till` but leave `created_at` at the original insert date, so a `created_at` filter silently drops them (BF-22).
- **Discovery `confidence` is a calibrated hit rate, not a score (2026-11-10).** It is the share of past discovery calls in the same signal band that beat the Nifty at 90 days. The raw score (`metadata.signal_score`) still drives selection and position sizing. Never compare `confidence` against the old 65/75 thresholds — those apply to the signal score.
- **One live discovery call per symbol.** Never insert a second active row for a symbol; never rewrite a call's entry/target/stoploss on re-confirmation (that let stops slide down behind falling stocks).
- **On-demand analysis runs a trimmed graph.** `POST /api/analyse` calls `run_pipeline(on_demand=True)`, which drops `sector_pe_snapshot`, `save_recs`, `monitor` and `log_run`. Ad-hoc single-symbol runs must never write a `daily_runs` row — it pollutes the run log and skews the P7-F data-quality percentages.
- **Build Anthropic SDK clients with `data.llm_utils.anthropic_client(key)`, never `anthropic.Anthropic(...)`** (test-enforced). Its response hook records every rejected call on the job run; a "credit balance is too low" rejection turns the run WARNING and raises one CRITICAL `anthropic_credit` alert (26–30 Nov 2026 ran out of credit unnoticed). Raw-HTTP call sites pass the error body to `note_llm_failure()`.
- **News agents score only recent headlines** (sentiment: 96 h; macro: its window). Google News is queried with `when:Nd` — it ranks by relevance, and stale items had decayed every holding to a flat neutral.
- **Agent scores always ship with a reason.** `agents/rationale.py` templates a 50–100 word explanation from the agent's own numbers — deliberately no LLM call, so it costs nothing per screened stock and cannot cite a figure the agent didn't produce. Stored as `agent_signals[name].reason`, surfaced to React as `agents[name].detail`.
- **Discovery price refresh.** `GET /api/discovery` refreshes live prices on every call (same pattern as GET /api/portfolio). `metadata.price` in recommendations is the snapshot at write-time; overwritten on each API response.
- **Discovery valid_till filter.** Closed calls (re-check sets valid_till to yesterday + `metadata.call_status`) drop out of `/api/discovery` automatically.
- **Governance alerts have no dedicated table.** Aggregated on the fly from `portfolio_alerts` (CRITICAL/DANGER severity) + `agent_performance` (DEGRADING trend).
- **debateStatus computed, not stored.** `research_proposals` only has `status`. `debateStatus` (pending/debating/approved) is computed from `debate_log` vote counts in `_transform_research()`.
- **Service_role BYPASSRLS.** Supabase service_role has built-in RLS bypass but still needs `GRANT ALL` for table privileges. Both are set in `db/migrations/grant_service_role_rls.sql`.
- **Symbol resolution two-layer.** `data/symbol_map.py::YF_SYMBOL_MAP` is used by all agents. `api/main.py::_NSE_OVERRIDES` covers the API layer. Both must be updated together when adding new aliases.

---

## Common tasks

**Add a new API endpoint:**
Edit `api/main.py` → add `@app.get("/api/...")` function → add corresponding `apiFetch()` call in `dashboard/src/App.jsx` useEffect.

**Add a new agent:**
1. Create `agents/new_agent.py` following the same pattern as `agents/technical.py`
2. Register it in `scheduler/orchestrator.py`
3. Add test in `tests/test_new_agent.py`

**Add a brand-name alias (symbol doesn't resolve to correct price):**
Add to BOTH `data/symbol_map.py::YF_SYMBOL_MAP` AND `api/main.py::_NSE_OVERRIDES`.
Also clear `_symbol_cache` on the running API pod (or redeploy) to pick up the change.

**Run all tests:**
```powershell
python -m pytest tests/ -q --tb=short
# Skip known-flaky network tests:
python -m pytest tests/ -q --tb=short --ignore=tests/test_research_agent.py --ignore=tests/test_fetchers_integration.py --ignore=tests/test_research_sources_integration.py
```

**Run integration tests only:**
```powershell
python -m pytest -m integration -v -s
```

**Apply a new DB migration:**
Run the SQL file in Supabase dashboard → SQL Editor.

**Check GitHub integration:**
```powershell
python -c "from governance.github_manager import GitHubManager; gm=GitHubManager(); print(gm.list_branches())"
```

**Smoke-test the worker (fires all jobs once):**
```powershell
python worker.py --now
```

---

## Warren bot — `agents/warren_bot.py`

Entry point: `analyse(symbol: str) -> dict` — never raises, always returns a result dict.
API endpoint: `GET /api/warren_bot/{symbol}` — 24-hr Supabase cache (`warren_bot_cache` table).

### Scoring dimensions (20 pts each, total 100 before bonuses)
| Dimension | Key inputs |
|---|---|
| Moat Strength | ROCE consistency, OPM%, revenue CAGR, promoter holding trend |
| ROCE Quality | 10-yr ROCE avg, consistency score, recent acceleration |
| Management Quality | Pledging %, promoter holding trend, dividend payout, capex efficiency |
| Earnings Consistency | EPS CAGR (5yr/10yr), consecutive growth years, recent PAT direction |
| DCF Valuation | Owner earnings DCF, 3-stage (5yr growth + 5yr fade + terminal), 12% discount rate, MOS% |

### Jhunjhunwala India Lens (bonus pts, cap 100 total)
- India consumption play (FMCG/Consumer/Retail/Finance/Pharma): +4 pts
- Early penetration (<30% national, large addressable market): +3 pts
- Cyclical trough (P/E < 10): +4 pts

### Hard disqualifiers (any one → signal = AVOID, score capped at 30)
- <5 years of screener data
- Market cap < ₹500 Cr
- Promoter pledging > 40%
- Loss-making in 3+ of last 5 years

### Data fetching
- `get_screener_data(symbol)` → snapshot ratios, P/E, P/B, market cap, sector
- `get_screener_history(symbol)` → 10-yr annual: revenue, OPM%, PAT, EPS, depreciation, capex, ROCE, ROE, dividend payout, promoter holding
- `get_ohlcv(symbol)` → current price (yfinance)

### Output keys

> The authoritative list of keys other modules READ is `agents/contracts.py` (WP-016), checked against a
> real recorded output in `tests/fixtures/agent_outputs/warren_bot.json`. The list below is historical and
> partly wrong (e.g. the code emits `intrinsic_value_per_share`, not `intrinsic_value`).

`symbol`, `signal`, `score`, `moat_score`, `roce_score`, `mgmt_score`, `earnings_score`, `dcf_score`,
`moat_type`, `roce_avg`, `eps_cagr_5yr`, `eps_cagr_10yr`, `revenue_cagr`,
`intrinsic_value`, `current_price`, `margin_of_safety_pct`, `owner_earnings`,
`jhunjhunwala_bonus_pts`, `is_consumption_play`, `is_early_penetration`, `is_cyclical_trough`,
`disqualifiers`, `commentary`, `data_quality`, `years_available`,
`agent_name` ("warren_bot"), `analysed_at`, `error`

> **Known issue (RESOLVED):** warren_bot `_log_to_supabase()` only inserts `agent_name` + `audit_date` — no `notes` column issue exists in current code. ✅

---

## Architecture review (WP-001 … WP-024, Nov 2026)

The Fable architecture review (`docs/architecture/REVIEW.md`, `TARGET_ARCHITECTURE.md`, ADR-001…008) was
executed as work packages. **Progress lives in `docs/architecture/STATUS.md`; the plan in
`docs/architecture/workplan.yaml`.** What a new session must know:

- **Numbers from code, narrative from the LLM (ADR-001, WP-018).** `scheduler/decision.py::decide()` sets
  action (composite rule BUY ≥ 65 / HOLD ≥ 45 / AVOID ≤ 30 — provisional, re-centred for equal weights —
  then the consensus gate), confidence (calibrated beat-Nifty rate of the composite band; 50 % "no track
  record" until 30 resolve; SELL/AVOID = P(underperform)), entry/stop (ATR), target (valuation gap ≤ 100 %).
  The LLM returns only bull/bear case, synthesis, headline, market constraints and a BUY→HOLD veto. Any
  synthesis or judge failure publishes the decision with a templated narrative. Rollback:
  `DECISION_SOURCE = "llm"` in `data/decision_config.py` (single home of weights, thresholds, sizing rules).
- **Equal agent weights (ADR-003, WP-003);** regime multipliers off. `agent_performance` is reporting only.
- **Holdings review (ADR-007, WP-021).** The 06:00 pipeline saves one `metadata.kind = "HOLDING_REVIEW"` row
  per open holding (exit_signal + thesis INTACT/WEAKENED/BROKEN; stop/target read from
  `portfolio_holdings`), never BUY, superseding yesterday's. Excluded from `/api/recommendations` and the
  paper book; shown on the Portfolio tab (`reviewAction`, `thesisStatus`). **The live review is also the
  only source of a holding's danger** (`danger_drop_pct`/`danger_confidence` columns + `metadata.danger_level`
  / `danger_triggers` from the fundamental agent): `scheduler/decision.py::holding_danger()` is read by
  `portfolio_monitor` (CRITICAL_DANGER alert, Telegram) and `GET /api/portfolio` (`dangerDropPct`…).
- **Thesis claims (WP-028, ADR-007).** `scheduler/decision.py::thesis_claims()` writes 2–4 checkable claims
  (revenue growth ≥ 0.8× entry, ROCE ≥ entry − 3, price above EMA200, promoter / FII+DII stake not down > 2 pts;
  bullish agents' metrics first, no LLM) into `metadata.thesis_claims` on every BUY and every NEW discovery
  call (re-confirmations keep the original). A holding's review tests its claims — from `linked_rec_id`, else
  frozen at its first review and carried forward (`thesis_claims_origin`) — BROKEN when ≥ half fail, WEAKENED
  on one; with nothing evaluable the WP-021 rule decides (`metadata.thesis_rule` = claims | fallback).
  `GET /api/portfolio` → `thesisClaims` [{metric, label, threshold, atEntry, today, status}].
- **Sizing (WP-019):** BASE for every call until a band's 90 % Wilson lower bound beats 55 % with n ≥ 30.
- **Candidate ledger (ADR-002, WP-012…014):** `candidates` table, one row per screened symbol per day
  (`data/candidate_ledger.py`), labelled with 30/90-day alpha at 18:30. `agents/shadow_model.py` +
  `scripts/evaluate_shadow_model.py` evaluate a model walk-forward (refuses below 300 rows / 8 weeks).
  Gate scores land on portfolio rows (WP-015).
- **Fail loud (ADR-005):** every worker job writes a `daily_runs` row (`data/run_log.py::tracked_job`,
  output made JSON-safe); `scheduler/invariants.py` + the 19:00 watchdog raise `JOB_INVARIANT` alerts;
  `db/contract.py` + `scripts/check_schema.py` catch schema drift; `tests/test_exception_policy.py` only
  lets the silent-handler allowlist shrink; `agents/contracts.py` + recorded fixtures catch consumers
  reading keys an agent doesn't emit; CI runs with dummy keys and a guard against live clients.
- **Stage 5 (WP-025…WP-031, planned 2026-12-13):** methods borrowed from public Claude trading/finance skills
  (tradermonty/claude-trading-skills, anthropics/financial-services, trader-skill) and re-implemented in our code —
  no third-party skill is installed. Residual-alpha regression, post-mortem labels, an exposure gate in shadow mode
  (ADR-009: ceiling + drawdown state + PASS/BLOCK pre-trade check, `EXPOSURE_GATE_MODE`), testable thesis claims at
  entry, results notes, discovery Filters 8 (relative strength) / 9 (post-results drift), project skills in `.claude/skills/`.
- **Project skills (WP-031):** `.claude/skills/{portfolio-review,pre-trade-check,trade-postmortem,market-brief}` may
  only run `python scripts/skill_api.py <portfolio|alerts|gate SYM|analyse SYM|postmortem|digest|regime>` (read-only
  CLI over the API: GETs + the dry-run POST /api/analyse; compact JSON) and Read — figures come only from its output.
  Needs `DASHBOARD_API_KEY` in `.env` (and optionally `BI_API_URL`; default the Railway URL).
  `/api/performance/outcomes?resolved_only=true` and newest-first `/api/portfolio/alerts` were added for them.
- **Evidence pack:** `python scripts/build_architect_pack.py` → `docs/architect_pack/CURRENT_STATE.md`
  (`--out PATH` writes elsewhere — the agent team uses `ops/pack/`)
  (runs by pipeline, job-ledger coverage, candidate ledger, every rate with n + 90 % interval).

## Agent team (2026-12-17)

Six Claude Code subagents run and improve the app; the owner approves and merges. Plan:
`docs/agent_team/PLAN.md`; rules every agent follows: `docs/agent_team/CHARTER.md`.
- **Roles** (`.claude/agents/`): `ops` (daily health → incidents), `quant` (weekly memo + testable
  hypotheses), `pm` (triage + WP specs in workplan.yaml format), `ceo` (picks ≤3 WPs/week, owner brief),
  `engineer` (one approved WP → branch → PR, /execute-wp contract), `qa` (no edit tools; QA-PASS/FAIL on the PR).
- **Playbooks** (`.claude/commands/`): `/ops-daily`, `/board-weekly`, `/build-next [WP]`, `/qa-review N`,
  `/ops-request "idea"`. Each checks the kill switch first.
- **State:** private repo `anand62002/bharat-intelligence-ops` (issues: inbox, incidents, memos, briefs, WP specs;
  #1 control — label `agents:paused` stops every run; #2 ops log). The code repo is PUBLIC: holdings/P&L never go there.
  Local scratch `ops/` is git-ignored (`ops/PAUSE` is a second kill switch).
- **Delegation (owner, 2027-01-02):** the main session approves routine WPs and merges their PRs after QA-PASS and green
  CI, with no daily or weekly limit. The owner decides only the major items listed in the charter (production data
  deletion or repair, migrations, decision rules, spend, secrets, the team's own rules).
- `skill_api.py health` (read-only, `/api/system/health`) added for Ops. **The default API URL in
  `skill_api.py` returns Railway's 404 "Application not found" (checked 2026-12-17) and `.env` has no
  `DASHBOARD_API_KEY`** — set `BI_API_URL` and `DASHBOARD_API_KEY` in `.env` before the skills or Ops'
  API checks can work.

## git history (recent)

| Commit | Change |
|---|---|
| (2026-12-16 — alert resolution) | **Nothing ever resolved an alert.** No code set `portfolio_alerts.resolved = true`; 9,850 rows were open (April → December), 99 % of them the portfolio monitor's own 24 h re-fires of the same condition, so the dashboard and `/api/governance/alerts` showed June stop-loss hits. New `scheduler/alert_resolver.py` (19:45 IST job, `tracked_job("alert_resolver")`) — rules in the repo-layout entry. Dry run on production 16 Dec: 9,806 of 9,850 would resolve (SUPERSEDED 9,740 · CONDITION_CLEARED 49 · ESCALATED 14 · HOLDING_CLOSED 2 · EXPIRED 1), 44 stay open. Owner approved on 16 Dec: one `--apply` resolved 9,806 (44 open remain) and the daily job now writes (`ALERT_RESOLVER_APPLY = True`). `tests/test_alert_resolver.py` (fake Supabase). |
| (2026-11-30 — holding danger source) | **CRITICAL DANGER could never fire.** `portfolio_monitor` and the dashboard read `portfolio_holdings.danger_*`, which no code writes (all 25 holdings null in production; zero CRITICAL_DANGER alerts ever); a comment claimed the orchestrator wrote them. Now both read the holding's live HOLDING_REVIEW rec (`scheduler/decision.py::holding_danger`, `review_for_holding`, `live_reviews_by_ticker`); the review's metadata carries the fundamental agent's `danger_level`/`danger_triggers`; thresholds moved to `data/decision_config.py` (`is_critical_danger()`); a dead per-holding rec query in the monitor removed. **Drop threshold lowered 70 → 55 (owner decision):** the fundamental agent's highest estimate is 55 % / 0.82 (`_DANGER_DROP["CRITICAL"]`, ≥3 primary distress triggers), so 70 was unreachable; 55/65 fires on that level and not on WARNING (30/0.55). Dashboard `isCriticalDanger` mirrors it. `tests/test_holding_danger.py` includes fundamental CRITICAL → `decide()` → monitor alert. |
| (2026-11-15 → 11-21 — architecture work packages) | WP-001…WP-024 executed (see the section above and `docs/architecture/STATUS.md`). Bugs found on the way and fixed: synthesis prompt said "Current price: ₹N/A" for every holding and the P7-C <5-year cap never fired (keys no agent emitted — WP-016); warren_bot failures looked valid; save_recs never saved ATR/data-years metadata; target-updater alerts / data-quality alert / sentiment flag wrote non-existent columns (WP-007); tests wrote to the production DB and called live judges (WP-008); `--no-save` discovery dry runs overwrote that day's `discovery_runs`; `portfolio_risk` never logged a run (NaN in its output); fake GIFT Nifty data (now NSE IX). Breeze removed (WP-024). |
| (2026-11-15 — dashboard redesign) | **Editorial Research redesign of the whole dashboard** (`ux-revamp`, merged). Direction picked from a Claude Design canvas with three working prototypes. New `C` palette + serif/sans/mono type + line icons (no emoji) + shared primitives (`EdTag`, `edBtn`, `Icon`, `useNarrow`, `AgentSignals`, `LevelsBar`…). **Discovery, Portfolio Recs, Portfolio, Market rebuilt** as list+detail / table+expand layouts with filters, search, sort, loading/empty/no-match states; Performance, Gov Research, Governance restyled. **Phone shell** (<760px): bottom tab bar + More sheet, ticker row, full-screen ARIA — found by measuring at 375/320px that the ARIA button sat off-screen, the ticker was 0px wide and tabs were 863px wide. Bugs fixed on the way: Recs "My holdings" never matched (symbol suffix + brand aliases); Portfolio's "Add holding" only opened ARIA (now a validated form that averages into existing positions); below-stop holdings read "+28.5% away"; alert prices printed raw floats; GIFT NIFTY "flat" shown as a red ▼; weekend Market tab had no brief (now falls back to the latest); `/api/market/digest` 500 on any parameter (`Optional` not imported in `api/main.py`). Unused `RiskGauge`/`ConfidenceGauge`/`CriticalDangerBanner`/`MarketDigestPanel` removed; `CI=true` build now clean. |
| (2026-11-12 — portfolio pipeline outage) | **The 06:00 portfolio pipeline had never saved a published row** (only SUPPRESSED rows existed; the first published rows landed 2026-11-13). Root cause: production `recommendations` has no `danger_drop_pct` (in db/schema.sql, never migrated) → every published-rec insert in `save_recs_node` failed with PGRST204; only SUPPRESSED rows (separate insert omitting it) landed. Invisible because the orchestrator's `daily_runs` insert also failed (non-existent `agents_run` column) — every daily_runs row was the discovery screener's, errors hard-coded 0. Compounding: `_synthesis_fields()` cut the synthesis to 300 chars for the judges (constraint_awareness/risk_disclosure scored 1 everywhere); Opus 5.5 judges (always thinking) truncated at 500 tokens ("Unterminated string … column 27") so votes were dropped; truncated/failed syntheses silently became the fallback template. Fixes: `_insert_tolerating_schema_drift()` (drops a missing column, retries, records `SCHEMA_DRIFT`); `db/migrations/add_danger_drop_pct_column.sql`; judges see the full synthesis, run at `effort: low`, `JUDGE_MAX_TOKENS` 2000, robust `raw_decode` parse, `JudgeTruncated` named; `CLAUDE_MAX_TOKENS` 16000, max_tokens/refusal raised explicitly, every fallback logged + counted as `SYNTHESIS_FALLBACK`; new `data/run_log.py` — one daily_runs writer tagged by `pipeline`, honest status (OK/WARNING/ALL_SUPPRESSED/NO_OUTPUT) with per-reason counts in `details` (`db/migrations/add_daily_runs_pipeline.sql`; falls back to base columns until applied). Verified: TITAN synthesis + live judges κ 0.161 → 0.519 (QUALIFIED, publishes); live probe insert succeeds with drift reported. |
| (2026-11-12 — architecture review kit) | **Fable architect-review process.** `docs/FABLE_ARCHITECT_REVIEW.md` replaces the stale July `FABLE5_REDESIGN_PROMPT.md`: Stage A evidence pack (`scripts/build_architect_pack.py` → `docs/architect_pack/CURRENT_STATE.md`, generated from code + live DB, aggregates only), Stage B Fable 5.1 review in Claude Code Plan mode → `docs/architecture/{REVIEW,TARGET_ARCHITECTURE,ADR-*}.md` + `workplan.yaml`, Stage C execution via the `/execute-wp WP-NNN` project command (`.claude/commands/execute-wp.md`: branch per WP, tests, acceptance table, PR, never merges/migrates; STATUS in `docs/architecture/STATUS.md`), Stage D monthly re-plan. The pack surfaced an OPEN finding: **every non-discovery recommendation since 2026-09-04 is SUPPRESSED (15 rows total) while `daily_runs` reports success** — root cause not yet investigated. `docs/ARCHITECTURE.md` marked stale. |
| (2026-11-12) | **Paper-portfolio P&L fixed.** `total_pnl_pct` was unrealised P&L / open capital, so it hid every realised loss (+6.41% shown vs −1.76% actual on ₹16.9 L deployed); alpha compared it with the Nifty since the first-ever position. New `compute_pnl_metrics()` used by the snapshot and `GET /api/paper/portfolio` (adds `unrealized_pnl_pct`, `deployed_capital`); alpha is now against the same trades in the Nifty. `scripts/backfill_paper_pnl.py` filled 95 missing `nifty_entry`/`nifty_exit` values and recomputed 179 snapshots (backup in `logs/`). Dashboard panel shows Total P&L (₹ and %) and Open positions separately. |
| (2026-11-11 session) | **Exit logic for real holdings.** (1) **Target extension had never run**: `target_updater` read `warren["intrinsic_value"]`, but warren_bot emits `intrinsic_value_per_share`, so intrinsic was always 0 — 12 holdings past 80% of target, `target_update_count`=0 on all; the steam/protect check and the laggard thin-upside test were dead too. The tests mocked the same wrong key. Fixed via `_intrinsic()` + a contract test. (2) **Stops topped out at +20%** — YATHARTH +81% with a +20% stop; now trails 15% below price above +40%. (3) **Exit marker** per holding on the Portfolio tab (EXIT / BOOK PARTIAL / REVIEW / TRAIL / HOLD, reason on hover, summary counts, rows sorted by urgency). (4) `ae4d0e8` had swept a parallel, in-progress dashboard redesign into the commit with invalid JSX, breaking the Vercel build; `4c279d7` restored the pre-redesign App.jsx plus only the functional changes (verified with a production build). The redesign is being done in a separate chat. |
| (2026-11-10 session — part 2) | **Discovery tab frozen on months-old calls; confidence uncalibrated; scroll broken.** (1) **Staleness, not pagination.** 233 discovery rows were simultaneously "valid" (valid_till = created + 180/270 days; the 10-day cooldown inserted a fresh duplicate every ~12-day screener cycle — INFY ×12, ITC ×7), and `/api/discovery` returned the top 50 by `upside_pct`, so May's +762% SPARC and +234% ITC held every slot and new finds (JIOFIN +26%, GRASIM +21%) never surfaced. `/api/recommendations` had the same top-N-by-upside bug with no date filter at all. Both now return one row per symbol, newest first. (2) **"Confidence" was the fundamental quality score**, and it ran inversely to outcomes: across 231 tracked calls, stated 90%+ beat Nifty 10/25 (median alpha −4.1%); predicted upside >200% beat Nifty 1/11 (median −6.4%); best realised return of all 231 was +64%. New `agents/call_calibration.py` turns the score into the band's historical hit rate (90 independent resolved calls, overall 46.7%; bands 44.9 / 56.3 / 41.2 / 40.3%). CRITICAL now also needs ≥60% calibrated — nothing qualifies today, by design. Upside capped at 100%. (3) **Tenure:** calls are 90 days (the only horizon with outcome data), re-checked daily by new `agents/discovery_rescorer.py` (16:45 IST). Re-confirmations had been rewriting entry/target/stoploss from that day's price, so SWIGGY fell 31% without ever hitting a stop; levels are now anchored to the original call. Applied to production: 233 rows → 81 symbols; 152 SUPERSEDED, 42 ACTIVE, 22 WEAKENED, 13 STOPPED_OUT, 4 TARGET_HIT. (4) **Scroll:** 3px scrollbars were invisible/ungrabbable; the Discovery runs panel nested a 200px scroll box inside a 480px one; five fixed-column tables clipped with `overflow:hidden`. Scrollbars 9px, single scroll area, tables scroll both axes with sticky headers. (5) Paper portfolio finding: all 333 positions are ₹5,000 "Half" — discovery always clears the HALF bar (signal ≥65, upside ≥20) and FULL needs warren_bot DCF MOS; `total_pnl_pct` divides UNREALISED P&L by open capital, so the snapshot shows +5.42% while total P&L is −₹31,899. Sizing redesign pending a decision. |
| (2026-11-10 session) | **Model deprecation sweep + single model registry.** Checked both providers' live deprecation pages. (1) **`gpt-4o-mini` deprecated 2026-10-14, shutdown 2027-01-14** → migrated to `gpt-6-luna` (GPT validation judge + `db/auto_seed_rag.py` classifier). `gpt-6-luna` rejects `max_tokens` (needs `max_completion_tokens`) and any non-default `temperature` — both 400s, verified live. (2) **`claude-haiku-4-5`'s guaranteed-until date (2026-10-15) had passed** → Haiku tier moved to `claude-haiku-5-5`. Haiku 5.5 runs adaptive thinking by default: a `thinking` block arrives first and spends the small max_tokens budgets (40–800), and three raw-HTTP sites (`sentiment.py` ×2, `market_digest.py`) read `content[0]["text"]`, which would have become silently empty. Every Haiku call now passes `HAIKU_THINKING={"type":"disabled"}`, and the raw-HTTP sites scan for the first text block. (3) **Model IDs were in ~10 files** — four hardcoded `claude-haiku-4-5-20251001`, bypassing the env var. New `data/model_config.py` is the only Python file allowed to hold a model ID; `tests/test_model_ids.py` now fails on any literal elsewhere, on any deprecated OpenAI model, on registry defaults that aren't current, on any Haiku call without `HAIKU_THINKING`, and if `aria.js` drifts from the registry. (4) **ARIA's model was chosen by the browser** (`App.jsx` sent `model` in the body and `aria.js` forwarded it verbatim) — `aria.js` now sets `ARIA_MODEL` server-side and overrides whatever the client sends; `App.jsx` reads the first text block via `ariaText()`. (5) **The GPT judge's "falls back to Haiku" was documentation only** — no such code existed; any OpenAI failure just dropped the vote and applied the single-judge kappa penalty. `_call_judge` now re-runs the judge on Haiku on any OpenAI exception (`tests/test_judge_fallback.py`). Every changed call site was verified live against the real APIs (sentiment ×2, digest, warren_bot, ticker normalise, fact-checker, contradiction reconciler, RAG classifier, GPT judge, Haiku fallback judge, ARIA via Node). `claude-sonnet-4-5` (retires 2026-11-30) was already out of live code since 2026-09-10. (6) **Railway pre-deploy check failed** (`scripts/test_synthesis.py`: `'ThinkingBlock' object has no attribute 'text'`) — the script duplicated the orchestrator's synthesis call but read `resp.content[0].text`; Opus 5.5 returns a thinking block first. Now uses `first_text()` + the orchestrator's `_extract_json()`, reports `max_tokens` truncation explicitly, and `tests/test_model_ids.py` fails on any `content[0].text` / `["content"][0]["text"]` read. Verified with a full local run on GAIL: ALL CHECKS PASSED. |
| (2026-08-15 session) | **Outcome tracking unblocked + governance loop closed.** (1) **tz-aware index broke every historical price lookup.** yfinance returns a tz-AWARE index (Asia/Kolkata) for NSE symbols; `_fetch_price_on_date` built tz-naive Timestamps from `rec_date`, so the subtraction raised `TypeError: Cannot subtract tz-naive and tz-aware datetime-like objects` — swallowed by the except clause into a silent `None` **at DEBUG level**. Every `nifty_entry` ever written was therefore NULL, and both `run_outcome_tracking()` and `run_forward_polling()` skip such rows on `if not entry_price or not nifty_entry: continue`. That single field froze the whole Performance tab for ~3 months. Fixed in `agents/outcome_tracker.py` and `agents/paper_portfolio.py` (tz stripped before any date maths); both now log failures at **WARNING**, which immediately exposed a *second* masked bug in paper_portfolio — `index - Timestamp` yields a `TimedeltaIndex` with no `.abs()` in this pandas version, so that lookup also returned None every call. `scripts/backfill_nifty_entry.py` repaired the 148 existing rows (62 NIFTY lookups, one per distinct rec_date). Poller then reported `polled=148 live_updated=148 t30_resolved=119 errors=0`; `outcome_t30` went 148 PENDING → 40 HIT / 66 PARTIAL / 13 MISS / 29 not-yet-due. t+90 correctly still empty (oldest rec 2026-05-18 → first resolution ~2026-08-16). (2) **Governance had a producer with no consumer.** `approve_proposal()` was reachable only from the CLI — no worker job, no API endpoint; `dashboard/api/research.js` wrote a status field under a comment claiming it "triggers Python approve_proposal via note", which nothing watches. 20 proposals and 160 debate entries had accumulated, including one at 8 FOR / 0 AGAINST still `pending`. New `evaluate_auto_approval()` + `auto_approve_proposals()` (supermajority ≥75% FOR, ≤1 AGAINST, ≥5 decisive votes, `cost_impact` in low/none/free/zero, `metadata.requires_paid_data` falsy, 3 PRs/run) wired after the 07:30 scan. Auto-**merge** added on top: `evaluate_auto_merge()` + `auto_merge_approved_prs()`, **unanimous only**, CI fully green, opt-in via `GOVERNANCE_AUTO_MERGE=true`, 2 merges/run. New `github_manager.get_pr_checks()` reads the **check-runs** API (GitHub Actions does not populate the legacy commit-status API, so a combined-status query returns empty and reads as "nothing failed") and treats **zero checks as not-green** so an untested PR fails closed. (3) `get_system_health._ok()` took 2 args but the Daily Pipeline check assigns `check_fn = _ok | _warn` and calls it with a hint — so the health panel crashed **only when the pipeline succeeded**, and the try/except reframed it as "Verify Supabase schema has daily_runs table". `_ok` now accepts an optional action. (4) `scripts/diagnose_performance.py` — verifies the key is `service_role` before reading (an anon key returns 0 rows under RLS and looks identical to an empty database) and reports which of the three failure modes is blocking. 76 new tests. |
| (2026-08-14 session) | **ARIA /analyse "no recommendation" — two root causes, both fixed.** Railway log 2026-08-13 19:35: `[TATASTEEL.NS] synthesis failed: float() argument must be a string or a real number, not 'NoneType'`. (1) **Claude JSON nulls crashed `_build_recommendation()`.** Claude emits explicit nulls for numeric fields that don't apply to the call it made (`"target": null`, `"upside_pct": null` on a HOLD — confirmed live on INFY). The orchestrator read them as `float(synthesis_data.get(key, default))`, and `dict.get(key, default)` does **not** substitute the default when the key exists with a None value → `TypeError`, symbol dropped from the run. New `_num(value, default)` helper in `scheduler/orchestrator.py` coerces None/NaN/inf/unparseable to a default; every numeric read of `synthesis_data` now goes through `_num()` (or `_f()` for the nullable price levels, which must stay None rather than collapse to 0.0). Sites fixed: `_build_recommendation` confidence/risk_score/horizon_days/upside_pct/upside_confidence/danger_drop_pct/danger_confidence, `_apply_consensus_gate`, the two P7-C confidence caps, and the earnings-guard downgrade. Also derives `upside_pct` from `target` vs current price when Claude gives a target but a null upside. (2) **`get_ohlcv()` returned yfinance's partial bar.** yfinance 1.2.x appends a current-session row with Volume but NaN OHLC; `close.iloc[-1]` was therefore NaN, so `DataCompletenessValidator` failed on "Current close price" and the **technical agent returned INSUFFICIENT_DATA for every symbol** (visible in the log as `completeness=88% critical_below_threshold=[Current close price]`). `data/fetchers.py::get_ohlcv` now drops NaN-Close rows once, for all callers — TATASTEEL technical went INSUFFICIENT_DATA → BUY(62), GAIL → STRONG_BUY. Same NaN-bar guard added to `regime_detector._fetch_ohlcv`, `outcome_tracker._price_on_date`, `paper_portfolio._price_on_date` and `target_updater._quick_technicals` (RSI). (3) `POST /api/analyse` now returns the real `state["errors"]` in the NO_RECOMMENDATION response instead of always claiming "suppressed", so a crash is distinguishable from a genuine validation suppression on the dashboard. (4) `db/migrations/allow_suppressed_action.sql` (✅ applied 2026-08-14) — the `recommendations_action_check` constraint rejected `action='SUPPRESSED'` (log 19:14:53, error 23514), so `_log_suppressed_synthesis()` had never persisted a row; migration widens the constraint, and the code now names the migration in its warning. 25 new tests in `tests/test_synthesis_null_fields.py`. Verified end-to-end locally (dry-run pipeline) on TATASTEEL/GAIL/INFY — all three return a full recommendation, `errors=[]`. |
| (2026-08-03 session — part 2) | **Discovery card UX overhaul** (commit `579edfd`): (1) `agents/discovery_screener.py` — `_save_discovery()` now computes and persists `entry_low` (price×0.98), `entry_high` (price×1.01), `target` (price×(1+upside/100)), `stoploss` (ATR floor from technical agent, fallback 15% below price) — was hardcoded None, so all discovery cards showed "—" for entry/target/stop; applied to both INSERT and UPDATE paths. (2) `api/main.py` — `_transform_recommendation()` gains `opportunityTier` field (CRITICAL/STANDARD from headline prefix). (3) `dashboard/src/App.jsx` — `ConfidenceGauge` component (confidence → green arc, replaces `RiskGauge` on discovery cards; riskScore=0 froze all gauges at "0 Low"); `BULL_SIGNALS`/`BEAR_SIGNALS` sets added (fixes 0 bull count — STRONG_BUY, BULLISH_ANALOGUE weren't in old array); `sc()` signal color in deep-dive updated same way; dynamic agent count label in deep-dive ("N-Agent Analysis"); `DiscoveryRecsTable` — new paginated (30/page) consolidated table of all live discovery recs sorted by date desc with entry/target/stoploss; ARIA analyse error now shows friendly NSE ticker hint on 4xx. **Known open issues from screenshots**: (a) Governance "24 symbols 24 errors" daily — likely kappa suppression or synthesis failure for all portfolio symbols; requires Railway logs to confirm root cause. (b) Fundamental agent hallucination rate high (DEGRADING trend) — data gap when screener.in returns 403 may cause agent to produce claims that fact_checker contradicts. Both need Railway log investigation. |
| (2026-08-03 session) | **OPS-2 weekly audit**: full interface/DB audit run — API routes, yfinance patterns, Supabase `.in_()` NULL handling, worker imports, migration-gated column fallbacks all clean; found 2 `_transform_*()` coverage gaps. **Risks/Catalysts wiring**: root cause was that the Discovery-tab deep-dive panel (`dashboard/src/App.jsx` "⚠ Risks"/"🚀 Catalysts") reads `metadata.risks`/`metadata.catalysts` on discovery-sourced recs, but `agents/discovery_screener.py` never wrote those keys — panel was permanently empty for every discovery stock. Fixed with new `_derive_catalysts_and_risks(result: DiscoveryResult)` in `discovery_screener.py`: `catalysts` = `screen_triggers` (already computed); `risks` = one line per agent voting SELL/AVOID (from `result.agent_signals`, no extra calls) + an illiquidity line when `liquidity_tier` is LOW/ILLIQUID. Wired into both the INSERT and UPDATE (re-confirmation) paths of `_save_discovery()`. 7 new tests in `tests/test_discovery_screener.py` (108 total, all passing). Note: `bull_case`/`bear_case` from the synthesis LLM are a separate, already-correct feature (surfaced only through the on-demand `/api/analyse` response, not through saved recs) — left untouched. **CLAUDE.md refresh**: repo layout tree updated with 11 previously-undocumented agent/data modules (`governance_screener.py`, `mgmt_quality.py`, `valuation_scenarios.py`, `regime_detector.py`, `earnings_guard.py`, `options_sentiment.py`, `portfolio_risk.py`, `target_updater.py`, `rec_outcome_seeder.py`, `backtester.py`, `base.py`, `gift_nifty_fetcher.py`, `impact_cost.py`, `scheduler/synthesis_validator.py`); `worker.py` schedule block rewritten to match the actual ~19-job schedule (was still showing the pre-P6/P7 6-job version); discovery screener documented as a standalone 10:30 IST job (not the orchestrator's final pipeline step, which changed with the P6 schedule redesign — `run_discovery_node` is now dead code in `orchestrator.py`); discovery CRITICAL threshold corrected to 40%/75% (was documented as 100%/70%); API endpoint table expanded from 15 to 37 routes; `recommendations`/`portfolio_holdings` schema rows updated with `metadata.risks/catalysts` and P7-A target-tracking columns. |
| (2026-07-22 session) | **ATR-14 stoploss**: `agents/technical.py` now computes `atr_14`, `atr_stoploss` (entry−2×ATR), `atr_stoploss_pct`; synthesis prompt (`prompts/orchestrator_synthesis.txt`) enforces stoploss ≥ ATR floor via `{atr_stoploss}` placeholder; orchestrator injects it from technical agent result. **ARIA /analyse command**: `POST /api/analyse` endpoint — runs full 10-agent pipeline (dry_run=True, no DB write), 180s timeout, returns analysis+agents dict; ARIA detects "analyse SYMBOL" intent → confirm → `<run_analyse>` tag → dashboard calls endpoint and shows result. **Weekly health audit**: `scripts/weekly_audit.py` — 9-check PASS/WARN/FAIL report (kappa, daily_runs, alpha_live, trendlyne, discovery, RAG, agent_performance, forward_poller, outcome_seeder); Sunday 07:45 IST worker job. **Architecture white paper**: `docs/ARCHITECTURE.md` rewritten for business/finance audience — 500-word executive summary + ~200-word elevator pitch per agent. **Fable 5 architect guide**: `docs/FABLE5_REDESIGN_PROMPT.md` updated with Part A structured pain-points prompt. 30 new tests (6 ATR + 14 weekly_audit + 10 on_demand_analyse). LOG_LEVEL=INFO set on Railway worker — kappa now visible at INFO level in Railway logs. |
| (fix macro test) | `tests/test_macro.py`: added `_fetch_india_macro_news` mock to `_mock_analyse_deps` helper — without it, live Google News RSS calls during tests produced a non-zero `news_adj`, breaking `test_score_components_sum` (95 ≠ 100). |
| (data-leakage-audit) | `governance/performance_tracker.py`: `LeakageViolation` + `DataLeakageReport` dataclasses; `_check_technical_temporal_integrity()` (BLOCKING: ohlcv_last_date > signal_ts+1d; WARNING: stale >7d), `_check_fundamental_temporal_integrity()` (WARNING: data_as_of > signal_ts), `_check_rag_temporal_integrity()` (BLOCKING: matched_event.event_date > signal_ts); `audit_data_leakage()` orchestrates all checks. `agents/technical.py`: added `ohlcv_last_date` field. `agents/fundamental.py`: added `data_as_of` field. `scheduler/orchestrator.py`: leakage audit called in `synthesise_node()` pre-consensus-gate, violations stored in `synthesis_data["metadata"]["leakage_violations"]`. 43 tests added. |
| (P6-C/D) | P6-C: `agents/market_digest.py` — Morning/Closing digest via single Haiku call; `db/migrations/create_market_digests.sql`; `GET /api/market/digest`; `MarketDigestPanel` React component (mood colour coding, impact badges, themes, sectors, nifty signal); worker jobs 08:45 IST (MORNING) + 16:20 IST (CLOSING). P6-D: `agents/sentiment.py` upgraded with D-1 BSE announcements (`get_bse_announcements()`), D-2 batch event classifier (Janus-Q: 8 event classes, `_batch_classify_headlines()`), D-3 temporal decay (`_temporal_weight()`, event-specific half-lives 2–48h), D-4 FinBERT ensemble (`_call_finbert_hf()`, 0.6×FinBERT+0.4×Haiku on top-5 headlines). `data/fetchers.py`: `get_bse_announcements()` added. 70 new tests (29 market_digest + 41 sentiment_elite); 4 pre-existing sentiment tests fixed (batch classifier mock + `haiku_calls` count fix). |
| (P6-A/B) | P6-A: `ConfidenceCalibrationChart` — buckets composite_score into 5 tiers, shows expected vs actual hit rate (calibration quality); `TopCallsPanel` — top 5 best/worst calls by t90 alpha. New `/api/performance/calibration` endpoint. P6-B: `BacktestPanel` — TRAIN/TEST/FULL split selector, summary tiles (avg hit rate/alpha/Sharpe/drawdown), per-run monthly table; wires to existing `/api/backtest/summary`. Both panels show proper empty states until data accumulates. |
| (BF-17 sector PE fix) | `_get_sector_pe()` in discovery_screener.py upgraded to three-layer lookup: (1) `compute_rolling_longrun_pe()` from live `sector_pe_snapshots` DB — auto-activates when ≥90 data points accumulated; (2) `SECTOR_LONGRUN_PE` from `sector_valuation.py` (5-yr structural median); (3) `DEFAULT_SECTOR_PE` 22x. Two-static-map architecture documented: `SECTOR_PE_MAP` (fundamental.py) = current-year forward scoring; `SECTOR_LONGRUN_PE` (sector_valuation.py) = structural 5-yr median for regime + discovery. Discovery PE filter (BF-17) uses structural median; fundamental scoring continues to use forward benchmarks. |
| (BF-16 discovery PE + consensus gate) | Filter 2 in discovery pre-screen replaced flat `PE < 50` with sector-relative three-tier logic (Tier A/B/C). Consensus gate added to orchestrator synthesis path + discovery CRITICAL tier (prevents 1-agent BUY promotions). Hallucination false-positive root causes fixed: `fact_check.txt` tolerances now metric-specific (PE ±15%, revenue ±20%, etc.); derived/computed claims (`upside_pct`, `danger_drop_pct`) removed from `_extract_claims()` in `fact_checker.py`. |
| (P5-D/E audit fix) | Interface & DB audit — 3 bugs fixed in `outcome_tracker.py`: (1) removed `progress=False` from `yf.download()` (deprecated yfinance 1.2.x); (2) changed `.in_("outcome_t90", ["PENDING", None])` → `.or_("outcome_t90.eq.PENDING,outcome_t90.is.null")` (Python `None` in `.in_()` generates literal `'None'` string, never matches SQL NULL); (3) all 3 P5-D/E functions now catch PGRST column-not-found errors and fall back gracefully (empty data) instead of HTTP 500 when migration not yet applied. Full audit: 21 dashboard apiFetch() calls verified vs defined routes; all DB column names verified vs code writes; worker imports verified vs exported functions. |
| (P5-D/E) | P5-D: `run_forward_polling()` in outcome_tracker.py — daily 16:30 IST batch live price snapshot (alpha_live/return_live/days_live) + t+30 milestone; `db/migrations/p5d_live_performance_columns.sql`; `job_forward_poller()` in worker.py. P5-E: `/api/performance/live` + `/api/attribution/live` endpoints; `LivePerformancePanel` component in dashboard (open positions table, by-action alpha tiles, avg return/alpha header); `AgentAttributionPanel` upgraded to show live attribution mode before 90d data exists |
| (P5-A/B) | P5-A: `compute_agent_attribution()` + `run_attribution_analysis()` added to `agents/outcome_tracker.py`; `GET /api/attribution/agents` endpoint — per-agent hit rate + avg alpha from resolved recommendation_outcomes. P5-B: `agents/paper_portfolio.py` — auto-follows BUY recs (FULL=₹10k/HALF=₹5k/QUARTER=₹2.5k), SL/target/horizon exits, daily snapshot; `db/migrations/create_paper_portfolio.sql`; worker jobs 07:05/16:15 IST; `GET /api/paper/portfolio` + `GET /api/paper/history` endpoints; PaperPortfolioPanel + AgentAttributionPanel in dashboard; 49 tests |
| (BF-15b) | BF-15b: ScraperAPI SSL cert fix — `session.verify=False` for CONNECT tunnel in Railway container; urllib3 warning suppressed; `test_scraper_connectivity.py` summary fixed (now correctly shows direct✅/proxy✅ separately); OPS-1 reminder added to EXECUTION_PLAN.md |
| (BF-15) | BF-15: Railway IP block fix — `data/proxy_session.py` proxy abstraction; apply_proxy_to_session() wired into screener.in + Trendlyne sessions; SCRAPERAPI_KEY / FIXIE_URL env vars; /api/debug/scraper-health endpoint; scripts/test_scraper_connectivity.py; Trendlyne 405 retry with alt URL patterns |
| (BF-13/14) | BF-13: market pulse dashes — yfinance 1.2.x column format fix (df["Close"][sym]); BF-14: DATA_DEGRADATION status in daily_runs when all symbols suppressed |
| (P5-C) | P5-C: `agents/rec_outcome_seeder.py` — backfill all recs into recommendation_outcomes; `run_seeder(dry_run, resolve_past)`; wired into worker.py at 06:55 IST; 17 tests |
| (DB-10 rewrite) | DB-10 complete rewrite: `_parse_screener_excel()` now parses `Data Sheet` tab (visual sheets use merged cells → all None); extracts years from `datetime` Report Date row, computes OPM% = (PBT+Interest+Depr−OtherIncome)/Sales×100, EPS = NetProfit/AdjustedEquityShares; export triggered via POST to `/user/company/export/{export_id}/` (id from page `formaction`), CSRF from `csrftoken` cookie via `X-CSRFToken` header; 31 tests (all pass); live test: RELIANCE 10yr clean |
| (DB-7/8/9/10) | DB-7: Market tab live news panel (Google News RSS, topic filter); DB-8: Recs tab "My Holdings" filter toggle; DB-9: "What ran today?" ARIA button + daily_run context type; DB-10: `_parse_screener_excel()` scaffold + Excel export wiring in `get_screener_history` |
| (P4-C) | P4-C: Governance numerical grounding — `_numerical_grounding_check` pre-LLM pass; deterministic VERIFIED/CONTRADICTED for PE/ROCE/promoter/RSI/EMA; 40 new tests |
| (P4-B) | P4-B: Symbol cache persistence — already built (`_load_symbol_resolutions` + `_persist_resolution`); marked complete |
| (P4-A) | P4-A: Warren bot commentary grounding — `_validate_commentary` + `_build_grounded_commentary` + JSON-structured Haiku prompt; tone follows signal; 27 new tests (62 total) |
| (P3-C-P5/P6) | P3-C-P5+P6: Promoter/insider signal — data/insider_signal.py shared module; sentiment.py +5/-10 pts; institutional.py +8 pts ACCUMULATING; 67 new tests |
| (P3-C-P2) | P3-C-P2: Earnings calendar enhanced — trendlyne_fetcher.get_upcoming_earnings(); earnings_fetcher.py Trendlyne tier-1.5; worker.py expanded to portfolio+discovery symbols |
| (P3-C-P3) | P3-C-P3: DVM Filter 6 in discovery pre-screen — opt-in via TRENDLYNE_SESSION; 10 tests |
| (P3-C-P1) | P3-C-P1: Trendlyne fundamentals as screener.in tier-2 fallback; data/trendlyne_fetcher.py |
| (P3-A)   | P3-A: Position sizing — agents/position_sizer.py, 4-tier model, wired into orchestrator + discovery + API + dashboard (45 tests) |
| (fix)    | fix: restore FII live data (NSE schema change + brotli encoding) + sentiment news-only fallback |
| (P2-C)   | P2-C: Portfolio concentration alerts — SECTOR_CONCENTRATION + MACRO_CLUSTER (54 tests) |
| (P2-B)   | P2-B: RAG corpus auto-refresh — db/auto_seed_rag.py + worker.py monthly job |
| `414ed30` | docs: add P3-C Comprehensive Trendlyne Integration plan to EXECUTION_PLAN.md |
| `51fa452` | Fix partial sell: ARIA qty field, partial vs full exit logic, backend field-clobber fix |
| `77d5775` | Fix log format string in backfill_embeddings (UUID id, not int) |
| `4472416` | Fix FII stale zeros, add India macro news monitoring, add embedding backfill script |
| `897ea26` | Fix yfinance 1.2.0 breaking changes + discovery screener pre-screen bugs |
| `a7ec99a` | Fix all price refresh failures + ARIA sell action |
| `d6fc799` | Fix symbol resolution for Shakti Pumps, GE Vernova, El Forge |
| `c5b2c4a` | Fix Vercel build + ARIA portfolio update bugs |
| `3f6d68d` | Fix Anthropic judge lazy-init: self-heal when ant_client=None |
| `293d517` | P1-C: Replace Claude Haiku judge with GPT-4o-mini for model diversity |
| Phase 0 | Sector WACC, macro sensitivity, owner earnings capex fix, discovery quality gate + FII filter fix, fallback thresholds |
| `5cb2b76` | Fix portfolio price failures: IHCL→INDHOTEL.NS, BHARATSEAT→BHARATSE.NS, HITACHIENERGYINDIA→POWERINDIA.NS + proactive aliases |

---

## Known Issues (tracked)

| Issue | Severity | File | Status |
|---|---|---|---|
| `warren_bot._log_to_supabase()` notes column issue | LOW | `agents/warren_bot.py` | ✅ Already correct — no issue |
| Options signal is India VIX proxy, not real option chain (NSE blocks server-side) | HIGH | `data/options_fetcher.py` | ✅ Trendlyne F&O is the primary source; Breeze removed 2026-11-21 (WP-024) |
| WACC hardcoded 12% for all stocks | HIGH | `agents/valuation_scenarios.py`, `agents/warren_bot.py` | ✅ Fixed (P0-A) — sector WACC table added |
| Macro score identical for all stocks in same pipeline run | HIGH | `scheduler/orchestrator.py` | ✅ Fixed (P0-B) — `get_sector_adjusted_macro_score()` wired |
| DCF owner earnings uses full capex (not 0.6× maintenance) in `valuation_scenarios.py` | MEDIUM | `agents/valuation_scenarios.py` | ✅ Fixed (P0-D) — `0.6 * capex` |
| Discovery CRITICAL threshold produces false positives from data artefacts | MEDIUM | `agents/discovery_screener.py` | ✅ Fixed (P0-E) — data quality gate + threshold changed to 40%/75% |
| FII filter in discovery pre-screen is index-level, not stock-specific | MEDIUM | `agents/discovery_screener.py` | ✅ Fixed (P0-F) — now uses `institutional_holding_pct ≥ 5%` |
| All 3 synthesis validation judges use Claude variants — correlated sampling | MEDIUM | `scheduler/synthesis_validator.py` | ✅ Fixed (P1-C) — GPT-4o-mini as 3rd judge + Anthropic lazy-init |
| `earnings_calendar` table not yet created | MEDIUM | `agents/earnings_guard.py` | ✅ Migration run + 150 events seeded |
| `fallback_synthesis` thresholds (≥72=BUY) uncalibrated | LOW | `scheduler/orchestrator.py` | ✅ Fixed (P1-D) — now ≥75/58/30 |
| Single data provider (screener.in) — no fallback if blocked | HIGH | `data/fetchers.py` | ✅ Fixed (P2-A) — Trendlyne tier-2 + yfinance tier-3 fallback chain |
| portfolio_monitor HTTP 400 on ALL recommendations queries (danger_trigger/window not in table) | CRITICAL | `scheduler/portfolio_monitor.py` | ✅ Fixed (Step 9) — removed non-existent columns from SELECT |
| `/api/portfolio/risk` returns HTTP 500 — NaN floats not JSON-serialisable | HIGH | `api/main.py` | ✅ Fixed (Step 9) — `_sanitise_floats()` wrapper added |
| `portfolio_risk_snapshots` table missing (PGRST205) | HIGH | `agents/portfolio_risk.py` | ✅ Migration created — run `db/migrations/create_portfolio_risk_snapshots.sql` |
| portfolio_risk uses wrong yf_symbol for IHCL/HITACHIENERGYINDIA/BHARATSEAT | MEDIUM | `agents/portfolio_risk.py` | ✅ Fixed (Step 9) — `_resolve_yf_symbol()` added to `_load_holdings()` |
| `institutional_flows` table stale since April 22 (fii_net=0.0 — NSE API blocked) | HIGH | `agents/institutional.py` | ✅ Fixed (BF-3) — zero rows filtered, NO_DATA returned correctly |
| Discovery screener returning 0 passes (yfinance NaN + wrong field names + threshold 4/5) | CRITICAL | `agents/discovery_screener.py` | ✅ Fixed (BF-2) — .dropna(), fii_holding_pct, threshold=3 |
| All portfolio prices stuck at upload price (yfinance 1.2.0 progress=False removed) | CRITICAL | `api/main.py`, `data/options_fetcher.py`, `agents/backtester.py` | ✅ Fixed (BF-1) — removed progress=False, added .dropna() |
| Macro agent blind to major announcements (PM Modi, budget, geopolitical) | HIGH | `agents/macro.py` | ✅ Fixed (BF-4) — Google News RSS macro monitoring added |
| 98 of 150 historical_events rows missing OpenAI embeddings | MEDIUM | `db/` | ✅ Fixed (BF-5) — all 150/150 now have embeddings |
| ARIA partial sell removes entire position instead of reducing qty | HIGH | `dashboard/src/App.jsx`, `api/main.py` | ✅ Fixed (BF-6) — partial sell support + backend field-clobber fix |
| CRITICAL_DANGER alert read `portfolio_holdings.danger_*`, which nothing writes | HIGH | `scheduler/portfolio_monitor.py`, `api/main.py` | ✅ Fixed 2026-11-30 — reads the live HOLDING_REVIEW; threshold lowered 70 → 55 so the fundamental agent's CRITICAL level (55 % / 82) can trigger it |
| No code resolved `portfolio_alerts` — 9,850 open rows, stale June alerts on the dashboard | MEDIUM | `scheduler/alert_resolver.py` | ✅ 2026-12-16 — backlog cleared with the owner's approval (`--apply`: 9,806 resolved, 44 open); daily job writes (`ALERT_RESOLVER_APPLY = True`) |
| Telegram not configured — STOPLOSS_HIT / CRITICAL alerts not delivered | HIGH | `scheduler/portfolio_monitor.py` | 🔲 Set TELEGRAM_BOT_TOKEN + TELEGRAM_CHAT_ID env vars on Railway |
| `recommendation_outcomes` table empty — no forward tracking | MEDIUM | `agents/outcome_tracker.py` | ✅ P5-C seeded; P5-D live poller fills alpha_live daily at 16:30 IST; `p5d_live_performance_columns.sql` migration ✅ applied 2026-05-20. |
| ICICI Breeze primary IP update | — | — | ✅ Obsolete — Breeze removed 2026-11-21 (WP-024) |
| No portfolio-level concentration alerts (sector overlap, macro cluster) | MEDIUM | `scheduler/portfolio_monitor.py` | ✅ Fixed (P2-C) — SECTOR_CONCENTRATION + MACRO_CLUSTER alerts added |
| No correlation-aware alerts (hidden concentration in same-direction movers) | MEDIUM | `scheduler/portfolio_monitor.py` | ✅ Fixed (P3-B) — CORR_CLUSTER alert: 60-day Pearson r>0.75, ≥2 pairs, 7-day dedup |
| screener.in + Trendlyne blocked from Railway (Errno 101 ENETUNREACHABLE / HTTP 405) | CRITICAL | `data/fetchers.py`, `data/trendlyne_analyst_fetcher.py` | ✅ Fixed BF-15 — `data/proxy_session.py` proxy abstraction built; SCRAPERAPI_KEY / FIXIE_URL env vars; ScraperAPI SSL cert fixed (BF-15b: `session.verify=False` for CONNECT tunnel). Direct connection currently working from Railway IP `152.55.180.59`. Proxy fires automatically if direct is blocked. **⏳ OPS-1: Review 2026-05-18/19 runs, buy ScraperAPI $29/month plan if needed.** |
| Market pulse cards showing "—" (all dashes) — yfinance 1.2.x column format change | HIGH | `api/main.py` `_fetch_prices_sync` | ✅ Fixed BF-13 — removed deprecated group_by/progress params, fixed column access pattern |
| ARIA /analyse returns NO_RECOMMENDATION — `float(None)` on Claude's JSON nulls kills the symbol | CRITICAL | `scheduler/orchestrator.py` | ✅ Fixed 2026-08-14 — `_num()` helper; every `synthesis_data` numeric read is None-safe |
| Technical agent returns INSUFFICIENT_DATA for every symbol — yfinance partial bar has NaN Close | CRITICAL | `data/fetchers.py` `get_ohlcv` | ✅ Fixed 2026-08-14 — NaN-Close rows dropped at the fetcher; same guard added to regime_detector / outcome_tracker / paper_portfolio / target_updater |
| `/api/analyse` reports every failure as "suppressed", hiding real crashes | MEDIUM | `api/main.py` | ✅ Fixed 2026-08-14 — `state["errors"]` surfaced in the NO_RECOMMENDATION response |
| `action='SUPPRESSED'` violates `recommendations_action_check` (23514) — suppressed recs never persisted | MEDIUM | `db/schema.sql`, `scheduler/orchestrator.py` | ✅ Fixed 2026-08-14 — `db/migrations/allow_suppressed_action.sql` applied in Supabase |

---

## Interface & DB Audit Checklist (OPS-2 — run weekly)

> **Recurring maintenance task.** Run every Sunday before market open (or after any major build session). Catches mismatches before they cause silent failures in production. Last full audit: 2026-12-13 (all 6 clean on main `7e5ff18`, re-checked on `2b516e8` after WP-025…027: 32 dashboard routes all defined; no `progress=False` / `.in_(None)`; 37 worker imports resolve; the three P5-D functions in `outcome_tracker.py` fall back on PGRST; transformers cover every written column the dashboard reads. Benign hits: `api/main.py` `_extract` tries `df[sym]["Close"]` only after the 1.2.x form; `recommendations.danger_drop_pct/_confidence` are not in `_transform_recommendation()` by design — holding danger comes via the HOLDING_REVIEW). Previous: 2026-11-30 (5 of 6 clean; `_transform_holding()` dropped `yf_symbol` → fixed, `yfSymbol` now sent. Also found: no code writes `portfolio_holdings.danger_*`, so the CRITICAL DANGER alert could never fire → fixed in `fix/holding-danger-source`: danger is read from the live HOLDING_REVIEW, threshold 55/65 in `data/decision_config.py`). Previous: 2026-11-10 (5 of 6 clean; the one gap — `_transform_research()` dropping every `research_proposals.metadata` field (authors, venue, published, expected_improvement, file_to_change, implementation_effort_hours, requires_paid_data, relevance_reason) — fixed same day: passed through as camelCase, rendered in the Governance research detail panel, covered by `tests/test_transform_research.py`). Follow-up: the `tag`/`type` placeholders ("Research"/"whitepaper" on every card) replaced by `governance/proposal_tags.py`; first dashboard tests added (`dashboard/src/App.test.jsx`, run with `cd dashboard && CI=true npx react-scripts test --watchAll=false`), which caught a `DiscoveryRecsTable` crash on recs without `createdAt` (offline/mock mode white-screened the app) — fixed. Previous audit: 2026-08-03 (all 6 checks clean — API routes, yfinance patterns, Supabase NULL handling, worker imports, migration fallbacks; found 2 `_transform_*()` coverage gaps, 1 fixed same session — see 2026-08-03 session in git history). Previous audit: 2026-05-20 (found 3 bugs — see P5-D/E audit fix in git history).

### What to check

| Area | Check | Common failure patterns |
|---|---|---|
| **API routes vs dashboard** | Every `apiFetch("/api/...")` in `App.jsx` must match a `@app.get/post(...)` in `api/main.py` | Route renamed in backend but not frontend (silent 404) |
| **DB column names** | Every `.update({...})` / `.insert({...})` key in Python code must match actual Supabase column | Migration added column but code still writes old name; or vice versa |
| **Worker imports** | Every `from agents.X import Y` in `worker.py` must be a real exported function | Function renamed/moved; worker silently skips job |
| **yfinance API** | No `progress=False` in `yf.download()` calls (deprecated yfinance 1.2.x → TypeError) | Added in new code without checking yfinance version compatibility |
| **Supabase NULL in `.in_()`** | Never pass Python `None` inside `.in_()` list → generates `'None'` string, never matches SQL NULL | Use `.or_("col.eq.VALUE,col.is.null")` pattern instead |
| **Migration-gated columns** | Any SELECT/UPDATE referencing a column from a new migration must catch `PGRST` errors and fall back gracefully | New migration not yet applied on prod → HTTP 500 instead of empty data |
| **Field name casing** | Backend DB fields are `snake_case`; React dashboard expects `camelCase`. Verify `_transform_*()` functions in `api/main.py` cover all new fields | New DB column added but not included in transformer → `undefined` in dashboard |

### How to run

```powershell
# 1. Grep all apiFetch calls in dashboard vs all route definitions in API
grep -n "apiFetch(" dashboard/src/App.jsx | grep -oP '"/api/[^"]+' | sort > /tmp/dashboard_routes.txt
grep -n "@app\.(get|post|put|delete)" api/main.py | grep -oP '"/api/[^"]+' | sort > /tmp/api_routes.txt
diff /tmp/dashboard_routes.txt /tmp/api_routes.txt

# 2. Check for progress=False in yf.download calls
grep -rn "progress=False" agents/ data/ api/ scheduler/

# 3. Check for Python None in .in_() Supabase calls
grep -rn "\.in_(" agents/ scheduler/ api/ | grep "None"

# 4. Check worker imports compile cleanly (catches missing/renamed functions)
python -c "import worker; print('worker.py imports OK')"

# 5. Check outcome_tracker migration status
python -c "from agents.outcome_tracker import get_live_performance_summary; r=get_live_performance_summary(); print('has_live_data:', r.get('has_live_data')); print('migration needed:', not r.get('has_live_data') and r.get('total_open',0)==0)"
```

### Known gotchas (recorded from past bugs)

- **yfinance MultiIndex** (1.2.x): use `df.xs("Close", axis=1, level=0)` or `df["Close"][sym]` — NOT `df[sym]["Close"]`
- **Supabase `.in_()` with None**: generates `IN ('PENDING', 'None')` — SQL NULL rows never matched. Always use `.or_()` filter string
- **`_transform_*()`** in `api/main.py`: adding a new DB column without adding it to the transformer means React gets `undefined` silently
- **P5-D live columns**: migration `db/migrations/p5d_live_performance_columns.sql` ✅ applied in Supabase (2026-05-20). `get_live_performance_summary()` now returns live data.

---

## Phase 0 — What changed (affects every production run from here)

### `agents/valuation_scenarios.py`
- **P0-D**: Owner earnings now uses `PAT + Dep - 0.6 × Capex` (was full capex). Aligns with warren_bot methodology.
- **P0-A**: `_SECTOR_WACC` dict added (FMCG 10% → Aviation 15%). `_get_sector_wacc(sector)` called in `_extract_base_params()`. Sector inferred from `raw.get("sector")`.

### `agents/warren_bot.py`
- **P0-A**: `_SECTOR_DISCOUNT_RATES` dict + `_get_sector_discount_rate(sector)` added. `_dcf_valuation()` now accepts optional `discount_rate` param. `analyse()` passes sector WACC from yfinance `info["sector"]`.
- **P0-C**: Already correct — `_log_to_supabase()` only inserts `agent_name` + `audit_date`. No change needed.

### `agents/macro.py`
- **P0-B**: `get_sector_adjusted_macro_score(macro_result, sector)` added at bottom of file. Adjusts macro score ±8 pts based on sector's specific macro outlook (IT benefits from weak INR, Oil&Gas penalised). Returns `sector_adjusted=True` flag to prevent double-adjustment.
- **BF-4**: `_fetch_india_macro_news()` + `_score_macro_news()` added. Fetches Google News RSS for 4 India macro query terms every run (no API key needed). Keyword-matches positive/negative macro shocks (±10 score adjustment). `analyse()` now outputs `macro_news_signal`, `macro_news_events` at top level + `detail.macro_news` sub-dict.

### `scheduler/orchestrator.py`
- **P0-B**: `_run_agents_for_symbol()` now calls `get_sector_adjusted_macro_score()` after Phase 1 gives the fundamental sector, replacing the identical market-wide macro result with a stock-specific one.
- **P1-D**: `_fallback_synthesis()` thresholds tightened: `≥75=BUY, ≥58=HOLD, ≤30=AVOID` (was 72/55/35).

### `agents/discovery_screener.py`
- **P0-F**: `prescreen()` Filter 3 replaced: was `_fii_net_buying()` (market-wide aggregate, same value for all 200 stocks) → now `institutional_holding_pct ≥ 5%` from screener data (stock-specific). Threshold simplified to 4-of-5 (no more relaxed 3-of-4 path since FII is no longer needed).
- **P0-E**: CRITICAL tier threshold changed from `upside ≥ 100% / conf ≥ 70%` to `upside ≥ 40% / conf ≥ 75% / data_quality != ESTIMATED`. Old 100% threshold fired almost exclusively on screener artefacts. New threshold is achievable for genuinely undervalued stocks and a meaningful step above STANDARD (20%/65%).
- **P0-B**: `_run_all_agents()` now applies `get_sector_adjusted_macro_score()` after the fundamental agent returns the sector.

---

## Execution Roadmap

Full investment-grade improvement plan: see **`EXECUTION_PLAN.md`** in project root.

> **Standing rule:** After every build session, update BOTH `CLAUDE.md` (technical state) AND `EXECUTION_PLAN.md` (visual progress tracker — mark items ✅ with date, update progress count).

**Phase summary:**
- **Pre-work** ✅: Run `create_earnings_calendar.sql` migration + seed 150 RAG events
- **Step 9** ✅: Analyse Railway + Vercel logs before coding
- **Phase 0 (P0)** ✅: Zero-cost code fixes — WACC, macro sensitivity, DCF fix, discovery thresholds
- **Phase 1 (P1)** ✅: Historical backtest framework, options paid feed, GPT-4o 3rd judge, score calibration
- **Bug Fix Session** ✅: yfinance 1.2.0 fix, discovery screener 0-pass bugs, FII stale zeros, macro news, embeddings, partial sell, symbol aliases
- **Phase 2 (P2)** ✅: P2-A (yfinance fallback), P2-B (RAG auto-refresh), P2-C (concentration alerts), P2-D (superseded by P3-C)
- **Phase 3 (P3)** ✅: P3-A ✅ (position sizing), P3-B ✅ (correlation alerts), P3-C ✅ (Trendlyne — all pillars: P1 fundamentals fallback, P2 earnings calendar, P3 DVM filter, P5 insider sentiment, P6 insider institutional)
- **Phase 4 (P4)** ✅ COMPLETE (except P4-D): P4-A commentary grounding ✅; P4-B symbol cache persistence ✅ (was already built); P4-C governance numerical grounding ✅; P4-D Angel One options ⬜ (lowest priority, needs TOTP secret)
- **Dashboard items (DB-6→DB-10)** ✅ ALL DONE: DB-6 PerformanceTab (was already built); DB-7 live news panel; DB-8 holdings filter; DB-9 "What ran today?" ARIA button; DB-10 Excel export fallback
- **Phase 5 (P5)** ✅ ALL DONE: P5-A (outcome tracker + attribution) ✅; P5-B (paper portfolio) ✅; P5-C (outcome seeder) ✅; P5-D (forward poller — batch live prices 16:30 IST, alpha_live/return_live/days_live, t+30 milestone) ✅; P5-E (live attribution dashboard — LivePerformancePanel + upgraded AgentAttributionPanel) ✅. Migration `db/migrations/p5d_live_performance_columns.sql` ✅ applied in Supabase.
- **Phase 6 (P6)**: P6-A ✅ (confidence calibration + top/worst calls in PerformanceTab); P6-B ✅ (backtest panel — TRAIN/TEST/FULL split selector, monthly runs table); P6-C ✅ (morning/closing digest — `agents/market_digest.py`, worker 08:45/16:20 IST, `GET /api/market/digest`, `MarketDigestPanel` component, `market_digests` table); P6-D ✅ D-1/D-2/D-3/D-4 (BSE feeds, batch event classifier, temporal decay, FinBERT ensemble in `agents/sentiment.py`)
- **OPS-2** 🔄 Recurring: Weekly interface + DB audit every Sunday — routes vs dashboard, column names vs code, worker imports, yfinance/Supabase API patterns
- **Session 2026-07-22** ✅: ATR-14 stoploss (technical.py + synthesis prompt constraint); ARIA /analyse on-demand command (POST /api/analyse); weekly health audit (scripts/weekly_audit.py + Sunday 07:45 IST worker job); ARCHITECTURE.md white paper rewrite; FABLE5 architect guide; 30 new tests. LOG_LEVEL=INFO set on Railway worker. KAPPA_SUPPRESS lowered to 0.30 (prior session). Alpha_live backfill for forward poller entry_price fix (prior session).
- **Phase 7 (P7)** ⬜ PENDING (awaits Fable 5 API access): P7-A (Fable 5 synthesis); P7-B (Fable 5 lead judge); P7-C (Data Density Firewall); P7-D (Signal Independence — ATR stoploss done, promote technical entry levels); P7-E (Adversarial debate); P7-F (Partial data alerting). See `EXECUTION_PLAN.md` for full spec.

**Estimated additional monthly cost at full build:** ₹1,039–3,498/month (Quantsapp options feed + Trendlyne fundamentals backup + OpenAI GPT judge, gpt-6-luna)
