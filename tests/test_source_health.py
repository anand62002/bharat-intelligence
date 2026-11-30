"""
tests/test_source_health.py — external-source failures are counted in daily_runs.

A working fallback hides the failure it covers. data/source_health.py counts
calls and failures per source during a job run and log_daily_run() writes them
into details.source_health, so NSE MCP / allIndices reliability can be read
from the job ledger after a few days instead of from Railway logs.
"""
import asyncio
import json
import sys
from pathlib import Path
from unittest.mock import patch

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from data import nse_mcp  # noqa: E402
from data import run_log  # noqa: E402
from data import source_health as sh  # noqa: E402


def test_scope_counts_calls_failures_latency_and_extras():
    with sh.source_health_scope() as h:
        sh.record("nse_mcp", True, latency_ms=100)
        sh.record("nse_mcp", False, "timeout", latency_ms=300)
        sh.record("nse_mcp_crosscheck", True, compared=31, max_abs_diff=0.0)
    d = h.as_dict()
    assert d["nse_mcp"] == {"calls": 2, "failures": 1, "last_error": "timeout", "avg_ms": 200}
    assert d["nse_mcp_crosscheck"]["compared"] == 31 and d["nse_mcp_crosscheck"]["failures"] == 0


def test_nested_scope_reuses_the_outer_run():
    with sh.source_health_scope() as outer:
        with sh.source_health_scope() as inner:
            sh.record("x", True)
        assert inner is outer
    assert outer.as_dict()["x"]["calls"] == 1


def test_calls_inside_asyncio_and_threads_land_in_the_run():
    async def work():
        sh.record("a", True)
        await asyncio.to_thread(sh.record, "a", False, "boom")
    with sh.source_health_scope() as h:
        asyncio.run(work())
    assert h.as_dict()["a"]["calls"] == 2 and h.as_dict()["a"]["failures"] == 1


def test_log_daily_run_writes_source_health_into_details():
    rows = []

    class C:
        def table(self, _):
            return self
        def insert(self, row):
            rows.append(row); return self
        def execute(self):
            return None

    with sh.source_health_scope():
        sh.record("nse_allindices", False, "ReadTimeout")
        run_log.log_daily_run(C(), "orchestrator", symbols_processed=1, errors=0,
                              duration_seconds=1, status="OK", details={"reasons": {}})
    det = rows[0]["details"]
    assert det["reasons"] == {} and det["source_health"]["nse_allindices"]["failures"] == 1
    json.dumps(det)


def test_tracked_job_row_carries_source_health():
    rows = []
    with patch.object(run_log, "_supabase_client", return_value=object()), \
         patch.object(run_log, "log_daily_run", side_effect=lambda c, n, **kw: rows.append(kw)):
        run_log.tracked_job("sector_job")(lambda: sh.record("nse_mcp", False, "down") or {})()
    # the scope has closed when tracked_job writes its row; the counts must still be there
    assert rows[0]["details"]["source_health"]["nse_mcp"]["failures"] == 1


def test_no_source_health_key_when_nothing_was_called():
    rows = []

    class C:
        def table(self, _): return self
        def insert(self, row): rows.append(row); return self
        def execute(self): return None
    with sh.source_health_scope():
        run_log.log_daily_run(C(), "x", symbols_processed=0, errors=0, duration_seconds=0, status="OK")
    assert "source_health" not in rows[0]["details"]


def test_nse_mcp_records_success_and_failure():
    with sh.source_health_scope() as h:
        with patch.object(nse_mcp, "_call_tool", return_value={"ok": 1}):
            nse_mcp.call_tool("bhavcopy", "t")
        with patch.object(nse_mcp, "_call_tool", side_effect=nse_mcp.NSEMCPError("down")):
            with pytest.raises(nse_mcp.NSEMCPError):
                nse_mcp.call_tool("bhavcopy", "t")
    d = h.as_dict()["nse_mcp"]
    assert d["calls"] == 2 and d["failures"] == 1 and "down" in d["last_error"]


def test_allindices_failure_is_recorded():
    from agents import sector_valuation as sv
    sv.clear_cache()
    with sh.source_health_scope() as h, patch.dict(sys.modules, {"requests": None}):
        assert sv._fetch_nse_all_index_pes() == {}
    assert h.as_dict()["nse_allindices"]["failures"] == 1
    sv.clear_cache()


@pytest.mark.parametrize("mcp, api, ok, compared", [
    ({"NIFTY IT": 28.0, "NIFTY BANK": 15.0}, {"NIFTY IT": 28.0, "NIFTY BANK": 15.2}, True, 2),
    ({"NIFTY IT": 28.0}, {"NIFTY IT": 31.0}, False, 1),          # disagree by > 1 P/E point
    ({}, {"NIFTY IT": 28.0}, False, 0),                           # MCP unreachable
    ({"NIFTY IT": 28.0}, {}, True, 0),                            # allIndices down, MCP fine
])
def test_daily_crosscheck(mcp, api, ok, compared):
    from agents import sector_valuation as sv
    from scheduler import sector_pe_tracker as t
    with sh.source_health_scope() as h, \
         patch.object(sv, "_fetch_mcp_index_pes", return_value=mcp), \
         patch.object(sv, "_nse_pe_cache", api):
        out = t._crosscheck_nse_mcp()
    rec = h.as_dict()["nse_mcp_crosscheck"]
    assert out["ok"] is ok and rec["compared"] == compared
    assert rec["failures"] == (0 if ok else 1)
