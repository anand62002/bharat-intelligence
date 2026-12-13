"""
agents/exposure_gate.py — portfolio exposure gate, shadow first (WP-027, ADR-009)

Why this exists
---------------
Every BUY is decided one symbol at a time. Nothing asks the questions a trader
asks before adding a position: how much should be deployed in this market, is
the book in a drawdown that calls for a pause, and does this order break a
concentration, liquidity or earnings rule? The pattern follows tradermonty's
Exposure Coach / Drawdown Circuit Breaker / Pre-Trade Discipline Gate skills and
trader-skill's trader-risk PASS/BLOCK, re-implemented here. No LLM.

What it computes
----------------
Once per run, ``market_state()``:
  ceiling_pct        share of capital that may be deployed: 100, −20 per regime
                     step below neutral (HIGH_VOLATILITY 1, BEAR 2), −10 per Nifty
                     distribution day above 4 in the last 25 sessions, floor 20
  distribution_days  sessions where the Nifty fell ≥ 0.2 % on market turnover above
                     the prior session's (turnover = Σ turnover_lacs per trade_date
                     in stock_delivery_daily; yfinance ^NSEI volume is unreliable)
  drawdown_state     TRADING_ALLOWED | COOLDOWN (≥ 8 %) | HALTED (≥ 15 %), from the
                     worse of the paper book's and the real holdings' peak-to-now
                     drawdown over a year
Per BUY, ``pretrade_check()`` → PASS | BLOCK with five checks: earnings within 7
days, liquidity tier LOW/ILLIQUID, sector weight after the trade > 30 %, ≥ 2
holdings with 60-session correlation > 0.75, single position after the trade
> 10 %. Any FAIL → BLOCK. A check that cannot be evaluated is UNKNOWN, reported
and never passed silently.

Shadow mode
-----------
``data/decision_config.py::EXPOSURE_GATE_MODE = "shadow"``: verdicts are stored on
recommendations.metadata.exposure_gate, on the candidate ledger row (features
.exposure_gate) and the market state on daily_runs.details.market_state. Nothing
else changes — action, size and paper positions are identical with the gate on or
off (tested). "enforce" needs the ADR-009 evidence first.

Conventions
-----------
- Real-holdings drawdown = today's quantities valued at each day's adjusted close
  over the last year (holdings without price history are excluded and named).
  The latest portfolio_risk snapshot was meant to supply this, but it stores the
  1-year MAXIMUM drawdown (not the current one) and was not saved after 2026-09-18.
- Paper-book drawdown: equity_t = C + total_pnl_t with C = the largest capital
  deployed in the window; drawdown = (peak equity − today's) / peak equity.
- Sector names for holdings come from the fundamentals cache (the same source as
  the candidate's sector), falling back to portfolio_holdings.sector.
- Never raises out of the public functions: a failure logs WARNING and the state
  is UNAVAILABLE (market) or the check is UNKNOWN (trade).
"""

from __future__ import annotations

import logging
import math
from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Any, Callable, Iterable, Optional

from data import decision_config as cfg

log = logging.getLogger(__name__)

PASS, FAIL, UNKNOWN = "PASS", "FAIL", "UNKNOWN"
BLOCK = "BLOCK"
TRADING_ALLOWED, COOLDOWN, HALTED = "TRADING_ALLOWED", "COOLDOWN", "HALTED"
UNAVAILABLE = "UNAVAILABLE"
NIFTY = "^NSEI"


def mode() -> str:
    m = str(getattr(cfg, "EXPOSURE_GATE_MODE", "off") or "off").lower()
    return m if m in ("off", "shadow", "enforce") else "off"


def enabled() -> bool:
    return mode() != "off"


def _f(v: Any) -> Optional[float]:
    try:
        x = float(v)
    except (TypeError, ValueError):
        return None
    return x if math.isfinite(x) else None


def _base(symbol: str) -> str:
    return str(symbol or "").upper().split(".")[0]


def _yf(symbol: str) -> str:
    s = str(symbol or "").upper()
    return s if s.endswith((".NS", ".BO")) or s.startswith("^") else f"{s}.NS"


# ─────────────────────────────────────────────────────────────────────────────
# Market state (pure)
# ─────────────────────────────────────────────────────────────────────────────

def distribution_days(nifty_close: dict[date, float], turnover: dict[date, float],
                      window: int = cfg.DISTRIBUTION_WINDOW_SESSIONS) -> tuple[Optional[int], int]:
    """
    (count, sessions_used) over the last `window` sessions that have both a Nifty
    close and market turnover; count is None when fewer than
    DISTRIBUTION_MIN_SESSIONS are usable.
    """
    days = sorted(d for d in nifty_close if d in turnover and nifty_close[d] and turnover[d])
    pairs = list(zip(days[:-1], days[1:]))[-window:]
    if len(pairs) < cfg.DISTRIBUTION_MIN_SESSIONS:
        return None, len(pairs)
    n = 0
    for prev, cur in pairs:
        chg = nifty_close[cur] / nifty_close[prev] - 1
        if chg <= -cfg.DISTRIBUTION_DROP_PCT / 100 and turnover[cur] > turnover[prev]:
            n += 1
    return n, len(pairs)


def ceiling_pct(regime: Optional[str], dist_days: Optional[int]) -> float:
    """Exposure ceiling. An unknown input contributes no cut (it is reported in inputs)."""
    steps = cfg.EXPOSURE_REGIME_STEPS.get(str(regime or "").upper(), 0)
    c = cfg.EXPOSURE_CEILING_BASE_PCT - cfg.EXPOSURE_REGIME_STEP_PCT * steps
    if dist_days is not None:
        c -= cfg.DISTRIBUTION_STEP_PCT * max(0, dist_days - cfg.DISTRIBUTION_FREE_DAYS)
    return max(cfg.EXPOSURE_CEILING_FLOOR_PCT, c)


def drawdown_pct(values: Iterable[Optional[float]]) -> Optional[float]:
    """Peak-to-latest drawdown in % (≥ 0) of a value series; None when empty."""
    vals = [v for v in (_f(x) for x in values) if v is not None and v > 0]
    if not vals:
        return None
    peak = max(vals)
    return max(0.0, (peak - vals[-1]) / peak * 100)


def paper_drawdown_pct(snapshots: list[dict]) -> tuple[Optional[float], Optional[float]]:
    """
    (drawdown %, exposure %) of the paper book from paper_portfolio_snapshots rows
    ordered by date. Capital C = the most ever deployed in the window.
    """
    rows = [r for r in snapshots if _f(r.get("total_pnl")) is not None]
    if not rows:
        return None, None
    cap = max((_f(r.get("total_invested")) or 0) for r in rows)
    if cap <= 0:
        return None, None
    dd = drawdown_pct(cap + _f(r["total_pnl"]) for r in rows)
    exposure = (_f(rows[-1].get("total_invested")) or 0) / cap * 100
    return dd, exposure


def holdings_value_series(holdings: list[dict], closes: dict[str, Any]) -> tuple[list[float], list[str]]:
    """Σ qty × adjusted close per day for holdings with history; also the symbols excluded."""
    import pandas as pd
    cols, missing = {}, []
    for h in holdings:
        df = closes.get(h["yf_symbol"])
        qty = _f(h.get("qty"))
        if df is None or len(df) == 0 or not qty:
            missing.append(h["yf_symbol"])
            continue
        cols[h["yf_symbol"]] = df["Close"] * qty
    if not cols:
        return [], missing
    frame = pd.DataFrame(cols).sort_index().ffill().dropna()
    return [float(v) for v in frame.sum(axis=1)], missing


def drawdown_state(dd: Optional[float]) -> str:
    if dd is None:
        return UNKNOWN
    if dd >= cfg.DRAWDOWN_HALT_PCT:
        return HALTED
    if dd >= cfg.DRAWDOWN_COOLDOWN_PCT:
        return COOLDOWN
    return TRADING_ALLOWED


def build_market_state(regime_row: Optional[dict], nifty_close: dict[date, float],
                       turnover: dict[date, float], paper_snapshots: list[dict],
                       holdings_values: list[float], missing_holdings: list[str],
                       run_date: date) -> dict:
    """Assemble the market state from already-loaded inputs (pure)."""
    regime = (regime_row or {}).get("regime")
    dist, used = distribution_days(nifty_close, turnover)
    paper_dd, exposure = paper_drawdown_pct(paper_snapshots)
    hold_dd = drawdown_pct(holdings_values)
    dds = [d for d in (paper_dd, hold_dd) if d is not None]
    worst = max(dds) if dds else None
    ceiling = ceiling_pct(regime, dist)
    missing = [k for k, v in (("regime", regime), ("distribution_days", dist),
                              ("paper_drawdown", paper_dd), ("holdings_drawdown", hold_dd)) if v is None]
    return {
        "as_of": run_date.isoformat(),
        "status": "PARTIAL" if missing else "OK",
        "ceiling_pct": round(ceiling, 1),
        "drawdown_state": drawdown_state(worst),
        "distribution_days": dist,
        "exposure_pct": None if exposure is None else round(exposure, 1),
        "above_ceiling": None if exposure is None else exposure > ceiling,
        "inputs": {
            "regime": regime,
            "regime_date": (regime_row or {}).get("regime_date"),
            "breadth_state": (regime_row or {}).get("breadth_state"),
            "distribution_sessions": used,
            "paper_drawdown_pct": None if paper_dd is None else round(paper_dd, 2),
            "holdings_drawdown_pct": None if hold_dd is None else round(hold_dd, 2),
            "holdings_without_history": missing_holdings,
            "missing": missing,
        },
    }


def unavailable(run_date: date, reason: str) -> dict:
    return {"as_of": run_date.isoformat(), "status": UNAVAILABLE, "error": reason[:300],
            "ceiling_pct": None, "drawdown_state": UNKNOWN, "distribution_days": None,
            "exposure_pct": None, "above_ceiling": None, "inputs": {}}


def summary_line(ms: dict) -> str:
    if ms.get("status") == UNAVAILABLE:
        return f"exposure gate [{mode()}]: market_state UNAVAILABLE — {ms.get('error')}"
    i = ms.get("inputs") or {}
    return (f"exposure gate [{mode()}]: market_state {ms['status']} ceiling={ms['ceiling_pct']}% "
            f"drawdown={ms['drawdown_state']} (paper {i.get('paper_drawdown_pct')}%, "
            f"holdings {i.get('holdings_drawdown_pct')}%) distribution_days={ms['distribution_days']} "
            f"regime={i.get('regime')} exposure={ms.get('exposure_pct')}%")


# ─────────────────────────────────────────────────────────────────────────────
# Pre-trade checks (pure given inputs)
# ─────────────────────────────────────────────────────────────────────────────

def _check(name: str, status: str, detail: str) -> dict:
    return {"name": name, "status": status, "detail": detail}


def check_earnings(earnings: Optional[dict]) -> dict:
    if not earnings or earnings.get("source") == "error":
        return _check("earnings", UNKNOWN, "earnings calendar unreadable")
    if earnings.get("has_upcoming_earnings"):
        return _check("earnings", FAIL, f"results on {earnings.get('earnings_date')} "
                                         f"({earnings.get('days_until')} days)")
    return _check("earnings", PASS, f"no results within {cfg.GATE_EARNINGS_DAYS} days")


def check_liquidity(tier: Optional[str]) -> dict:
    t = str(tier or "").upper()
    if not t or t == "UNKNOWN":
        return _check("liquidity", UNKNOWN, "liquidity tier unavailable")
    if t in cfg.GATE_ILLIQUID_TIERS:
        return _check("liquidity", FAIL, f"liquidity tier {t}")
    return _check("liquidity", PASS, f"liquidity tier {t}")


def check_sector(sector: Optional[str], position_pct: Optional[float],
                 sector_values: dict[str, float], book_value: float) -> dict:
    if not sector:
        return _check("sector", UNKNOWN, "sector unknown")
    if position_pct is None:
        return _check("sector", UNKNOWN, "position size unknown")
    if book_value <= 0:
        return _check("sector", UNKNOWN, "no holdings book to weigh against")
    trade = position_pct / 100 * book_value
    held = sector_values.get(sector.strip().lower(), 0.0)
    after = (held + trade) / (book_value + trade) * 100
    status = FAIL if after > cfg.GATE_MAX_SECTOR_PCT else PASS
    return _check("sector", status, f"{sector} {after:.1f}% of book after the trade "
                                    f"(limit {cfg.GATE_MAX_SECTOR_PCT:.0f}%)")


def check_position(symbol: str, position_pct: Optional[float],
                   holding_values: dict[str, float], book_value: float) -> dict:
    if position_pct is None:
        return _check("position", UNKNOWN, "position size unknown")
    if book_value <= 0:
        after = 100.0 if position_pct > 0 else 0.0
    else:
        trade = position_pct / 100 * book_value
        after = (holding_values.get(_base(symbol), 0.0) + trade) / (book_value + trade) * 100
    status = FAIL if after > cfg.GATE_MAX_POSITION_PCT else PASS
    return _check("position", status, f"{after:.1f}% of book after the trade "
                                      f"(limit {cfg.GATE_MAX_POSITION_PCT:.0f}%)")


def check_correlation(symbol: str, closes: dict[str, Any], holding_yf: list[str]) -> dict:
    import pandas as pd
    cand = closes.get(_yf(symbol))
    if cand is None or len(cand) < cfg.GATE_CORR_SESSIONS // 2:
        return _check("correlation", UNKNOWN, "no recent price history for the candidate")
    n = cfg.GATE_CORR_SESSIONS
    c = cand["Close"].pct_change().dropna().tail(n)
    hits, tested = [], 0
    for y in holding_yf:
        if _base(y) == _base(symbol) or y not in closes:
            continue
        h = closes[y]["Close"].pct_change().dropna().tail(n)
        both = pd.concat([c, h], axis=1, join="inner").dropna()
        if len(both) < n // 2:
            continue
        tested += 1
        r = both.iloc[:, 0].corr(both.iloc[:, 1])
        if r is not None and math.isfinite(r) and r > cfg.GATE_CORR_THRESHOLD:
            hits.append(f"{_base(y)} {r:.2f}")
    if tested == 0:
        return _check("correlation", UNKNOWN, "no holding with enough overlapping history")
    status = FAIL if len(hits) >= cfg.GATE_CORR_MIN_HOLDINGS else PASS
    return _check("correlation", status,
                  f"{len(hits)} of {tested} holdings above {cfg.GATE_CORR_THRESHOLD}"
                  + (f": {', '.join(hits)}" if hits else ""))


def verdict(checks: list[dict]) -> str:
    return BLOCK if any(c["status"] == FAIL for c in checks) else PASS


# ─────────────────────────────────────────────────────────────────────────────
# Run context: loads once, answers per symbol
# ─────────────────────────────────────────────────────────────────────────────

_TURNOVER_CACHE: dict[date, float] = {}    # past sessions never change; worker process reuses


@dataclass
class GateContext:
    run_date: date
    market: dict
    holdings: list[dict] = field(default_factory=list)     # {symbol, yf_symbol, qty, value, sector}
    closes: dict[str, Any] = field(default_factory=dict)   # yf → DataFrame[Close]
    fetch: Optional[Callable[[list[str]], dict]] = None    # lazy loader for a missed candidate

    @property
    def book_value(self) -> float:
        return sum(h["value"] for h in self.holdings)

    def sector_values(self) -> dict[str, float]:
        out: dict[str, float] = {}
        for h in self.holdings:
            k = str(h.get("sector") or "").strip().lower()
            if k:
                out[k] = out.get(k, 0.0) + h["value"]
        return out

    def holding_values(self) -> dict[str, float]:
        return {_base(h["symbol"]): h["value"] for h in self.holdings}

    def check(self, symbol: str, *, sector: Optional[str], position_pct: Optional[float],
              liquidity_tier: Optional[str] = None, earnings: Optional[dict] = None) -> dict:
        """Pre-trade verdict for one BUY candidate. Never raises."""
        checks: list[dict] = []
        try:
            if earnings is None:
                earnings = _earnings(symbol)
            checks.append(check_earnings(earnings))
            if liquidity_tier is None:
                liquidity_tier = _liquidity(symbol, position_pct, self.book_value)
            checks.append(check_liquidity(liquidity_tier))
            checks.append(check_sector(sector, position_pct, self.sector_values(), self.book_value))
            if _yf(symbol) not in self.closes and self.fetch:
                try:
                    self.closes.update(self.fetch([_yf(symbol)]))
                except Exception as exc:
                    log.warning("exposure gate: price history for %s unavailable: %s", symbol, exc)
            checks.append(check_correlation(symbol, self.closes, [h["yf_symbol"] for h in self.holdings]))
            checks.append(check_position(symbol, position_pct, self.holding_values(), self.book_value))
        except Exception as exc:
            log.warning("exposure gate: pre-trade check for %s failed: %s", symbol, exc)
            done = {c["name"] for c in checks}
            checks += [_check(n, UNKNOWN, f"check failed: {exc}"[:200])
                       for n in ("earnings", "liquidity", "sector", "correlation", "position") if n not in done]
        m = self.market or {}
        return {
            "mode": mode(),
            "verdict": verdict(checks),
            "failed": [c["name"] for c in checks if c["status"] == FAIL],
            "unknown": [c["name"] for c in checks if c["status"] == UNKNOWN],
            "checks": checks,
            "position_pct": position_pct,
            "market": {k: m.get(k) for k in ("status", "ceiling_pct", "drawdown_state",
                                             "distribution_days", "exposure_pct", "above_ceiling")},
            "as_of": self.run_date.isoformat(),
        }


def _earnings(symbol: str) -> Optional[dict]:
    from agents.earnings_guard import check_pre_earnings
    return check_pre_earnings(symbol, days_window=cfg.GATE_EARNINGS_DAYS)


def _liquidity(symbol: str, position_pct: Optional[float], book_value: float) -> Optional[str]:
    from data.impact_cost import estimate_impact_cost
    trade = (position_pct or cfg.BASE_POSITION_PCT) / 100 * book_value if book_value > 0 else 5_00_000
    try:
        return estimate_impact_cost(symbol, trade_value_inr=max(trade, 1.0)).get("liquidity_tier")
    except Exception as exc:
        log.warning("exposure gate: impact cost for %s unavailable: %s", symbol, exc)
        return None


# ── Loaders ──────────────────────────────────────────────────────────────────

def _load_holdings(client) -> list[dict]:
    rows = (client.table("portfolio_holdings").select("symbol,yf_symbol,qty,current_price,avg_buy,sector")
            .eq("status", "OPEN").execute().data or [])
    out = []
    for r in rows:
        qty = _f(r.get("qty")) or 0
        px = _f(r.get("current_price")) or _f(r.get("avg_buy")) or 0
        # Same alias resolution as portfolio_risk: some rows still store a brand
        # name (IHCL.NS, HITACHIENERGYINDIA.NS) that yfinance does not serve.
        from agents.portfolio_risk import _resolve_yf_symbol
        yf = _resolve_yf_symbol(r.get("symbol") or "", r.get("yf_symbol"))
        out.append({"symbol": r.get("symbol"), "yf_symbol": yf or _yf(r.get("symbol")),
                    "qty": qty, "value": qty * px, "sector": r.get("sector")})
    return out


def _cache_sectors(client, holdings: list[dict]) -> None:
    """Holdings' sectors from the fundamentals cache — the candidate's taxonomy."""
    from agents.residual_alpha import load_fundamentals
    try:
        fund = load_fundamentals(client, [h["yf_symbol"] for h in holdings])
    except Exception as exc:
        log.warning("exposure gate: fundamentals cache unreadable, using holdings' own sectors: %s", exc)
        return
    for h in holdings:
        s = (fund.get(h["yf_symbol"]) or {}).get("sector")
        if s:
            h["sector"] = s


def _load_paper_snapshots(client, run_date: date) -> list[dict]:
    since = run_date - timedelta(days=cfg.DRAWDOWN_LOOKBACK_DAYS)
    return (client.table("paper_portfolio_snapshots").select("snapshot_date,total_invested,total_pnl")
            .gte("snapshot_date", since.isoformat()).order("snapshot_date").execute().data or [])


def _market_turnover(client, sessions: list[date]) -> dict[date, float]:
    """Σ turnover_lacs per trade_date (all series). Cached per process for past sessions."""
    out: dict[date, float] = {}
    for d in sessions:
        if d in _TURNOVER_CACHE:
            out[d] = _TURNOVER_CACHE[d]
            continue
        total, start, page = 0.0, 0, 1000
        while True:
            rows = (client.table("stock_delivery_daily").select("turnover_lacs")
                    .eq("trade_date", d.isoformat()).order("symbol").order("series")
                    .range(start, start + page - 1).execute().data or [])
            total += sum(_f(r.get("turnover_lacs")) or 0 for r in rows)
            if len(rows) < page:
                break
            start += page
        if total > 0:
            out[d] = total
            _TURNOVER_CACHE[d] = total
    return out


def _download(yf_symbols: list[str], start: date, end: date) -> dict[str, Any]:
    from agents.residual_alpha import fetch_history
    return fetch_history(yf_symbols, start, end, fields=("Close",), include_nifty=True)


def build_context(run_date: Optional[date] = None, client=None,
                  prefetch: Iterable[str] = ()) -> Optional[GateContext]:
    """
    Load everything the gate needs once per run. Returns None when the gate is
    off. A failure anywhere logs WARNING and yields market status UNAVAILABLE —
    per-trade checks still run on whatever loaded.
    """
    if not enabled():
        return None
    run_date = run_date or date.today()
    ctx = GateContext(run_date=run_date, market=unavailable(run_date, "not computed"))
    end = run_date
    start = run_date - timedelta(days=cfg.DRAWDOWN_LOOKBACK_DAYS + 10)
    ctx.fetch = lambda syms: _download(syms, run_date - timedelta(days=cfg.GATE_CORR_SESSIONS * 2), end)
    try:
        if client is None:
            from data.candidate_ledger import get_client
            client = get_client()
        if client is None:
            raise RuntimeError("no Supabase client")
        ctx.holdings = _load_holdings(client)
        _cache_sectors(client, ctx.holdings)
        syms = sorted({h["yf_symbol"] for h in ctx.holdings} | {_yf(s) for s in prefetch})
        ctx.closes = _download(syms, start, end)
        nifty = ctx.closes.get(NIFTY)
        nifty_close = ({d.date(): float(v) for d, v in nifty["Close"].items()}
                       if nifty is not None else {})
        sessions = sorted(nifty_close)[-(cfg.DISTRIBUTION_WINDOW_SESSIONS + 2):]
        turnover = _market_turnover(client, sessions)
        from agents.regime_detector import load_current_regime
        values, missing = holdings_value_series(ctx.holdings, ctx.closes)
        ctx.market = build_market_state(load_current_regime(), nifty_close, turnover,
                                        _load_paper_snapshots(client, run_date), values, missing, run_date)
    except Exception as exc:
        log.warning("exposure gate: market_state failed — gate UNAVAILABLE for this run: %s", exc)
        ctx.market = unavailable(run_date, f"{type(exc).__name__}: {exc}")
    log.info(summary_line(ctx.market))
    return ctx


def gate_counts(verdicts: Iterable[dict]) -> dict:
    """{n, pass, block, by_check: {name: n_failed}} for run logs and the evidence pack."""
    vs = [v for v in verdicts if v]
    by: dict[str, int] = {}
    for v in vs:
        for n in v.get("failed") or []:
            by[n] = by.get(n, 0) + 1
    return {"n": len(vs), "pass": sum(1 for v in vs if v.get("verdict") == PASS),
            "block": sum(1 for v in vs if v.get("verdict") == BLOCK), "by_check": by}


# ─────────────────────────────────────────────────────────────────────────────
# Evidence pack (ADR-009's pre-registered test, reported as data arrives)
# ─────────────────────────────────────────────────────────────────────────────

ADR_MIN_ROWS = 300
ADR_MIN_WEEKS = 8


def _week(d: Any) -> Optional[date]:
    try:
        x = date.fromisoformat(str(d)[:10])
    except (TypeError, ValueError):
        return None
    return x - timedelta(days=x.weekday())


def _beat_rate(rows: list[dict], col: str) -> str:
    """Beat-Nifty rate with a 90 % interval on weekly clusters."""
    import numpy as np
    from agents.shadow_model import cluster_rate
    ys = [1.0 if _f(r.get(col)) > 0 else 0.0 for r in rows]
    if not ys:
        return "n=0"
    rate, lo, hi, n = cluster_rate(np.array(ys), [_week(r.get("run_date")) for r in rows])
    return f"{rate * 100:.1f}% [{lo * 100:.1f}–{hi * 100:.1f}] (n={n})"


def render_evidence(rows: list[dict], market: Optional[dict] = None) -> str:
    """
    Ledger rows carrying features.exposure_gate → markdown: today's market state,
    share blocked by check, and PASS vs BLOCK beat-Nifty rates where labelled.
    """
    lines = [f"- Mode: `{mode()}` (data/decision_config.py EXPOSURE_GATE_MODE). Shadow changes nothing."]
    if market:
        lines.append(f"- Latest market state: {summary_line(market).split(': ', 1)[-1]}")
    gated = [r for r in rows if isinstance((r.get("features") or {}).get("exposure_gate"), dict)]
    if not gated:
        lines.append("- No gate verdicts recorded yet (first runs after WP-027 deploys).")
        return "\n".join(lines)
    vs = [r["features"]["exposure_gate"] for r in gated]
    c = gate_counts(vs)
    weeks = {_week(r.get("run_date")) for r in gated}
    lines += [f"- Verdicts: {c['n']} over {len(weeks)} weeks — PASS {c['pass']}, BLOCK {c['block']} "
              f"({c['block'] / c['n'] * 100:.0f}% blocked)", "",
              "| Check | FAIL | UNKNOWN | share failing |", "|---|---|---|---|"]
    for name in ("earnings", "liquidity", "sector", "correlation", "position"):
        fail = sum(1 for v in vs if name in (v.get("failed") or []))
        unk = sum(1 for v in vs if name in (v.get("unknown") or []))
        lines.append(f"| {name} | {fail} | {unk} | {fail / len(vs) * 100:.0f}% |")
    states: dict[str, int] = {}
    for v in vs:
        s = (v.get("market") or {}).get("drawdown_state") or UNKNOWN
        states[s] = states.get(s, 0) + 1
    lines += ["", f"- Drawdown state at decision: {states}"]
    for col, label in (("alpha_t30", "30 days (provisional)"), ("alpha_t90", "90 days (ADR-009 test)")):
        lab = [r for r in gated if _f(r.get(col)) is not None]
        p = [r for r in lab if r["features"]["exposure_gate"].get("verdict") == PASS]
        b = [r for r in lab if r["features"]["exposure_gate"].get("verdict") == BLOCK]
        lines += ["", f"**PASS vs BLOCK — beat Nifty at {label}**", "",
                  f"- PASS: {_beat_rate(p, col)}", f"- BLOCK: {_beat_rate(b, col)}"]
    lab90 = [r for r in gated if _f(r.get("alpha_t90")) is not None]
    w90 = {_week(r.get("run_date")) for r in lab90}
    ready = len(lab90) >= ADR_MIN_ROWS and len(w90) >= ADR_MIN_WEEKS
    lines += ["", f"- ADR-009 test needs ≥{ADR_MIN_ROWS} labelled rows over ≥{ADR_MIN_WEEKS} weeks: "
                  f"have {len(lab90)} over {len(w90)} — {'READY' if ready else 'not yet'}."]
    return "\n".join(lines)


def evidence(client) -> str:
    """Load gated ledger rows + the latest market state and render (evidence pack)."""
    rows, start, page = [], 0, 1000
    while True:
        chunk = (client.table("candidates").select("run_date,source,features,alpha_t30,alpha_t90")
                 .not_.is_("features->exposure_gate", "null")
                 .range(start, start + page - 1).execute().data or [])
        rows += chunk
        if len(chunk) < page:
            break
        start += page
    market = None
    try:
        dr = (client.table("daily_runs").select("details").in_("pipeline", ["discovery", "orchestrator"])
              .order("created_at", desc=True).limit(10).execute().data or [])
        market = next(((r.get("details") or {}).get("market_state") for r in dr
                       if (r.get("details") or {}).get("market_state")), None)
    except Exception as exc:
        log.warning("exposure gate evidence: daily_runs unreadable: %s", exc)
    return render_evidence(rows, market)
