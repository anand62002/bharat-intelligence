"""
tests/test_alert_resolver.py — scheduler/alert_resolver.py. No live DB: an in-memory
fake Supabase client that understands the handful of query-builder calls used.
"""
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from scheduler import alert_resolver as ar  # noqa: E402

NOW = datetime(2026, 12, 16, 14, 0, tzinfo=timezone.utc)
_seq = iter(range(1, 10_000))


def alert(alert_type, *, hours_ago=0.0, days_ago=0.0, holding="h1", symbol="ABC",
          severity="WARNING", title="t", resolved=False):
    return {"id": f"a{next(_seq)}", "alert_type": alert_type, "severity": severity,
            "symbol": symbol, "holding_id": holding, "title": title, "resolved": resolved,
            "created_at": (NOW - timedelta(days=days_ago, hours=hours_ago)).isoformat()}


HOLDINGS = [{"id": "h1", "symbol": "ABC", "status": "OPEN"},
            {"id": "h2", "symbol": "XYZ", "status": "CLOSED"}]


def reasons(p):
    return {aid: r for aid, (r, _) in p.resolve.items()}


# ── plan(): rules ─────────────────────────────────────────────────────────────

def test_holding_closed_resolves_even_the_newest_alert():
    a = alert("STOPLOSS_HIT", holding="h2", hours_ago=1)
    assert reasons(ar.plan([a], HOLDINGS, NOW, True)) == {a["id"]: "HOLDING_CLOSED"}


def test_superseded_keeps_only_the_newest_per_holding_and_type():
    old = alert("STOPLOSS_HIT", days_ago=100)
    mid = alert("STOPLOSS_HIT", days_ago=1)
    new = alert("STOPLOSS_HIT", hours_ago=2)
    other_holding = alert("STOPLOSS_HIT", holding="h3", days_ago=1)   # different key
    r = reasons(ar.plan([new, old, mid, other_holding], HOLDINGS, NOW, True))
    assert r == {old["id"]: "SUPERSEDED", mid["id"]: "SUPERSEDED"}


def test_portfolio_level_alerts_key_on_symbol():
    it_old = alert("SECTOR_CONCENTRATION", holding=None, symbol="IT", days_ago=1)
    it_new = alert("SECTOR_CONCENTRATION", holding=None, symbol="IT", hours_ago=1)
    bank = alert("SECTOR_CONCENTRATION", holding=None, symbol="Banking", days_ago=1)
    r = reasons(ar.plan([it_old, it_new, bank], HOLDINGS, NOW, True))
    assert r == {it_old["id"]: "SUPERSEDED"}


def test_proximity_escalated_by_a_newer_hit():
    prox = alert("STOPLOSS_PROXIMITY", hours_ago=20)
    hit = alert("STOPLOSS_HIT", hours_ago=2)
    prox_after = alert("TARGET_PROXIMITY", hours_ago=1)
    older_hit = alert("TARGET_HIT", hours_ago=5)      # hit BEFORE the proximity: keep it
    r = reasons(ar.plan([prox, hit, prox_after, older_hit], HOLDINGS, NOW, True))
    assert r == {prox["id"]: "ESCALATED"}


def test_condition_cleared_after_refire_window_plus_grace():
    stale = alert("TARGET_HIT", hours_ago=24 + ar.REFIRE_GRACE_HOURS + 1)
    fresh = alert("STOPLOSS_HIT", hours_ago=24 + ar.REFIRE_GRACE_HOURS - 1)
    corr_recent = alert("CORR_CLUSTER", holding=None, symbol="PORTFOLIO", days_ago=6)
    corr_stale = alert("CORR_CLUSTER", holding=None, symbol="PORTFOLIO2", days_ago=11)
    r = reasons(ar.plan([stale, fresh, corr_recent, corr_stale], HOLDINGS, NOW, True))
    assert r == {stale["id"]: "CONDITION_CLEARED", corr_stale["id"]: "CONDITION_CLEARED"}


def test_stale_price_follows_the_holding_condition_rules():
    kept = alert("STALE_PRICE", severity="DANGER", hours_ago=95)
    older = alert("STALE_PRICE", severity="DANGER", hours_ago=120)
    cleared = alert("STALE_PRICE", severity="DANGER", holding="h3", hours_ago=97)
    closed = alert("STALE_PRICE", severity="DANGER", holding="h2", hours_ago=1)
    r = reasons(ar.plan([kept, older, cleared, closed], HOLDINGS, NOW, True))
    assert r == {older["id"]: "SUPERSEDED", cleared["id"]: "CONDITION_CLEARED",
                 closed["id"]: "HOLDING_CLOSED"}


def test_condition_cleared_skipped_when_monitor_not_healthy():
    stale = alert("TARGET_HIT", days_ago=30)
    old = alert("TARGET_HIT", days_ago=60)
    p = ar.plan([stale, old], HOLDINGS, NOW, monitor_healthy=False)
    assert reasons(p) == {old["id"]: "SUPERSEDED"}        # newest stays
    assert any("CONDITION_CLEARED" in s for s in p.skipped_rules)


def test_holdings_not_loaded_skips_holding_closed():
    a = alert("STOPLOSS_HIT", holding="h2", hours_ago=1)
    p = ar.plan([a], None, NOW, True)
    assert p.resolve == {}
    assert any("HOLDING_CLOSED" in s for s in p.skipped_rules)


def test_unknown_holding_id_is_not_treated_as_closed():
    a = alert("STOPLOSS_HIT", holding="h-missing", hours_ago=1)
    assert ar.plan([a], HOLDINGS, NOW, True).resolve == {}


def test_partial_holding_counts_as_open():
    a = alert("STOPLOSS_HIT", holding="h4", hours_ago=1)
    hs = HOLDINGS + [{"id": "h4", "symbol": "P", "status": "PARTIAL"}]
    assert ar.plan([a], hs, NOW, True).resolve == {}


def test_rec_outcome_alerts_without_holding_are_events_not_conditions():
    # performance_tracker writes TARGET_HIT/STOPLOSS_HIT with no holding: never superseded,
    # expire by severity TTL
    info_old = alert("TARGET_HIT", holding=None, severity="INFO", days_ago=15)
    info_new = alert("TARGET_HIT", holding=None, severity="INFO", days_ago=13)
    warn = alert("STOPLOSS_HIT", holding=None, severity="WARNING", days_ago=20)
    r = reasons(ar.plan([info_old, info_new, warn], HOLDINGS, NOW, True))
    assert r == {info_old["id"]: "EXPIRED"}


def test_one_off_events_expire_by_severity():
    note_old = alert("RESULTS_NOTE", severity="INFO", days_ago=15)
    note_new = alert("RESULTS_NOTE", severity="INFO", days_ago=10)
    thesis = alert("THESIS_REVIEW", severity="WARNING", days_ago=29)
    thesis_old = alert("THESIS_REVIEW", severity="WARNING", days_ago=31)
    unknown = alert("SOMETHING_NEW", severity="CRITICAL", days_ago=31)
    r = reasons(ar.plan([note_old, note_new, thesis, thesis_old, unknown], HOLDINGS, NOW, True))
    assert r == {note_old["id"]: "EXPIRED", thesis_old["id"]: "EXPIRED", unknown["id"]: "EXPIRED"}


def test_job_invariant_superseded_per_job_from_title():
    a1 = alert("JOB_INVARIANT", holding=None, symbol=None, severity="CRITICAL", days_ago=3,
               title="Job invariant: forward_poller 2026-12-13 — MISSING")
    a2 = alert("JOB_INVARIANT", holding=None, symbol=None, severity="CRITICAL", days_ago=1,
               title="Job invariant: forward_poller 2026-12-15 — FAILED")
    b = alert("JOB_INVARIANT", holding=None, symbol=None, severity="CRITICAL", days_ago=3,
              title="Job invariant: nse_archives 2026-12-13 — MISSING")
    r = reasons(ar.plan([a1, a2, b], HOLDINGS, NOW, True))
    assert r == {a1["id"]: "SUPERSEDED"}


def test_hallucination_alerts_superseded_per_agent():
    f1 = alert("HIGH_HALLUCINATION_RATE", holding=None, symbol="fundamental", days_ago=5)
    f2 = alert("HIGH_HALLUCINATION_RATE", holding=None, symbol="fundamental", days_ago=2)
    t1 = alert("HIGH_HALLUCINATION_RATE", holding=None, symbol="technical", days_ago=5)
    assert reasons(ar.plan([f1, f2, t1], HOLDINGS, NOW, True)) == {f1["id"]: "SUPERSEDED"}


def test_resolved_and_unreadable_rows_are_ignored():
    done = alert("STOPLOSS_HIT", days_ago=100, resolved=True)
    bad = alert("STOPLOSS_HIT", days_ago=100)
    bad["created_at"] = "not a date"
    p = ar.plan([done, bad], HOLDINGS, NOW, True)
    assert p.resolve == {} and sum(p.unresolved_by_type.values()) == 0


def test_counts_per_type_and_reason():
    rows = [alert("STOPLOSS_HIT", days_ago=d) for d in (1, 2, 3)] + \
           [alert("REC_MILESTONE", severity="INFO", holding="h2", days_ago=1)]
    c = ar.plan(rows, HOLDINGS, NOW, True).counts()
    assert c["unresolved"] == 4 and c["resolve"] == 3 and c["remaining"] == 1
    assert c["by_type"]["STOPLOSS_HIT"]["SUPERSEDED"] == 2
    assert c["by_type"]["STOPLOSS_HIT"]["remaining"] == 1
    assert c["by_type"]["REC_MILESTONE"]["HOLDING_CLOSED"] == 1
    assert c["by_reason"]["SUPERSEDED"] == 2 and c["by_reason"]["EXPIRED"] == 0


# ── run(): fake Supabase ──────────────────────────────────────────────────────

class _Res:
    def __init__(self, data):
        self.data = data


class _Query:
    def __init__(self, db, table):
        self.db, self.table, self.filters, self.op, self.payload = db, table, [], "select", None
        self.rng = None
        self.lim = None

    def select(self, *_a, **_k):
        return self

    def update(self, payload):
        self.op, self.payload = "update", payload
        return self

    def eq(self, col, val):
        self.filters.append(lambda r: r.get(col) == val)
        return self

    def gte(self, col, val):
        self.filters.append(lambda r: str(r.get(col)) >= str(val))
        return self

    def in_(self, col, vals):
        vals = list(vals)
        self.filters.append(lambda r: r.get(col) in vals)
        return self

    def order(self, *_a, **_k):
        return self

    def range(self, a, b):
        self.rng = (a, b)
        return self

    def limit(self, n):
        self.lim = n
        return self

    def execute(self):
        if self.table in self.db.fail:
            raise RuntimeError(f"{self.table} down")
        rows = [r for r in self.db.tables[self.table] if all(f(r) for f in self.filters)]
        if self.op == "update":
            self.db.updates.append(len(rows))
            for r in rows:
                r.update(self.payload)
            return _Res([dict(r) for r in rows])
        if self.table == "portfolio_alerts":
            rows.sort(key=lambda r: r["created_at"])
        if self.rng:
            rows = rows[self.rng[0]:self.rng[1] + 1]
        if self.lim:
            rows = rows[:self.lim]
        return _Res([dict(r) for r in rows])


class FakeDB:
    def __init__(self, alerts, holdings=HOLDINGS, monitor_runs=None, fail=()):
        self.tables = {
            "portfolio_alerts": alerts,
            "portfolio_holdings": [dict(h) for h in holdings],
            "daily_runs": monitor_runs if monitor_runs is not None else
            [{"pipeline": "portfolio_monitor", "status": "OK", "run_date": NOW.date().isoformat()}],
        }
        self.updates = []
        self.fail = set(fail)

    def table(self, name):
        return _Query(self, name)


def _backlog():
    return ([alert("STOPLOSS_HIT", days_ago=d) for d in range(0, 5)]
            + [alert("REC_MILESTONE", severity="INFO", holding="h2", days_ago=1)])


def test_run_dry_run_writes_nothing():
    db = FakeDB(_backlog())
    out = ar.run(db, apply=False, now=NOW)
    assert out["mode"] == "dry_run" and out["count"] == 0 and out["resolve"] == 5
    assert db.updates == []
    assert all(not a["resolved"] for a in db.tables["portfolio_alerts"])


def test_run_default_mode_follows_config_switch(monkeypatch):
    from data import decision_config
    monkeypatch.setattr(decision_config, "ALERT_RESOLVER_APPLY", False)
    db = FakeDB(_backlog())
    assert ar.run(db, now=NOW)["mode"] == "dry_run" and db.updates == []


def test_shipped_config_applies():
    from data.decision_config import ALERT_RESOLVER_APPLY
    assert ALERT_RESOLVER_APPLY is True      # owner approved writing on 2026-12-16


def test_run_apply_resolves_planned_rows_only(monkeypatch):
    monkeypatch.setattr(ar, "_UPDATE_CHUNK", 2)
    rows = _backlog()
    newest = rows[0]
    db = FakeDB(rows)
    out = ar.run(db, apply=True, now=NOW)
    assert out["count"] == 5 and out["errors"] == []
    assert db.updates == [2, 2, 1]
    assert [a["id"] for a in db.tables["portfolio_alerts"] if not a["resolved"]] == [newest["id"]]


def test_run_pages_through_more_than_one_page(monkeypatch):
    monkeypatch.setattr(ar, "_PAGE", 2)
    db = FakeDB(_backlog())
    assert ar.run(db, apply=False, now=NOW)["unresolved"] == 6


def test_run_without_monitor_run_skips_condition_cleared():
    rows = [alert("TARGET_HIT", days_ago=30)]
    out = ar.run(FakeDB(rows, monitor_runs=[]), apply=False, now=NOW)
    assert out["resolve"] == 0 and out["monitor_healthy"] is False


def test_run_load_failure_is_reported_not_raised():
    out = ar.run(FakeDB([], fail={"portfolio_alerts"}), apply=True, now=NOW)
    assert out["count"] == 0 and out["errors"] and "load failed" in out["errors"][0]


def test_run_holdings_failure_skips_rule_only():
    rows = [alert("REC_MILESTONE", severity="INFO", holding="h2", hours_ago=1)]
    out = ar.run(FakeDB(rows, fail={"portfolio_holdings"}), apply=False, now=NOW)
    assert out["resolve"] == 0 and any("HOLDING_CLOSED" in s for s in out["skipped_rules"])


def test_format_report_lists_every_type():
    text = ar.format_report(ar.run(FakeDB(_backlog()), apply=False, now=NOW))
    assert "STOPLOSS_HIT" in text and "REC_MILESTONE" in text and "would" not in text.lower()


def test_worker_schedules_resolver_after_watchdog():
    import worker
    sched = worker.build_scheduler()
    job = sched.get_job("alert_resolver")
    assert job is not None and job.func is worker.job_alert_resolver
    fields = {f.name: str(f) for f in job.trigger.fields}
    assert (fields["hour"], fields["minute"]) == ("19", "45")
