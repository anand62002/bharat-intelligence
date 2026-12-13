"""Tests for agents/results_note.py (WP-029, ADR-001)."""
from __future__ import annotations

import uuid
from datetime import date

import pytest
from bs4 import BeautifulSoup

from agents import results_note as rn
from data.fetchers import _parse_quarterly_results
from scheduler import decision as d

TODAY = date(2026, 11, 12)

# Shape of screener's quarterly table (section#quarters), TITAN Sep 2026 figures
HTML = """
<section id="quarters"><table class="data-table">
<thead><tr><th></th><th>Jun 2025</th><th>Sep 2025</th><th>Dec 2025</th><th>Mar 2026</th>
<th>Jun 2026</th><th>Sep 2026</th></tr></thead>
<tbody>
<tr><td>Sales+</td><td>17,000</td><td>18,725</td><td>25,416</td><td>26,920</td><td>21,356</td><td>20,614</td></tr>
<tr><td>YoY Sales growth</td><td>1%</td><td>+29%</td><td>+43%</td><td>+80%</td><td>+29%</td><td>+10%</td></tr>
<tr><td>Expenses+</td><td>1</td><td>16,850</td><td>22,703</td><td>24,982</td><td>18,466</td><td>17,631</td></tr>
<tr><td>Operating Profit</td><td>1</td><td>1,875</td><td>2,713</td><td>1,938</td><td>2,890</td><td>2,983</td></tr>
<tr><td>OPM %</td><td>1%</td><td>10%</td><td>11%</td><td>7%</td><td>14%</td><td>14%</td></tr>
<tr><td>Net Profit+</td><td>1</td><td>1,120</td><td>1,684</td><td>1,179</td><td>1,777</td><td>2,393</td></tr>
<tr><td>EPS in Rs</td><td>1</td><td>12.62</td><td>18.97</td><td>13.28</td><td>20.02</td><td>26.95</td></tr>
</tbody></table></section>
"""


def quarterly():
    return _parse_quarterly_results(BeautifulSoup(HTML, "html.parser"), "TITAN")


# ── fetcher ───────────────────────────────────────────────────────────────────

def test_parse_keeps_last_five_quarters():
    q = quarterly()
    assert q["quarters"] == ["Sep 2025", "Dec 2025", "Mar 2026", "Jun 2026", "Sep 2026"]
    assert q["sales"] == [18725.0, 25416.0, 26920.0, 21356.0, 20614.0]
    assert q["operating_profit"][-1] == 2983.0
    assert q["net_profit"][-1] == 2393.0 and q["eps"][-1] == 26.95


def test_parse_no_table_is_none():
    assert _parse_quarterly_results(BeautifulSoup("<html></html>", "html.parser")) is None


def test_bank_revenue_row_maps_to_sales():
    html = HTML.replace("Sales+", "Revenue+").replace("Operating Profit", "Financing Profit")
    q = _parse_quarterly_results(BeautifulSoup(html, "html.parser"))
    assert q["sales"][-1] == 20614.0 and "operating_profit" not in q


# ── growth maths ──────────────────────────────────────────────────────────────

def test_growth_maths_on_fixture_quarters():
    f = rn.compute(quarterly())
    assert f["quarter"] == "Sep 2026" and f["year_ago_quarter"] == "Sep 2025"
    assert f["lines"]["sales"] == {"value": 20614.0, "yoy_pct": 10.1, "qoq_pct": -3.5}
    assert f["lines"]["net_profit"]["yoy_pct"] == 113.7
    assert f["lines"]["eps"]["qoq_pct"] == 34.6
    assert f["margin_pct"] == 14.5 and f["margin_year_ago_pct"] == 10.0
    assert f["margin_change_pts"] == 4.5


def test_growth_off_a_loss_is_not_reported():
    q = quarterly()
    q["net_profit"][0] = -50.0
    assert rn.compute(q)["lines"]["net_profit"]["yoy_pct"] is None


def test_fewer_than_five_quarters_has_no_yoy():
    q = {k: v[-2:] for k, v in quarterly().items()}
    f = rn.compute(q)
    assert f["lines"]["sales"]["yoy_pct"] is None and f["lines"]["sales"]["qoq_pct"] == -3.5
    assert rn.compute({"quarters": ["Sep 2026"], "sales": [1.0]}) is None


def test_quarter_end():
    assert rn.quarter_end("Sep 2026") == date(2026, 9, 30)
    assert rn.quarter_end("Mar 2024") == date(2024, 3, 31)
    assert rn.quarter_end("junk") is None


# ── thesis claims re-tested ───────────────────────────────────────────────────

CLAIMS = [
    {"metric": "revenue_growth_yoy", "op": ">=", "threshold": 16.0, "source_agent": "fundamental",
     "value_at_entry": 20.0, "label": "revenue growth stays ≥ 80% of entry (20.0%)"},
    {"metric": "roce", "op": ">=", "threshold": 15.0, "source_agent": "fundamental",
     "value_at_entry": 18.0, "label": "ROCE stays within 3 pts of entry (18.0%)"},
    {"metric": "price_vs_ema200_pct", "op": ">=", "threshold": 0.0, "source_agent": "technical",
     "value_at_entry": 10.0, "label": "price stays above its 200-day EMA"},
]


def test_recheck_claims_fresh_fundamentals_and_review_for_the_rest():
    review = [dict(CLAIMS[2], today=4.2, status="PASS")]
    out = rn.recheck_claims(CLAIMS, {"revenue_growth": 9.0, "roce": 19.0}, review)
    by = {c["metric"]: c for c in out}
    assert by["revenue_growth_yoy"]["status"] == "FAIL" and by["revenue_growth_yoy"]["source"] == "results"
    assert by["roce"]["status"] == "PASS"
    assert by["price_vs_ema200_pct"]["status"] == "PASS"
    assert by["price_vs_ema200_pct"]["source"] == "daily review"
    assert d.thesis_from_claims(out)[0] == "WEAKENED"


# ── wording: grounding and template ───────────────────────────────────────────

def test_grounding_accepts_input_numbers_and_rounding():
    src = "Revenue ₹20,614 Cr: +10.1% YoY; margin 14.5% (+4.5 pts); Sep 2026"
    assert rn.ungrounded_numbers("Revenue of ₹20,614 Cr rose 10.1% (about 10%) in Sep 2026; "
                                 "margin 14.5%, up 4.5 pts.", src) == []


def test_grounding_rejects_invented_number():
    src = "Revenue ₹20,614 Cr: +10.1% YoY"
    assert rn.ungrounded_numbers("Revenue ₹20,614 Cr, +10.1%; guidance implies 18% growth.", src) == [18.0]


def test_invented_number_falls_back_to_template(monkeypatch, caplog):
    monkeypatch.setattr(rn, "llm_note", lambda prompt: "Revenue grew 10.1% and the stock should reach ₹4,200.")
    n = rn.build({"symbol": "TITAN"}, {"quarterly_results": quarterly()})
    assert n["source"] == "template" and n["rejected_numbers"] == [4200.0]
    assert n["text"].startswith("TITAN reported its Sep 2026 quarter.")
    assert "not in its input" in caplog.text


def test_grounded_llm_note_is_kept(monkeypatch):
    monkeypatch.setattr(rn, "llm_note", lambda prompt: "Revenue rose 10.1% YoY to ₹20,614 Cr; margin 14.5%.")
    n = rn.build({"symbol": "TITAN"}, {"quarterly_results": quarterly()})
    assert n["source"] == "llm" and n["text"].startswith("Revenue rose")


def test_overlong_llm_note_falls_back(monkeypatch):
    monkeypatch.setattr(rn, "llm_note", lambda prompt: "word " * 400)
    assert rn.build({"symbol": "TITAN"}, {"quarterly_results": quarterly()})["source"] == "template"


def test_no_llm_key_gives_template(monkeypatch, caplog):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    n = rn.build({"symbol": "TITAN"}, {"quarterly_results": quarterly(), "revenue_growth": 9.0},
                 claims=CLAIMS)
    assert n["source"] == "template"
    assert "Revenue ₹20,614 Cr: +10.1% YoY, -3.5% QoQ" in n["text"]
    assert "Thesis" in n["text"] and "1 of 1 entry claims failed" in n["text"]
    assert "ANTHROPIC_API_KEY not set" in caplog.text


def test_prompt_uses_model_registry(monkeypatch):
    calls = {}

    class Msgs:
        def create(self, **kw):
            calls.update(kw)
            return type("R", (), {"content": [type("B", (), {"type": "text", "text": "ok"})()],
                                  "usage": None})()

    class Client:
        messages = Msgs()

    monkeypatch.setenv("ANTHROPIC_API_KEY", "dummy")
    monkeypatch.setattr("data.llm_utils.anthropic_client", lambda key: Client())
    assert rn.llm_note("p") == "ok"
    from data.model_config import HAIKU_MODEL, HAIKU_THINKING
    assert calls["model"] == HAIKU_MODEL and calls["thinking"] == HAIKU_THINKING


def test_llm_failure_gives_none(monkeypatch, caplog):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "dummy")
    def boom(key):
        raise RuntimeError("credit balance is too low")
    monkeypatch.setattr("data.llm_utils.anthropic_client", boom)
    assert rn.llm_note("p") is None
    assert "Haiku call failed" in caplog.text


# ── the job ───────────────────────────────────────────────────────────────────

class _Q:
    def __init__(self, db, table):
        self.db, self.table, self.f, self.op, self.payload = db, table, [], "select", None

    def select(self, *a, **k): return self
    def order(self, *a, **k): return self
    def limit(self, *a): return self

    def eq(self, col, val):
        self.f.append(lambda r: _get(r, col) == val)
        return self

    def gte(self, col, val):
        self.f.append(lambda r: str(_get(r, col)) >= str(val))
        return self

    def lte(self, col, val):
        self.f.append(lambda r: str(_get(r, col)) <= str(val))
        return self

    def insert(self, row):
        self.op, self.payload = "insert", row
        return self

    def execute(self):
        rows = self.db.setdefault(self.table, [])
        if self.op == "insert":
            rows.append(dict(self.payload, id=str(uuid.uuid4())))
            return type("R", (), {"data": [rows[-1]]})()
        return type("R", (), {"data": [r for r in rows if all(f(r) for f in self.f)]})()


def _get(r, col):
    if "->>" in col:
        a, b = col.split("->>")
        return (r.get(a) or {}).get(b)
    return r.get(col)


class DB:
    def __init__(self, earnings_date="2026-11-11"):
        self.t = {
            "portfolio_holdings": [
                {"id": "h1", "symbol": "TITAN", "yf_symbol": "TITAN.NS", "status": "OPEN"},
                {"id": "h2", "symbol": "IHCL", "yf_symbol": "INDHOTEL.NS", "status": "OPEN"},
                {"id": "h3", "symbol": "INFY", "yf_symbol": "INFY.NS", "status": "OPEN"},
            ],
            "earnings_calendar": [{"symbol": "TITAN", "earnings_date": earnings_date},
                                  {"symbol": "INFY", "earnings_date": "2026-10-01"}],
            "recommendations": [{"symbol": "TITAN.NS", "created_at": "2026-11-12",
                                 "metadata": {"kind": "HOLDING_REVIEW", "holding_id": "h1",
                                              "thesis_claims": [dict(c, today=5.0, status="PASS")
                                                                for c in CLAIMS]}}],
            "portfolio_alerts": [],
        }

    def table(self, name):
        return _Q(self.t, name)


def _fetch(q=None):
    def f(symbol):
        f.calls.append(symbol)
        return {"quarterly_results": q or quarterly(), "revenue_growth": 9.0, "roce": 19.0}
    f.calls = []
    return f


def test_job_writes_one_info_alert_per_reporting_holding(monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    db, fetch = DB(), _fetch()
    monkeypatch.setattr("data.fetchers.get_screener_data", fetch)
    out = rn.run(db, TODAY)
    assert out["due"] == 1 and out["count"] == 1 and fetch.calls == ["TITAN"]
    (a,) = db.t["portfolio_alerts"]
    assert a["severity"] == "INFO" and a["alert_type"] == "RESULTS_NOTE"
    assert a["title"] == "Results: TITAN — Sep 2026 quarter" and a["holding_id"] == "h1"
    assert "1 of 3 entry claims failed" in a["detail"]          # claims re-tested, not frozen


def test_no_duplicate_note_for_the_same_quarter(monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    db = DB()
    monkeypatch.setattr("data.fetchers.get_screener_data", _fetch())
    rn.run(db, TODAY)
    out = rn.run(db, date(2026, 11, 13))
    assert out["count"] == 0 and "already written" in out["skipped"]["TITAN"]
    assert len(db.t["portfolio_alerts"]) == 1


def test_stale_screener_quarter_is_skipped_for_retry(monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    q = quarterly()
    q["quarters"] = ["Jun 2025", "Sep 2025", "Dec 2025", "Mar 2026", "Jun 2026"]
    db = DB(earnings_date="2027-02-10")                  # reports Dec 2026; screener still on Jun 2026
    monkeypatch.setattr("data.fetchers.get_screener_data", _fetch(q))
    out = rn.run(db, date(2027, 2, 11))
    assert out["count"] == 0 and "not posted yet" in out["skipped"]["TITAN"]


def test_outside_window_nothing_due(monkeypatch):
    db = DB(earnings_date="2026-11-01")
    monkeypatch.setattr("data.fetchers.get_screener_data", _fetch())
    assert rn.run(db, TODAY)["due"] == 0


def test_brand_alias_holding_matches_on_yf_symbol(monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    db = DB()
    db.t["earnings_calendar"] = [{"symbol": "INDHOTEL", "earnings_date": "2026-11-12"}]
    fetch = _fetch()
    monkeypatch.setattr("data.fetchers.get_screener_data", fetch)
    out = rn.run(db, TODAY)
    assert out["count"] == 1 and fetch.calls == ["INDHOTEL"]
    assert db.t["portfolio_alerts"][0]["symbol"] == "IHCL"


def test_dry_run_saves_nothing(monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    db = DB()
    monkeypatch.setattr("data.fetchers.get_screener_data", _fetch())
    out = rn.run(db, TODAY, save=False)
    assert out["count"] == 1 and db.t["portfolio_alerts"] == []


def test_cached_row_without_table_refetches_uncached():
    def raw(symbol):
        return {"quarterly_results": quarterly()}

    def persist(symbol):
        return {"pe": 20}
    persist._persist_cache_uncached = raw

    def fetch(symbol):
        return {"pe": 20}
    fetch.__wrapped__ = persist
    assert rn._screener(fetch, "TITAN")["quarterly_results"]["quarters"][-1] == "Sep 2026"


def test_load_failure_is_reported_not_raised(caplog):
    class Boom:
        def table(self, *_):
            raise RuntimeError("db down")
    out = rn.run(Boom(), TODAY)
    assert out["errors"] and "could not load" in caplog.text


# ── schedule ──────────────────────────────────────────────────────────────────

def test_worker_schedules_results_note_after_archives():
    from datetime import datetime
    import worker
    sched = worker.build_scheduler()
    job = sched.get_job("results_note")
    assert job is not None and job.func is worker.job_results_note
    monday = datetime(2026, 11, 16, 0, 0, tzinfo=worker.IST)
    t = job.trigger.get_next_fire_time(None, monday)
    archives = sched.get_job("nse_archives").trigger.get_next_fire_time(None, monday)
    assert (t.hour, t.minute) == (19, 15) and t > archives
