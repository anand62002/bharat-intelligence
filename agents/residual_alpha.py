"""
agents/residual_alpha.py — is our alpha skill, or exposure in disguise? (WP-025, ADR-006)

Why this exists
---------------
Discovery calls stated at 90 %+ confidence beat the Nifty 10 times in 25. When a
call does beat it, that could be skill. It could also be the system loading up on
small caps, recent winners or high-beta stocks during a market that rewarded them.
This module regresses realised alpha on characteristics known at entry. The
intercept is what is left once those exposures are accounted for: the residual
alpha.

Read-only. Nothing in production reads it. The method follows tradermonty's
"Residual Edge Analyzer" skill (OLS + cluster-robust errors), re-implemented here.

Method
------
- Datasets, kept separate:
  outcomes   resolved recommendation_outcomes, alpha_t90 (BUY calls; stored as a
             fraction, converted to points here)
  paper      closed paper_portfolio_positions, alpha_pct (already in percent)
  candidates labelled candidate-ledger rows, alpha_t30 (fraction → points;
             provisional: 30 days)
  Each keeps one call per symbol per 30 days (ADR-006 primary metric).
- Characteristics. Each is computed only from bars strictly before the entry date:
  beta        60-session beta of daily returns to the Nifty
  rel_mom     126-session return minus the Nifty's over the same window (pts)
  log_mcap    log10 market cap in ₹ Cr at entry, from the cached screener snapshot,
              scaled by price(entry)/price(snapshot). This assumes the share count did
              not change; buybacks, splits and QIPs are small next to the price move.
  log_turn    log10 of the 20-session median daily turnover, ₹ Cr
  sector      dummies for sectors with >= 15 rows, demeaned, so the intercept
              averages over the sample's own sector mix
- Reference point. beta is centred on 1 and rel_mom on 0; market cap and turnover
  on the sample's own medians. So the intercept is the expected alpha for a call of
  typical size and liquidity with market beta and no momentum tilt. Whether the
  alpha is "just small caps" is answered by the market-cap slope, not by
  extrapolating the intercept to a large cap the sample rarely holds.
- Errors: cluster-robust (sandwich), clustered by entry week (calls in the same
  week share one market). Intervals at 90 % use a t critical value with
  (clusters − 1) degrees of freedom.
- Refuses to fit below MIN_ROWS complete rows or MIN_WEEKS weeks, and says so.

Pure functions (characteristics, fit, render) take plain data and are unit-tested.
The loaders (load_datasets, fetch_history, load_fundamentals) are the only I/O.
"""

from __future__ import annotations

import logging
import math
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from typing import Any, Iterable, Optional

import numpy as np

log = logging.getLogger(__name__)

MIN_ROWS = 60
MIN_WEEKS = 6
MIN_SECTOR_ROWS = 15
BETA_BARS = 60
MOM_BARS = 126
TURN_BARS = 20
DEDUPE_DAYS = 30
Z90 = 1.6449

REF_BETA = 1.0
NIFTY = "^NSEI"

NUMERIC = ("beta", "rel_mom", "log_mcap", "log_turn")
LABELS = {
    "beta": "beta to Nifty (per 1.0 above 1)",
    "rel_mom": "6-month return vs Nifty (per 10 pts)",
    "log_mcap": "market cap (per 10× larger)",
    "log_turn": "daily turnover (per 10× larger)",
}
# rel_mom is stored in points and reported per 10 points.
SCALE = {"beta": 1.0, "rel_mom": 10.0, "log_mcap": 1.0, "log_turn": 1.0}

DATASETS = {
    "outcomes": "Resolved portfolio/discovery calls (recommendation_outcomes, alpha at 90 days)",
    "paper": "Closed paper-book positions (alpha over each position's holding period)",
    "candidates": "Candidate ledger (alpha at 30 days, provisional)",
}


@dataclass
class Call:
    symbol: str          # yfinance ticker
    entry: date
    alpha: float         # percentage points vs the Nifty


@dataclass
class Coef:
    name: str
    est: float
    lo: float
    hi: float


@dataclass
class FitResult:
    ok: bool
    reason: str = ""
    n: int = 0
    weeks: int = 0
    dropped: dict[str, int] = field(default_factory=dict)
    raw_mean: tuple[float, float, float] = (float("nan"),) * 3
    intercept: Optional[Coef] = None
    coefs: list[Coef] = field(default_factory=list)
    r2: float = float("nan")
    rank_deficient: bool = False
    ref_mcap_cr: float = float("nan")    # median market cap the intercept refers to
    ref_turn_cr: float = float("nan")    # median daily turnover the intercept refers to


# ─────────────────────────────────────────────────────────────────────────────
# Small helpers
# ─────────────────────────────────────────────────────────────────────────────

def week_of(d: date) -> date:
    return d - timedelta(days=d.weekday())


def _f(v: Any) -> Optional[float]:
    try:
        x = float(v)
    except (TypeError, ValueError):
        return None
    return x if math.isfinite(x) else None


def _d(v: Any) -> Optional[date]:
    if isinstance(v, datetime):
        return v.date()
    if isinstance(v, date):
        return v
    try:
        return date.fromisoformat(str(v)[:10])
    except (TypeError, ValueError):
        return None


def t90(df: int) -> float:
    """Two-sided 90 % Student-t critical value (Cornish–Fisher expansion; no scipy)."""
    if df <= 0:
        return float("inf")
    z = Z90
    return z + (z ** 3 + z) / (4 * df) + (5 * z ** 5 + 16 * z ** 3 + 3 * z) / (96 * df ** 2)


def dedupe(calls: list[Call], days: int = DEDUPE_DAYS) -> list[Call]:
    """One call per symbol per `days`; the first one counts (ADR-006)."""
    last: dict[str, date] = {}
    keep = []
    for c in sorted(calls, key=lambda c: (c.entry, c.symbol)):
        prev = last.get(c.symbol)
        if prev is None or (c.entry - prev).days >= days:
            keep.append(c)
            last[c.symbol] = c.entry
    return keep


def cluster_mean(y: np.ndarray, weeks: list[date]) -> tuple[float, float, float]:
    """Mean with a 90 % interval, clusters = weeks."""
    n = len(y)
    if n == 0:
        return float("nan"), float("nan"), float("nan")
    m = float(np.mean(y))
    groups: dict[date, float] = {}
    counts: dict[date, int] = {}
    for yi, w in zip(y, weeks):
        groups[w] = groups.get(w, 0.0) + float(yi)
        counts[w] = counts.get(w, 0) + 1
    g = len(groups)
    if g < 2:
        return m, float("-inf"), float("inf")
    resid = sum((groups[w] - m * counts[w]) ** 2 for w in groups)
    se = math.sqrt(g / (g - 1) * resid) / n
    t = t90(g - 1)
    return m, m - t * se, m + t * se


# ─────────────────────────────────────────────────────────────────────────────
# Characteristics at entry (pure: histories are passed in)
# ─────────────────────────────────────────────────────────────────────────────

def _before(series, entry: date):
    """Bars strictly before the entry date, so nothing from the entry day is used."""
    idx = [d.date() if hasattr(d, "date") else d for d in series.index]
    mask = np.array([d < entry for d in idx])
    return series[mask]


def characteristics(call: Call, hist: Optional[Any], nifty: Optional[Any],
                    fund: Optional[dict]) -> tuple[dict, Optional[str]]:
    """
    Characteristics of one call. Returns (values, None), or ({}, reason) when a
    numeric characteristic cannot be computed. hist / nifty are DataFrames with
    Close (and Volume for hist), indexed by date. fund is {market_cap, sector,
    snapshot_date}, market cap in ₹ Cr.
    """
    if hist is None or len(hist) == 0:
        return {}, "no_price_history"
    if nifty is None or len(nifty) == 0:
        return {}, "no_nifty_history"
    close = _before(hist["Close"].dropna(), call.entry)
    nclose = _before(nifty["Close"].dropna(), call.entry)
    if len(close) < MOM_BARS + 1 or len(nclose) < MOM_BARS + 1:
        return {}, "short_history"

    # Momentum vs Nifty over the last 126 sessions before entry.
    s_ret = float(close.iloc[-1] / close.iloc[-MOM_BARS - 1] - 1) * 100
    n_ret = float(nclose.iloc[-1] / nclose.iloc[-MOM_BARS - 1] - 1) * 100
    rel_mom = s_ret - n_ret

    # Beta from aligned daily returns over the last 60 sessions.
    r = close.pct_change().dropna()
    nr = nclose.pct_change().dropna()
    common = r.index.intersection(nr.index)[-BETA_BARS:]
    if len(common) < BETA_BARS // 2:
        return {}, "short_history"
    rv, nv = r.loc[common].to_numpy(float), nr.loc[common].to_numpy(float)
    var = float(np.var(nv, ddof=1))
    if var <= 0:
        return {}, "short_history"
    beta = float(np.cov(rv, nv, ddof=1)[0, 1] / var)

    # Turnover: 20-session median of close × volume, in ₹ Cr.
    if "Volume" not in hist:
        return {}, "no_volume"
    vol = _before(hist["Volume"], call.entry).reindex(close.index)
    turn = (close * vol).dropna().iloc[-TURN_BARS:]
    turn = turn[turn > 0]
    if len(turn) < TURN_BARS // 2:
        return {}, "no_volume"
    log_turn = math.log10(float(np.median(turn.to_numpy(float))) / 1e7)

    # Market cap at entry: snapshot cap scaled by price(entry)/price(snapshot).
    cap = _f((fund or {}).get("market_cap"))
    snap = _d((fund or {}).get("snapshot_date"))
    if not cap or cap <= 0 or snap is None:
        return {}, "no_market_cap"
    full = hist["Close"].dropna()
    at_snap = _before(full, snap + timedelta(days=1))
    if len(at_snap) == 0:
        return {}, "no_market_cap"
    mcap_entry = cap * float(close.iloc[-1]) / float(at_snap.iloc[-1])
    if mcap_entry <= 0:
        return {}, "no_market_cap"

    return {
        "beta": beta,
        "rel_mom": rel_mom,
        "log_mcap": math.log10(mcap_entry),
        "log_turn": log_turn,
        "sector": (fund or {}).get("sector") or "Unknown",
    }, None


# ─────────────────────────────────────────────────────────────────────────────
# Regression (pure)
# ─────────────────────────────────────────────────────────────────────────────

def references(rows: list[dict]) -> dict[str, float]:
    """Centring points: beta 1, momentum 0, size and turnover at the sample median."""
    return {"beta": REF_BETA, "rel_mom": 0.0,
            "log_mcap": float(np.median([r["log_mcap"] for r in rows])),
            "log_turn": float(np.median([r["log_turn"] for r in rows]))}


def design(rows: list[dict]) -> tuple[np.ndarray, list[str]]:
    """Design matrix: intercept, centred numeric characteristics, demeaned sector dummies."""
    n = len(rows)
    cols = [np.ones(n)]
    names = ["intercept"]
    refs = references(rows)
    for k in NUMERIC:
        cols.append(np.array([(r[k] - refs[k]) / SCALE[k] for r in rows], float))
        names.append(k)
    counts: dict[str, int] = {}
    for r in rows:
        counts[r["sector"]] = counts.get(r["sector"], 0) + 1
    big = sorted(s for s, c in counts.items() if c >= MIN_SECTOR_ROWS)
    # Leave one large sector out when every row is in a large sector; otherwise the
    # small-sector rows form the omitted group.
    if big and sum(counts[s] for s in big) == n:
        big = big[1:]
    for s in big:
        d = np.array([1.0 if r["sector"] == s else 0.0 for r in rows])
        cols.append(d - d.mean())
        names.append(f"sector:{s}")
    return np.column_stack(cols), names


def fit(rows: list[dict]) -> FitResult:
    """
    OLS of alpha on characteristics. Each row needs alpha, entry (date) and the
    keys characteristics() returns. Rows with a missing value are counted, not imputed.
    """
    complete, dropped = [], {}
    for r in rows:
        if r.get("reason"):
            dropped[r["reason"]] = dropped.get(r["reason"], 0) + 1
            continue
        if _f(r.get("alpha")) is None or any(_f(r.get(k)) is None for k in NUMERIC):
            dropped["missing_value"] = dropped.get("missing_value", 0) + 1
            continue
        complete.append(r)

    weeks = [week_of(r["entry"]) for r in complete]
    g = len(set(weeks))
    res = FitResult(ok=False, n=len(complete), weeks=g, dropped=dropped)
    if len(complete) < MIN_ROWS or g < MIN_WEEKS:
        res.reason = (f"insufficient data: {len(complete)} complete rows over {g} weeks "
                      f"(need >= {MIN_ROWS} rows and >= {MIN_WEEKS} weeks)")
        return res

    y = np.array([float(r["alpha"]) for r in complete])
    X, names = design(complete)
    k = X.shape[1]
    refs = references(complete)
    res.ref_mcap_cr, res.ref_turn_cr = 10 ** refs["log_mcap"], 10 ** refs["log_turn"]
    res.raw_mean = cluster_mean(y, weeks)

    xtx_inv = np.linalg.pinv(X.T @ X)
    res.rank_deficient = int(np.linalg.matrix_rank(X)) < k
    beta = xtx_inv @ X.T @ y
    u = y - X @ beta
    ss_tot = float(np.sum((y - y.mean()) ** 2))
    res.r2 = 1 - float(np.sum(u ** 2)) / ss_tot if ss_tot > 0 else float("nan")

    meat = np.zeros((k, k))
    for w in set(weeks):
        idx = [i for i, wi in enumerate(weeks) if wi == w]
        s = X[idx].T @ u[idx]
        meat += np.outer(s, s)
    n = len(y)
    adj = (g / (g - 1)) * ((n - 1) / max(n - k, 1))
    cov = adj * xtx_inv @ meat @ xtx_inv
    se = np.sqrt(np.clip(np.diag(cov), 0, None))
    t = t90(g - 1)

    coefs = [Coef(nm, float(b), float(b - t * s), float(b + t * s))
             for nm, b, s in zip(names, beta, se)]
    res.intercept, res.coefs = coefs[0], coefs[1:]
    res.ok = True
    return res


def naive_se(rows: list[dict]) -> np.ndarray:
    """Classical (non-clustered) OLS standard errors, for comparison in tests and reports."""
    y = np.array([float(r["alpha"]) for r in rows])
    X, _ = design(rows)
    xtx_inv = np.linalg.pinv(X.T @ X)
    u = y - X @ (xtx_inv @ X.T @ y)
    s2 = float(u @ u) / max(len(y) - X.shape[1], 1)
    return np.sqrt(np.diag(s2 * xtx_inv))


# ─────────────────────────────────────────────────────────────────────────────
# Report (pure)
# ─────────────────────────────────────────────────────────────────────────────

def _fmt(c: Coef) -> str:
    return f"{c.est:+.2f} [{c.lo:+.2f}, {c.hi:+.2f}]"


def _verdict(res: FitResult) -> str:
    ic = res.intercept
    if ic.lo > 0:
        return "residual alpha is positive: the 90 % interval is above zero."
    if ic.hi < 0:
        return "residual alpha is negative: the 90 % interval is below zero."
    return "residual alpha is not distinguishable from zero (the 90 % interval includes 0)."


def render(name: str, total: int, deduped: int, res: FitResult) -> str:
    """Markdown block for one dataset."""
    lines = [f"**{DATASETS.get(name, name)}** — {total} rows, {deduped} after one call per symbol per "
             f"{DEDUPE_DAYS} days."]
    if res.dropped:
        lines.append("Rows without complete characteristics: "
                     + ", ".join(f"{k} {v}" for k, v in sorted(res.dropped.items())) + ".")
    if not res.ok:
        lines.append(f"_Not fitted — {res.reason}._")
        return "\n\n".join(lines)
    m, lo, hi = res.raw_mean
    lines.append(f"Fitted on n = {res.n} calls over {res.weeks} entry weeks. "
                 f"Mean raw alpha {m:+.2f} pts [{lo:+.2f}, {hi:+.2f}] (90 %, weekly clusters). "
                 f"The intercept refers to beta 1, no momentum tilt, a ₹{res.ref_mcap_cr:,.0f} Cr "
                 f"market cap and ₹{res.ref_turn_cr:,.1f} Cr/day turnover (the sample medians).")
    table = ["| Term | Estimate, pts of alpha [90 % interval] |", "|---|---|",
             f"| **Residual alpha (intercept)** | **{_fmt(res.intercept)}** |"]
    for c in res.coefs:
        label = LABELS.get(c.name, c.name.replace("sector:", "sector: "))
        table.append(f"| {label} | {_fmt(c)} |")
    lines.append("\n".join(table))
    tail = f"R² = {res.r2:.3f}. Verdict: {_verdict(res)}"
    if res.rank_deficient:
        tail += " Warning: the design matrix is rank-deficient; read the coefficients with care."
    lines.append(tail)
    return "\n\n".join(lines)


METHOD_NOTE = (
    "OLS of each call's alpha on characteristics known before entry. The intercept is the "
    "expected alpha for a stock with beta 1, no 6-month momentum tilt vs the Nifty, the sample's "
    "median market cap and turnover, and its average sector mix; a small-cap tilt shows as a "
    "negative market-cap slope. Alpha is in percentage points. Errors are clustered by entry week. Market cap at entry = cached screener market cap × price(entry)/price(snapshot). "
    "Source: `agents/residual_alpha.py` (WP-025)."
)


# ─────────────────────────────────────────────────────────────────────────────
# I/O: loaders
# ─────────────────────────────────────────────────────────────────────────────

def _all(client, table: str, cols: str, apply) -> list[dict]:
    out, start, page = [], 0, 1000
    while True:
        q = apply(client.table(table).select(cols)).range(start, start + page - 1)
        rows = q.execute().data or []
        out.extend(rows)
        if len(rows) < page:
            return out
        start += page


def _yf(symbol: Any) -> Optional[str]:
    s = str(symbol or "").strip().upper()
    if not s:
        return None
    if s.endswith((".NS", ".BO")) or s.startswith("^"):
        return s
    try:
        from data.symbol_map import resolve_yf
        return resolve_yf(s) or f"{s}.NS"
    except Exception as exc:
        log.warning("residual_alpha: symbol resolution failed for %s: %s", s, exc)
        return f"{s}.NS"


def load_datasets(client) -> dict[str, list[Call]]:
    """The three datasets, before deduplication."""
    out: dict[str, list[Call]] = {}

    rows = _all(client, "recommendation_outcomes", "symbol,action,rec_date,alpha_t90",
                lambda q: q.not_.is_("alpha_t90", "null").eq("action", "BUY"))
    # alpha_t90 / alpha_t30 are stored as fractions (outcome_tracker, candidate_ledger);
    # paper alpha_pct is already in percent. Everything here is in percentage points.
    out["outcomes"] = [Call(y, d, a * 100) for r in rows
                       if (y := _yf(r.get("symbol"))) and (d := _d(r.get("rec_date")))
                       and (a := _f(r.get("alpha_t90"))) is not None]

    rows = _all(client, "paper_portfolio_positions", "symbol,yf_symbol,entry_date,alpha_pct,status",
                lambda q: q.eq("status", "CLOSED").not_.is_("alpha_pct", "null"))
    out["paper"] = [Call(y, d, a) for r in rows
                    if (y := _yf(r.get("yf_symbol") or r.get("symbol"))) and (d := _d(r.get("entry_date")))
                    and (a := _f(r.get("alpha_pct"))) is not None]

    try:
        rows = _all(client, "candidates", "symbol,yf_symbol,run_date,alpha_t30",
                    lambda q: q.not_.is_("alpha_t30", "null"))
    except Exception as exc:
        log.warning("residual_alpha: candidates table unreadable: %s", exc)
        rows = []
    out["candidates"] = [Call(y, d, a * 100) for r in rows
                         if (y := _yf(r.get("yf_symbol") or r.get("symbol"))) and (d := _d(r.get("run_date")))
                         and (a := _f(r.get("alpha_t30"))) is not None]
    return out


def load_fundamentals(client, yf_symbols: Iterable[str]) -> dict[str, dict]:
    """{yf_symbol: {market_cap (₹ Cr), sector, snapshot_date}} from the persistent fundamentals cache."""
    by_base: dict[str, list[str]] = {}
    for s in set(yf_symbols):
        by_base.setdefault(s.split(".")[0], []).append(s)
    out: dict[str, dict] = {}
    bases = sorted(by_base)
    for i in range(0, len(bases), 200):
        chunk = bases[i:i + 200]
        rows = (client.table("fundamentals_cache").select("symbol,payload,fetched_at")
                .eq("kind", "snapshot").in_("symbol", chunk).execute().data or [])
        for r in rows:
            p = r.get("payload") or {}
            # The cache stores market cap in rupees for every source (fetchers.py and
            # trendlyne_fetcher.py multiply crores by 1e7); convert to ₹ Cr here.
            cap = _f(p.get("market_cap"))
            rec = {"market_cap": cap / 1e7 if cap else None, "sector": p.get("sector"),
                   "snapshot_date": _d(r.get("fetched_at"))}
            for y in by_base.get(r.get("symbol"), []):
                out[y] = rec
    return out


def fetch_history(yf_symbols: Iterable[str], start: date, end: date,
                  fields: tuple[str, ...] = ("Close", "Volume"),
                  include_nifty: bool = True) -> dict[str, Any]:
    """{ticker: DataFrame[fields]} adjusted daily bars, batch downloads of 150 tickers.
    Also used by agents/postmortem.py (fields High/Low/Close, no Nifty)."""
    import pandas as pd
    import yfinance as yf

    syms = sorted(set(yf_symbols) | ({NIFTY} if include_nifty else set()))
    out: dict[str, Any] = {}
    for i in range(0, len(syms), 150):
        chunk = syms[i:i + 150]
        try:
            df = yf.download(chunk, start=str(start), end=str(end + timedelta(days=1)),
                             interval="1d", auto_adjust=True, threads=True)
        except Exception as exc:
            log.warning("residual_alpha: price download failed for %d symbols: %s", len(chunk), exc)
            continue
        if df is None or df.empty:
            log.warning("residual_alpha: empty price download for %d symbols", len(chunk))
            continue
        for sym in chunk:
            try:
                if isinstance(df.columns, pd.MultiIndex):
                    sub = pd.DataFrame({f: df[f][sym] for f in fields})
                else:
                    sub = df[list(fields)].copy()
            except KeyError:
                continue
            sub = sub.dropna(subset=["Close"])
            if sub.empty:
                continue
            idx = pd.to_datetime(sub.index)
            if getattr(idx, "tz", None) is not None:
                idx = idx.tz_localize(None)
            sub.index = idx
            out[sym] = sub
    return out


def analyse(client) -> list[tuple[str, int, int, FitResult]]:
    """Load, characterise and fit every dataset. Returns (name, total, deduped, result) per dataset."""
    data = load_datasets(client)
    deduped = {k: dedupe(v) for k, v in data.items()}
    calls = [c for v in deduped.values() for c in v]
    if not calls:
        return [(k, len(data[k]), 0, fit([])) for k in DATASETS]
    syms = {c.symbol for c in calls}
    start = min(c.entry for c in calls) - timedelta(days=int(MOM_BARS * 1.6) + 20)
    fund = load_fundamentals(client, syms)
    snap_dates = [f["snapshot_date"] for f in fund.values() if f.get("snapshot_date")]
    end = max([c.entry for c in calls] + snap_dates)
    hist = fetch_history(syms, start, end)
    nifty = hist.get(NIFTY)

    results = []
    for name in DATASETS:
        rows = []
        for c in deduped.get(name, []):
            vals, reason = characteristics(c, hist.get(c.symbol), nifty, fund.get(c.symbol))
            rows.append({"alpha": c.alpha, "entry": c.entry, "reason": reason, **vals})
        results.append((name, len(data.get(name, [])), len(deduped.get(name, [])), fit(rows)))
    return results


def report(client) -> str:
    """Markdown report for every dataset (used by the script and the evidence pack)."""
    parts = [render(*r) for r in analyse(client)]
    return "\n\n".join(parts + [f"_{METHOD_NOTE}_"])
