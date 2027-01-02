"""
tests/test_stale_price.py — STALE_PRICE alert (WP-041, ADR-005).

A failed price fetch was replaced silently by the stored price, so a holding
could sit on a frozen price, with its stop check running on it, and nobody was
told. The monitor now records which holdings it could not price (price_check, in
the run's daily_runs row) and alerts when a whole session passed without one.

Everything runs against an in-memory fake Supabase; yfinance and NSE are patched.
"""
import sys
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from data import nse_mcp, run_log  # noqa: E402
from scheduler import portfolio_monitor as pm  # noqa: E402

# Mon 4 Jan 2027 is "today"; Fri 1 Jan is the last earlier session.
THU, FRI, SAT, MON = date(2026, 12, 31), date(2027, 1, 1), date(2027, 1, 2), date(2027, 1, 4)
SESSIONS = [date(2026, 12, 29), date(2026, 12, 30), THU, FRI, MON]


# ── fakes ────────────────────────────────────────────────────────────────────

class _Query:
    def __init__(self, db, table):
        self.db, self.table = db, table
        self.filters, self.op, self.payload, self.cols = [], "select", None, ""

    def select(self, cols="*", **_k):
        self.cols = cols
        return self

    def insert(self, payload):
        self.op, self.payload = "insert", payload
        return self

    def update(self, payload):
        self.op, self.payload = "update", payload
        return self

    def eq(self, col, val):
        if "->" not in col:
            self.filters.append(lambda r: r.get(col) == val)
        return self

    def gte(self, col, val):
        self.filters.append(lambda r: str(r.get(col)) >= str(val))
        return self

    def order(self, *_a, **_k):
        return self

    limit = order

    def execute(self):
        if self.table in self.db.fail:
            raise RuntimeError(f"{self.table} down")
        rows = self.db.tables.setdefault(self.table, [])
        if self.op == "insert":
            row = {"id": f"{self.table}-{len(rows)}", "created_at": datetime.now(timezone.utc).isoformat(),
                   **self.payload}
            rows.append(row)
            return type("R", (), {"data": [row]})()
        hit = [r for r in rows if all(f(r) for f in self.filters)]
        if self.op == "update":
            for r in hit:
                r.update(self.payload)
        if self.table == "daily_runs" and "price_check:" in self.cols:
            # PostgREST's details->output->price_check: null when any step is missing
            hit = [{"run_date": r["run_date"],
                    "price_check": ((r.get("details") or {}).get("output") or {}).get("price_check")}
                   for r in hit]
        return type("R", (), {"data": [dict(r) for r in hit]})()


class FakeDB:
    def __init__(self, holdings, runs=(), fail=()):
        self.tables = {"portfolio_holdings": holdings, "daily_runs": list(runs), "portfolio_alerts": []}
        self.fail = set(fail)

    def table(self, name):
        return _Query(self, name)

    @property
    def stale(self):
        return [a for a in self.tables["portfolio_alerts"] if a["alert_type"] == "STALE_PRICE"]


def holding(hid="h1", symbol="AAA", yf_symbol=None, **kw):
    return {"id": hid, "symbol": symbol, "yf_symbol": yf_symbol or f"{symbol}.NS", "status": "OPEN",
            "qty": 1, "avg_buy": 100.0, "current_price": 101.5, "stoploss_price": None,
            "target_price": None, **kw}


def price_check(checked=("h1",), unpriced=("h1",), yfinance=(), nifty_bar=MON):
    return {"checked": list(checked), "unpriced": list(unpriced), "yfinance": list(yfinance),
            "nifty_bar": nifty_bar.isoformat() if nifty_bar else None}


def run_row(day, checked=("h1",), unpriced=("h1",), yfinance=(), bar=None, **kw):
    return {"pipeline": "portfolio_monitor", "run_date": day.isoformat(), "status": "OK",
            "details": {"output": {"price_check": price_check(checked, unpriced, yfinance, bar or day)}},
            **kw}


@pytest.fixture
def market(monkeypatch):
    """Patchable market: yf[symbol] = (price, bar date), nse[symbol] = price."""
    class M:
        today = MON
        sessions = list(SESSIONS)
        yf: dict = {}
        nse: dict = {}
        calls: list = []
        nifty_calls = 0
    m = M()
    m.yf, m.nse, m.calls = {}, {}, []

    def nifty():
        m.nifty_calls += 1
        if isinstance(m.sessions, Exception):
            raise m.sessions
        return m.sessions

    def yf_quote(symbol):
        m.calls.append(symbol)
        return m.yf.get(symbol, (None, None))
    monkeypatch.setattr(pm, "_nifty_sessions", nifty)
    monkeypatch.setattr(pm, "_today_ist", lambda: m.today)
    monkeypatch.setattr(pm, "_fetch_yf_quote", yf_quote)
    monkeypatch.setattr(nse_mcp, "live_price", lambda s: m.nse.get(s))
    monkeypatch.setattr(pm, "_check_correlation", lambda *a, **k: [])
    monkeypatch.setattr(pm, "_send_telegram", lambda *a, **k: True)
    return m


def run(monkeypatch, db, **kw):
    monkeypatch.setattr(pm, "_supabase", lambda: db)
    return pm.run(**kw)


FULL_SESSION = [run_row(FRI) for _ in range(4)]


# ── when it alerts ───────────────────────────────────────────────────────────

def test_full_session_and_this_run_unpriced_gives_one_alert_in_24h(market, monkeypatch):
    db = FakeDB([holding()], FULL_SESSION)
    out = run(monkeypatch, db)
    assert out["alerts_created"] == 1 and out["errors"] == []
    (a,) = db.stale
    assert a["severity"] == "DANGER" and a["holding_id"] == "h1" and a["symbol"] == "AAA"
    assert "101.50" in a["detail"] and "Stop and target checks" in a["detail"]
    assert "01 Jan 2027" in a["title"]
    assert run(monkeypatch, db)["alerts_created"] == 0
    assert len(db.stale) == 1


def test_only_the_unpriced_holding_alerts(market, monkeypatch):
    market.nse["BBB"] = 50.0
    both = [run_row(FRI, checked=("h1", "h2"), unpriced=("h1", "h2"))] * 2
    db = FakeDB([holding(), holding("h2", "BBB")], both)
    out = run(monkeypatch, db)
    assert [a["holding_id"] for a in db.stale] == ["h1"]
    assert out["price_check"] == price_check(["h1", "h2"], ["h1"])


def test_special_saturday_session_alerts(market, monkeypatch):
    market.today, market.sessions = SAT, [THU, FRI, SAT]
    db = FakeDB([holding()], FULL_SESSION)
    assert run(monkeypatch, db)["alerts_created"] == 1


def test_sessions_come_from_the_nifty_so_a_holiday_is_skipped(market, monkeypatch):
    # Friday was a holiday: priced from an old close that day or not, Thursday decides
    market.sessions = [THU, MON]
    db = FakeDB([holding()], [run_row(THU)] * 2 + [run_row(FRI)] * 4)
    assert run(monkeypatch, db)["alerts_created"] == 1
    assert "31 Dec 2026" in db.stale[0]["title"]


# ── when it must not ─────────────────────────────────────────────────────────

@pytest.mark.parametrize("runs", [
    pytest.param([], id="first day after deploy, no rows"),
    pytest.param([{"pipeline": "portfolio_monitor", "run_date": FRI.isoformat(),
                   "details": {"output": {"holdings_checked": 1}}}] * 4, id="rows from before WP-041"),
    pytest.param([{"pipeline": "portfolio_monitor", "run_date": FRI.isoformat(),
                   "status": "FAILED", "details": {"output": {}}}] * 4, id="failed runs"),
    pytest.param([{"pipeline": "portfolio_monitor", "run_date": FRI.isoformat(),
                   "details": {"output": {"price_check": "<truncated: 30000 chars>"}}}] * 4, id="truncated"),
    pytest.param([run_row(FRI, unpriced=())] * 4, id="one failed fetch today"),
    pytest.param([run_row(FRI), run_row(FRI, unpriced=()), run_row(FRI)], id="priced once in the session"),
    pytest.param([run_row(FRI)], id="only one run checked it"),
    pytest.param([run_row(FRI, checked=("h9",), unpriced=("h9",))] * 4, id="holding added today"),
    pytest.param([run_row(FRI)] * 4 + [run_row(SAT, unpriced=())], id="priced since, at the weekend"),
    pytest.param([run_row(FRI)] * 4 + [run_row(MON, unpriced=())], id="priced earlier today"),
    pytest.param([run_row(FRI)] * 4 + [run_row(SAT, unpriced=(), yfinance=["h1"], bar=FRI)],
                 id="yfinance has the session's close at the weekend"),
    pytest.param([run_row(FRI)] * 4 + [run_row(MON, unpriced=(), yfinance=["h1"], bar=FRI)],
                 id="yfinance has the session's close before today's Nifty bar"),
    pytest.param([run_row(FRI)] * 3 + [run_row(FRI, unpriced=(), bar=THU)], id="NSE answered before the Nifty bar"),
    pytest.param([run_row(FRI)] * 3 + [run_row(FRI, unpriced=(), yfinance=["h1"])], id="yfinance priced in the session"),
    pytest.param([run_row(FRI)] + [run_row(FRI, unpriced=(), yfinance=["h1"], bar=THU)] * 3,
                 id="runs before the Nifty bar are not held against it"),
    pytest.param([run_row(FRI)] * 3 + [{"pipeline": "portfolio_monitor", "run_date": FRI.isoformat(), "details": {
        "output": {"price_check": {"checked": ["h1"], "unpriced": []}}}}], id="priced, row without the new fields"),
    pytest.param([run_row(THU)] * 4 + [run_row(FRI, unpriced=())] * 4, id="older session, since recovered"),
    pytest.param([run_row(MON)] * 3, id="only today's runs"),
    pytest.param([run_row(FRI, pipeline="target_updater")] * 4, id="another job's rows"),
])
def test_no_alert_without_a_full_unpriced_session(market, monkeypatch, runs):
    db = FakeDB([holding()], runs)
    out = run(monkeypatch, db)
    assert db.stale == [] and out["errors"] == []
    assert out["price_check"] == price_check()


@pytest.mark.parametrize("today,sessions", [
    (SAT, [THU, FRI]), (date(2027, 1, 3), [THU, FRI]), (MON, [THU, FRI]),      # Sat, Sun, holiday
])
def test_no_alert_when_the_nifty_has_no_bar_today(market, monkeypatch, today, sessions):
    market.today, market.sessions = today, sessions
    db = FakeDB([holding()], [run_row(THU)] * 4 + FULL_SESSION)
    out = run(monkeypatch, db)
    assert db.stale == [] and out["errors"] == []


def test_failed_history_read_is_a_warning_not_an_alert(market, monkeypatch):
    db = FakeDB([holding()], FULL_SESSION, fail={"daily_runs"})
    out = run(monkeypatch, db)
    assert db.stale == [] and len(out["errors"]) == 1 and "daily_runs down" in out["errors"][0]


def test_yahoo_outage_leaves_no_alert_and_no_evidence(market, monkeypatch):
    market.sessions = RuntimeError("yahoo down")
    market.nse["BBB"] = 50.0
    db = FakeDB([holding(), holding("h2", "BBB")], FULL_SESSION)
    out = run(monkeypatch, db)
    assert db.stale == [] and out["errors"] == ["Nifty lookup: yahoo down"]
    # h1 cannot be judged, so this run may not count against it later
    assert out["price_check"] == price_check(["h2"], [], nifty_bar=None)
    assert out["holdings_checked"] == 2


def test_alert_that_cannot_be_saved_shows_in_the_run(market, monkeypatch):
    db = FakeDB([holding()], FULL_SESSION, fail={"portfolio_alerts"})
    assert run(monkeypatch, db)["errors"] == ["AAA: STALE_PRICE alert not saved"]


# ── the Nifty's bar for the day comes late ────────────────────────────────────

def _replay(market, monkeypatch, bar_at_open):
    """
    The stock's last bar is Monday 4 Jan and NSE is silent. Runs the job four times
    a day, Mon to Wed; returns {(day, run number)} that raised an alert. With
    bar_at_open=False the first run of each day sees no Nifty bar for that day.
    """
    days = [MON, MON + timedelta(days=1), MON + timedelta(days=2)]
    market.yf["AAA"] = (99.0, MON)
    db = FakeDB([holding()])
    monkeypatch.setattr(pm, "_supabase", lambda: db)
    monkeypatch.setattr(run_log, "_supabase_client", lambda: db)
    job, fired = run_log.tracked_job("portfolio_monitor")(pm.run), []
    for d in days:
        for n in range(4):
            market.today = d
            market.sessions = [FRI] + [x for x in days if x < d or (x == d and (n or bar_at_open))]
            before = len(db.stale)
            job()
            db.tables["daily_runs"][-1]["run_date"] = d.isoformat()
            if len(db.stale) > before:
                fired.append((d.strftime("%a"), n))
    return fired


def test_alert_next_morning_when_the_nifty_bar_is_there_at_the_open(market, monkeypatch):
    assert _replay(market, monkeypatch, bar_at_open=True) == [("Wed", 0)]


def test_late_nifty_bar_does_not_delay_the_alert_a_day(market, monkeypatch):
    # was Thursday: Tuesday 09:15 saw Monday's bar as fresh and cleared Tuesday
    assert _replay(market, monkeypatch, bar_at_open=False) == [("Wed", 1)]


def test_late_bar_on_tuesday_only_still_alerts_at_wednesday_open(market, monkeypatch):
    tue, wed = MON + timedelta(days=1), MON + timedelta(days=2)
    market.today, market.sessions = wed, [FRI, MON, tue, wed]
    market.yf["AAA"] = (99.0, MON)
    db = FakeDB([holding()], [run_row(MON, unpriced=(), yfinance=["h1"])] * 4
                + [run_row(tue, unpriced=(), yfinance=["h1"], bar=MON)] + [run_row(tue)] * 3)
    assert run(monkeypatch, db)["alerts_created"] == 1


# ── what counts as a fresh price ─────────────────────────────────────────────

@pytest.mark.parametrize("quote,nifty,fresh", [
    (pm.Quote(10.0, "nse_mcp", None), MON, True),
    (pm.Quote(10.0, "nse_mcp", None), None, True),
    (pm.Quote(10.0, "yfinance", MON), MON, True),
    (pm.Quote(10.0, "yfinance", MON), FRI, True),       # the Nifty bar can lag
    (pm.Quote(10.0, "yfinance", FRI), MON, False),      # old bar
    (pm.Quote(10.0, "yfinance", None), MON, False),     # info dict: undated
    (pm.Quote(None, "none", None), MON, False),
    (pm.Quote(10.0, "yfinance", MON), None, None),
    (pm.Quote(None, "none", None), None, None),
])
def test_is_fresh(quote, nifty, fresh):
    assert pm._is_fresh(quote, nifty) is fresh


def test_old_yfinance_bar_counts_as_unpriced_but_is_still_used(market, monkeypatch):
    market.yf["AAA"] = (99.0, FRI)
    db = FakeDB([holding()], FULL_SESSION)
    out = run(monkeypatch, db)
    assert out["price_check"]["unpriced"] == ["h1"] and len(db.stale) == 1
    assert db.tables["portfolio_holdings"][0]["current_price"] == 99.0      # unchanged behaviour


def _ticker(monkeypatch, hist, info=None):
    class T:
        def __init__(self, symbol):
            self.info = info or {}

        def history(self, period):
            if isinstance(hist, Exception):
                raise hist
            return hist
    monkeypatch.setattr(pm.yf, "Ticker", T)


def _bars(closes, tz="Asia/Kolkata", end="2027-01-04"):
    idx = pd.date_range(end=end, periods=len(closes), freq="D", tz="Asia/Kolkata")
    return pd.DataFrame({"Close": closes}, index=idx.tz_convert(tz) if tz else idx.tz_localize(None))


@pytest.mark.parametrize("tz", ["Asia/Kolkata", "UTC", None])
def test_bar_dates_are_ist_and_nan_bars_are_skipped(monkeypatch, tz):
    _ticker(monkeypatch, _bars([10.0, 11.0, float("nan")], tz))
    assert pm._fetch_yf_quote("AAA") == (11.0, date(2027, 1, 3))
    assert pm._nifty_sessions() == [SAT, date(2027, 1, 3)]


def test_info_fallback_has_no_date(monkeypatch):
    _ticker(monkeypatch, pd.DataFrame(), {"regularMarketPrice": 12.0})
    assert pm._fetch_yf_quote("AAA") == (12.0, None)


@pytest.mark.parametrize("hist", [pd.DataFrame(), _bars([float("nan")]), ValueError("down")])
def test_nifty_lookup_without_bars_raises(monkeypatch, hist):
    _ticker(monkeypatch, hist)
    with pytest.raises((RuntimeError, ValueError)):
        pm._nifty_sessions()


# ── pricing by yf_symbol ─────────────────────────────────────────────────────

def test_yf_symbol_is_tried_only_when_the_symbol_has_no_price(market):
    market.yf.update({"AAA": (10.0, MON), "ZZZ.NS": (77.0, MON)})
    h = holding(yf_symbol="ZZZ.NS")
    assert pm._quote_holding(h, MON).price == 10.0 and market.calls == ["AAA"]
    market.yf["AAA"] = (9.0, FRI)                        # old, but a price: kept
    assert pm._quote_holding(h, MON).price == 9.0
    del market.yf["AAA"]
    assert pm._quote_holding(h, MON) == pm.Quote(77.0, "yfinance", MON)


@pytest.mark.parametrize("bar,sessions,unpriced", [
    (date(2026, 12, 21), SESSIONS, ["h1"]),                # two weeks old
    (None, SESSIONS, ["h1"]),                              # undated
    (MON, RuntimeError("yahoo down"), []),                 # age cannot be judged
])
def test_old_yf_symbol_price_never_replaces_the_stored_one(market, monkeypatch, bar, sessions, unpriced):
    market.sessions = sessions
    market.yf["ABC.BO"] = (60.0, bar)
    db = FakeDB([holding(symbol="ABC", yf_symbol="ABC.BO", stoploss_price=80.0)])
    out = run(monkeypatch, db)
    assert market.calls == ["ABC", "ABC.BO"]
    assert db.tables["portfolio_holdings"][0]["current_price"] == 101.5
    assert db.tables["portfolio_alerts"] == []             # 60 would have been a false stop hit
    assert out["price_check"]["unpriced"] == unpriced


def test_fresh_yf_symbol_price_is_used_for_the_stop_check(market, monkeypatch):
    market.yf["ABC.BO"] = (60.0, MON)
    db = FakeDB([holding(symbol="ABC", yf_symbol="ABC.BO", stoploss_price=80.0)])
    out = run(monkeypatch, db)
    assert [a["alert_type"] for a in db.tables["portfolio_alerts"]] == ["STOPLOSS_HIT"]
    assert db.tables["portfolio_holdings"][0]["current_price"] == 60.0
    assert out["price_check"] == price_check(unpriced=[], yfinance=["h1"])


def test_same_ticker_is_not_fetched_twice(market):
    for sym, yf_sym in (("AAA", "AAA.NS"), ("IHCL", "INDHOTEL.NS"), ("AAA", None)):
        market.calls.clear()
        assert pm._quote_holding({"symbol": sym, "yf_symbol": yf_sym}, MON).price is None
        assert market.calls == [sym]


# ── the job ledger round trip ────────────────────────────────────────────────

def test_price_check_survives_the_ledger_and_drives_the_alert(market, monkeypatch):
    """Four tracked runs on Friday, one on Monday: one Nifty lookup each, one alert."""
    db = FakeDB([holding()])
    monkeypatch.setattr(pm, "_supabase", lambda: db)
    monkeypatch.setattr(run_log, "_supabase_client", lambda: db)
    job = run_log.tracked_job("portfolio_monitor")(pm.run)

    market.today, market.sessions = FRI, [THU, FRI]
    for _ in range(4):
        job()
    assert db.stale == [] and market.nifty_calls == 4
    rows = db.tables["daily_runs"]
    assert [r["details"]["output"]["price_check"] for r in rows] == [
        price_check(nifty_bar=FRI)] * 4
    for r in rows:                                       # log_daily_run stamps the real today
        r["run_date"] = FRI.isoformat()

    market.today, market.sessions = MON, SESSIONS
    job()
    assert len(db.stale) == 1 and rows[-1]["status"] == "OK"


def test_ledger_run_is_warning_when_the_nifty_lookup_fails(market, monkeypatch):
    db = FakeDB([holding()])
    monkeypatch.setattr(pm, "_supabase", lambda: db)
    monkeypatch.setattr(run_log, "_supabase_client", lambda: db)
    market.sessions = RuntimeError("yahoo down")
    run_log.tracked_job("portfolio_monitor")(pm.run)()
    assert db.tables["daily_runs"][0]["status"] == "WARNING"


def test_a_price_check_for_many_holdings_is_not_truncated():
    ids = [f"{i:08d}-0000-0000-0000-000000000000" for i in range(100)]
    out = {"errors": [], "price_check": {"checked": ids, "unpriced": ids}}
    assert run_log._trim(out)["price_check"]["checked"] == ids


def test_dry_run_writes_nothing(market, monkeypatch, capsys):
    db = FakeDB([holding()], FULL_SESSION)
    run(monkeypatch, db, dry_run=True)
    assert db.tables["portfolio_alerts"] == [] and "STALE_PRICE" in capsys.readouterr().out
