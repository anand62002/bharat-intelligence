"""
data/nse_archives.py — stock-level institutional activity from NSE's archive files.

Why this exists
---------------
The institutional agent scored every holding from MARKET-wide FII/DII flows:
the NSE bulk-deal API it used for stock-level data is blocked from servers and
its yfinance fallback reports ~0 % institutional ownership for Indian stocks,
so on 2026-11-30 all 24 holdings scored 85 STRONG_BUY from the same number.
Daily FII flows per stock are not published anywhere. What NSE does publish,
without a session cookie, on nsearchives.nseindia.com:

  content/equities/bulk.csv               bulk deals, named clients — LATEST DAY ONLY
  content/equities/block.csv              block deals, named clients — latest day only
  products/content/sec_bhavdata_full_DDMMYYYY.csv
                                          delivery qty / % for every stock — any date

ingest_day() loads them into bulk_block_deals and stock_delivery_daily (worker
job nse_archives, 18:45 IST). Bulk/block history starts the day the job first
runs; delivery can be backfilled (backfill_delivery / --backfill-delivery N).

Most bulk-deal rows are HFT/prop desks buying and selling the same stock the
same day. classify_client() tags them PROP, and a client that both bought and
sold a symbol that day is marked round_trip — neither counts as institutional
accumulation. classify_client is keyword-based (client_name is stored, so rows
can be reclassified when the rules improve).

Tables: db/migrations/create_nse_archive_tables.sql (owner applies).
CLI:
    python -m data.nse_archives --dry-run                 # fetch + parse, no writes
    python -m data.nse_archives                           # load today
    python -m data.nse_archives --backfill-delivery 365   # delivery history
"""
from __future__ import annotations

import argparse
import csv
import io
import logging
import os
import re
import sys
import threading
import time
from datetime import date, datetime, timedelta, timezone
from typing import Any, Optional
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

log = logging.getLogger(__name__)

BASE = "https://nsearchives.nseindia.com"
BULK_URL = f"{BASE}/content/equities/bulk.csv"
BLOCK_URL = f"{BASE}/content/equities/block.csv"
DELIVERY_URL = BASE + "/products/content/sec_bhavdata_full_{ddmmyyyy}.csv"
_HEADERS = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                          "(KHTML, like Gecko) Chrome/120.0 Safari/537.36",
            "Accept": "text/csv,*/*"}
TIMEOUT_S = 30
DELIVERY_SERIES = {"EQ", "BE", "BZ", "SM", "ST"}     # equities incl. trade-to-trade and SME
BATCH_SIZE = 500
MIGRATION = "db/migrations/create_nse_archive_tables.sql"
IST = timezone(timedelta(hours=5, minutes=30))


class ArchiveNotPublished(RuntimeError):
    """NSE returned 404 — the file for that date does not exist (holiday, or not yet out)."""


# ── fetching ─────────────────────────────────────────────────────────────────

def fetch_text(url: str, timeout: float = TIMEOUT_S) -> str:
    """GET an archive file. Raises ArchiveNotPublished on 404, RuntimeError otherwise."""
    from data.source_health import record
    started = time.monotonic()
    try:
        with urlopen(Request(url, headers=_HEADERS), timeout=timeout) as resp:
            raw = resp.read()
    except HTTPError as exc:
        ms = (time.monotonic() - started) * 1000
        if exc.code == 404:
            record("nse_archives", True, latency_ms=ms)        # reachable; file just not there
            raise ArchiveNotPublished(url) from exc
        record("nse_archives", False, f"HTTP {exc.code} {url}", ms)
        raise RuntimeError(f"NSE archive HTTP {exc.code}: {url}") from exc
    except (URLError, TimeoutError, OSError) as exc:
        record("nse_archives", False, f"{exc} {url}", (time.monotonic() - started) * 1000)
        raise RuntimeError(f"NSE archive unreachable ({exc}): {url}") from exc
    text = raw.decode("utf-8", "replace")
    if text.lstrip().lower().startswith("<!doctype") or text.lstrip().startswith("<html"):
        record("nse_archives", False, f"HTML instead of CSV {url}", (time.monotonic() - started) * 1000)
        raise RuntimeError(f"NSE archive returned an HTML page, not CSV: {url}")
    record("nse_archives", True, latency_ms=(time.monotonic() - started) * 1000)
    return text


# ── client classification ────────────────────────────────────────────────────

def _rx(*words: str) -> re.Pattern:
    return re.compile(r"\b(?:" + "|".join(words) + r")\b", re.I)


_MF = _rx(r"MUTUAL FUND", r"MF", r"ASSET MANAGEMENT", r"AMC", r"TRUSTEE COMPANY")
_INSURANCE = _rx(r"INSURANCE", r"ASSURANCE", r"LIFE INSURANCE CORPORATION")
# HFT / proprietary desks that dominate bulk-deal files with same-day round trips.
_PROP = _rx(r"QE SECURITIES", r"MICROCURVES", r"JUNOMONETA", r"HRTI", r"ALPHAGREP",
            r"GRAVITON", r"IRAGE", r"J4S FINANCIAL", r"QICAP", r"NK SECURITIES",
            r"TOWER RESEARCH", r"JUMP TRADING", r"SILVERLEAF", r"PACE STOCK", r"ARIHANT CAPITAL",
            r"SHARE INDIA", r"DOLAT", r"MANSI SHARE", r"MATHISYS", r"PRUDENT BROKING",
            r"IMC INDIA", r"CLT RESEARCH", r"MUSIGMA")
# Foreign portfolio investors: legal forms and domiciles used almost only by FPIs,
# plus the global houses that appear in NSE deal files.
_FII = _rx(r"PTE\.?", r"LLC", r"PLC", r"SICAV", r"SCSP", r"L\.?P\.?", r"MAURITIUS", r"SINGAPORE",
           r"CAYMAN", r"LUXEMBOURG", r"IRELAND", r"MORGAN STANLEY", r"GOLDMAN SACHS",
           r"SOCIETE GENERALE", r"BNP PARIBAS", r"CITIGROUP GLOBAL", r"J\.?P\.? ?MORGAN",
           r"NOMURA", r"MERRILL LYNCH", r"BOFA SECURITIES", r"UBS", r"CLSA", r"VANGUARD",
           r"BLACKROCK", r"ISHARES", r"FIDELITY", r"NORGES BANK", r"GOVERNMENT OF SINGAPORE",
           r"ABU DHABI", r"INVESTMENT AUTHORITY", r"COPTHALL", r"ELARA INDIA OPPORTUNITIES",
           r"ASIA[- ]PACIFIC", r"EMERGING MARKETS?")
_BANK = _rx(r"BANK")


def classify_client(name: str) -> str:
    """FII | MF | INSURANCE | BANK | PROP | OTHER (first match wins, in that order of trust)."""
    n = name or ""
    if _MF.search(n):
        return "MF"
    if _INSURANCE.search(n):
        return "INSURANCE"
    if _PROP.search(n) or "(PROP)" in n.upper():
        return "PROP"
    if _FII.search(n):
        return "FII"
    if _BANK.search(n):
        return "BANK"
    return "OTHER"


# ── parsing ──────────────────────────────────────────────────────────────────

def _num(v: Any) -> Optional[float]:
    s = str(v or "").replace(",", "").strip()
    if s in ("", "-"):
        return None
    try:
        return float(s)
    except ValueError:
        return None


def _date(v: str) -> Optional[str]:
    for fmt in ("%d-%b-%Y", "%d-%B-%Y", "%d-%m-%Y"):
        try:
            return datetime.strptime(v.strip().title(), fmt).date().isoformat()
        except ValueError:
            continue
    return None


def parse_deals(text: str, kind: str) -> list[dict]:
    """Rows of bulk.csv / block.csv → bulk_block_deals dicts (round_trip marked)."""
    rows: list[dict] = []
    for r in csv.DictReader(io.StringIO(text)):
        r = {(k or "").strip().lower(): (v or "").strip() for k, v in r.items()}
        price_key = next((k for k in r if k.startswith("trade price")), None)
        qty, price = _num(r.get("quantity traded")), _num(r.get(price_key) if price_key else None)
        side = r.get("buy/sell", "").upper()
        d = _date(r.get("date", ""))
        if not (d and r.get("symbol") and r.get("client name") and qty and price
                and side in ("BUY", "SELL")):
            continue
        rows.append({
            "deal_date": d, "kind": kind, "symbol": r["symbol"].upper(),
            "security_name": r.get("security name") or None,
            "client_name": r["client name"], "client_type": classify_client(r["client name"]),
            "side": side, "quantity": int(qty), "price": price,
            "value_cr": round(qty * price / 1e7, 4), "round_trip": False,
        })
    sides: dict[tuple, set] = {}
    for x in rows:
        sides.setdefault((x["deal_date"], x["symbol"], x["client_name"]), set()).add(x["side"])
    for x in rows:
        x["round_trip"] = sides[(x["deal_date"], x["symbol"], x["client_name"])] == {"BUY", "SELL"}
    # NSE files can repeat an identical line; keep one per unique key
    seen, out = set(), []
    for x in rows:
        k = (x["deal_date"], x["kind"], x["symbol"], x["client_name"], x["side"], x["quantity"], x["price"])
        if k not in seen:
            seen.add(k)
            out.append(x)
    return out


def parse_delivery(text: str) -> list[dict]:
    """sec_bhavdata_full → stock_delivery_daily dicts for equity series."""
    out = []
    for r in csv.DictReader(io.StringIO(text)):
        r = {(k or "").strip().upper(): (v or "").strip() for k, v in r.items()}
        series = r.get("SERIES", "")
        d = _date(r.get("DATE1", ""))
        if series not in DELIVERY_SERIES or not d or not r.get("SYMBOL"):
            continue
        traded, deliv = _num(r.get("TTL_TRD_QNTY")), _num(r.get("DELIV_QTY"))
        out.append({
            "trade_date": d, "symbol": r["SYMBOL"].upper(), "series": series,
            "close": _num(r.get("CLOSE_PRICE")),
            "traded_qty": int(traded) if traded is not None else None,
            "deliv_qty": int(deliv) if deliv is not None else None,
            "deliv_pct": _num(r.get("DELIV_PER")),
            "turnover_lacs": _num(r.get("TURNOVER_LACS")),
        })
    return out


# ── end-of-day bars for price-history gaps ───────────────────────────────────
# yfinance sometimes leaves the latest session's close NaN until well after the
# next morning: on 9 weekday 06:00 runs in Nov 2026 five holdings were analysed
# on a close one session old. data/fetchers.get_ohlcv() calls missing_bars() to
# add the absent session(s) from NSE's own daily file.

EOD_PUBLISHED_IST_HOUR = 18      # sec_bhavdata_full for a date appears ~18:00 IST
_MISS_RETRY_S = 1800             # re-try a not-yet-published date after 30 min
_eod_cache: dict[str, tuple[float, Optional[dict]]] = {}
_eod_lock = threading.Lock()


def parse_bars(text: str) -> dict[str, dict]:
    """sec_bhavdata_full → {SYMBOL: {date, Open, High, Low, Close, Volume}} for equity series."""
    out: dict[str, dict] = {}
    for r in csv.DictReader(io.StringIO(text)):
        r = {(k or "").strip().upper(): (v or "").strip() for k, v in r.items()}
        if r.get("SERIES", "") not in DELIVERY_SERIES:
            continue
        d = _date(r.get("DATE1", ""))
        o, h, lo, c = (_num(r.get(k)) for k in ("OPEN_PRICE", "HIGH_PRICE", "LOW_PRICE", "CLOSE_PRICE"))
        if not d or not r.get("SYMBOL") or None in (o, h, lo, c):
            continue
        out[r["SYMBOL"].upper()] = {"date": d, "Open": o, "High": h, "Low": lo, "Close": c,
                                    "Volume": _num(r.get("TTL_TRD_QNTY")) or 0.0}
    return out


def _eod_file(day: date) -> Optional[dict]:
    """Parsed bars for one date's file (cached per process); None if not published."""
    key = day.isoformat()
    with _eod_lock:
        hit = _eod_cache.get(key)
        if hit and (hit[1] is not None or time.time() - hit[0] < _MISS_RETRY_S):
            return hit[1]
    try:
        bars: Optional[dict] = parse_bars(fetch_text(DELIVERY_URL.format(ddmmyyyy=day.strftime("%d%m%Y"))))
    except ArchiveNotPublished:
        bars = None
    with _eod_lock:
        _eod_cache[key] = (time.time(), bars)
    return bars


def missing_bars(nse_symbol: str, last_bar: date, now: Optional[datetime] = None) -> list[dict]:
    """
    NSE bars for trading days after `last_bar`, oldest first. Weekends are
    skipped; today is only tried once its file can exist (after 18:00 IST).
    A holiday date may serve another day's file — each bar carries its own
    DATE1, so only dates after last_bar are returned, each once.
    Raises on network errors (the caller logs and keeps yfinance's data).
    """
    now = now or datetime.now(IST)
    today = now.date()
    out: dict[str, dict] = {}
    d = last_bar + timedelta(days=1)
    while d <= today:
        if d.weekday() < 5 and (d < today or now.hour >= EOD_PUBLISHED_IST_HOUR):
            bars = _eod_file(d)
            bar = (bars or {}).get(nse_symbol.upper())
            if bar and bar["date"] > last_bar.isoformat():
                out[bar["date"]] = bar
        d += timedelta(days=1)
    return [out[k] for k in sorted(out)]


# ── storing ──────────────────────────────────────────────────────────────────

def _missing_table(exc: Exception) -> bool:
    s = str(exc)
    return "PGRST205" in s or ("relation" in s and "does not exist" in s)


def _upsert(client, table: str, rows: list[dict], on_conflict: str) -> int:
    n = 0
    for i in range(0, len(rows), BATCH_SIZE):
        chunk = rows[i:i + BATCH_SIZE]
        try:
            client.table(table).upsert(chunk, on_conflict=on_conflict).execute()
        except Exception as exc:
            if _missing_table(exc):
                raise RuntimeError(f"table {table} does not exist — apply {MIGRATION}") from exc
            raise
        n += len(chunk)
    return n


# ── Readers for the discovery screen (WP-030) ───────────────────────────────
# PostgREST pages at 1,000 rows; aggregates are disabled (PGRST123).
PAGE = 1000
CALENDAR_SESSION = "RELIANCE"    # always traded: its rows give the session calendar


def session_dates(client, until: date, n: int) -> list[str]:
    """The last n trading sessions on or before `until` (oldest first), from one
    liquid stock's delivery rows. One query."""
    rows = (client.table("stock_delivery_daily").select("trade_date")
            .eq("symbol", CALENDAR_SESSION).eq("series", "EQ")
            .lte("trade_date", until.isoformat()).order("trade_date", desc=True)
            .limit(n).execute().data or [])
    return sorted(str(r["trade_date"])[:10] for r in rows)


def closes_on(client, trade_date: str) -> dict[str, float]:
    """
    {symbol: close} for every listed equity on one session (paged). All equity
    series, EQ preferred: a stock moves between EQ and BE/SM (trade-to-trade,
    SME) without its price changing, so a 6-month return must span the move.
    """
    out: dict[str, tuple[bool, float]] = {}
    start = 0
    while True:
        rows = (client.table("stock_delivery_daily").select("symbol,series,close")
                .eq("trade_date", trade_date).in_("series", sorted(DELIVERY_SERIES))
                .order("symbol").order("series")
                .range(start, start + PAGE - 1).execute().data or [])
        for r in rows:
            if r.get("close"):
                eq = r.get("series") == "EQ"
                if eq or r["symbol"] not in out:
                    out[r["symbol"]] = (eq, float(r["close"]))
        if len(rows) < PAGE:
            return {sym: c for sym, (_eq, c) in out.items()}
        start += PAGE


def history(client, symbols: list[str], since: date, per_query: int = 5) -> dict[str, list[dict]]:
    """
    {symbol: [{trade_date, close, turnover_lacs}, …] oldest first, one row per
    session} since `since`, across equity series (EQ preferred on a session that
    has two). `per_query` symbols per request keeps each under one page.
    """
    by: dict[str, dict[str, dict]] = {s: {} for s in symbols}
    for i in range(0, len(symbols), per_query):
        rows = (client.table("stock_delivery_daily")
                .select("symbol,series,trade_date,close,turnover_lacs")
                .in_("symbol", symbols[i:i + per_query]).in_("series", sorted(DELIVERY_SERIES))
                .gte("trade_date", since.isoformat()).order("trade_date")
                .limit(PAGE).execute().data or [])
        for r in rows:
            day = str(r["trade_date"])[:10]
            seen = by.setdefault(r["symbol"], {})
            if r.get("series") == "EQ" or day not in seen:
                seen[day] = r
    return {s: [d[k] for k in sorted(d)] for s, d in by.items()}


def _get_client():
    from data.candidate_ledger import get_client
    return get_client()


def ist_today() -> date:
    return datetime.now(IST).date()


def ingest_day(client=None, day: Optional[date] = None, dry_run: bool = False) -> dict:
    """
    Load the latest bulk/block deals and the day's delivery file.
    Returns a summary dict; problems are listed in "errors" (never raises).
    A missing delivery file (404) on a weekend/holiday is not an error.
    """
    day = day or ist_today()
    out: dict = {"day": day.isoformat(), "deals": 0, "deals_by_type": {}, "deal_dates": [],
                 "delivery_rows": 0, "errors": [], "notes": []}
    if client is None and not dry_run:
        client = _get_client()
        if client is None:
            out["errors"].append("no Supabase client")
            return out

    deals: list[dict] = []
    for kind, url in (("BULK", BULK_URL), ("BLOCK", BLOCK_URL)):
        try:
            deals += parse_deals(fetch_text(url), kind)
        except ArchiveNotPublished:
            out["notes"].append(f"{kind.lower()}.csv not published")
        except Exception as exc:
            out["errors"].append(f"{kind.lower()} deals: {exc}")
            log.warning("nse_archives: %s deals failed: %s", kind, exc)
    out["deal_dates"] = sorted({d["deal_date"] for d in deals})
    by_type: dict[str, int] = {}
    for d in deals:
        by_type[d["client_type"]] = by_type.get(d["client_type"], 0) + 1
    out["deals_by_type"] = by_type
    if deals and not dry_run:
        try:
            out["deals"] = _upsert(client, "bulk_block_deals", deals,
                                   "deal_date,kind,symbol,client_name,side,quantity,price")
        except Exception as exc:
            out["errors"].append(f"store deals: {exc}")
            log.warning("nse_archives: storing deals failed: %s", exc)
    elif dry_run:
        out["deals"] = len(deals)

    try:
        rows = parse_delivery(fetch_text(DELIVERY_URL.format(ddmmyyyy=day.strftime("%d%m%Y"))))
        if not rows:
            out["errors"].append(f"delivery file for {day} had no equity rows")
        elif dry_run:
            out["delivery_rows"] = len(rows)
        else:
            out["delivery_rows"] = _upsert(client, "stock_delivery_daily", rows,
                                           "trade_date,symbol,series")
    except ArchiveNotPublished:
        msg = f"delivery file for {day} not published"
        (out["notes"] if day.weekday() >= 5 else out["errors"]).append(msg)
        if day.weekday() < 5:
            log.warning("nse_archives: %s (holiday, or not yet out)", msg)
    except Exception as exc:
        out["errors"].append(f"delivery: {exc}")
        log.warning("nse_archives: delivery failed: %s", exc)

    out["count"] = out["deals"] + out["delivery_rows"]
    log.info("nse_archives %s: deals=%d %s delivery_rows=%d errors=%d%s", day, out["deals"],
             by_type, out["delivery_rows"], len(out["errors"]), " [DRY RUN]" if dry_run else "")
    return out


def backfill_delivery(days: int, client=None, end: Optional[date] = None,
                      dry_run: bool = False, pause_s: float = 0.5) -> dict:
    """Delivery files for the last `days` calendar days (weekends skipped, 404s counted)."""
    end = end or ist_today()
    if client is None and not dry_run:
        client = _get_client()
    out = {"files": 0, "rows": 0, "not_published": 0, "errors": []}
    for i in range(days, -1, -1):
        d = end - timedelta(days=i)
        if d.weekday() >= 5:
            continue
        try:
            rows = parse_delivery(fetch_text(DELIVERY_URL.format(ddmmyyyy=d.strftime("%d%m%Y"))))
            out["files"] += 1
            out["rows"] += len(rows) if dry_run else _upsert(
                client, "stock_delivery_daily", rows, "trade_date,symbol,series")
        except ArchiveNotPublished:
            out["not_published"] += 1
        except Exception as exc:
            out["errors"].append(f"{d}: {exc}")
            log.warning("nse_archives backfill %s: %s", d, exc)
            if "does not exist" in str(exc):
                break
        time.sleep(pause_s)
    log.info("nse_archives backfill: %s", out)
    return out


def _main(argv: Optional[list[str]] = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[1])
    ap.add_argument("--dry-run", action="store_true", help="fetch and parse only; write nothing")
    ap.add_argument("--date", help="YYYY-MM-DD for the delivery file (default: today IST)")
    ap.add_argument("--backfill-delivery", type=int, metavar="DAYS")
    a = ap.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    if a.backfill_delivery:
        r = backfill_delivery(a.backfill_delivery, dry_run=a.dry_run)
    else:
        r = ingest_day(day=date.fromisoformat(a.date) if a.date else None, dry_run=a.dry_run)
    print(r)
    return 1 if r.get("errors") else 0


if __name__ == "__main__":
    sys.exit(_main())
