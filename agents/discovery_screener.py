"""
agents/discovery_screener.py — Proactive Discovery Screener
============================================================
Scans the NIFTY 500 universe daily for NEW opportunities that are NOT
already in the user's portfolio, runs all 7 analysis agents on pre-screened
candidates, and saves ranked discovery ideas to Supabase.

Entry point:
    run_discovery(max_candidates=15) -> list[DiscoveryResult]

Pre-screen filters (stock passes if it meets 4+ of 5):
    1. RSI between 40 and 65  (not overbought, not deeply oversold)
    2. PE vs sector peers: ≤ sector_median (undervalued), ≤ sector×1.2 (fair),
       or ≤ sector×2.0 with revenue_growth>30% (growth premium). Hard cap: PE>80 fails.
    3. Institutional holding ≥ 5%  (smart money present in this stock)
    4. Revenue growth YoY > 15%
    5. Price above 200-day EMA

Opportunity tiers:
    CRITICAL  — upside_pct >= 40 AND upside_confidence >= 75 AND data_quality != ESTIMATED
    STANDARD  — upside_pct >= 20 AND confidence >= 65
"""

import hashlib
import logging
import math
import os
import random
import sys
import time
from dataclasses import dataclass, field, asdict, replace as _dc_replace
from datetime import date, datetime, timedelta
from typing import Optional

import numpy as np

from dotenv import load_dotenv

load_dotenv()

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

from data.fetchers import get_ohlcv, get_nse_fii_dii, get_screener_data  # noqa: E402
from data import run_cache as _run_cache  # noqa: E402  — P7-H
from data import candidate_ledger  # noqa: E402  — WP-013 (ADR-002)
from data import decision_config as _decision_cfg  # noqa: E402  — WP-027 (BASE position for the gate)
from agents.base import DataCompletenessValidator  # noqa: E402
from agents.call_calibration import CALL_HORIZON_DAYS  # noqa: E402

log = logging.getLogger(__name__)
AGENT_NAME = "discovery_screener"
_dcv = DataCompletenessValidator()

# ──────────────────────────────────────────────────────────────────────────────
# Thresholds
# ──────────────────────────────────────────────────────────────────────────────
_RSI_LOW            = 40.0
_RSI_HIGH           = 65.0

# PE valuation filter — sector-relative thresholds (Filter 2)
# ─────────────────────────────────────────────────────────────
# _PE_ABSOLUTE_CAP    : hard ceiling — no stock above this passes, regardless of sector
#                       (prevents pathologically overvalued stocks even in high-PE sectors)
# _PE_SECTOR_RATIO_OK : up to this multiple of sector median PE is "fair value" (passes)
#                       e.g. FMCG sector PE 48x × 1.2 = 57.6x still passes
#                       e.g. Metals sector PE 12x × 1.2 = 14.4x is the fair-value ceiling
# _PE_SECTOR_RATIO_GROWTH: growth override ceiling — high-growth stocks can justify up to
#                       2x their sector PE median (still capped by _PE_ABSOLUTE_CAP)
# _GROWTH_PE_OVERRIDE : minimum revenue growth % to trigger the growth premium allowance
_PE_ABSOLUTE_CAP         = 80.0   # absolute hard stop (no stock passes above this)
_PE_SECTOR_RATIO_OK      = 1.2    # ≤ 1.2x sector median = fair value → passes
_PE_SECTOR_RATIO_GROWTH  = 2.0    # ≤ 2x sector median if growth > _GROWTH_PE_OVERRIDE
_GROWTH_PE_OVERRIDE      = 30.0   # revenue growth % that unlocks growth premium allowance
_REVENUE_GROWTH_MIN      = 15.0   # YoY %
_MIN_PRESCREEN_PASS        = 3   # must pass this many of 5 filters
                                 # (revenue_growth is frequently None from screener.in,
                                 #  making effective ceiling 4 available filters — 3/4 pass rate)
_MIN_PRESCREEN_PASS_NO_FII = 2   # legacy constant (kept for backward compat)

_CRITICAL_UPSIDE    = 40.0   # ≥40% upside — achievable for real opportunities, not data artefacts
_CRITICAL_CONF      = 75.0   # ≥75% confidence — tighter bar than STANDARD to ensure conviction
_STANDARD_UPSIDE    = 20.0
_STANDARD_CONF      = 65.0
# The thresholds above gate on the RAW signal score (`upside_confidence` on
# DiscoveryResult) — that score is good at ranking candidates. What is stored and
# shown as `confidence` is the calibrated historical hit rate for the score's
# band (agents/call_calibration.py), because the raw score is not a probability:
# across 231 tracked calls, stated 90%+ "confidence" beat Nifty only 40% of the time.

# CRITICAL additionally needs the calibrated hit rate to clear this bar. Until the
# track record supports it, nothing is labelled CRITICAL — the old banner
# promised "high conviction" on calls whose band beat Nifty ~40% of the time.
_CRITICAL_CALIBRATED_MIN = 60.0

# Valuation gap (sector-PE re-rating) above this is stored but not used as the
# call's upside: calls with a >200% gap beat Nifty 1/11 times (median −6.4%), and
# gaps that large are usually a structural discount (conglomerate, PSU) or a data
# artefact (e.g. 2,509% "revenue growth"), not a near-term re-rating.
_UPSIDE_CAP = 100.0
# NOTE: CRITICAL also requires data_quality != "ESTIMATED" (enforced in run_discovery classify block).
# Rationale: old threshold of 100% upside fired almost exclusively on screener data artefacts for
# illiquid small-caps. 40%/75% distinguishes meaningfully from STANDARD (20%/65%) while remaining
# achievable for genuinely undervalued mid/large-cap stocks on NSE.

_INTER_STOCK_DELAY  = 0.5    # seconds between yfinance calls to avoid rate-limiting

# ──────────────────────────────────────────────────────────────────────────────
# Universe rotation constants
# ──────────────────────────────────────────────────────────────────────────────
# Each daily run processes a deterministic slice of the full NSE universe so
# every stock is visited at least once per month.
#
# Coverage maths (full NSE EQ universe ≈ 1 700 symbols):
#   1 700 ÷ 200 per day = 9-day full cycle  →  ~3× coverage per month
#   Max-prescreen of 200 is the number of symbols passed through the fast
#   pre-screen filters; up to max_candidates (default 25) that pass are then
#   given the expensive 7-agent deep analysis.

_EPOCH                  = date(2025, 1, 1)        # day-number epoch for slice rotation
_UNIVERSE_SHUFFLE_SEED  = 0x6272617274            # "bhrat" — stable per-corpus shuffle
_MAX_CANDIDATES_DEFAULT = 25                      # symbols given full 7-agent analysis
_MAX_PRESCREEN_DEFAULT  = 200                     # symbols pre-screened per daily run

# ──────────────────────────────────────────────────────────────────────────────
# NIFTY 500 Universe
# ──────────────────────────────────────────────────────────────────────────────
# Representative 100-symbol liquid subset used as default.
# NSE publishes the full 500 at:
#   https://www.niftyindices.com/IndexConstituents/ind_nifty500list.csv
# Call fetch_nifty500_symbols() to download the live list.

NIFTY500_SYMBOLS: list[str] = [
    # ── NIFTY 50 — large-cap anchors ─────────────────────────────────────────
    "RELIANCE.NS","TCS.NS","HDFCBANK.NS","INFY.NS","ICICIBANK.NS",
    "HINDUNILVR.NS","KOTAKBANK.NS","SBIN.NS","BHARTIARTL.NS","ITC.NS",
    "AXISBANK.NS","LT.NS","ASIANPAINT.NS","MARUTI.NS","NESTLEIND.NS",
    "TITAN.NS","BAJFINANCE.NS","SUNPHARMA.NS","WIPRO.NS","HCLTECH.NS",
    "ULTRACEMCO.NS","NTPC.NS","ONGC.NS","POWERGRID.NS","COALINDIA.NS",
    "TECHM.NS","BAJAJFINSV.NS","DIVISLAB.NS","GRASIM.NS","HINDALCO.NS",
    "JSWSTEEL.NS","CIPLA.NS","DRREDDY.NS","APOLLOHOSP.NS","BPCL.NS",
    "TATASTEEL.NS","INDUSINDBK.NS","TATACONSUM.NS","BRITANNIA.NS","EICHERMOT.NS",
    "HEROMOTOCO.NS","ADANIPORTS.NS","SBILIFE.NS","HDFCLIFE.NS","ICICIPRULI.NS",
    "PIDILITIND.NS","DABUR.NS","SIEMENS.NS","ABB.NS","HAVELLS.NS",
    # ── IT & Technology ───────────────────────────────────────────────────────
    "LTIM.NS","MPHASIS.NS","COFORGE.NS","LTTS.NS","PERSISTENT.NS",
    "OFSS.NS","KPITTECH.NS","TATAELXSI.NS","CYIENT.NS",
    # ── Banking & Finance ─────────────────────────────────────────────────────
    "BANKBARODA.NS","PNB.NS","CANBK.NS","FEDERALBNK.NS","IDFCFIRSTB.NS",
    "AUBANK.NS","RBLBANK.NS","BANDHANBNK.NS","KARURVYSYA.NS","CSBBANK.NS",
    "CHOLAFIN.NS","MUTHOOTFIN.NS","MANAPPURAM.NS","BAJAJHLDNG.NS","M&MFIN.NS",
    "SHRIRAMFIN.NS","LICHSGFIN.NS","CANFINHOME.NS","AAVAS.NS","HOMEFIRST.NS",
    "CAMS.NS","CDSL.NS","BSE.NS","MCX.NS","IEX.NS","ANGELONE.NS",
    # ── Pharma & Healthcare ───────────────────────────────────────────────────
    "AUROPHARMA.NS","LUPIN.NS","BIOCON.NS","TORNTPHARM.NS","ALKEM.NS",
    "LAURUSLABS.NS","GRANULES.NS","NATCOPHARM.NS","IPCALAB.NS","AJANTPHARM.NS",
    "GLAND.NS","LALPATHLAB.NS","METROPOLIS.NS","SYNGENE.NS","ERIS.NS",
    # ── Auto & Auto-Ancillaries ───────────────────────────────────────────────
    "ESCORTS.NS","ASHOKLEY.NS","TVSMOTOR.NS","BALKRISIND.NS","MRF.NS",
    "BHARATFORG.NS","BOSCHLTD.NS","MOTHERSON.NS","APOLLOTYRE.NS","CEATLTD.NS",
    "ENDURANCE.NS","SUPRAJIT.NS","CRAFTSMAN.NS","SONACOMS.NS",
    # ── Realty ────────────────────────────────────────────────────────────────
    "DLF.NS","GODREJPROP.NS","PRESTIGE.NS","OBEROIRLTY.NS","PHOENIXLTD.NS",
    "BRIGADE.NS","SOBHA.NS","LODHA.NS","SUNTECK.NS",
    # ── Consumer & Retail ────────────────────────────────────────────────────
    "CROMPTON.NS","POLYCAB.NS","KANSAINER.NS","BERGEPAINT.NS","INDIGO.NS",
    "IRCTC.NS","CONCOR.NS","ETERNAL.NS","NYKAA.NS","POLICYBZR.NS",
    "DMART.NS","TRENT.NS","ABFRL.NS","BATAINDIA.NS","VMART.NS",
    "SHOPERSTOP.NS","JUBLFOOD.NS","WESTLIFE.NS","DEVYANI.NS","SAPPHIRE.NS",
    "VGUARD.NS","BLUESTARCO.NS","VOLTAS.NS","SYMPHONY.NS","RAJESHEXPO.NS",
    # ── Cement ────────────────────────────────────────────────────────────────
    "JKCEMENT.NS","RAMCOCEM.NS","SHREECEM.NS","AMBUJACEM.NS","ACC.NS",
    "DALBHARAT.NS","HEIDELBERG.NS","BIRLACORP.NS",
    # ── FMCG & Consumer Staples ───────────────────────────────────────────────
    "GODREJCP.NS","EMAMILTD.NS","JYOTHYLAB.NS","MARICO.NS","COLPAL.NS",
    "VBL.NS",
    # ── Power & Utilities ─────────────────────────────────────────────────────
    "TATAPOWER.NS","TORNTPOWER.NS","CESC.NS","JSWENERGY.NS","ADANIGREEN.NS",
    "RECLTD.NS","PFC.NS","IRFC.NS","NHPC.NS","SJVN.NS","HUDCO.NS",
    # ── Metals & Mining ───────────────────────────────────────────────────────
    "SAIL.NS","NATIONALUM.NS","VEDL.NS","HINDZINC.NS","MOIL.NS",
    "APLAPOLLO.NS","RATNAMANI.NS","WELSPUNLIV.NS","GPIL.NS","JINDALSAW.NS",
    # ── Chemicals & Specialty ────────────────────────────────────────────────
    "DEEPAKNITR.NS","AARTIIND.NS","NAVINFLUOR.NS","SRF.NS","PIIND.NS",
    "VINATIORG.NS","FINEORG.NS","ALKYLAMINE.NS","ROSSARI.NS","ANUPAMRAS.NS",
    # ── Fertilizers & Agro ────────────────────────────────────────────────────
    "CHAMBLFERT.NS","COROMANDEL.NS","GSFC.NS","GNFC.NS","RCF.NS",
    # ── Infrastructure & Capital Goods ───────────────────────────────────────
    "SUPREMEIND.NS","PRINCEPIPE.NS","FINOLEXCAB.NS","KEI.NS","ASTRAZEN.NS",
    "NCC.NS","KEC.NS","KALPATARU.NS","ENGINERSIN.NS","TITAGARH.NS",
    # ── Hospitality & QSR ────────────────────────────────────────────────────
    "BARBEQUE-N.NS","INDHOTEL.NS","LEMONTREE.NS","CHALET.NS",
]

# De-duplicate, exclude bad symbols, and resolve known corrections
from data.symbol_map import clean_symbol_list  # noqa: E402
NIFTY500_SYMBOLS = clean_symbol_list(NIFTY500_SYMBOLS)


def fetch_nifty500_symbols() -> list[str]:
    """
    Download the live NIFTY 500 constituent list from NSE.
    Falls back to the hardcoded NIFTY500_SYMBOLS on any failure.
    """
    try:
        import urllib.request
        url = (
            "https://www.niftyindices.com/IndexConstituents/ind_nifty500list.csv"
        )
        req = urllib.request.Request(
            url,
            headers={"User-Agent": "BharatIntelligence/1.0"},
        )
        with urllib.request.urlopen(req, timeout=15) as resp:
            lines = resp.read().decode("utf-8", errors="replace").splitlines()
        symbols = []
        for line in lines[1:]:          # skip header
            parts = line.split(",")
            if len(parts) >= 3:
                sym = parts[2].strip()  # "Symbol" is column 3
                if sym:
                    symbols.append(sym + ".NS")
        if len(symbols) >= 200:
            log.info("Fetched %d NIFTY 500 symbols from NSE", len(symbols))
            return clean_symbol_list(symbols)   # resolve + deduplicate
    except Exception as exc:
        log.warning("NSE NIFTY500 fetch failed, using hardcoded list: %s", exc)
    return list(NIFTY500_SYMBOLS)


def fetch_all_nse_equity_symbols() -> list[str]:
    """
    Download the full NSE main-board equity master file (EQUITY_L.csv) and
    return all EQ-series tickers as 'SYMBOL.NS' strings (~1 700 symbols).

    NSE publishes this file publicly at:
        https://nsearchives.nseindia.com/content/equities/EQUITY_L.csv

    CSV columns (no quoting): SYMBOL, NAME OF COMPANY, SERIES, DATE OF LISTING,
        PAID UP VALUE, MARKET LOT, ISIN NUMBER, FACE VALUE

    Falls back to ``fetch_nifty500_symbols()`` on any network / parse error so
    the pipeline never halts due to an unreachable NSE endpoint.
    """
    try:
        import urllib.request
        url = "https://nsearchives.nseindia.com/content/equities/EQUITY_L.csv"
        req = urllib.request.Request(
            url,
            headers={
                "User-Agent": "Mozilla/5.0 (BharatIntelligence/1.0)",
                "Accept": "text/csv,*/*",
            },
        )
        with urllib.request.urlopen(req, timeout=20) as resp:
            raw = resp.read().decode("utf-8", errors="replace")

        symbols: list[str] = []
        for line in raw.splitlines()[1:]:       # skip header row
            parts = line.split(",")
            if len(parts) < 3:
                continue
            sym    = parts[0].strip()
            series = parts[2].strip().upper()
            if sym and series == "EQ":          # main-board equity only
                symbols.append(sym + ".NS")

        if len(symbols) >= 500:                 # sanity: expect 1000+
            log.info(
                "fetch_all_nse_equity_symbols: %d EQ symbols from EQUITY_L.csv",
                len(symbols),
            )
            return clean_symbol_list(symbols)

        log.warning(
            "fetch_all_nse_equity_symbols: only %d symbols parsed — too few, "
            "falling back to NIFTY 500",
            len(symbols),
        )
    except Exception as exc:
        log.warning("fetch_all_nse_equity_symbols failed: %s — falling back to NIFTY 500", exc)

    return fetch_nifty500_symbols()


# ──────────────────────────────────────────────────────────────────────────────
# DiscoveryResult dataclass
# ──────────────────────────────────────────────────────────────────────────────

@dataclass
class DiscoveryResult:
    symbol:              str
    opportunity_tier:    str           # "CRITICAL" | "STANDARD"
    upside_pct:          float
    upside_confidence:   float         # 0–100
    upside_basis:        str           # 3-sentence explanation
    upside_horizon:      str           # e.g. "3–6 months"
    screen_triggers:     list[str]     # which pre-screen filters fired
    agent_signals:       dict          # per-agent signal + score
    composite_score:     float         # weighted average of all agent scores
    current_price:       Optional[float]
    sector:              str
    liquidity_tier:      Optional[str] = None   # HIGH | MEDIUM | LOW | ILLIQUID | UNKNOWN
    impact_cost_pct:     Optional[float] = None
    forward_pe:          Optional[float] = None
    peg_ratio_fwd:       Optional[float] = None
    eps_growth_pct:      Optional[float] = None
    valuation_gap_pct:   Optional[float] = None   # raw gap before _UPSIDE_CAP
    saved_rec_id:        Optional[str] = None   # Supabase recommendations.id
    sizing:              Optional[dict] = None  # WP-019: size_from_probability() result
    exposure_gate:       Optional[dict] = None  # WP-027: pre-trade verdict (shadow — changes nothing)
    thesis_claims:       Optional[list] = None  # WP-028: entry thesis; saved on INSERT only
    discovered_at:       str = field(
        default_factory=lambda: datetime.utcnow().isoformat()
    )

    def to_dict(self) -> dict:
        return asdict(self)


class DiscoveryList(list):
    """run_discovery()'s result: a plain list of DiscoveryResult, plus the number
    of candidate-ledger rows written this run (WP-013) for the job ledger."""
    ledger_rows: int = 0


# ──────────────────────────────────────────────────────────────────────────────
# Pre-screen helpers (fast — yfinance + screener only, no LLM calls)
# ──────────────────────────────────────────────────────────────────────────────

def _ema(series, span: int):
    """Exponential moving average via pandas ewm."""
    return series.ewm(span=span, adjust=False).mean()


def _rsi(close, period: int = 14) -> Optional[float]:
    """Return latest RSI value or None if insufficient data."""
    if len(close) < period + 5:
        return None
    delta = close.diff()
    gain  = delta.clip(lower=0)
    loss  = (-delta).clip(lower=0)
    avg_gain = gain.ewm(com=period - 1, min_periods=period).mean()
    avg_loss = loss.ewm(com=period - 1, min_periods=period).mean()
    # When avg_loss == 0 all moves were gains → RSI = 100
    rs = avg_gain / avg_loss.where(avg_loss != 0, float("nan"))
    rsi_series = rs.where(avg_loss == 0, 100 - (100 / (1 + rs)))
    rsi_series = rsi_series.where(avg_loss != 0, 100.0)
    val = rsi_series.iloc[-1]
    if val != val:    # NaN guard
        return None
    return float(val)


def _price_above_ema200(close) -> bool:
    """True if latest close is above 200-day EMA."""
    if len(close) < 50:
        return False
    ema200 = _ema(close, 200)
    return float(close.iloc[-1]) > float(ema200.iloc[-1])


def _fii_net_buying(fii_data: Optional[dict]) -> Optional[bool]:
    """
    Returns:
        True  — FII data available and shows net buying  (positive net flow)
        False — FII data available but net selling / neutral
        None  — FII data unavailable (NSE API blocked / network error)

    Returning None lets the caller distinguish "not buying" from "we don't know",
    so the pre-screen threshold can be relaxed appropriately.

    NOTE: This function is kept for compatibility but is no longer used in
    prescreen(). Filter 3 now checks stock-specific institutional holding % via
    screener data instead of the index-level market-wide FII net flow.
    """
    if fii_data is None:
        return None   # API unavailable — treat as unknown, not as "not buying"
    try:
        return float(fii_data.get("fii_net", 0)) > 0
    except (TypeError, ValueError):
        return None   # malformed payload → also unknown


_MIN_INSTITUTIONAL_HOLDING_PCT = 5.0   # Filter 3: stock must have ≥5% institutional ownership
_MIN_DVM_SCORE = 45.0                  # Filter 6: Trendlyne DVM composite score threshold (0–100)
# Filter 7 — institutional accumulation (2026-12-01). Filter 3 checks the LEVEL
# of institutional ownership; a stock whose FIIs and DIIs are cutting their
# stake passed it all the same. Filter 7 looks for accumulation in the data the
# NSE archive job stores (stock_delivery_daily, bulk_block_deals):
#   delivery: 20-day delivery % at least 3 points above its 90-day level, price
#             up over the 20 days, average turnover at least Rs 1 Cr/day (thin
#             stocks always show high delivery — Zenith Exports at 96 %).
#             3 points ≈ the top tenth of liquid stocks: on the 26/27/30 Nov
#             slices the 90th percentile was 3.8–4.5 pp; with price up, 7–9 of
#             ~120 liquid stocks qualified per day (at 5 pp: 0–3).
#   deals:    net buying by FIIs / MFs / insurers / banks in bulk or block deals
#             over 30 days, same-day round trips excluded
_ACCUM_DELIVERY_PP     = 3.0
_ACCUM_MIN_TURNOVER_CR = 1.0
_ACCUM_DEAL_DAYS       = 30
_ACCUM_INSTITUTIONS    = ("FII", "MF", "INSURANCE", "BANK")
# Filter 8 — relative strength (WP-030, ADR-002): 126-session (~6-month)
# close-to-close return, percentile-ranked across every listed NSE equity. Leaders
# keep leading (tradermonty Relative Strength Ranker). Closes in
# stock_delivery_daily are UNADJUSTED: a return below −45 % is far more often a
# bonus/split (1:1 bonus = −50 %) than a crash, and is dropped (null), which also
# keeps it out of the ranking.
_RS_SESSIONS        = 126
_RS_MIN_PCTILE      = 80.0
_RS_SPLIT_GUARD_PCT = -45.0
# Filter 9 — post-results drift (PEAD; tradermonty PEAD Screener): results in the
# last 60 days, a results-session return ≥ +4 % on turnover ≥ 2× its 50-session
# median, and the gap still held (today's close above the close before the
# results session). Announcement time is unknown (in or after market hours), so
# the results session is the better of the results day and the next session.
# The table holds closes only, so "held" uses the pre-results close (the gap-fill
# level) rather than the results-day low.
_PEAD_WINDOW_DAYS     = 60
_PEAD_MIN_GAP_PCT     = 4.0
_PEAD_MIN_TURNOVER_X  = 2.0
_PEAD_BASE_SESSIONS   = 50
_PEAD_MIN_BASE        = 20
# earnings_calendar rows whose date is a guess, not an announcement: a "results
# reaction" measured on a guessed day is noise (106 of 364 rows on 13 Dec 2026).
_PEAD_UNRELIABLE_SOURCES = ("heuristic_estimate",)


def _get_sector_pe(sector: str) -> float:
    """
    Return the sector median P/E for the given sector string.

    Three-layer lookup (most data-driven → most static):

      1. compute_rolling_longrun_pe() from sector_pe_snapshots — live DB median
         built from real NSE/yfinance daily observations.  Only used when the
         DB has >= 90 data points for this sector (≈3 months of daily runs).
         Automatically improves as the platform accumulates history.

      2. SECTOR_LONGRUN_PE in agents/sector_valuation.py — the "5-year structural
         median" calibrated to Nifty sectoral indices (Dec 2019 – Dec 2024).
         This is the canonical structural benchmark — used when live DB is thin
         or Supabase is unavailable.

      3. DEFAULT_SECTOR_PE (22.0) — Nifty 500 long-run median. Fallback for
         completely unknown sectors or import failures.

    NOTE: agents/fundamental.py has its own SECTOR_PE_MAP with slightly different
    values (calibrated for current-year scoring rather than structural medians).
    This function deliberately uses SECTOR_LONGRUN_PE (structural median) because
    the discovery pre-screen is a relative filter — we want "cheap vs long-run
    history", not "cheap vs today's forward estimates".

    Examples:
        "Energy"  → 12.0   (not cheap at PE 25, but cheap at PE 10)
        "FMCG"    → 44.0   (PE 40 is actually a value signal here)
        "Banking" → 14.0   (PE 18 is a mild premium, not a red flag)
        ""        → 22.0   (default NSE 500 long-run median)
    """
    _DEFAULT = 22.0
    key = (sector or "").strip().lower()
    if not key:
        return _DEFAULT

    # Layer 1: live rolling median from sector_pe_snapshots (auto-updating)
    try:
        from scheduler.sector_pe_tracker import compute_rolling_longrun_pe
        live_pe = compute_rolling_longrun_pe(key)
        if live_pe is not None:
            return live_pe
    except Exception as exc:
        # Insufficient data returns None (no exception); this is a real failure.
        log.warning("_get_sector_pe(%s): live rolling median failed — using static map: %s",
                    sector, exc)

    # Layer 2: static 5-year structural median from sector_valuation.py
    try:
        from agents.sector_valuation import SECTOR_LONGRUN_PE
        if key in SECTOR_LONGRUN_PE:
            return SECTOR_LONGRUN_PE[key]
    except ImportError:
        pass

    # Layer 3: DEFAULT_SECTOR_PE from fundamental.py (Nifty 500 long-run median)
    try:
        from agents.fundamental import DEFAULT_SECTOR_PE
        return DEFAULT_SECTOR_PE
    except ImportError:
        return _DEFAULT


def prescreen(
    symbol: str,
    fii_data: Optional[dict] = None,   # kept for API compatibility; no longer used for Filter 3
    features: Optional[dict] = None,   # WP-013: filled in place with what the screen computed
    inst_signal: Optional[dict] = None,  # Filter 7: from _load_institutional_signals()
    momentum: Optional[dict] = None,     # Filters 8/9: from _load_momentum_signals() (WP-030)
) -> tuple[bool, list[str]]:
    """
    Run the 6 quick pre-screen filters against a single symbol.

    Threshold logic: must accumulate ≥ _MIN_PRESCREEN_PASS (3) triggers (absolute
    count; it has been 3 since BF-2 — older text here said 4).
    - Filters 1–5 always evaluated (OHLCV + screener.in data).
    - Filter 6 (DVM) only evaluated when TRENDLYNE_SESSION env var is set;
      silently skipped when unavailable (no impact on threshold).

    Filters:
      1. RSI between 40–65  (momentum sweet spot)
      2. PE relative to sector peers  (sector-aware valuation):
           Tier A: PE ≤ sector_median_PE × 1.0  → undervalued vs peers (strong signal)
           Tier B: PE ≤ sector_median_PE × 1.2 AND PE ≤ 80  → fair value vs peers
           Tier C: PE ≤ sector_median_PE × 2.0 AND PE ≤ 80 AND revenue_growth > 30%
                   → growth premium justified by strong growth
           Hard fail: PE > 80  (absolute cap regardless of sector or growth)
           (sector_median_PE from three-layer lookup: live DB rolling median →
            SECTOR_LONGRUN_PE in sector_valuation.py → DEFAULT_SECTOR_PE 22x)
      3. Institutional holding ≥ 5%  (smart money present)
      4. Revenue growth YoY > 15%  (business momentum)
      5. Price above 200-day EMA   (uptrend confirmed)
      6. Trendlyne DVM composite ≥ 45  (business quality + value + momentum)
         Optional — fires only when TRENDLYNE_SESSION is configured.
      7. Institutions accumulating (delivery-backed buying or net institutional
         bulk/block deals) — see _load_institutional_signals(). Counts toward
         the same threshold.
      8. Relative-strength leader: 126-session return ≥ 80th percentile of
         all listed NSE equities (WP-030).
      9. Post-results drift: results ≤ 60 days ago, results-session return
         ≥ +4 % on ≥ 2× median turnover, gap still held (WP-030).

    Filter 3 was changed from index-level FII net flow (market-wide aggregate,
    same value for ALL stocks = methodologically wrong) to stock-specific
    institutional holding % from screener data.

    Returns:
        (passes: bool, triggers: list[str])

    features (WP-013): when a dict is passed it is filled with the values the
    screen computed (price, RSI, EMA200, PE, sector PE, revenue growth,
    institutional holding, DVM, filters passed, skip reason) for the
    candidate ledger. The return value is unchanged.
    """
    triggers: list[str] = []
    feat: dict = features if features is not None else {}
    # WP-030: raw RS / PEAD values for every screened symbol, fired or not, so
    # the candidate ledger can evaluate the filters (recorded before any skip).
    rs_pead = momentum or {}
    for k in ("rs_pct", "rs_return_pct", "pead_gap_pct", "pead_days_since", "pead_turnover_x",
              "pead_held"):
        feat[k] = rs_pead.get(k)

    # ── Fetch OHLCV ───────────────────────────────────────────────────────────
    df = get_ohlcv(symbol, period="1y")
    if df is None or len(df) < 30:
        feat.update(passed=False, skip_reason="NO_OHLCV")
        return False, []

    # ── Data completeness check (skip symbol cleanly, no hallucinated screen) ─
    # yfinance ≥1.x appends today's incomplete candle as NaN — always dropna()
    # before taking iloc[-1] so a NaN close doesn't block every stock.
    _close_series = df["Close"].dropna() if "Close" in df.columns else None
    _close_val    = float(_close_series.iloc[-1]) if (_close_series is not None and not _close_series.empty) else None
    _vol_avg      = float(df["Volume"].fillna(0).mean()) if "Volume" in df.columns and not df.empty else None
    feat["price"] = _close_val
    _chk = _dcv.validate({
        "symbol":     symbol,
        "ohlcv_rows": len(df),
        "close":      _close_val,
        "volume_avg": _vol_avg,
    }, "discovery_screener")
    if not _chk.is_sufficient:
        log.debug(
            "prescreen(%s): INSUFFICIENT_DATA — %s", symbol, _chk.summary()
        )
        feat.update(passed=False, skip_reason="INSUFFICIENT_DATA")
        return False, []

    # ── Earnings guard: skip symbols with earnings ≤5 days away ─────────────
    try:
        from agents.earnings_guard import check_pre_earnings
        eg = check_pre_earnings(symbol, days_window=5)
        if eg["has_upcoming_earnings"] and eg["warning_level"] == "CRITICAL":
            log.debug(
                "prescreen(%s): skipped — earnings in %s days (%s)",
                symbol, eg.get("days_until"), eg.get("earnings_date"),
            )
            feat.update(passed=False, skip_reason="EARNINGS_WINDOW",
                        earnings_days_until=eg.get("days_until"))
            return False, []
    except Exception as exc:
        log.warning("prescreen(%s): earnings guard failed — screening without it: %s", symbol, exc)

    # ── Liquidity guard: skip ILLIQUID symbols (impact cost ≥ 1%) ────────────
    try:
        from data.impact_cost import estimate_impact_cost
        liq = estimate_impact_cost(symbol, trade_value_inr=5_00_000)
        if liq.get("liquidity_tier") == "ILLIQUID":
            log.debug(
                "prescreen(%s): skipped — ILLIQUID (impact_cost=%.2f%%, daily_vol=₹%.0f)",
                symbol, liq.get("impact_cost_pct") or 0, liq.get("avg_daily_volume_inr") or 0,
            )
            feat.update(passed=False, skip_reason="ILLIQUID",
                        impact_cost_pct=liq.get("impact_cost_pct"))
            return False, []
    except Exception as exc:
        log.warning("prescreen(%s): liquidity check failed — screening without it: %s", symbol, exc)

    close = df["Close"].dropna()   # strip trailing NaN from today's incomplete candle

    # Filter 1: RSI 40–65
    rsi_val = _rsi(close)
    feat["rsi"] = rsi_val
    if rsi_val is not None and _RSI_LOW <= rsi_val <= _RSI_HIGH:
        triggers.append(f"RSI {rsi_val:.1f} in 40–65 sweet spot")

    # Filter 5: Price above 200 EMA
    above_200 = _price_above_ema200(close)
    feat["above_ema200"] = bool(above_200)
    if above_200:
        triggers.append("Price above 200-day EMA (uptrend confirmed)")

    # ── Fetch screener fundamentals ───────────────────────────────────────────
    raw = get_screener_data(symbol)

    if raw is not None:
        pe             = raw.get("pe")
        revenue_growth = raw.get("revenue_growth")
        sector_str     = raw.get("sector") or ""
        sector_pe      = _get_sector_pe(sector_str)
        feat.update(pe=pe, sector=sector_str or None, sector_pe=sector_pe,
                    revenue_growth=revenue_growth)

        # Filter 2: Sector-relative PE valuation (three tiers + hard cap)
        # ────────────────────────────────────────────────────────────────
        # Compares stock PE against its sector median rather than a flat
        # absolute. A PE of 40x is cheap for FMCG (sector 48x) but expensive
        # for Metals (sector 12x). Absolute cap of 80 prevents genuinely
        # overvalued stocks from passing even in high-PE sectors.
        if pe is not None and pe <= 0:
            # Negative/zero PE (loss-making): treat as no PE data
            pe = None

        if pe is not None:
            pe_vs_sector = pe / sector_pe  # 1.0 = at sector median
            at_or_below  = pe_vs_sector <= 1.0
            fair_value   = pe_vs_sector <= _PE_SECTOR_RATIO_OK and pe <= _PE_ABSOLUTE_CAP
            growth_ok    = (
                revenue_growth is not None
                and revenue_growth > _GROWTH_PE_OVERRIDE
                and pe_vs_sector <= _PE_SECTOR_RATIO_GROWTH
                and pe <= _PE_ABSOLUTE_CAP
            )

            if at_or_below:
                triggers.append(
                    f"PE {pe:.1f}x ≤ sector median {sector_pe:.0f}x"
                    + (f" ({sector_str})" if sector_str else "")
                    + " — undervalued vs peers"
                )
            elif fair_value:
                triggers.append(
                    f"PE {pe:.1f}x within 20% of sector median {sector_pe:.0f}x"
                    + (f" ({sector_str})" if sector_str else "")
                    + " — fair value vs peers"
                )
            elif growth_ok:
                triggers.append(
                    f"PE {pe:.1f}x ({pe_vs_sector:.1f}x sector median {sector_pe:.0f}x) "
                    f"justified by {revenue_growth:.0f}% revenue growth"
                )
            # else: PE is too expensive vs sector — filter does not pass
            if pe > _PE_ABSOLUTE_CAP:
                log.debug(
                    "prescreen(%s): PE %.1f > hard cap %.0f — Filter 2 skipped",
                    symbol, pe, _PE_ABSOLUTE_CAP,
                )
        else:
            # No PE data: growth override still applies (unknown valuation, but
            # strong growth is a positive signal even without a PE to benchmark)
            if revenue_growth is not None and revenue_growth > _GROWTH_PE_OVERRIDE:
                triggers.append(
                    f"Revenue growth {revenue_growth:.1f}% > {_GROWTH_PE_OVERRIDE:.0f}%"
                    " (no PE data — growth signal only)"
                )

        # Filter 4: Revenue growth YoY > 15%
        if revenue_growth is not None and revenue_growth > _REVENUE_GROWTH_MIN:
            triggers.append(f"Revenue growth YoY {revenue_growth:.1f}% > 15%")

    # Filter 3: Stock-specific institutional holding ≥ 5%
    # Uses screener data already fetched above (no extra API call).
    # This is methodologically correct: we want stocks WHERE smart money is already
    # present for THIS specific stock, not a market-wide FII aggregate that is
    # identical for all 200 symbols in the slice.
    if raw is not None:
        # Screener.in returns fii_holding_pct and dii_holding_pct separately.
        # Sum them for total institutional; fall back to any variant key present.
        fii_pct = raw.get("fii_holding_pct") or raw.get("fii_holding") or 0.0
        dii_pct = raw.get("dii_holding_pct") or raw.get("dii_holding") or 0.0
        try:
            inst_pct: float | None = float(fii_pct or 0) + float(dii_pct or 0)
            if inst_pct == 0.0:
                # Try legacy / alternate keys
                alt = (raw.get("institutional_holding_pct")
                       or raw.get("institutional_holding")
                       or raw.get("total_institutional"))
                inst_pct = float(alt) if alt is not None else None
        except (TypeError, ValueError):
            inst_pct = None

        feat["institutional_pct"] = inst_pct
        if inst_pct is not None and inst_pct >= _MIN_INSTITUTIONAL_HOLDING_PCT:
            triggers.append(
                f"Institutional holding {inst_pct:.1f}% ≥ 5% (smart money present)"
            )
        # If data is missing, we simply don't add the trigger (filter not passed)

    # Filter 6: Trendlyne DVM composite score ≥ 45 (optional quality gate)
    # ─────────────────────────────────────────────────────────────────────────
    # Only attempted when TRENDLYNE_SESSION is configured (otherwise silently
    # skipped — no impact on the 4-trigger threshold).
    #
    # When Trendlyne was already used as tier-2 fallback for screener data,
    # the equity page is already cached → this call is free (no extra HTTP req).
    # When screener.in succeeded, this adds one lightweight Trendlyne request.
    #
    # DVM dimensions:
    #   Durability  — business quality / moat proxy (higher = better business)
    #   Valuation   — value vs sector peers (higher = cheaper vs peers)
    #   Momentum    — price + earnings momentum (higher = stronger trend)
    #   Composite   — simple average; ≥45 means stock is at least median quality
    import os as _os
    if _os.getenv("TRENDLYNE_SESSION"):
        try:
            from data.trendlyne_fetcher import get_trendlyne_dvm
            dvm = get_trendlyne_dvm(symbol)
            if dvm is not None and dvm.get("composite_dvm") is not None:
                comp = dvm["composite_dvm"]
                feat["dvm_composite"] = comp
                if comp >= _MIN_DVM_SCORE:
                    dur = dvm.get("durability_score") or 0
                    val = dvm.get("valuation_score")  or 0
                    mom = dvm.get("momentum_score")   or 0
                    triggers.append(
                        f"DVM composite {comp:.0f}≥{_MIN_DVM_SCORE:.0f} "
                        f"(Dur={dur:.0f} Val={val:.0f} Mom={mom:.0f})"
                    )
                else:
                    log.debug(
                        "prescreen(%s): DVM composite %.1f < %.1f threshold",
                        symbol, comp, _MIN_DVM_SCORE,
                    )
        except Exception as _dvm_exc:
            # DVM is an optional enhancement — never block prescreen on failure
            log.warning("prescreen(%s): DVM filter skipped (%s)", symbol, _dvm_exc)

    # Filter 7: institutions accumulating this stock (precomputed for the slice)
    if inst_signal is not None:
        feat["inst_accumulation"] = inst_signal
        if inst_signal.get("accumulating"):
            triggers.append(f"Institutions accumulating: {inst_signal.get('reason')}")

    # Filter 8: relative-strength leader (top fifth of the NSE EQ universe, 6 months)
    if rs_pead.get("rs_leader"):
        triggers.append(f"Relative strength {rs_pead['rs_pct']:.0f}th pct "
                        f"({rs_pead['rs_return_pct']:+.1f}% over {_RS_SESSIONS} sessions)")
    # Filter 9: post-results drift — strong results reaction that has held
    if rs_pead.get("pead"):
        triggers.append(f"Post-results drift: {rs_pead['pead_gap_pct']:+.1f}% on results "
                        f"({rs_pead['pead_turnover_x']:.1f}x turnover) {rs_pead['pead_days_since']}d ago, held")

    # Threshold: ≥ _MIN_PRESCREEN_PASS (3) real triggers, however many filters
    # could fire (DVM and Filters 7–9 add chances, not requirements).
    threshold = _MIN_PRESCREEN_PASS
    real_hits = sum(1 for t in triggers if not t.startswith("["))
    passes = real_hits >= threshold
    feat.update(passed=passes, filters_passed=real_hits, triggers=list(triggers),
                fundamentals_available=raw is not None)
    return passes, triggers


# ──────────────────────────────────────────────────────────────────────────────
# Full 7-agent analysis
# ──────────────────────────────────────────────────────────────────────────────

def _load_institutional_signals(symbols: list[str], today: date, client=None) -> dict[str, dict]:
    """
    Filter 7 inputs for the whole slice: {NSE symbol: {accumulating, reason, ...}}.
    Reads our own tables in a handful of queries (no screener/NSE calls).
    Returns {} when the database is unavailable — the filter then never fires.
    """
    from agents.institutional import _nse_symbol
    if client is None:
        client = _read_client()
    if client is None or not symbols:
        return {}
    nse = sorted({_nse_symbol(s) for s in symbols})
    since_deliv = (today - timedelta(days=150)).isoformat()
    since_deals = (today - timedelta(days=_ACCUM_DEAL_DAYS)).isoformat()
    delivery: dict[str, list[dict]] = {s: [] for s in nse}
    deals: dict[str, float] = {}
    try:
        for i in range(0, len(nse), 8):          # 8 x ~105 trading days < 1,000-row page
            rows = (client.table("stock_delivery_daily")
                    .select("symbol,trade_date,close,deliv_pct,turnover_lacs")
                    .in_("symbol", nse[i:i + 8]).in_("series", ["EQ", "BE", "BZ", "SM", "ST"])
                    .gte("trade_date", since_deliv).order("trade_date")
                    .limit(1000).execute().data or [])
            for r in rows:
                delivery.setdefault(r["symbol"], []).append(r)
        for i in range(0, len(nse), 100):
            for d in (client.table("bulk_block_deals")
                      .select("symbol,client_type,side,value_cr,round_trip")
                      .in_("symbol", nse[i:i + 100]).gte("deal_date", since_deals)
                      .limit(1000).execute().data or []):
                if d.get("client_type") in _ACCUM_INSTITUTIONS and not d.get("round_trip"):
                    sign = 1 if d.get("side") == "BUY" else -1
                    deals[d["symbol"]] = deals.get(d["symbol"], 0.0) + sign * float(d["value_cr"])
    except Exception as exc:
        log.warning("Filter 7: institutional data unavailable (%s) — filter skipped today", exc)
        return {}
    return {s: _accumulation(delivery.get(s, []), deals.get(s)) for s in nse}


# ── Filters 8 / 9 (WP-030) ───────────────────────────────────────────────────

_RS_CACHE: dict[str, dict] = {}     # {latest session: {symbol: (return %, percentile)}}


def _rs_universe(client, today: date) -> dict[str, tuple[float, float]]:
    """
    {symbol: (126-session return %, percentile 0–100)} for every NSE EQ stock,
    from two sessions' closes. ~8 queries, independent of slice size; cached
    per process per session.
    """
    import pandas as pd
    from data import nse_archives
    sessions = nse_archives.session_dates(client, today, _RS_SESSIONS + 1)
    if len(sessions) < _RS_SESSIONS + 1:
        log.warning("Filter 8: only %d sessions of delivery data (need %d) — run "
                    "python -m data.nse_archives --backfill-delivery 200", len(sessions), _RS_SESSIONS + 1)
        return {}
    start, end = sessions[0], sessions[-1]
    if end in _RS_CACHE:
        return _RS_CACHE[end]
    now, then = nse_archives.closes_on(client, end), nse_archives.closes_on(client, start)
    rets = {}
    for sym, c in now.items():
        p0 = then.get(sym)
        if p0 and p0 > 0:
            r = (c / p0 - 1) * 100
            if r > _RS_SPLIT_GUARD_PCT:
                rets[sym] = r
    if not rets:
        return {}
    ser = pd.Series(rets)
    pct = ser.rank(pct=True, method="average") * 100
    out = {s: (round(float(ser[s]), 2), round(float(pct[s]), 1)) for s in ser.index}
    _RS_CACHE.clear()
    _RS_CACHE[end] = out
    log.info("Filter 8: %d-session returns for %d listed NSE equities (%s → %s)",
             _RS_SESSIONS, len(out), start, end)
    return out


def _pead(rows: list[dict], results_on: date, today: date) -> dict:
    """
    Filter 9 rule for one stock: rows = its EQ delivery rows (oldest first) and
    results_on = its results date. Empty dict when the history cannot say.
    """
    if not rows:
        return {}
    dates = [str(r["trade_date"])[:10] for r in rows]
    key = results_on.isoformat()
    after = [i for i, d in enumerate(dates) if d >= key]
    if not after or after[0] < _PEAD_MIN_BASE:
        return {}                                    # no session on/after results, or no baseline
    cands = [i for i in after[:2] if i >= 1 and rows[i].get("close") and rows[i - 1].get("close")]
    if dates[after[0]] != key:                       # results on a holiday → only the next session
        cands = cands[:1]
    if not cands:
        return {}
    def ret(i):
        return (float(rows[i]["close"]) / float(rows[i - 1]["close"]) - 1) * 100
    i = max(cands, key=ret)
    gap = ret(i)
    if gap <= _RS_SPLIT_GUARD_PCT:                   # unadjusted bonus/split on results day
        return {}
    base = [float(r["turnover_lacs"]) for r in rows[max(0, after[0] - _PEAD_BASE_SESSIONS):after[0]]
            if r.get("turnover_lacs")]
    if len(base) < _PEAD_MIN_BASE or not rows[i].get("turnover_lacs"):
        return {}
    base.sort()
    mid = len(base) // 2
    median = base[mid] if len(base) % 2 else (base[mid - 1] + base[mid]) / 2
    tx = float(rows[i]["turnover_lacs"]) / median if median > 0 else None
    held = float(rows[-1]["close"]) > float(rows[i - 1]["close"])
    out = {"pead_gap_pct": round(gap, 2), "pead_days_since": (today - results_on).days,
           "pead_turnover_x": round(tx, 2) if tx is not None else None, "pead_held": held,
           "pead_results_date": key}
    out["pead"] = bool(gap >= _PEAD_MIN_GAP_PCT and tx is not None and tx >= _PEAD_MIN_TURNOVER_X and held)
    return out


def _load_momentum_signals(symbols: list[str], today: date, client=None) -> dict[str, dict]:
    """
    Filters 8 and 9 for the whole slice: {NSE symbol: {rs_pct, rs_return_pct,
    rs_leader, pead_*, pead}}. Reads our own tables in a bounded number of
    queries (RS ~8 for the universe; PEAD 1 + one per 6 reporting symbols).
    Returns {} when the database is unavailable — the filters then never fire.
    """
    from agents.institutional import _nse_symbol
    if client is None:
        client = _read_client()
    if client is None or not symbols:
        return {}
    nse = sorted({_nse_symbol(s) for s in symbols})
    out: dict[str, dict] = {s: {} for s in nse}
    try:
        rs = _rs_universe(client, today)
        for s in nse:
            if s in rs:
                ret, pct = rs[s]
                out[s].update(rs_return_pct=ret, rs_pct=pct, rs_leader=pct >= _RS_MIN_PCTILE)
    except Exception as exc:
        log.warning("Filter 8: relative strength unavailable (%s) — filter skipped today", exc)
    try:
        from data import nse_archives
        since = today - timedelta(days=_PEAD_WINDOW_DAYS)
        reported: dict[str, date] = {}
        for i in range(0, len(nse), 100):
            for r in (client.table("earnings_calendar").select("symbol,earnings_date,source")
                      .in_("symbol", nse[i:i + 100]).gte("earnings_date", since.isoformat())
                      .lte("earnings_date", today.isoformat()).execute().data or []):
                if r.get("source") in _PEAD_UNRELIABLE_SOURCES:
                    continue
                d = date.fromisoformat(str(r["earnings_date"])[:10])
                if d > reported.get(r["symbol"], date.min):
                    reported[r["symbol"]] = d                 # the latest results in the window
        if reported:
            first = min(reported.values())
            hist = nse_archives.history(client, sorted(reported), first - timedelta(days=80), per_query=6)
            for s, d in reported.items():
                out.setdefault(s, {}).update(_pead(hist.get(s, []), d, today))
    except Exception as exc:
        log.warning("Filter 9: post-results data unavailable (%s) — filter skipped today", exc)
    return out


def _new_filter_counts(features_by_symbol: dict[str, dict]) -> dict:
    """daily_runs.details: how many passes Filters 8 and 9 fired on, and how many
    passes they decided (the symbol would have missed the ≥4 bar without it)."""
    out = {}
    for name, prefix in (("filter8_relative_strength", "Relative strength"),
                         ("filter9_post_results_drift", "Post-results drift")):
        fired = [f for f in features_by_symbol.values()
                 if any(str(t).startswith(prefix) for t in f.get("triggers") or [])]
        passed = [f for f in fired if f.get("passed")]
        out[name] = {"fired": len(fired), "passes": len(passed),
                     "decisive": sum(1 for f in passed
                                     if (f.get("filters_passed") or 0) - 1 < _MIN_PRESCREEN_PASS)}
    out["features_rs_pct"] = sum(1 for f in features_by_symbol.values() if f.get("rs_pct") is not None)
    out["screened"] = len(features_by_symbol)
    return out


def _read_client():
    """A Supabase client for READS only (Filter 7). Deliberately not the candidate
    ledger's get_client(): a --no-save dry run must never open the writer, but
    it should screen exactly like a real run."""
    url, key = os.environ.get("SUPABASE_URL"), os.environ.get("SUPABASE_SERVICE_KEY")
    if not url or not key:
        log.warning("Filter 7: SUPABASE_URL/SUPABASE_SERVICE_KEY not set — filter skipped")
        return None
    try:
        from supabase import create_client
        return create_client(url, key)
    except Exception as exc:
        log.warning("Filter 7: could not create Supabase client (%s) — filter skipped", exc)
        return None


def _accumulation(rows: list[dict], inst_net_cr: Optional[float]) -> dict:
    """Filter 7 rule for one stock from its delivery rows (oldest first) and net deals."""
    out: dict = {"accumulating": False, "inst_net_cr_30d": inst_net_cr}
    reasons: list[str] = []
    pct = [float(r["deliv_pct"]) for r in rows if r.get("deliv_pct") is not None]
    closes = [float(r["close"]) for r in rows if r.get("close")]
    turnover = [float(r["turnover_lacs"]) / 100 for r in rows[-20:] if r.get("turnover_lacs")]
    if len(pct) >= 40 and len(closes) >= 21 and turnover:
        d20 = sum(pct[-20:]) / 20
        d90 = sum(pct[-90:]) / len(pct[-90:])
        move = (closes[-1] / closes[-21] - 1) * 100
        adv = sum(turnover) / len(turnover)
        out.update(deliv_pct_20d=round(d20, 1), deliv_pct_90d=round(d90, 1),
                   price_change_20d_pct=round(move, 1), avg_turnover_cr=round(adv, 2))
        if d20 - d90 >= _ACCUM_DELIVERY_PP and move > 0 and adv >= _ACCUM_MIN_TURNOVER_CR:
            reasons.append(f"delivery {d20:.0f}% vs {d90:.0f}% (90d) with price +{move:.1f}%")
    if inst_net_cr is not None and inst_net_cr > 0:
        reasons.append(f"institutions net bought Rs {inst_net_cr:.0f} Cr in bulk/block deals")
    out["accumulating"] = bool(reasons)
    out["reason"] = "; ".join(reasons) or None
    return out


def _run_all_agents(symbol: str, macro_result: Optional[dict] = None) -> dict:
    """
    Run all 7 analysis agents for a given symbol.
    macro and commodities are symbol-agnostic — pass pre-fetched results to avoid
    redundant API calls when processing multiple symbols.

    Returns a dict keyed by agent name.
    """
    results: dict[str, dict] = {}

    # 1. Technical
    try:
        from agents.technical import analyse as tech_analyse
        results["technical"] = tech_analyse(symbol)
    except Exception as exc:
        log.warning("[%s] technical agent failed: %s", symbol, exc)
        results["technical"] = {"signal": "NO_DATA", "score": 0, "agent_name": "technical"}

    # 2. Fundamental
    try:
        from agents.fundamental import analyse as fund_analyse
        results["fundamental"] = fund_analyse(symbol)
    except Exception as exc:
        log.warning("[%s] fundamental agent failed: %s", symbol, exc)
        results["fundamental"] = {"signal": "NO_DATA", "score": 0, "agent_name": "fundamental"}

    # 3. Sentiment
    try:
        from agents.sentiment import analyse as sent_analyse
        results["sentiment"] = sent_analyse(symbol)
    except Exception as exc:
        log.warning("[%s] sentiment agent failed: %s", symbol, exc)
        results["sentiment"] = {"signal": "NO_DATA", "score": 0, "agent_name": "sentiment"}

    # 4. Institutional
    try:
        from agents.institutional import analyse as inst_analyse
        pledging = (
            results["fundamental"]
            .get("detail", {})
            .get("governance", {})
            .get("promoter_pledging")
        )
        results["institutional"] = inst_analyse(symbol, promoter_pledging=pledging)
    except Exception as exc:
        log.warning("[%s] institutional agent failed: %s", symbol, exc)
        results["institutional"] = {"signal": "NO_DATA", "score": 0, "agent_name": "institutional"}

    # 5. Macro (symbol-agnostic — reuse pre-fetched if provided)
    # Apply sector-adjusted macro score so each stock's macro signal reflects
    # its own sector's sensitivity (P0-B fix: was identical for all stocks).
    base_macro = macro_result
    if base_macro is None:
        try:
            from agents.macro import analyse as macro_analyse
            base_macro = macro_analyse()
        except Exception as exc:
            log.warning("macro agent failed: %s", exc)
            base_macro = {"signal": "NEUTRAL", "score": 50, "agent_name": "macro"}

    try:
        from agents.macro import get_sector_adjusted_macro_score
        fund_sector = (
            results.get("fundamental", {})
            .get("detail", {})
            .get("sector", "")
        ) or ""
        results["macro"] = get_sector_adjusted_macro_score(base_macro, fund_sector)
    except Exception as _mac_exc:
        log.warning("[%s] sector macro adjust failed (non-fatal): %s", symbol, _mac_exc)
        results["macro"] = base_macro

    # 6. Historical RAG
    try:
        from agents.historical_rag import analyse as rag_analyse
        tech_detail  = results["technical"].get("detail", {})
        fund_detail  = results["fundamental"].get("detail", {})
        macro_detail = results["macro"].get("detail", {})
        description  = _build_rag_description(symbol, tech_detail, fund_detail, macro_detail)
        results["historical_rag"] = rag_analyse(description)
    except Exception as exc:
        log.warning("[%s] historical_rag agent failed: %s", symbol, exc)
        results["historical_rag"] = {"signal": "NO_DATA", "score": 50, "agent_name": "historical_rag"}

    # 7. Commodities (symbol-agnostic)
    try:
        from agents.commodities import analyse as comm_analyse
        results["commodities"] = comm_analyse()
    except Exception as exc:
        log.warning("commodities agent failed: %s", exc)
        results["commodities"] = {"signal": "NEUTRAL", "score": 50, "agent_name": "commodities"}

    return results


def _build_rag_description(
    symbol: str,
    tech_detail: dict,
    fund_detail: dict,
    macro_detail: dict,
) -> str:
    """Build a natural-language description of current conditions for RAG lookup."""
    parts = [f"Stock: {symbol}."]
    rsi = tech_detail.get("rsi", {}).get("value")
    if rsi is not None:
        parts.append(f"RSI {rsi:.1f}.")
    rev_growth = fund_detail.get("growth", {}).get("revenue_growth")
    if rev_growth is not None:
        parts.append(f"Revenue growth {rev_growth:.1f}% YoY.")
    inr = macro_detail.get("inr_usd", {}).get("value")
    if inr is not None:
        parts.append(f"INR at {inr:.2f}.")
    us10y = macro_detail.get("us10y", {}).get("value")
    if us10y is not None:
        parts.append(f"US 10Y yield {us10y:.2f}%.")
    return " ".join(parts) if len(parts) > 1 else f"NSE stock analysis for {symbol}"


# ──────────────────────────────────────────────────────────────────────────────
# Composite scoring
# ──────────────────────────────────────────────────────────────────────────────

def _composite_score(agent_results: dict) -> float:
    """
    Weighted average of all agent scores, 0–100.

    Weights come from data/decision_config.py (ADR-003: equal across agents).
    Never define an agent-weight table here — tests/test_decision_config.py
    fails if any module other than decision_config does.
    """
    from data.decision_config import discovery_weights
    total_w = 0.0
    weighted_sum = 0.0
    for name, weight in discovery_weights().items():
        res = agent_results.get(name, {})
        score = res.get("score")
        if score is not None:
            weighted_sum += float(score) * weight
            total_w += weight
    if total_w == 0:
        return 0.0
    return round(weighted_sum / total_w, 2)


def _best_upside(agent_results: dict) -> tuple[float, float]:
    """
    Return (upside_pct, upside_confidence) from whichever agent
    gives the highest upside with adequate confidence.
    Prioritises fundamental → technical.
    """
    fund   = agent_results.get("fundamental", {})
    tech   = agent_results.get("technical", {})
    hist   = agent_results.get("historical_rag", {})

    # Fundamental upside (primary)
    f_upside = fund.get("upside_pct") or 0.0
    f_conf   = (fund.get("score") or 0) * 1.0   # use fund score as proxy confidence

    # Technical upside (secondary)
    t_upside = tech.get("upside_pct") or 0.0
    t_conf   = (tech.get("confidence") or 0) * 100

    # Historical RAG boosts confidence if bullish analogue
    rag_boost = 5.0 if hist.get("signal") == "BULLISH_ANALOGUE" else 0.0

    # Macro boosts confidence if RISK_ON
    macro_boost = 5.0 if agent_results.get("macro", {}).get("signal") == "RISK_ON" else 0.0

    # Pick the higher upside, then compute blended confidence
    if f_upside >= t_upside:
        upside = f_upside
        conf   = min(100.0, f_conf + rag_boost + macro_boost)
    else:
        upside = t_upside
        conf   = min(100.0, t_conf + rag_boost + macro_boost)

    return float(upside), round(float(conf), 2)


# ──────────────────────────────────────────────────────────────────────────────
# Narrative generation
# ──────────────────────────────────────────────────────────────────────────────

def _upside_basis(symbol: str, agent_results: dict, tier: str) -> str:
    """
    Generate a 3-sentence upside basis explanation from agent outputs.
    No LLM call — deterministic from agent signals.

    When the sector is in a notable valuation regime (COMPRESSED / STRETCHED /
    EXTREME), a macro-level sector context sentence is appended so the user
    understands how the sector's own historical cycle affects the opportunity.
    """
    fund   = agent_results.get("fundamental", {})
    tech   = agent_results.get("technical", {})
    inst   = agent_results.get("institutional", {})
    macro  = agent_results.get("macro", {})
    hist   = agent_results.get("historical_rag", {})

    sentences: list[str] = []

    # Extract sector regime data (added in Priority 1 build)
    f_detail      = fund.get("detail", {})
    sv_regime     = f_detail.get("sector_regime", {})
    regime_label  = sv_regime.get("regime")          # e.g. "COMPRESSED", "EXTREME"
    regime_dev    = sv_regime.get("deviation_pct")   # e.g. -22.5
    regime_mult   = sv_regime.get("multiplier", 1.0) # e.g. 1.20
    regime_source = sv_regime.get("data_source", "")

    # Sentence 1: Fundamental value driver
    f_signal = fund.get("signal", "NO_DATA")
    f_upside = fund.get("upside_pct")
    rev_g    = f_detail.get("growth_quality", {}).get("revenue_growth_yoy")
    pe       = f_detail.get("profitability", {}).get("pe")

    if f_signal in ("STRONG_BUY", "BUY") and f_upside:
        s1 = (
            f"Fundamentals are compelling — {symbol} trades at"
            f"{f' PE {pe:.1f}x' if pe else ''} with"
            f"{f' {rev_g:.1f}% YoY revenue growth' if rev_g else ' strong growth'},"
            f" implying {f_upside:.0f}% upside to fair value."
        )
    elif f_upside:
        s1 = (
            f"Fair-value analysis suggests {f_upside:.0f}% upside potential for {symbol}"
            f" based on sector PE and projected earnings."
        )
    else:
        s1 = f"Fundamental screening identified {symbol} as a value candidate within its sector."
    sentences.append(s1.strip())

    # Sentence 2: Technical / institutional confirmation
    t_signal  = tech.get("signal", "NO_DATA")
    # Stock-level: change in this company's FII + DII holding last quarter (was the
    # market-wide 5-session FII flow, identical for every stock).
    inst_1q = (inst.get("fii_change_1q_pp") or 0) + (inst.get("dii_change_1q_pp") or 0)
    if t_signal in ("STRONG_BUY", "BUY") and inst_1q > 0:
        s2 = (
            f"Technical structure shows a {t_signal.replace('_', ' ').title()} setup"
            f" with FIIs and DIIs raising their combined stake by {inst_1q:.1f} pp last quarter."
        )
    elif t_signal in ("STRONG_BUY", "BUY"):
        s2 = (
            f"Price action is constructive with a {t_signal.replace('_', ' ').title()}"
            f" technical signal, suggesting momentum is intact."
        )
    elif inst_1q > 0:
        s2 = (
            f"FIIs and DIIs raised their combined stake by {inst_1q:.1f} pp last quarter,"
            f" indicating institutional accumulation ahead of a potential re-rating."
        )
    else:
        s2 = "Price is holding above key moving averages, suggesting the downside is limited."
    sentences.append(s2.strip())

    # Sentence 3: Macro / historical context + horizon
    macro_sig = macro.get("signal", "NEUTRAL")
    hist_sig  = hist.get("signal", "NO_DATA")
    horizon   = f"{CALL_HORIZON_DAYS}-day"

    if macro_sig == "RISK_ON" and hist_sig == "BULLISH_ANALOGUE":
        s3 = (
            f"The macro environment is RISK_ON and historical analogues are bullish,"
            f" supporting a {horizon} investment horizon for this discovery."
        )
    elif macro_sig == "RISK_ON":
        s3 = (
            f"A favourable macro backdrop (RISK_ON) provides a tailwind for"
            f" this {horizon} opportunity."
        )
    elif hist_sig == "BULLISH_ANALOGUE":
        s3 = (
            f"Historical market analogues are bullish, suggesting the current setup"
            f" has precedent for significant returns over a {horizon} horizon."
        )
    else:
        s3 = (
            f"This is a {'high-conviction' if tier == 'CRITICAL' else 'moderate-conviction'}"
            f" discovery with a suggested {horizon} investment horizon."
        )
    sentences.append(s3.strip())

    # Sentence 4 (optional): Sector valuation regime context
    # Only emitted when the sector has a notable (non-FAIR) live regime so the
    # user knows whether they are buying into a cheap or expensive sector cycle.
    _regime_notable = regime_label in (
        "COMPRESSED", "MILDLY_COMPRESSED",
        "MILDLY_STRETCHED", "STRETCHED", "EXTREME",
    )
    _regime_live = regime_source not in ("fallback_fair", "not_fetched", "")
    if regime_label and _regime_notable and _regime_live and regime_dev is not None:
        if regime_label in ("COMPRESSED", "MILDLY_COMPRESSED"):
            dev_abs = abs(regime_dev)
            s4 = (
                f"Macro context: the sector is currently trading {dev_abs:.0f}% BELOW"
                f" its long-run median valuation ({regime_label}) — the benchmark was"
                f" tightened by {regime_mult:.2f}x, meaning this stock looks even more"
                f" attractive relative to where the sector historically re-rates."
            )
        elif regime_label == "EXTREME":
            s4 = (
                f"Caution: the sector is in an EXTREME valuation premium"
                f" ({regime_dev:+.0f}% above long-run median) — benchmarks were"
                f" tightened by {regime_mult:.2f}x, so upside estimates are"
                f" conservative and the sector is vulnerable to mean-reversion."
            )
        else:  # MILDLY_STRETCHED or STRETCHED
            s4 = (
                f"Sector context: the sector is trading {regime_dev:+.0f}% above"
                f" its long-run median ({regime_label}) — valuation benchmarks are"
                f" adjusted by {regime_mult:.2f}x to reflect elevated sector pricing."
            )
        sentences.append(s4.strip())

    return "  ".join(sentences)


# ──────────────────────────────────────────────────────────────────────────────
# Daily slice rotation helpers
# ──────────────────────────────────────────────────────────────────────────────

def _daily_slice(
    universe:   list[str],
    slice_size: int,
    run_date:   Optional[date] = None,
) -> list[str]:
    """
    Return today's deterministic slice of *universe* of length *slice_size*.

    Algorithm
    ---------
    1. Shuffle the full universe once with a fixed seed so the order is stable
       across runs but different from the original list order.
    2. Compute today's day-number relative to _EPOCH and use it to pick the
       starting index with wraparound, guaranteeing every symbol is visited
       in a predictable, repeating cycle.

    The slice wraps cleanly — when the window crosses the end of the list it
    continues from the beginning — so every symbol appears in exactly one
    slice per cycle.

    Args:
        universe:   Full symbol list (any order; will be shuffled internally).
        slice_size: Number of symbols to return (i.e. ``_MAX_PRESCREEN_DEFAULT``).
        run_date:   Date to use for rotation (defaults to today).  Pass an
                    explicit date in tests to get deterministic output.

    Returns:
        A list of exactly ``min(slice_size, len(universe))`` symbols.
    """
    if not universe:
        return []

    n          = len(universe)
    slice_size = min(slice_size, n)

    # Stable shuffle — same seed → same order every time regardless of input order
    rng = random.Random(_UNIVERSE_SHUFFLE_SEED)
    shuffled = list(universe)
    rng.shuffle(shuffled)

    # Day number since epoch drives the window start
    today    = run_date or date.today()
    day_num  = (today - _EPOCH).days
    start    = (day_num * slice_size) % n

    # Wrap-around slice
    end = start + slice_size
    if end <= n:
        return shuffled[start:end]
    # Wraparound: take tail + head
    return shuffled[start:] + shuffled[: end - n]


def _coverage_stats(
    universe:     list[str],
    max_prescreen: int,
    run_date:     Optional[date] = None,
) -> dict:
    """
    Return a dict describing how far through the full universe today's run is.

    Keys
    ----
    universe_size       : total symbols in universe
    slice_size          : symbols pre-screened today
    cycle_length_days   : days to cover the entire universe once
    today_position      : 1-based day within the current cycle
    cycle_pct_complete  : % of universe covered so far in this cycle
    est_full_coverage   : ISO date when the current cycle completes
    monthly_passes      : estimated full-universe passes per 30 days
    """
    today      = run_date or date.today()
    n          = len(universe)
    slice_size = min(max_prescreen, n)
    if slice_size == 0:
        return {}

    cycle_days    = math.ceil(n / slice_size)                 # e.g. 9 for 1700÷200
    day_num       = (today - _EPOCH).days
    pos_in_cycle  = (day_num % cycle_days) + 1               # 1-based
    pct_complete  = round(pos_in_cycle / cycle_days * 100, 1)
    days_left     = cycle_days - pos_in_cycle
    est_complete  = (today + timedelta(days=days_left)).isoformat()
    monthly_passes = round(30 / cycle_days, 1)

    return {
        "universe_size":      n,
        "slice_size":         slice_size,
        "cycle_length_days":  cycle_days,
        "today_position":     pos_in_cycle,
        "cycle_pct_complete": pct_complete,
        "est_full_coverage":  est_complete,
        "monthly_passes":     monthly_passes,
    }


# ──────────────────────────────────────────────────────────────────────────────
# Portfolio exclusion
# ──────────────────────────────────────────────────────────────────────────────

def _load_portfolio_symbols() -> set[str]:
    """
    Load all open symbols from Supabase portfolio_holdings.
    Returns empty set if Supabase is not configured or call fails.
    """
    url = os.environ.get("SUPABASE_URL")
    key = os.environ.get("SUPABASE_SERVICE_KEY")
    if not url or not key:
        return set()
    try:
        from supabase import create_client
        resp = (
            create_client(url, key)
            .table("portfolio_holdings")
            .select("symbol")
            .eq("status", "OPEN")
            .execute()
        )
        return {
            row["symbol"].upper().replace(".NS", "").replace(".BO", "")
            for row in (resp.data or [])
        }
    except Exception as exc:
        log.warning("Could not load portfolio holdings: %s", exc)
        return set()


def _normalise_symbol(sym: str) -> str:
    """Strip .NS / .BO suffix for comparison."""
    return sym.upper().replace(".NS", "").replace(".BO", "")


# ──────────────────────────────────────────────────────────────────────────────
# Supabase persistence
# ──────────────────────────────────────────────────────────────────────────────


_RISK_AGENT_LABELS = {
    "technical":      "Technical",
    "fundamental":    "Fundamental",
    "sentiment":      "Sentiment",
    "institutional":  "Institutional",
    "macro":          "Macro",
    "historical_rag": "Historical pattern",
}


def _derive_catalysts_and_risks(result: DiscoveryResult) -> tuple[list[str], list[str]]:
    """
    Build the Discovery tab's Risks/Catalysts panel content from data already
    computed during the scan (no extra agent calls). Catalysts reuse the
    pre-screen triggers; risks surface any agent that voted bearish plus a
    liquidity flag when the stock is thinly traded.
    """
    catalysts = list(result.screen_triggers)

    risks: list[str] = []
    for name, label in _RISK_AGENT_LABELS.items():
        sig_data = result.agent_signals.get(name) or {}
        signal   = str(sig_data.get("signal") or "").upper()
        if signal in ("SELL", "AVOID"):
            score = sig_data.get("score")
            score_str = f" (score {score:.0f}/100)" if isinstance(score, (int, float)) else ""
            risks.append(f"{label} agent flags {signal}{score_str}")

    if result.liquidity_tier in ("LOW", "ILLIQUID"):
        cost_str = f" ({result.impact_cost_pct:.1f}% impact cost)" if result.impact_cost_pct is not None else ""
        if result.liquidity_tier == "ILLIQUID":
            risks.append(f"Illiquid stock{cost_str} — may be hard to exit at size")
        else:
            risks.append(f"Low liquidity{cost_str} — expect meaningful slippage on exit")

    gap = result.valuation_gap_pct
    if gap is not None and gap > _UPSIDE_CAP:
        risks.append(
            f"Valuation gap of {gap:.0f}% capped at {_UPSIDE_CAP:.0f}% — gaps this large are "
            "usually a structural discount or a data artefact, not a near-term re-rating"
        )

    return catalysts, risks


def _agent_signals_with_reasons(agent_signals: dict) -> dict:
    """
    Compact the full agent-results dict down to what the dashboard needs:
    signal, score, and a plain-English `reason` explaining the vote.

    The reason is templated from the agent's own numbers (agents/rationale.py) —
    no LLM call, so this adds no cost or latency per screened stock.
    """
    from agents.rationale import build_rationale

    return {
        k: {
            "signal": (v or {}).get("signal"),
            "score":  (v or {}).get("score"),
            "reason": build_rationale(k, v),
        }
        for k, v in (agent_signals or {}).items()
    }


def _size_discovery(result: DiscoveryResult, action: str = "BUY") -> dict:
    """
    WP-019 (ADR-006): size from the CALIBRATED band, not the raw score.

    The raw score is ≥ 65 for every discovery call, so all 334 paper positions
    came out the same HALF size. BASE until the band's 90 % lower bound proves an
    edge. Logs one line per call, on dry runs too. Returns {} (logged) on failure.
    """
    try:
        from agents.position_sizer import size_from_probability
        cal = _get_calibration()
        sz = size_from_probability(
            hit_rate    = cal.confidence(result.upside_confidence),
            band_n      = cal.band_n(result.upside_confidence),
            lower_bound = cal.lower_bound(result.upside_confidence),
            action      = action,
        )
        log.info("  %s sizing: %s%s — %s", result.symbol, sz["position_tier"],
                 " (conviction locked)" if sz["conviction_locked"] else "", sz["sizing_rationale"])
        return sz
    except Exception as exc:
        log.warning("  %s position sizing failed: %s", result.symbol, exc)
        return {}


def _entry_claims(agent_results: dict) -> Optional[list]:
    """WP-028: 2–4 testable claims from the agents' own numbers (scheduler/decision.py)."""
    from scheduler.decision import thesis_claims
    return thesis_claims(agent_results) or None


def _gate_meta(result: DiscoveryResult) -> dict:
    """metadata.exposure_gate when the gate ran (WP-027); nothing otherwise."""
    return {"exposure_gate": result.exposure_gate} if result.exposure_gate else {}


def _save_discovery(result: DiscoveryResult) -> Optional[str]:
    """
    Save or update a discovery recommendation.

    10-day deduplication:  if the same symbol already has an is_discovery=True
    row created within the last 10 days, we UPDATE that row's metadata to
    increment discovery_count and append today's date to discovery_dates instead
    of creating a new row.  This keeps one card per symbol in the dashboard while
    preserving the "repeated signal" information as a conviction badge.

    New symbols (first appearance or outside the 10-day window) get a fresh INSERT.
    """
    url = os.environ.get("SUPABASE_URL")
    key = os.environ.get("SUPABASE_SERVICE_KEY")
    if not url or not key:
        log.warning("_save_discovery(%s): SUPABASE_URL/SUPABASE_SERVICE_KEY not set — skipping save", result.symbol)
        return None
    try:
        from supabase import create_client

        tier   = result.opportunity_tier
        action = "BUY"

        # ── Position sizing (WP-019, ADR-006) — decided in run_discovery ──────
        _sizing = result.sizing or _size_discovery(result, action)
        pos_pct   = _sizing.get("suggested_position_pct")
        pos_label = _sizing.get("position_label")
        sizing_meta: dict = {
            "sizing_tier":        _sizing.get("position_tier"),
            "sizing_rationale":   _sizing.get("sizing_rationale"),
            "conviction_locked":  _sizing.get("conviction_locked"),
            "sizing_lower_bound": _sizing.get("lower_bound"),
        } if _sizing else {}

        client   = create_client(url, key)
        today    = date.today().isoformat()
        catalysts, risks = _derive_catalysts_and_risks(result)

        # ── Compute entry / target / stoploss from price + upside ─────────────
        cp = result.current_price or 0.0
        _entry_low  = round(cp * 0.98, 2) if cp else None
        _entry_high = round(cp * 1.01, 2) if cp else None
        _target     = round(cp * (1 + result.upside_pct / 100), 2) if cp and result.upside_pct else None
        _tech       = (result.agent_signals.get("technical") or {})
        _atr_sl     = _tech.get("atr_stoploss")
        _stoploss   = (round(float(_atr_sl), 2)
                       if _atr_sl and isinstance(_atr_sl, (int, float)) and _atr_sl > 0
                       else (round(cp * 0.85, 2) if cp else None))

        # ── Merge into the symbol's ACTIVE call if one exists ─────────────────
        # One live call per symbol. This used to match only rows created in the
        # last 10 days, so every ~12-day screener cycle added a fresh duplicate —
        # INFY had 12 concurrent "valid" rows, each with a 6–9 month valid_till,
        # which crowded new finds out of the dashboard.
        existing = (
            client.table("recommendations")
            .select("id,metadata,upside_pct,upside_confidence,created_at,"
                    "entry_low,entry_high,target,stoploss")
            .eq("symbol", result.symbol)
            .eq("is_discovery", True)
            .gte("valid_till", today)
            .order("created_at", desc=True)
            .limit(1)
            .execute()
            .data or []
        )

        if existing:
            # ── UPDATE: increment conviction counter ──────────────────────────
            existing_row   = existing[0]
            rec_id         = existing_row["id"]
            old_meta       = existing_row.get("metadata") or {}
            discovery_dates = old_meta.get("discovery_dates", [existing_row["created_at"][:10]])
            if today not in discovery_dates:
                discovery_dates.append(today)
            discovery_count = len(discovery_dates)

            cal = _get_calibration()
            hit_rate = cal.confidence(result.upside_confidence)
            updated_meta = {
                **old_meta,
                **_calibration_meta(result, cal),
                **sizing_meta,     # WP-019: rationale only; the call's size is not rewritten
                **_gate_meta(result),   # WP-027 (shadow): today's verdict
                "call_status":      "ACTIVE",
                "call_date":        old_meta.get("call_date") or discovery_dates[0],
                "call_price":       old_meta.get("call_price") or old_meta.get("price"),
                "price":            result.current_price,  # refresh snapshot price
                "discovery_score":  result.composite_score,
                "discovery_count":  discovery_count,
                "discovery_dates":  discovery_dates,
                "last_confirmed_at": today,
                "risks":            risks,       # refresh — bearish agents may have changed
                "catalysts":        catalysts,
            }
            client.table("recommendations").update({
                "metadata":          updated_meta,
                # Refresh agent votes + rationales — a re-confirmation re-ran all
                # agents, so the stored explanation must reflect today's numbers.
                "agent_signals":     _agent_signals_with_reasons(result.agent_signals),
                "upside_pct":        result.upside_pct,
                "upside_confidence": hit_rate,
                "confidence":        hit_rate,
                "horizon_days":      CALL_HORIZON_DAYS,
                "valid_till":        _call_valid_till(),
                "headline": (
                    f"{'⚡ CRITICAL' if tier == 'CRITICAL' else '✅ STANDARD'} DISCOVERY"
                    f" ×{discovery_count}: {result.symbol} — {result.upside_pct:.0f}% upside"
                ),
                "summary":     result.upside_basis,
                # A re-confirmation keeps the ORIGINAL call levels. Rewriting them
                # from today's price let the stop slide down behind a falling stock
                # (SWIGGY −31% without a stop). Only fill levels an old row lacks.
                "entry_low":   existing_row.get("entry_low")  or _entry_low,
                "entry_high":  existing_row.get("entry_high") or _entry_high,
                "target":      existing_row.get("target")     or _target,
                "stoploss":    existing_row.get("stoploss")   or _stoploss,
            }).eq("id", rec_id).execute()
            log.info(
                "_save_discovery(%s): UPDATED existing rec %s (count=%d) tier=%s upside=%.1f%%",
                result.symbol, rec_id, discovery_count, tier, result.upside_pct,
            )
            return rec_id

        # ── INSERT: no active call for this symbol ─────────────────────────────
        cal = _get_calibration()
        hit_rate = cal.confidence(result.upside_confidence)
        row = {
            "symbol":                 result.symbol,
            "action":                 action,
            "confidence":             hit_rate,
            "upside_pct":             result.upside_pct,
            "upside_confidence":      hit_rate,
            "risk_score":             None,
            "entry_low":              _entry_low,
            "entry_high":             _entry_high,
            "target":                 _target,
            "stoploss":               _stoploss,
            "horizon_days":           CALL_HORIZON_DAYS,
            "headline": (
                f"{'⚡ CRITICAL' if tier == 'CRITICAL' else '✅ STANDARD'} DISCOVERY: "
                f"{result.symbol} — {result.upside_pct:.0f}% upside potential"
            ),
            "summary":                result.upside_basis,
            "agent_signals": _agent_signals_with_reasons(result.agent_signals),
            "gov_check":              {"flags": [], "passed": True, "note": "discovery_auto"},
            "is_discovery":           True,
            "valid_till":             _call_valid_till(),
            "suggested_position_pct": pos_pct,
            "position_label":         pos_label,
            "metadata": {
                "price":             result.current_price,
                "sector":            result.sector,
                # WP-004: frozen at insert. metadata.signal_score is refreshed by
                # re-confirmations and the daily re-check; this one never changes,
                # so the outcome row records the score the call was made on.
                "call_signal_score": result.upside_confidence,
                "discovery_score":   result.composite_score,
                "screen_triggers":   result.screen_triggers,
                "risks":             risks,
                "catalysts":         catalysts,
                "upside_basis":      result.upside_basis,
                "upside_horizon":    result.upside_horizon,
                **_calibration_meta(result, cal),
                **sizing_meta,     # WP-019
                **_gate_meta(result),   # WP-027 (shadow)
                # WP-028: the entry thesis. INSERT only — a re-confirmation (the
                # UPDATE path above) never rewrites the claims the call was made on.
                **({"thesis_claims": result.thesis_claims} if result.thesis_claims else {}),
                "call_date":         today,
                "call_price":        result.current_price,
                "call_status":       "ACTIVE",
                "liquidity_tier":    result.liquidity_tier,
                "impact_cost_pct":   result.impact_cost_pct,
                "forward_pe":        result.forward_pe,
                "peg_ratio_fwd":     result.peg_ratio_fwd,
                "eps_growth_pct":    result.eps_growth_pct,
                # Discovery streak tracking
                "discovery_count":   1,
                "discovery_dates":   [today],
                "last_confirmed_at": today,
            },
        }

        resp = client.table("recommendations").insert(row).execute()
        if resp.data:
            rec_id = resp.data[0].get("id")
            log.info(
                "_save_discovery(%s): INSERT OK → id=%s tier=%s upside=%.1f%%",
                result.symbol, rec_id, tier, result.upside_pct,
            )
            return rec_id

        log.warning("_save_discovery(%s): INSERT returned no data — resp=%s", result.symbol, resp)

    except Exception as exc:
        log.error("_save_discovery(%s): FAILED — %s", result.symbol, exc, exc_info=True)
    return None


_CALL_HORIZON_LABEL = f"{CALL_HORIZON_DAYS}-day call · re-checked daily"

_calibration_cache: dict = {}


def _get_calibration():
    """
    Calibration for today, loaded once per process per day. Never raises —
    load_calibration falls back to a neutral 50% without a track record.
    """
    from agents.call_calibration import Calibration, load_calibration
    today = date.today().isoformat()
    if _calibration_cache.get("date") != today:
        url = os.getenv("SUPABASE_URL", "")
        key = os.getenv("SUPABASE_SERVICE_KEY", "")
        cal = Calibration()
        if url and key:
            try:
                from supabase import create_client
                cal = load_calibration(create_client(url, key))
            except Exception as exc:
                log.warning("discovery: calibration load failed (%s) — neutral confidence", exc)
        _calibration_cache.update(date=today, cal=cal)
    return _calibration_cache["cal"]


def _calibration_meta(result: "DiscoveryResult", cal) -> dict:
    """Metadata recording how `confidence` was derived, for the dashboard."""
    return {
        "signal_score":       result.upside_confidence,
        "calibration_n":      cal.band_n(result.upside_confidence),
        "calibration_as_of":  cal.as_of,
        "has_track_record":   cal.has_history,
        "valuation_gap_pct":  result.valuation_gap_pct,
        "call_horizon_days":  CALL_HORIZON_DAYS,
    }


def _call_valid_till() -> str:
    """A call stays live for CALL_HORIZON_DAYS from its latest confirmation."""
    return (date.today() + timedelta(days=CALL_HORIZON_DAYS)).isoformat()


# ──────────────────────────────────────────────────────────────────────────────
# Current price helper
# ──────────────────────────────────────────────────────────────────────────────

def _current_price(symbol: str) -> Optional[float]:
    df = get_ohlcv(symbol, period="5d")
    if df is None or df.empty:
        return None
    return float(df["Close"].iloc[-1])


def _sector_from_fundamental(agent_results: dict) -> str:
    detail = agent_results.get("fundamental", {}).get("detail", {})
    return detail.get("sector", "UNKNOWN")


# ──────────────────────────────────────────────────────────────────────────────
# Main discovery run
# ──────────────────────────────────────────────────────────────────────────────

# P7-H: one cache scope for the whole discovery run. Pre-screen fetches each
# slice symbol once; the deep-analysis phase then re-reads the same symbols
# ~9 times each, so those all resolve from cache.
@_run_cache.scoped("discovery")
def run_discovery(
    max_candidates:     int   = _MAX_CANDIDATES_DEFAULT,
    max_prescreen:      int   = _MAX_PRESCREEN_DEFAULT,
    use_extended_universe: bool = True,
    save_to_db:         bool  = True,
    inter_delay:        float = _INTER_STOCK_DELAY,
    _run_date:          Optional[date] = None,    # test hook — leave None in production
) -> list[DiscoveryResult]:
    """
    Full discovery pipeline with daily slice rotation:

        1. Load universe
           - use_extended_universe=True  → fetch_all_nse_equity_symbols() (~1 700 EQ tickers)
           - use_extended_universe=False → fetch_nifty500_symbols() (NIFTY 500 subset)
        2. Exclude portfolio holdings
        3. Select today's deterministic slice of max_prescreen symbols
        4. Pre-screen all slice symbols (≥3 of the quick filters) — no early exit
        5. Run all 7 agents on up to max_candidates symbols that passed pre-screen
        6. Classify CRITICAL / STANDARD opportunities
        7. Save to Supabase recommendations table
        8. Return sorted list — CRITICAL first, then by upside_pct desc

    Rotation guarantee
    ------------------
    With the default max_prescreen=200 and ~1 700 EQ symbols the full universe
    is covered in a 9-day cycle, giving ~3 full passes per month.

    Args:
        max_candidates:        Max stocks for full 7-agent analysis per run (default 25).
        max_prescreen:         Symbols in today's rotation slice (default 200).
        use_extended_universe: True → full NSE EQ universe; False → NIFTY 500 only.
        save_to_db:            If True, persist discoveries to Supabase.
        inter_delay:           Seconds between yfinance calls (rate-limit protection).
        _run_date:             Override today's date (unit-test hook only).

    Returns:
        list[DiscoveryResult] — sorted CRITICAL first, then upside_pct descending.
    """
    start_ts  = time.time()
    today     = _run_date or date.today()
    log.info("=== Discovery Screener starting (date=%s) ===", today.isoformat())

    # ── 1. Universe ────────────────────────────────────────────────────────────
    if use_extended_universe:
        full_universe = fetch_all_nse_equity_symbols()
        log.info("Extended NSE EQ universe: %d symbols", len(full_universe))
    else:
        full_universe = fetch_nifty500_symbols()
        log.info("NIFTY 500 universe: %d symbols", len(full_universe))

    # ── 2. Exclude portfolio ───────────────────────────────────────────────────
    portfolio_syms = _load_portfolio_symbols()
    if portfolio_syms:
        log.info("Excluding %d portfolio holdings", len(portfolio_syms))
    full_universe = [
        s for s in full_universe
        if _normalise_symbol(s) not in portfolio_syms
    ]
    log.info("After portfolio exclusion: %d symbols", len(full_universe))

    # ── 3. Coverage stats + today's rotation slice ───────────────────────────
    cov = _coverage_stats(full_universe, max_prescreen, run_date=today)
    log.info(
        "Coverage: cycle=%d days | today=day %d/%d (%.1f%%) | "
        "est full coverage %s | ~%.1f passes/month",
        cov.get("cycle_length_days", 0),
        cov.get("today_position", 0),
        cov.get("cycle_length_days", 0),
        cov.get("cycle_pct_complete", 0.0),
        cov.get("est_full_coverage", "?"),
        cov.get("monthly_passes", 0.0),
    )
    slice_symbols = _daily_slice(full_universe, max_prescreen, run_date=today)
    log.info("Today's slice: %d symbols (indices rotated by date)", len(slice_symbols))

    # ── 4. Pre-fetch market-wide data once ────────────────────────────────────
    fii_data = None
    try:
        fii_data = get_nse_fii_dii()
    except Exception as exc:
        log.warning("FII/DII fetch failed: %s", exc)

    macro_result = None
    try:
        from agents.macro import analyse as macro_analyse
        macro_result = macro_analyse()
        log.info("Macro signal: %s (score %s)", macro_result.get("signal"), macro_result.get("score"))
    except Exception as exc:
        log.warning("Macro pre-fetch failed: %s", exc)

    # ── 5. Pre-screen the entire slice (no early exit) ────────────────────────
    # We deliberately screen every symbol in today's slice so that the rotation
    # guarantee holds — a break would mean symbols near the end of the slice
    # are never evaluated.  Only the deep 7-agent analysis is capped.
    log.info("Pre-screening %d symbols …", len(slice_symbols))
    screened: list[tuple[str, list[str]]] = []
    features_by_symbol: dict[str, dict] = {}
    inst_signals = _load_institutional_signals(slice_symbols, today)
    log.info("Filter 7: %d/%d symbols show institutional accumulation",
             sum(1 for v in inst_signals.values() if v.get("accumulating")), len(slice_symbols))
    from agents.institutional import _nse_symbol as _inst_sym
    momentum = _load_momentum_signals(slice_symbols, today)
    log.info("Filter 8: %d/%d symbols are relative-strength leaders (≥%.0fth pct; %d ranked)",
             sum(1 for v in momentum.values() if v.get("rs_leader")), len(slice_symbols),
             _RS_MIN_PCTILE, sum(1 for v in momentum.values() if v.get("rs_pct") is not None))
    log.info("Filter 9: %d/%d symbols show post-results drift (%d reported in %dd)",
             sum(1 for v in momentum.values() if v.get("pead")), len(slice_symbols),
             sum(1 for v in momentum.values() if "pead_gap_pct" in v), _PEAD_WINDOW_DAYS)

    for symbol in slice_symbols:
        feats: dict = {}
        features_by_symbol[symbol] = feats
        try:
            passes, triggers = prescreen(symbol, fii_data=fii_data, features=feats,
                                         inst_signal=inst_signals.get(_inst_sym(symbol)),
                                         momentum=momentum.get(_inst_sym(symbol)))
            feats.setdefault("passed", bool(passes))
            if passes:
                screened.append((symbol, triggers))
                log.info("  PASS %-25s triggers=%d", symbol, len(triggers))
        except Exception as exc:
            feats.update(passed=False, skip_reason="ERROR", error=str(exc)[:200])
            log.warning("  prescreen error for %s: %s", symbol, exc)
        time.sleep(inter_delay)

    log.info("Pre-screen complete: %d/%d passed", len(screened), len(slice_symbols))
    new_filters = _new_filter_counts(features_by_symbol)
    log.info("Filter 8 contributed to %(passes)d passes (%(decisive)d decisive); fired on %(fired)d",
             new_filters["filter8_relative_strength"])
    log.info("Filter 9 contributed to %(passes)d passes (%(decisive)d decisive); fired on %(fired)d",
             new_filters["filter9_post_results_drift"])

    # ── 5b. Candidate ledger: one row per screened symbol (WP-013, ADR-002) ──
    # Dry runs (--no-save) write nothing. The Nifty level is fetched once.
    ledger_client = None
    ledger_rows_written = 0
    if save_to_db:
        ledger_client = candidate_ledger.get_client()
        ledger_nifty = candidate_ledger.nifty_level()
        ledger_rows_written = candidate_ledger.record_candidates(ledger_client, [
            candidate_ledger.screen_row(today, sym, "discovery", passed=bool(f.get("passed")),
                                        features=f, nifty=ledger_nifty)
            for sym, f in features_by_symbol.items()
        ])
        log.info("Candidate ledger: %d/%d screened rows recorded",
                 ledger_rows_written, len(features_by_symbol))
    deep_rows: dict[str, dict] = {}

    # Cap deep analysis at max_candidates (most-recently screened first is fine;
    # the pre-screen itself has no ranking so order = position in rotated slice)
    candidates = screened[:max_candidates]

    # ── 5c. Exposure gate (WP-027, ADR-009) — shadow: recorded, changes nothing.
    # Market state once per run; one price download covers every candidate.
    gate_ctx = None
    gate_verdicts: list[dict] = []
    try:
        from agents import exposure_gate
        gate_ctx = exposure_gate.build_context(today, client=ledger_client,
                                               prefetch=[s for s, _ in candidates])
    except Exception as exc:
        log.warning("exposure gate unavailable for this run: %s", exc)

    # ── 6. Full 7-agent analysis ───────────────────────────────────────────────
    discoveries: list[DiscoveryResult] = []

    for symbol, triggers in candidates:
        log.info("Running full analysis: %s", symbol)
        try:
            agent_results = _run_all_agents(symbol, macro_result=macro_result)
            upside_pct, upside_conf = _best_upside(agent_results)
            valuation_gap = upside_pct
            upside_pct = min(upside_pct, _UPSIDE_CAP)
            comp_score = _composite_score(agent_results)

            # ── Classify ──────────────────────────────────────────────────────
            fund_res = agent_results.get("fundamental", {})
            fund_data_quality = fund_res.get("data_quality") or ""

            # Ledger row for the deep pass; tier/rec_id are filled in below.
            deep_rows[symbol] = candidate_ledger.deep_row(
                today, symbol, "discovery",
                features={**features_by_symbol.get(symbol, {}),
                          "composite_score": comp_score, "upside_pct": round(upside_pct, 2),
                          "valuation_gap_pct": round(valuation_gap, 2)},
                agent_signals={k: {"signal": v.get("signal"), "score": v.get("score")}
                               for k, v in agent_results.items()},
                signal_score=upside_conf, data_quality=fund_data_quality, tier=None, rec_id=None,
            )
            gate_verdict = None
            if gate_ctx is not None:
                gate_verdict = gate_ctx.check(
                    symbol, sector=_sector_from_fundamental(agent_results),
                    position_pct=_decision_cfg.BASE_POSITION_PCT,
                )
                gate_verdicts.append(gate_verdict)
                deep_rows[symbol]["features"]["exposure_gate"] = gate_verdict
                log.info("  exposure gate %s: %s failed=%s unknown=%s", symbol, gate_verdict["verdict"],
                         gate_verdict["failed"], gate_verdict["unknown"])

            # CRITICAL data quality gate: only promote to CRITICAL when we have
            # real data (not estimated/proxy FCF yield). High upside from
            # ESTIMATED data is a screener artefact, not a real opportunity.
            # STANDARD tier is allowed with lower-quality data since the bar is lower.
            # NOTE: "FALLBACK" (yfinance fallback) is NOT treated as estimated —
            # yfinance data is real market data, just less complete than screener.in.
            is_estimated = fund_data_quality.upper() in ("ESTIMATED", "NO_DATA", "PARTIAL")

            if upside_pct >= _CRITICAL_UPSIDE and upside_conf >= _CRITICAL_CONF:
                if is_estimated:
                    # Demote to STANDARD rather than discard — real signal may still exist
                    log.info(
                        "  %s demoted CRITICAL→STANDARD: data_quality=%s "
                        "(upside=%.1f%% may be artefact)",
                        symbol, fund_data_quality, upside_pct,
                    )
                    tier = "STANDARD" if upside_pct >= _STANDARD_UPSIDE and upside_conf >= _STANDARD_CONF else None
                else:
                    # Consensus gate: require ≥2 bullish agents for CRITICAL tier.
                    # A single bullish agent with strong upside numbers can inflate
                    # upside_conf above 75% even when other agents are bearish.
                    _bull_agents = [
                        n for n in ("technical", "fundamental", "sentiment",
                                    "institutional", "macro", "historical_rag")
                        if str(agent_results.get(n, {}).get("signal", "")).upper() == "BUY"
                    ]
                    _bear_agents = [
                        n for n in ("technical", "fundamental", "sentiment",
                                    "institutional", "macro", "historical_rag")
                        if str(agent_results.get(n, {}).get("signal", "")).upper() in ("AVOID", "SELL")
                    ]
                    if len(_bull_agents) < 2 and len(_bear_agents) >= 2:
                        log.info(
                            "  %s demoted CRITICAL→STANDARD: consensus gate "
                            "(bulls=%s bears=%s)",
                            symbol, _bull_agents, _bear_agents,
                        )
                        tier = "STANDARD" if upside_pct >= _STANDARD_UPSIDE and upside_conf >= _STANDARD_CONF else None
                    else:
                        tier = "CRITICAL"
                    if tier == "CRITICAL" and fund_data_quality.upper() == "FALLBACK":
                        log.info(
                            "  %s CRITICAL (yfinance fallback data — screener.in unavailable)",
                            symbol,
                        )
            elif upside_pct >= _STANDARD_UPSIDE and upside_conf >= _STANDARD_CONF:
                tier = "STANDARD"
            else:
                tier = None

            if tier is None:
                log.info("  %s below thresholds (upside=%.1f%% conf=%.1f)",
                         symbol, upside_pct, upside_conf)
                continue

            if tier == "CRITICAL":
                _hit_rate = _get_calibration().confidence(upside_conf)
                if _hit_rate < _CRITICAL_CALIBRATED_MIN:
                    log.info(
                        "  %s demoted CRITICAL→STANDARD: calibrated hit rate %.1f%% < %.0f%% "
                        "for signal score %.0f", symbol, _hit_rate, _CRITICAL_CALIBRATED_MIN, upside_conf,
                    )
                    tier = "STANDARD"

            horizon = _CALL_HORIZON_LABEL
            basis   = _upside_basis(symbol, agent_results, tier)
            price   = _current_price(symbol)
            sector  = _sector_from_fundamental(agent_results)

            # ── Impact cost (liquidity) ───────────────────────────────────────
            liq_tier = None
            liq_cost = None
            try:
                from data.impact_cost import estimate_impact_cost
                liq = estimate_impact_cost(symbol, trade_value_inr=5_00_000)
                liq_tier = liq.get("liquidity_tier")
                liq_cost = liq.get("impact_cost_pct")
            except Exception as exc:
                log.warning("[%s] impact cost unavailable: %s", symbol, exc)

            # ── Forward estimates ─────────────────────────────────────────────
            fwd_pe       = None
            fwd_peg      = None
            fwd_eps_gr   = None
            try:
                from data.forward_estimates import get_forward_estimates
                fe = get_forward_estimates(symbol)
                fwd_pe     = fe.get("forward_pe")
                fwd_peg    = fe.get("peg_ratio")
                fwd_eps_gr = fe.get("eps_growth_pct")
            except Exception as exc:
                log.warning("[%s] forward estimates unavailable: %s", symbol, exc)

            dr = DiscoveryResult(
                symbol            = symbol,
                opportunity_tier  = tier,
                upside_pct        = round(upside_pct, 2),
                upside_confidence = upside_conf,
                upside_basis      = basis,
                upside_horizon    = horizon,
                screen_triggers   = triggers,
                agent_signals     = {
                    k: {"signal": v.get("signal"), "score": v.get("score")}
                    for k, v in agent_results.items()
                },
                composite_score   = comp_score,
                current_price     = price,
                sector            = sector,
                liquidity_tier    = liq_tier,
                impact_cost_pct   = liq_cost,
                forward_pe        = fwd_pe,
                peg_ratio_fwd     = fwd_peg,
                eps_growth_pct    = fwd_eps_gr,
                valuation_gap_pct = round(valuation_gap, 2),
                exposure_gate     = gate_verdict,
                thesis_claims     = _entry_claims(agent_results),
            )

            # ── CRITICAL discovery: light hallucination check (P6-D κ≥0.35) ──────
            # STANDARD discoveries skip the validator — existing consensus gate is
            # sufficient.  CRITICAL discoveries run a 3-rubric kappa check to catch
            # hallucinations before they reach the dashboard.
            if tier == "CRITICAL":
                try:
                    import asyncio as _asyncio
                    import anthropic as _anthropic
                    from scheduler.synthesis_validator import validate_discovery_synthesis as _vds

                    _ant_key = os.environ.get("ANTHROPIC_API_KEY", "")
                    if _ant_key:
                        from data.llm_utils import anthropic_client
                        _ant_client = anthropic_client(_ant_key)
                        # run_discovery() is synchronous — use asyncio.run() to call async validator
                        try:
                            _loop = _asyncio.get_event_loop()
                            if _loop.is_running():
                                # running inside async context (orchestrator) — create a sub-loop
                                import concurrent.futures as _cf
                                with _cf.ThreadPoolExecutor(max_workers=1) as _ex:
                                    _future = _ex.submit(
                                        _asyncio.run,
                                        _vds(symbol, {"action": "BUY", "upside_pct": upside_pct,
                                                      "confidence": upside_conf}, agent_results, _ant_client)
                                    )
                                    _vout = _future.result(timeout=90)
                            else:
                                _vout = _loop.run_until_complete(
                                    _vds(symbol, {"action": "BUY", "upside_pct": upside_pct,
                                                  "confidence": upside_conf}, agent_results, _ant_client)
                                )
                        except RuntimeError:
                            _vout = _asyncio.run(
                                _vds(symbol, {"action": "BUY", "upside_pct": upside_pct,
                                              "confidence": upside_conf}, agent_results, _ant_client)
                            )

                        # WP-015: the discovery gate score goes on the ledger row,
                        # whatever the outcome (suppressed rows included).
                        deep_rows[symbol]["gate_score"] = candidate_ledger._num(_vout.aggregate_kappa)
                        if _vout.status == "SUPPRESSED":
                            log.warning(
                                "  ⛔ %s CRITICAL suppressed by hallucination check (κ=%.3f) — "
                                "demoting to STANDARD: %s",
                                symbol, _vout.aggregate_kappa, _vout.suppression_reason,
                            )
                            # Demote to STANDARD rather than discard — signal may still be real
                            if upside_pct >= _STANDARD_UPSIDE and upside_conf >= _STANDARD_CONF:
                                tier = "STANDARD"
                                dr = _dc_replace(dr, opportunity_tier="STANDARD")
                            else:
                                log.info("  %s also fails STANDARD thresholds — discarding", symbol)
                                continue
                        else:
                            log.info(
                                "  ✅ %s CRITICAL passed hallucination check (κ=%.3f, %s)",
                                symbol, _vout.aggregate_kappa, _vout.status,
                            )
                    else:
                        log.debug(
                            "  %s CRITICAL hallucination check skipped (no ANTHROPIC_API_KEY)",
                            symbol,
                        )
                except Exception as _ve:
                    log.warning(
                        "  %s CRITICAL hallucination check failed (%s) — keeping CRITICAL",
                        symbol, _ve,
                    )

            # ── Size (WP-019) — before persisting, so dry runs show it too ────
            dr.sizing = _size_discovery(dr)
            # The verdict assumed a BASE position; re-check if sizing chose another.
            _pos = (dr.sizing or {}).get("suggested_position_pct")
            if gate_ctx is not None and _pos is not None and _pos != _decision_cfg.BASE_POSITION_PCT:
                dr.exposure_gate = gate_ctx.check(symbol, sector=sector, position_pct=_pos,
                                                  liquidity_tier=liq_tier)
                deep_rows[symbol]["features"]["exposure_gate"] = dr.exposure_gate

            # ── Persist ───────────────────────────────────────────────────────
            deep_rows[symbol]["tier"] = tier
            if save_to_db:
                rec_id = _save_discovery(dr)
                dr.saved_rec_id = rec_id
                if rec_id:
                    deep_rows[symbol].update(rec_id=rec_id, stage="PROMOTED")
                if rec_id:
                    log.info("  ✅ Saved discovery %s → rec_id=%s", symbol, rec_id)
                else:
                    log.warning(
                        "  ⚠ Discovery %s [%s] NOT saved to DB — "
                        "will not appear in dashboard discovery tab",
                        symbol, tier,
                    )
            else:
                dr.saved_rec_id = "dry_run"  # --no-save mode: treat as "saved" for counting

            # Only append if the record was actually persisted (or this is a dry run).
            # This ensures discovery_symbols in the run log only lists stocks that
            # genuinely appear in the recommendations table — so the ⚡ icon in the
            # dashboard only fires for stocks the user can actually see.
            if dr.saved_rec_id:
                discoveries.append(dr)
            log.info(
                "  ✓ %s [%s] upside=%.1f%% conf=%.1f comp_score=%.1f",
                symbol, tier, upside_pct, upside_conf, comp_score,
            )

        except Exception as exc:
            log.error("Full analysis failed for %s: %s", symbol, exc, exc_info=True)

        time.sleep(inter_delay)

    # ── 6b. Candidate ledger: update the deep-analysed rows (same key) ───────
    if save_to_db and deep_rows:
        ledger_rows_written += candidate_ledger.record_candidates(ledger_client, deep_rows.values())

    # ── 7. Sort: CRITICAL first, then by upside_pct desc ─────────────────────
    discoveries.sort(
        key=lambda d: (0 if d.opportunity_tier == "CRITICAL" else 1, -d.upside_pct)
    )

    elapsed = round(time.time() - start_ts, 1)
    log.info(
        "=== Discovery complete: %d opportunities | %d pre-screened | %.1fs ===",
        len(discoveries), len(slice_symbols), elapsed,
    )

    # ── 8. Log daily run ──────────────────────────────────────────────────────
    passed_syms    = [s for s, _ in screened]          # all pre-screen passers
    # discovery_syms = only symbols with saved_rec_id set — i.e. actually
    # persisted to recommendations table (or "dry_run" in --no-save mode).
    # This is now guaranteed correct because discoveries.append() is gated
    # on dr.saved_rec_id being truthy (fixed in the loop above).
    discovery_syms = [d.symbol for d in discoveries]

    # A dry run (--no-save) writes nothing. It used to log here, which added a
    # fake discovery row to daily_runs and, because discovery_runs upserts on
    # run_date, overwrote that day's real screened/passed/discovery lists.
    if not save_to_db:
        log.info("Dry run: daily_runs / discovery_runs not written")
        out = DiscoveryList(discoveries)
        out.ledger_rows = 0
        return out

    _log_daily_run(
        symbols_processed  = len(candidates),
        discoveries        = len(discoveries),
        duration           = elapsed,
        coverage_stats     = cov,
        slice_symbols      = slice_symbols,
        passed_symbols     = passed_syms,
        discovery_symbols  = discovery_syms,
        run_date           = today,
        details            = {"candidates_written": ledger_rows_written,
                              "new_filters": new_filters,           # WP-030
                              **_gate_run_details(gate_ctx, gate_verdicts)},
    )

    out = DiscoveryList(discoveries)
    out.ledger_rows = ledger_rows_written
    return out


def _gate_run_details(gate_ctx, verdicts: list[dict]) -> dict:
    """daily_runs.details for the exposure gate (WP-027): market state + verdict counts."""
    if gate_ctx is None:
        return {}
    from agents.exposure_gate import gate_counts
    return {"market_state": gate_ctx.market, "exposure_gate": gate_counts(verdicts)}


def _log_daily_run(
    symbols_processed: int,
    discoveries:       int,
    duration:          float,
    coverage_stats:    Optional[dict]  = None,
    slice_symbols:     Optional[list]  = None,
    passed_symbols:    Optional[list]  = None,
    discovery_symbols: Optional[list]  = None,
    run_date:          Optional[date]  = None,
    details:           Optional[dict]  = None,
) -> None:
    url = os.environ.get("SUPABASE_URL")
    key = os.environ.get("SUPABASE_SERVICE_KEY")
    if not url or not key:
        return

    today_str = (run_date or date.today()).isoformat()

    try:
        from supabase import create_client
        client = create_client(url, key)

        # ── daily_runs: aggregate pipeline log ───────────────────────────────
        # Tagged pipeline='discovery' so it is never mistaken for the 06:00
        # portfolio pipeline's run (it was the only writer for months).
        # The rich coverage/discovery detail goes into discovery_runs (below).
        from data.run_log import log_daily_run
        log_daily_run(
            client, "discovery",
            symbols_processed=symbols_processed, errors=0, duration_seconds=duration,
            status="OK", details=details, run_date=run_date or date.today(),
        )
    except Exception as exc:
        log.warning("daily_runs log failed: %s", exc)

    # ── discovery_runs: detailed screened-symbols log ─────────────────────────
    # This is the table the dashboard queries to show "what was screened today".
    # Upsert on run_date so re-runs on the same day update the row rather than
    # duplicating it.
    try:
        from supabase import create_client
        client = create_client(url, key)

        slice_list  = list(slice_symbols or [])
        passed_list = list(passed_symbols or [])
        disc_list   = list(discovery_symbols or [])

        dr_row = {
            "run_date":           today_str,
            "slice_symbols":      slice_list,
            "passed_symbols":     passed_list,
            "discovery_symbols":  disc_list,
            "coverage_stats":     coverage_stats or {},
            "total_screened":     len(slice_list),
            "total_passed":       len(passed_list),
            "total_discoveries":  len(disc_list),
        }
        # Upsert: on conflict on run_date, update the row
        client.table("discovery_runs").upsert(
            dr_row, on_conflict="run_date"
        ).execute()
        log.info(
            "discovery_runs logged: screened=%d  passed=%d  discoveries=%d",
            len(slice_list), len(passed_list), len(disc_list),
        )
    except Exception as exc:
        log.warning("discovery_runs log failed: %s", exc)


# ──────────────────────────────────────────────────────────────────────────────
# CLI entry point
# ──────────────────────────────────────────────────────────────────────────────

if __name__ == "__main__":
    import argparse
    import json

    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(message)s",
    )

    parser = argparse.ArgumentParser(
        description="Bharat Intelligence Discovery Screener",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples
--------
  # Default: full NSE EQ universe, 200-symbol slice, 25 deep analyses
  python -m agents.discovery_screener

  # Wider pre-screen, more deep analyses
  python -m agents.discovery_screener --max-prescreen 300 --max 40

  # Restrict to NIFTY 500 (faster, ~9 min vs ~25 min)
  python -m agents.discovery_screener --nifty500

  # Dry-run (no Supabase writes)
  python -m agents.discovery_screener --no-save

  # Show coverage stats and exit without running
  python -m agents.discovery_screener --coverage-only
        """,
    )
    parser.add_argument(
        "--max",
        type=int, default=_MAX_CANDIDATES_DEFAULT,
        help=f"Max candidates for full 7-agent analysis (default {_MAX_CANDIDATES_DEFAULT})",
    )
    parser.add_argument(
        "--max-prescreen",
        type=int, default=_MAX_PRESCREEN_DEFAULT,
        help=f"Symbols in today's rotation slice (default {_MAX_PRESCREEN_DEFAULT})",
    )
    parser.add_argument(
        "--nifty500",
        action="store_true",
        help="Use NIFTY 500 universe instead of full NSE EQ universe",
    )
    parser.add_argument(
        "--no-save",
        action="store_true",
        help="Skip Supabase persistence (dry run)",
    )
    parser.add_argument(
        "--coverage-only",
        action="store_true",
        help="Print today's coverage stats and exit without running",
    )
    args = parser.parse_args()

    if args.coverage_only:
        use_ext = not args.nifty500
        univ    = fetch_all_nse_equity_symbols() if use_ext else fetch_nifty500_symbols()
        cov     = _coverage_stats(univ, args.max_prescreen)
        print(json.dumps(cov, indent=2))
        sys.exit(0)

    results = run_discovery(
        max_candidates        = args.max,
        max_prescreen         = args.max_prescreen,
        use_extended_universe = not args.nifty500,
        save_to_db            = not args.no_save,
    )

    print(f"\n{'='*60}")
    print(f"DISCOVERY RESULTS — {len(results)} opportunities found")
    print(f"{'='*60}")
    for r in results:
        print(json.dumps(r.to_dict(), indent=2, default=str))
