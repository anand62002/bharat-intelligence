"""
scheduler/alert_resolver.py — resolves portfolio_alerts that no longer describe anything live.

Until December 2026 nothing set portfolio_alerts.resolved = true: 9,850 unresolved rows
had piled up (April → December), and the dashboard and /api/governance/alerts showed
June stop-loss hits next to today's. Most of the pile is the portfolio monitor's own
re-fires: it runs four times a day and raises a condition alert again once the previous
one is 24 h old (168 h for CORR_CLUSTER), for as long as the condition holds.

Rules (the first that matches wins; every resolved row gets one reason):

  HOLDING_CLOSED     The alert names a holding whose status is no longer OPEN/PARTIAL.
  SUPERSEDED         A newer unresolved alert has the same key (type + holding, or type +
                     symbol for alerts without a holding; JOB_INVARIANT keys on the job).
                     The newest row carries the condition, so one row per key stays.
  ESCALATED          STOPLOSS_PROXIMITY / TARGET_PROXIMITY with a newer STOPLOSS_HIT /
                     TARGET_HIT for the same holding.
  CONDITION_CLEARED  A monitor condition alert (see CONDITION_REFIRE_HOURS) that has not
                     re-fired within its window + REFIRE_GRACE_HOURS: the condition stopped
                     holding. Only applied when the portfolio monitor has logged a
                     successful run in the last MONITOR_HEALTHY_DAYS days — a monitor that
                     is down stops re-firing too, and that must not read as "cleared".
  EXPIRED            Everything else (one-off events: results notes, target raises, rec
                     outcomes, job invariants, governance warnings, unknown types) after
                     EVENT_TTL_DAYS by severity.

What it never does: resolve the newest alert of a live condition, touch resolved rows,
delete anything, or write any column but `resolved`. Writers' dedup checks are safe
with this: the monitor's dedup only looks at unresolved rows inside its re-fire window
(which SUPERSEDED / CONDITION_CLEARED never resolve), and results_note / invariants
dedup ignores `resolved`.

Writes only when data/decision_config.py ALERT_RESOLVER_APPLY is True (owner switch,
same pattern as EXPOSURE_GATE_MODE); until then the daily job logs what it would do.

CLI:
  python -m scheduler.alert_resolver            # dry run: counts per type and reason
  python -m scheduler.alert_resolver --apply    # write (needs the owner's approval)
"""
from __future__ import annotations

import logging
import os
import re
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
from typing import Iterable, Optional

log = logging.getLogger(__name__)

# ── rules ─────────────────────────────────────────────────────────────────────

# Monitor condition alerts → hours between re-fires while the condition holds
# (scheduler/portfolio_monitor.py _DEDUP_WINDOW_HOURS / _CORR_DEDUP_HOURS).
CONDITION_REFIRE_HOURS: dict[str, int] = {
    "STOPLOSS_HIT": 24, "STOPLOSS_PROXIMITY": 24,
    "TARGET_HIT": 24, "TARGET_PROXIMITY": 24,
    "REC_MILESTONE": 24, "CRITICAL_DANGER": 24, "STALE_PRICE": 24,
    "SECTOR_CONCENTRATION": 24, "MACRO_CLUSTER": 24,
    "CORR_CLUSTER": 168,
}
# Raised per holding by the monitor; the same type names are also written WITHOUT a
# holding by governance/performance_tracker (rec outcomes) — those are one-off events.
HOLDING_CONDITION_TYPES = {
    "STOPLOSS_HIT", "STOPLOSS_PROXIMITY", "TARGET_HIT", "TARGET_PROXIMITY",
    "REC_MILESTONE", "CRITICAL_DANGER", "STALE_PRICE",
}
# Portfolio-level monitor alerts (symbol = sector / macro cluster / "PORTFOLIO").
PORTFOLIO_CONDITION_TYPES = {"SECTOR_CONCENTRATION", "MACRO_CLUSTER", "CORR_CLUSTER"}

# Recurring system alerts: a newer one supersedes the older for the same key.
RECURRING_SYSTEM_TYPES = {"JOB_INVARIANT", "HIGH_HALLUCINATION_RATE", "DATA_QUALITY_DEGRADED"}

ESCALATES_TO = {"STOPLOSS_PROXIMITY": "STOPLOSS_HIT", "TARGET_PROXIMITY": "TARGET_HIT"}

REFIRE_GRACE_HOURS = 72          # missed runs / a long weekend before "cleared"
MONITOR_HEALTHY_DAYS = 2         # monitor must have a good daily_runs row this recent
EVENT_TTL_DAYS = {"INFO": 14, "WARNING": 30, "DANGER": 30, "CRITICAL": 30}
DEFAULT_EVENT_TTL_DAYS = 30

OPEN_HOLDING_STATUSES = {"OPEN", "PARTIAL"}

REASONS = ("HOLDING_CLOSED", "SUPERSEDED", "ESCALATED", "CONDITION_CLEARED", "EXPIRED")

_JOB_RE = re.compile(r"^Job invariant:\s+(\S+)")


# ── planning (pure) ───────────────────────────────────────────────────────────

def _ts(value) -> Optional[datetime]:
    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=timezone.utc)
    if not value:
        return None
    try:
        dt = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def _is_condition(a: dict) -> bool:
    t = a.get("alert_type")
    if t in HOLDING_CONDITION_TYPES:
        return bool(a.get("holding_id"))
    return t in PORTFOLIO_CONDITION_TYPES


def alert_key(a: dict) -> Optional[tuple]:
    """Supersession key, or None for one-off events (never superseded)."""
    t = a.get("alert_type")
    if _is_condition(a):
        return (t, a.get("holding_id") or a.get("symbol"))
    if t == "JOB_INVARIANT":
        m = _JOB_RE.match(a.get("title") or "")
        return (t, m.group(1)) if m else None
    if t in RECURRING_SYSTEM_TYPES:
        return (t, a.get("symbol"))
    return None


@dataclass
class Plan:
    resolve: dict[str, tuple[str, str]] = field(default_factory=dict)   # id → (reason, type)
    unresolved_by_type: Counter = field(default_factory=Counter)
    skipped_rules: list[str] = field(default_factory=list)

    def counts(self) -> dict:
        by_type: dict[str, dict] = {}
        for t, n in sorted(self.unresolved_by_type.items(), key=lambda kv: -kv[1]):
            by_type[t] = {"unresolved": n, "resolve": 0, **{r: 0 for r in REASONS}}
        for reason, t in self.resolve.values():
            row = by_type.setdefault(t, {"unresolved": 0, "resolve": 0, **{r: 0 for r in REASONS}})
            row[reason] += 1
            row["resolve"] += 1
        for row in by_type.values():
            row["remaining"] = row["unresolved"] - row["resolve"]
        by_reason = Counter(r for r, _ in self.resolve.values())
        return {
            "unresolved": sum(self.unresolved_by_type.values()),
            "resolve": len(self.resolve),
            "remaining": sum(self.unresolved_by_type.values()) - len(self.resolve),
            "by_reason": {r: by_reason.get(r, 0) for r in REASONS},
            "by_type": by_type,
            "skipped_rules": list(self.skipped_rules),
        }


def plan(alerts: Iterable[dict], holdings: Optional[list[dict]], now: datetime,
         monitor_healthy: bool) -> Plan:
    """
    Decide which unresolved alerts to resolve. `holdings` None = could not be loaded
    (HOLDING_CLOSED skipped). Pure: no I/O.
    """
    now = _ts(now) or datetime.now(timezone.utc)
    p = Plan()
    rows = []
    for a in alerts:
        if a.get("resolved"):
            continue
        ts = _ts(a.get("created_at"))
        if ts is None or not a.get("id"):
            continue                                    # unreadable row: leave it
        rows.append((ts, a))
        p.unresolved_by_type[a.get("alert_type") or "?"] += 1
    rows.sort(key=lambda r: r[0])

    status_by_holding = None
    if holdings:
        status_by_holding = {h.get("id"): str(h.get("status") or "").upper() for h in holdings}
    else:
        p.skipped_rules.append("HOLDING_CLOSED (portfolio_holdings not loaded)")
    if not monitor_healthy:
        p.skipped_rules.append("CONDITION_CLEARED (no successful portfolio_monitor run in "
                               f"the last {MONITOR_HEALTHY_DAYS} days)")

    newest_by_key: dict[tuple, datetime] = {}
    newest_hit_by_holding: dict[tuple, datetime] = defaultdict(lambda: datetime.min.replace(tzinfo=timezone.utc))
    for ts, a in rows:
        k = alert_key(a)
        if k is not None:
            newest_by_key[k] = max(newest_by_key.get(k, ts), ts)
        if a.get("alert_type") in ESCALATES_TO.values() and a.get("holding_id"):
            hk = (a["alert_type"], a["holding_id"])
            newest_hit_by_holding[hk] = max(newest_hit_by_holding[hk], ts)

    for ts, a in rows:
        t = a.get("alert_type") or "?"
        reason = None
        hid = a.get("holding_id")
        if status_by_holding is not None and hid and hid in status_by_holding \
                and status_by_holding[hid] not in OPEN_HOLDING_STATUSES:
            reason = "HOLDING_CLOSED"
        k = alert_key(a)
        if reason is None and k is not None and newest_by_key.get(k, ts) > ts:
            reason = "SUPERSEDED"
        if reason is None and t in ESCALATES_TO and hid \
                and _is_condition(a) and newest_hit_by_holding.get((ESCALATES_TO[t], hid), ts) > ts:
            reason = "ESCALATED"
        if reason is None:
            if _is_condition(a):
                limit = timedelta(hours=CONDITION_REFIRE_HOURS[t] + REFIRE_GRACE_HOURS)
                if monitor_healthy and now - ts > limit:
                    reason = "CONDITION_CLEARED"
            else:
                ttl = EVENT_TTL_DAYS.get(str(a.get("severity") or "").upper(),
                                         DEFAULT_EVENT_TTL_DAYS)
                if now - ts > timedelta(days=ttl):
                    reason = "EXPIRED"
        if reason:
            p.resolve[str(a["id"])] = (reason, t)
    return p


# ── I/O ───────────────────────────────────────────────────────────────────────

_PAGE = 1000
_UPDATE_CHUNK = 200


def _client():
    from supabase import create_client
    return create_client(os.environ["SUPABASE_URL"], os.environ["SUPABASE_SERVICE_KEY"])


def load_unresolved(client) -> list[dict]:
    out: list[dict] = []
    offset = 0
    while True:
        page = (client.table("portfolio_alerts")
                .select("id,alert_type,severity,symbol,holding_id,title,created_at,resolved")
                .eq("resolved", False).order("created_at").order("id")
                .range(offset, offset + _PAGE - 1).execute().data or [])
        out.extend(page)
        if len(page) < _PAGE:
            return out
        offset += _PAGE


def load_holdings(client) -> Optional[list[dict]]:
    try:
        return client.table("portfolio_holdings").select("id,symbol,status").execute().data or None
    except Exception as exc:
        log.warning("alert resolver: could not load portfolio_holdings: %s", exc)
        return None


def monitor_is_healthy(client, today: Optional[date] = None) -> bool:
    today = today or date.today()
    since = (today - timedelta(days=MONITOR_HEALTHY_DAYS)).isoformat()
    try:
        rows = (client.table("daily_runs").select("status")
                .eq("pipeline", "portfolio_monitor").gte("run_date", since)
                .in_("status", ["OK", "WARNING"]).limit(1).execute().data or [])
        return bool(rows)
    except Exception as exc:
        log.warning("alert resolver: could not read portfolio_monitor runs: %s", exc)
        return False


def apply_plan(client, p: Plan) -> tuple[int, list[str]]:
    ids = list(p.resolve)
    done, errors = 0, []
    for i in range(0, len(ids), _UPDATE_CHUNK):
        chunk = ids[i:i + _UPDATE_CHUNK]
        try:
            res = (client.table("portfolio_alerts").update({"resolved": True})
                   .in_("id", chunk).eq("resolved", False).execute())
            done += len(res.data or []) if res.data is not None else len(chunk)
        except Exception as exc:
            log.warning("alert resolver: update of %d rows failed: %s", len(chunk), exc)
            errors.append(f"update chunk {i // _UPDATE_CHUNK}: {exc}")
    return done, errors


def run(client=None, *, apply: Optional[bool] = None, now: Optional[datetime] = None) -> dict:
    """
    Plan, and write when `apply` (default: decision_config.ALERT_RESOLVER_APPLY).
    Returns a JSON-safe dict for tracked_job: count = rows resolved (0 in dry run).
    Never raises.
    """
    if apply is None:
        from data.decision_config import ALERT_RESOLVER_APPLY
        apply = bool(ALERT_RESOLVER_APPLY)
    now = now or datetime.now(timezone.utc)
    out: dict = {"mode": "apply" if apply else "dry_run", "count": 0, "errors": []}
    try:
        client = client or _client()
        alerts = load_unresolved(client)
        holdings = load_holdings(client)
        healthy = monitor_is_healthy(client, now.date())
    except Exception as exc:
        log.warning("alert resolver: load failed: %s", exc)
        out["errors"].append(f"load failed: {exc}")
        return out
    p = plan(alerts, holdings, now, healthy)
    out.update(p.counts())
    out["monitor_healthy"] = healthy
    if apply and p.resolve:
        done, errs = apply_plan(client, p)
        out["count"] = done
        out["errors"].extend(errs)
    log.info("alert resolver (%s): %d unresolved, %d %s, by reason %s",
             out["mode"], out["unresolved"], out["resolve"],
             "resolved" if apply else "would be resolved", out["by_reason"])
    return out


def format_report(out: dict) -> str:
    lines = [f"Alert resolver - {out.get('mode')}",
             f"unresolved {out.get('unresolved', 0)} -> resolve {out.get('resolve', 0)}, "
             f"remaining {out.get('remaining', 0)}"
             + (f" (written: {out['count']})" if out.get("mode") == "apply" else "")]
    for rule in out.get("skipped_rules") or []:
        lines.append(f"skipped rule: {rule}")
    hdr = ["type", "unresolved", "resolve", *REASONS, "remaining"]
    lines.append(f"{hdr[0]:<24}" + "".join(f"{h:>19}" for h in hdr[1:]))
    for t, row in (out.get("by_type") or {}).items():
        vals = [row["unresolved"], row["resolve"], *(row[r] for r in REASONS), row["remaining"]]
        lines.append(f"{t:<24}" + "".join(f"{v:>19}" for v in vals))
    lines.append("by reason: " + ", ".join(f"{k} {v}" for k, v in (out.get("by_reason") or {}).items()))
    for e in out.get("errors") or []:
        lines.append(f"error: {e}")
    return "\n".join(lines)


if __name__ == "__main__":
    import argparse
    from dotenv import load_dotenv
    load_dotenv()
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--apply", action="store_true",
                    help="write resolved=true (production data — needs the owner's approval)")
    args = ap.parse_args()
    print(format_report(run(apply=args.apply)))
