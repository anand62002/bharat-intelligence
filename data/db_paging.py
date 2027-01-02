"""
data/db_paging.py — read a whole Supabase result, past PostgREST's 1,000-row cap (WP-032, ADR-005).

Why this exists
---------------
PostgREST answers a select with at most 1,000 rows and does not say that it cut
the result. The outcome seeder read "every" outcome row that way, did not find
most of them, and inserted ~200 duplicates a day.

Interface
---------
    fetch_all(build_query, page=1000, key="id") -> list[dict]

        rows = fetch_all(lambda: client.table("recommendation_outcomes")
                         .select("id,rec_id").eq("action", "BUY"))

build_query returns a FRESH query each call: select and filters only, with no
order, limit or range. The select must include `key`, a unique column.

Pages continue from the last key seen (key > last, ordered by key) rather than
by offset, so rows inserted, deleted or re-filtered while paging cannot shift a
page and make it skip or repeat a row. A row inserted during the read may or may
not be included. Rows come back in key order: sort them afterwards if it matters.

Fails closed: an error on any page propagates. The caller gets every row or an
exception, never a partial list.
"""

from __future__ import annotations

from typing import Any, Callable

PAGE = 1000      # PostgREST's max-rows on this project


def fetch_all(build_query: Callable[[], Any], page: int = PAGE, key: str = "id") -> list[dict]:
    rows: list[dict] = []
    last: Any = None
    while True:
        query = build_query()
        if last is not None:
            query = query.gt(key, last)
        batch = query.order(key).limit(page).execute().data
        if batch is None:
            raise RuntimeError("fetch_all: a page came back without data")
        # Stop on an empty page, not a short one: a server cap below `page`
        # makes every page short.
        if not batch:
            return rows
        newest = batch[-1].get(key)
        if newest is None:
            raise ValueError(f"fetch_all: the select must include the key column {key!r}")
        if last is not None and newest <= last:
            raise RuntimeError(f"fetch_all: paging did not advance past {key}={last!r}")
        rows.extend(batch)
        last = newest
