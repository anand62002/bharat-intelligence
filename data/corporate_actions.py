"""
data/corporate_actions.py — put a stored price on today's split-adjusted basis (WP-034, ADR-006).

Why this exists
---------------
We store the price seen on the day of a call. yfinance re-states its whole price
history after every split or bonus, so a later price is on a different basis
from the stored one: a 2-for-1 split with a flat share price read as -50%.

Interface
---------
    factor(yf_symbol, entry_date, stored_entry) -> float | None
        Number to DIVIDE a stored price by. 1.0 = no adjustment needed.
        None = unknown: the caller must leave its value unresolved and count it,
        never fall back to the unadjusted price.
    adjusted_entry(yf_symbol, entry_date, stored_entry) -> float | None
        stored_entry / factor, or None.
    prefetch({yf_symbol: earliest entry_date})
        Optional: one batched download before calling factor() for many symbols.
    clear()
        Forget everything fetched (tests, or a caller that needs a fresh read).

The same factor applies to every level stored with that entry: divide the stop
and the target by it, and multiply a share quantity by it. The stored row itself
is never rewritten here.

How the factor is chosen
------------------------
yfinance reports both splits and bonuses as new shares per old share, on the
ex-date (2-for-1 split = 2.0, 1:1 bonus = 2.0, 1:2 bonus = 1.5).

Some stored entries were back-filled from history that was already adjusted, so
a split after the entry date does not prove the entry needs adjusting. The
stored price is compared with today's adjusted close on the entry date, and the
product of splits that best explains the ratio wins:

    ratio ~ 1                    already adjusted            -> 1.0
    ratio ~ all splits           never adjusted              -> their product
    ratio ~ the latest few       back-filled between splits  -> those only

A ratio that matches none of them (MATCH_TOLERANCE) returns None. A split on the
entry date itself is judged the same way: a pre-open entry holds the previous,
unsplit close; an intraday one is already on the new basis.

Limit: for a very small bonus (1:10 = 1.1) a normal day's move between the
stored price and that day's close can hide the difference, an error of at most
the size of the bonus.
"""

from __future__ import annotations

import logging
import math
import threading
import time
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Any, Mapping, Optional

import yfinance as yf

log = logging.getLogger(__name__)

CACHE_TTL_S = 1800.0        # one job run; a later job in the same worker refetches
BATCH_SIZE = 200            # symbols per yfinance download
LOOKBACK_DAYS = 100         # shortest history fetched, so calls of different ages share it
EDGE_DAYS = 10              # extra days before the entry, for weekends and holidays
COVERAGE_GAP_DAYS = 7       # history starting later than this after the entry may hide a split
MATCH_TOLERANCE = 1.25      # stored price vs adjusted close may differ by this much, either way


@dataclass(frozen=True)
class _History:
    since: date                              # start date requested
    close: Any                               # adjusted closes: naive daily index, no NaN
    splits: tuple[tuple[date, float], ...]   # (ex-date, new shares per old), oldest first


_cache: dict[str, tuple[float, Optional[_History]]] = {}   # None = lookup failed this run
_lock = threading.Lock()


def clear() -> None:
    with _lock:
        _cache.clear()


def _naive_days(series: Any) -> Any:
    """Same series on a tz-naive, midnight index (yfinance returns Asia/Kolkata for NSE)."""
    import pandas as pd
    idx = pd.DatetimeIndex(series.index)
    if idx.tz is not None:
        idx = idx.tz_localize(None)
    out = series.copy()
    out.index = idx.normalize()
    return out


def _download(symbols: list[str], since: date) -> dict[str, _History]:
    """
    Adjusted closes and splits since `since`. A symbol whose lookup failed is
    ABSENT from the result: yfinance signals failure with empty data, which
    must not be read as "no splits".
    """
    try:
        df = yf.download(symbols, start=str(since), interval="1d", auto_adjust=True, actions=True)
    except Exception as exc:
        log.warning("Split lookup failed for %d symbols (e.g. %s): %s", len(symbols), symbols[0], exc)
        return {}
    if df is None or df.empty:
        log.warning("Split lookup returned nothing for %d symbols (e.g. %s)", len(symbols), symbols[0])
        return {}
    out: dict[str, _History] = {}
    for sym in symbols:
        if ("Close", sym) not in df.columns or ("Stock Splits", sym) not in df.columns:
            continue
        close = _naive_days(df[("Close", sym)]).dropna()
        if close.empty:
            continue
        ratios = _naive_days(df[("Stock Splits", sym)]).dropna()
        splits = tuple(sorted((ts.date(), float(r)) for ts, r in ratios.items()
                              if r > 0 and r != 1.0))
        out[sym] = _History(since, close, splits)
    return out


def _start(entry_date: date) -> date:
    return min(entry_date, date.today() - timedelta(days=LOOKBACK_DAYS)) - timedelta(days=EDGE_DAYS)


def _cached(symbol: str, since: date) -> tuple[bool, Optional[_History]]:
    """(known, history). Not known when absent, expired, or fetched from a later start."""
    with _lock:
        hit = _cache.get(symbol)
    if hit is None or time.monotonic() - hit[0] > CACHE_TTL_S:
        return False, None
    if hit[1] is not None and hit[1].since > since:
        return False, None
    return True, hit[1]


def _store(symbol: str, history: Optional[_History]) -> None:
    with _lock:
        _cache[symbol] = (time.monotonic(), history)


def prefetch(entries: Mapping[str, date]) -> None:
    """
    Fetch many symbols in batches. `entries` maps yfinance symbol to its earliest
    entry date. Never raises; factor() retries a symbol this could not fetch.
    """
    todo = sorted(s for s, d in entries.items() if not _cached(s, _start(d))[0])
    for i in range(0, len(todo), BATCH_SIZE):
        chunk = todo[i:i + BATCH_SIZE]
        for sym, hist in _download(chunk, min(_start(entries[s]) for s in chunk)).items():
            _store(sym, hist)


def _history(symbol: str, entry_date: date) -> Optional[_History]:
    since = _start(entry_date)
    known, hist = _cached(symbol, since)
    if not known:
        hist = _download([symbol], since).get(symbol)
        _store(symbol, hist)
    return hist


def factor(yf_symbol: str, entry_date: date, stored_entry: Any) -> Optional[float]:
    """
    Number to divide `stored_entry` by to compare it with yfinance prices fetched
    today (see the module docstring). 1.0 when nothing needs adjusting; None when
    that cannot be established. Never raises for a failed lookup.
    """
    from agents.outcome_tracker import _close_near   # the one "price on a date" definition

    try:
        stored = float(stored_entry)
    except (TypeError, ValueError):
        stored = math.nan
    if not math.isfinite(stored) or stored <= 0:
        log.warning("[%s] split factor: unusable stored entry %r", yf_symbol, stored_entry)
        return None

    hist = _history(yf_symbol, entry_date)
    if hist is None:
        log.warning("[%s] split factor: lookup failed, entry %s", yf_symbol, entry_date)
        return None
    first_bar = hist.close.index[0].date()
    if first_bar > entry_date + timedelta(days=COVERAGE_GAP_DAYS):
        log.warning("[%s] split factor: history starts %s, after the entry on %s",
                    yf_symbol, first_bar, entry_date)
        return None

    ratios = [r for ex_date, r in hist.splits if ex_date >= entry_date]
    if not ratios:
        return 1.0

    then = _close_near(hist.close, entry_date)
    if then is None or then <= 0:
        log.warning("[%s] split factor: no adjusted close near %s", yf_symbol, entry_date)
        return None
    seen = stored / then
    candidates = [math.prod(ratios[i:]) for i in range(len(ratios) + 1)]   # all ... latest, none
    best = min(candidates, key=lambda c: abs(math.log(seen / c)))
    if abs(math.log(seen / best)) > math.log(MATCH_TOLERANCE):
        log.warning("[%s] split factor: stored %.2f vs adjusted close %.2f on %s matches none of %s",
                    yf_symbol, stored, then, entry_date, [round(c, 4) for c in candidates])
        return None
    return float(best)


def adjusted_entry(yf_symbol: str, entry_date: date, stored_entry: Any) -> Optional[float]:
    """`stored_entry` on today's split-adjusted basis, or None when factor() is unknown."""
    f = factor(yf_symbol, entry_date, stored_entry)
    return None if f is None else float(stored_entry) / f
