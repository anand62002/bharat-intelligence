"""
data/source_health.py — per-run call/failure counts for external data sources.

Why this exists
---------------
A fallback that works hides the failure it covers: when NSE's allIndices API
fails, sector P/E quietly comes from NSE MCP or yfinance, and the only trace is
a log line on Railway. This module counts every call to an instrumented source
during a job run, and data/run_log.log_daily_run() writes the counts into that
run's daily_runs row as details.source_health:

    {"nse_mcp":        {"calls": 1, "failures": 0, "avg_ms": 412, "last_error": null},
     "nse_allindices": {"calls": 1, "failures": 1, "avg_ms": 10031,
                        "last_error": "ReadTimeout(...)"},
     "nse_mcp_crosscheck": {"calls": 1, "failures": 0, "compared": 31, "max_abs_diff": 0.0}}

No new table: daily_runs is already the job ledger (WP-005). After a few days:

    select run_date, pipeline, details->'source_health'
    from daily_runs where details ? 'source_health' order by created_at desc;

Scope works like data/llm_utils.llm_usage_scope: a ContextVar holding a shared
mutable counter, so calls from the job thread, asyncio.run() inside it and
asyncio.to_thread() workers all land in the same run. Calls outside any scope
(API requests, bare thread pools) go to UNATTRIBUTED.
"""
from __future__ import annotations

import contextlib
import contextvars
import logging
import threading
from typing import Any, Iterator, Optional


log = logging.getLogger(__name__)


class SourceHealth:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._s: dict[str, dict] = {}

    def record(self, source: str, ok: bool, error: Any = None,
               latency_ms: Optional[float] = None, **extra: Any) -> None:
        with self._lock:
            e = self._s.setdefault(source, {"calls": 0, "failures": 0, "_ms": 0.0, "_n_ms": 0,
                                            "last_error": None})
            e["calls"] += 1
            if not ok:
                e["failures"] += 1
                e["last_error"] = str(error)[:300] if error is not None else "failed"
            if latency_ms is not None:
                e["_ms"] += float(latency_ms)
                e["_n_ms"] += 1
            e.update(extra)

    def as_dict(self) -> dict:
        with self._lock:
            out = {}
            for src, e in self._s.items():
                d = {k: v for k, v in e.items() if not k.startswith("_")}
                if e["_n_ms"]:
                    d["avg_ms"] = round(e["_ms"] / e["_n_ms"])
                out[src] = d
            return out

    def __bool__(self) -> bool:
        return bool(self._s)


UNATTRIBUTED = SourceHealth()
_current: contextvars.ContextVar[Optional[SourceHealth]] = contextvars.ContextVar(
    "source_health", default=None)


@contextlib.contextmanager
def source_health_scope() -> Iterator[SourceHealth]:
    """Count source calls for everything inside this block (one job run).

    Re-entrant: an inner scope reuses the outer one, so a job that writes its
    own daily_runs row inside tracked_job still sees every call.
    """
    outer = _current.get()
    if outer is not None:
        yield outer
        return
    health = SourceHealth()
    token = _current.set(health)
    try:
        yield health
    finally:
        _current.reset(token)


def record(source: str, ok: bool, error: Any = None,
           latency_ms: Optional[float] = None, **extra: Any) -> None:
    """Record one call. Never raises — accounting must not break a data fetch."""
    try:
        h = _current.get()
        (UNATTRIBUTED if h is None else h).record(source, ok, error, latency_ms, **extra)
    except Exception as exc:
        log.warning("source_health: could not record %s call: %s", source, exc)


def current_snapshot() -> dict:
    """Counts for the current run ({} outside a scope or when nothing was called)."""
    h = _current.get()
    return {} if h is None else h.as_dict()
