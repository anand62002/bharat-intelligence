"""
tests/test_nse_archives.py — stock-level institutional data from NSE archive files.

The institutional agent scored every holding from market-wide FII flows (24/24
at 85 STRONG_BUY on 2026-11-30) because its stock-level sources were blocked.
NSE's archive files need no session: bulk/block deals with named clients and
delivery % for every stock. These tests pin the parsing, the client
classification (HFT/prop churn must not look like institutional buying), and
the daily job.
"""
import sys
from datetime import date
from pathlib import Path
from unittest.mock import patch

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from data import nse_archives as na  # noqa: E402
from scheduler import invariants as inv  # noqa: E402

_REAL_FETCH_TEXT = na.fetch_text           # captured before conftest's offline stub

BULK = """Date,Symbol,Security Name,Client Name,Buy/Sell,Quantity Traded,Trade Price / Wght. Avg. Price,Remarks
30-NOV-2026,AGIIL,Agi Infra Limited,QE SECURITIES LLP,BUY,"1,150,000",307.77,-
30-NOV-2026,AGIIL,Agi Infra Limited,QE SECURITIES LLP,SELL,1150000,308.10,-
30-NOV-2026,TITAN,Titan Company Ltd,SBI MUTUAL FUND,BUY,200000,4700.00,-
30-NOV-2026,TITAN,Titan Company Ltd,SBI MUTUAL FUND,BUY,200000,4700.00,-
30-NOV-2026,XYZ,Xyz Ltd,SOMEONE,HOLD,10,1.0,-
"""
BLOCK = """Date,Symbol,Security Name,Client Name,Buy/Sell,Quantity Traded,Trade Price / Wght. Avg. Price
30-NOV-2026,IGIL,Intl Gemological Inst Ltd,MORGAN STANLEY ASIA SINGAPORE PTE,BUY,599521,417.00
"""
DELIVERY = """SYMBOL, SERIES, DATE1, PREV_CLOSE, OPEN_PRICE, HIGH_PRICE, LOW_PRICE, LAST_PRICE, CLOSE_PRICE, AVG_PRICE, TTL_TRD_QNTY, TURNOVER_LACS, NO_OF_TRADES, DELIV_QTY, DELIV_PER
20MICRONS, EQ, 27-Nov-2026, 176.43, 176.00, 180.00, 176.00, 180.00, 178.83, 178.53, 28814, 51.44, 948, 17672, 61.33
SOMEBOND, N1, 27-Nov-2026, 100, 100, 100, 100, 100, 100, 100, 10, 0.01, 1, 10, 100.00
NEWSME, SM, 27-Nov-2026, 50, 50, 50, 50, 50, 50, 50, 1000, 0.5, 3, -, -
"""


@pytest.mark.parametrize("name, expected", [
    ("SBI MUTUAL FUND", "MF"),
    ("BARODA BNP PARIBAS MUTUAL FUND", "MF"),             # MF beats the FII bank name
    ("ICICI PRUDENTIAL LIFE INSURANCE COMPANY LIMITED", "INSURANCE"),
    ("QE SECURITIES LLP", "PROP"),
    ("KAMAL KUMAR DUGAR & CO  (PROP) KAMAL KUM", "PROP"),
    ("MORGAN STANLEY ASIA SINGAPORE PTE", "FII"),
    ("NORGES BANK ON ACCOUNT OF THE GOVERNMENT PENSION FUND GLOBAL", "FII"),
    ("CITIGROUP GLOBAL MARKETS MAURITIUS PRIVATE LIMITED", "FII"),
    ("ISHARES CORE MSCI EMERGING MARKETS ETF", "FII"),
    ("STATE BANK OF INDIA", "BANK"),
    ("RATHOD MANOJ CHHAGANLAL HUF", "OTHER"),
    ("MFUND TRADERS", "OTHER"),                            # "MF" must be a whole word
])
def test_classify_client(name, expected):
    assert na.classify_client(name) == expected


def test_parse_deals_marks_round_trips_dedups_and_skips_bad_rows():
    rows = na.parse_deals(BULK, "BULK")
    assert len(rows) == 3                                  # duplicate MF line + HOLD row dropped
    qe = [r for r in rows if r["client_name"] == "QE SECURITIES LLP"]
    assert all(r["round_trip"] and r["client_type"] == "PROP" for r in qe)
    assert qe[0]["quantity"] == 1_150_000 and qe[0]["deal_date"] == "2026-11-30"
    mf = next(r for r in rows if r["symbol"] == "TITAN")
    assert not mf["round_trip"] and mf["value_cr"] == pytest.approx(94.0)


def test_parse_block_file_without_remarks_column():
    (r,) = na.parse_deals(BLOCK, "BLOCK")
    assert (r["kind"], r["client_type"], r["symbol"]) == ("BLOCK", "FII", "IGIL")


def test_parse_delivery_keeps_equity_series_and_handles_dashes():
    rows = {r["symbol"]: r for r in na.parse_delivery(DELIVERY)}
    assert set(rows) == {"20MICRONS", "NEWSME"}            # bond series N1 dropped
    assert rows["20MICRONS"]["deliv_pct"] == 61.33 and rows["20MICRONS"]["trade_date"] == "2026-11-27"
    assert rows["NEWSME"]["deliv_qty"] is None and rows["NEWSME"]["deliv_pct"] is None


class _Client:
    def __init__(self, fail_table=None):
        self.written, self.fail_table = {}, fail_table
        self._t = None

    def table(self, name):
        self._t = name
        return self

    def upsert(self, rows, on_conflict=None):
        if self._t == self.fail_table:
            raise RuntimeError("{'code': 'PGRST205', 'message': 'Could not find the table'}")
        self.written.setdefault(self._t, []).extend(rows)
        return self

    def execute(self):
        return None


def _fetch(files):
    def f(url, timeout=None):
        for key, body in files.items():
            if key in url:
                if body is None:
                    raise na.ArchiveNotPublished(url)
                return body
        raise AssertionError(url)
    return f


def test_ingest_day_stores_deals_and_delivery():
    c = _Client()
    with patch.object(na, "fetch_text", _fetch({"bulk.csv": BULK, "block.csv": BLOCK,
                                                "sec_bhavdata_full_27112026": DELIVERY})):
        out = na.ingest_day(c, day=date(2026, 11, 27))
    assert out["errors"] == [] and out["deals"] == 4 and out["delivery_rows"] == 2
    assert out["deals_by_type"] == {"PROP": 2, "MF": 1, "FII": 1}
    assert len(c.written["bulk_block_deals"]) == 4 and len(c.written["stock_delivery_daily"]) == 2


def test_missing_delivery_on_weekday_is_an_error_but_not_on_weekend():
    files = {"bulk.csv": BULK, "block.csv": BLOCK, "sec_bhavdata_full": None}
    with patch.object(na, "fetch_text", _fetch(files)):
        weekday = na.ingest_day(_Client(), day=date(2026, 11, 27))      # Friday
        saturday = na.ingest_day(_Client(), day=date(2026, 11, 28))
    assert any("not published" in e for e in weekday["errors"])
    assert saturday["errors"] == [] and any("not published" in n for n in saturday["notes"])


def test_missing_table_names_the_migration():
    c = _Client(fail_table="bulk_block_deals")
    with patch.object(na, "fetch_text", _fetch({"bulk.csv": BULK, "block.csv": BLOCK,
                                                "sec_bhavdata_full": DELIVERY})):
        out = na.ingest_day(c, day=date(2026, 11, 27))
    assert any("create_nse_archive_tables.sql" in e for e in out["errors"])
    assert out["delivery_rows"] == 2                       # delivery still stored


def test_html_reply_is_rejected_not_parsed(monkeypatch):
    monkeypatch.setattr(na, "fetch_text", _REAL_FETCH_TEXT)
    class R:
        def __enter__(self): return self
        def __exit__(self, *a): return False
        def read(self): return b"<!DOCTYPE html><html>blocked</html>"
    with patch.object(na, "urlopen", return_value=R()):
        with pytest.raises(RuntimeError, match="HTML page"):
            na.fetch_text(na.BULK_URL)


def test_backfill_skips_weekends_and_counts_missing_files():
    c = _Client()
    seen = []

    def f(url, timeout=None):
        seen.append(url)
        if "28112026" in url or "26112026" in url:
            raise na.ArchiveNotPublished(url)
        return DELIVERY
    with patch.object(na, "fetch_text", f):
        out = na.backfill_delivery(7, client=c, end=date(2026, 11, 30), pause_s=0)
    assert not any(u.endswith(("29112026.csv", "28112026.csv", "22112026.csv")) for u in seen)
    assert out["not_published"] == 1 and out["files"] == 5      # 23,24,25,27,30 Nov


def test_worker_schedules_the_job_on_weekdays_after_publication():
    import worker
    job = next(j for j in worker.build_scheduler().get_jobs() if j.id == "nse_archives")
    fields = {f.name: str(f) for f in job.trigger.fields}
    assert fields["hour"] == "18" and fields["minute"] == "45" and fields["day_of_week"] == "mon-fri"


def test_invariant_requires_delivery_rows():
    ok = {"status": "OK", "details": {"output": {"delivery_rows": 3480, "deals": 190}}}
    bad = {"status": "WARNING", "details": {"output": {"delivery_rows": 0, "errors": ["x"]}}}
    assert inv._nse_archives(ok, inv.Context()) is None
    assert "no delivery rows" in inv._nse_archives(bad, inv.Context())
