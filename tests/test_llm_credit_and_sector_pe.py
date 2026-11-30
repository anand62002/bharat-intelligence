"""
tests/test_llm_credit_and_sector_pe.py — outages are named, and sector P/E has an official backup.

26–30 Nov 2026: the Anthropic account ran out of credit. Every Claude call was
rejected ("Your credit balance is too low"), each job fell back quietly, and
the market digest and research agent still logged OK. Now a rejected call is
recorded on the job run, the run is WARNING, one CRITICAL alert is raised, the
19:00 watchdog flags it too, and sentiment says when it fell back to keywords.

Sector P/E gains NSE's official MCP server as a second source (between the
cookie-seeded allIndices API and the yfinance constituent estimate), and the
watchdog alerts when the day has no sector P/E snapshot.
"""
import io
import json
import sys
from pathlib import Path
from unittest.mock import MagicMock, patch
from urllib.error import HTTPError

import httpx
import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from data import llm_utils as lu  # noqa: E402
from data import nse_mcp  # noqa: E402
from data import run_log  # noqa: E402
from scheduler import invariants as inv  # noqa: E402

_REAL_CALL_TOOL = nse_mcp._call_tool      # captured before conftest's offline stub


@pytest.fixture
def real_mcp_client(monkeypatch):
    monkeypatch.setattr(nse_mcp, "_call_tool", _REAL_CALL_TOOL)


CREDIT_BODY = json.dumps({"type": "error", "error": {
    "type": "invalid_request_error",
    "message": "Your credit balance is too low to access the Anthropic API. "
               "Please go to Plans & Billing to upgrade or purchase credits."}})


# ── recording rejected calls ─────────────────────────────────────────────────

def test_credit_error_is_recorded_on_the_run():
    with lu.llm_usage_scope() as usage:
        assert lu.note_llm_failure(CREDIT_BODY) is True
        assert lu.note_llm_failure("HTTP 529 overloaded") is False
    assert usage.failures == 2 and usage.credit_exhausted is True
    assert usage.as_dict()["credit_exhausted"] is True


def test_other_failures_do_not_claim_credit_exhaustion():
    with lu.llm_usage_scope() as usage:
        lu.note_llm_failure("rate_limit_error")
    assert usage.failures == 1 and usage.credit_exhausted is False


def test_sdk_response_hook_sees_the_rejection():
    req = httpx.Request("POST", "https://api.anthropic.com/v1/messages")
    with lu.llm_usage_scope() as usage:
        lu._inspect_response(httpx.Response(400, text=CREDIT_BODY, request=req))
        lu._inspect_response(httpx.Response(200, text="{}", request=req))
    assert usage.failures == 1 and usage.credit_exhausted


def test_anthropic_client_installs_the_hook():
    with patch("anthropic.Anthropic") as A:
        lu.anthropic_client("k")
    http_client = A.call_args.kwargs["http_client"]
    assert lu._inspect_response in http_client.event_hooks["response"]


def test_no_call_site_builds_a_bare_anthropic_client():
    import re
    pat = re.compile(r"\b(?:anthropic|_anthropic|_ant)\.Anthropic\(")
    offenders = [str(f.relative_to(ROOT)) for d in ("agents", "data", "scheduler", "governance", "api")
                 for f in (ROOT / d).rglob("*.py")
                 if f.name != "llm_utils.py"
                 and any(pat.search(ln) and "client instance" not in ln and not ln.lstrip().startswith("#")
                         for ln in f.read_text(encoding="utf-8").splitlines())]
    assert not offenders, f"use data.llm_utils.anthropic_client(): {offenders}"


# ── the job ledger and the alert ─────────────────────────────────────────────

def _run_tracked(job_fn, logs_own_row=False):
    rows, alerts = [], []
    with patch.object(run_log, "_supabase_client", return_value=object()), \
         patch.object(run_log, "log_daily_run", side_effect=lambda c, name, **kw: rows.append(kw)), \
         patch.object(inv, "raise_alerts", side_effect=lambda c, b: alerts.extend(b) or {}):
        run_log.tracked_job("market_digest_morning", logs_own_row=logs_own_row)(job_fn)()
    return rows, alerts


def test_job_that_fell_back_for_lack_of_credit_is_warning_and_alerts():
    def job():
        lu.note_llm_failure(CREDIT_BODY)       # call site fell back; job "succeeds"
        return {"count": 1}
    rows, alerts = _run_tracked(job)
    assert rows[0]["status"] == "WARNING"
    assert rows[0]["details"]["llm_usage"]["credit_exhausted"] is True
    assert [a.job for a in alerts] == ["anthropic_credit"]
    assert "credit balance is too low" in alerts[0].message


def test_job_with_own_row_still_raises_the_alert():
    rows, alerts = _run_tracked(lambda: lu.note_llm_failure(CREDIT_BODY) and {}, logs_own_row=True)
    assert rows == [] and [a.job for a in alerts] == ["anthropic_credit"]


def test_healthy_job_stays_ok_without_alert():
    rows, alerts = _run_tracked(lambda: {"count": 3})
    assert rows[0]["status"] == "OK" and alerts == []


# ── raw-HTTP call sites (sentiment, market digest) ───────────────────────────

def _http_error():
    return HTTPError("https://api.anthropic.com/v1/messages", 400, "Bad Request", {},
                     io.BytesIO(CREDIT_BODY.encode()))


def test_sentiment_batch_classifier_records_credit_and_falls_back():
    from agents import sentiment as s
    with patch.object(s, "urlopen", side_effect=_http_error()), \
         patch.dict("os.environ", {"ANTHROPIC_API_KEY": "dummy"}), lu.llm_usage_scope() as usage:
        out = s._batch_classify_headlines([{"title": "Order win"}], "X.NS")
    assert out[0]["fallback"] is True and usage.credit_exhausted


def test_market_digest_records_credit():
    from agents import market_digest as md
    fn = next(getattr(md, n) for n in dir(md) if n.startswith("_call") and "haiku" in n.lower())
    with patch.object(md, "urlopen", side_effect=_http_error()), \
         patch.dict("os.environ", {"ANTHROPIC_API_KEY": "dummy"}), lu.llm_usage_scope() as usage:
        with pytest.raises(Exception, match="credit balance"):
            try:
                fn("prompt")
            except TypeError:
                fn("prompt", "MORNING")
    assert usage.credit_exhausted


def test_sentiment_rationale_admits_keyword_scoring():
    from agents.rationale import _sentiment
    lines = _sentiment({"detail": {"headlines_analysed": 5, "classifier": "keyword_fallback"}})
    assert any("keyword matching only" in ln and "Claude call failed" in ln for ln in lines)
    assert not any("keyword" in ln for ln in _sentiment({"detail": {"classifier": "haiku"}}))


# ── watchdog ─────────────────────────────────────────────────────────────────

def test_watchdog_flags_credit_exhaustion_from_any_row():
    rows = {"research_agent": {"details": {"llm_usage": {"credit_exhausted": True}}},
            "orchestrator": {"details": {"errors": ["APOLLO.NS: SYNTHESIS_FALLBACK (… Your credit "
                                                    "balance is too low to access …)"]}},
            "forward_poller": {"details": {}}}
    assert inv._credit_exhausted_jobs(rows) == ["orchestrator", "research_agent"]


def test_orchestrator_invariant_requires_a_sector_pe_snapshot():
    row = {"status": "OK", "details": {"recommendations": 24}}
    ok = inv.Context(open_holdings=24, live_reviews=24, sector_pe_rows=40)
    assert inv._orchestrator(row, ok) is None
    missing = inv.Context(open_holdings=24, live_reviews=24, sector_pe_rows=0)
    assert "sector_pe_snapshots" in inv._orchestrator(row, missing)
    unknown = inv.Context(open_holdings=24, live_reviews=24)          # count failed → no false alarm
    assert inv._orchestrator(row, unknown) is None


# ── NSE MCP client ───────────────────────────────────────────────────────────

class _Resp(io.BytesIO):
    def __enter__(self): return self
    def __exit__(self, *a): return False


def _reply(payload, sse=False, is_error=False):
    body = {"jsonrpc": "2.0", "id": 1,
            "result": {"isError": is_error, "content": [{"type": "text", "text": json.dumps(payload)}]}}
    raw = json.dumps(body)
    return _Resp((f"event: message\ndata: {raw}\n\n" if sse else raw).encode())


def test_nse_mcp_parses_plain_and_sse_replies(real_mcp_client):
    with patch.object(nse_mcp, "urlopen", return_value=_reply({"a": 1})):
        assert nse_mcp.call_tool("bhavcopy", "x") == {"a": 1}
    with patch.object(nse_mcp, "urlopen", return_value=_reply({"a": 2}, sse=True)):
        assert nse_mcp.call_tool("bhavcopy", "x") == {"a": 2}


@pytest.mark.parametrize("reply", [
    _Resp(json.dumps({"jsonrpc": "2.0", "id": 1, "error": {"message": "Unknown tool"}}).encode()),
    _reply({"error": "could not be fetched from NSE right now"}),
    _reply("boom", is_error=True),
    _Resp(b"<html>bad gateway</html>"),
])
def test_nse_mcp_failures_raise_named_errors(reply, real_mcp_client):
    with patch.object(nse_mcp, "urlopen", return_value=reply):
        with pytest.raises(nse_mcp.NSEMCPError):
            nse_mcp.call_tool("bhavcopy", "x")


def test_index_pes_normalises_names_and_skips_missing_pe():
    snap = {"date": "2026-11-30", "indices": [
        {"indexName": "Nifty IT", "pe": 28.41}, {"indexName": "Nifty Oil & Gas", "pe": 12.0},
        {"indexName": "Nifty REITs", "pe": None}, {"indexName": "Nifty Bank", "pe": 0}]}
    nse_mcp._index_pe_cache = {}
    with patch.object(nse_mcp, "call_tool", return_value=snap):
        assert nse_mcp.index_pes() == {"NIFTY IT": 28.41, "NIFTY OIL AND GAS": 12.0}
    nse_mcp._index_pe_cache = {}


# ── sector P/E source order ──────────────────────────────────────────────────

def test_sector_pe_uses_mcp_when_nse_api_fails_then_yfinance():
    from agents import sector_valuation as sv
    sv.clear_cache()
    with patch.object(sv, "_fetch_nse_all_index_pes", return_value={}), \
         patch.object(sv, "_fetch_mcp_index_pes", return_value={"NIFTY IT": 27.5}), \
         patch.object(sv, "_fetch_yf_constituent_pe", return_value=30.0):
        assert sv._get_live_pe_with_source("it") == (27.5, "nse_mcp")
        assert sv._get_live_pe_with_source("pharma") == (30.0, "yfinance_constituents")
    with patch.object(sv, "_fetch_nse_all_index_pes", return_value={"NIFTY IT": 26.0}), \
         patch.object(sv, "_fetch_mcp_index_pes", side_effect=AssertionError("not needed")):
        assert sv._get_live_pe_with_source("it") == (26.0, "nse_api")
    sv.clear_cache()


def test_mcp_failure_backs_off_instead_of_retrying_per_sector():
    from agents import sector_valuation as sv
    sv.clear_cache()
    calls = MagicMock(side_effect=nse_mcp.NSEMCPError("down"))
    with patch("data.nse_mcp.index_pes", calls):
        assert sv._fetch_mcp_index_pes() == {} and sv._fetch_mcp_index_pes() == {}
    assert calls.call_count == 1
    sv.clear_cache()
