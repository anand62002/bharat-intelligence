"""
tests/fake_postgrest.py — an in-memory Supabase client that cuts a select at
`cap` rows without saying so, as PostgREST does (WP-032).

    client = FakeClient({"recommendations": [...]})
    client.fail["recommendations"] = 2      # its 2nd and later selects raise
    client.writes                           # [("update", table, values, [row ids]), ...]
    client.selects["recommendations"]       # number of select requests

A row without an "id" is given one. Updates and inserts change the stored rows.
"""

from __future__ import annotations

import copy
from collections import Counter


def _str(v):
    return None if v is None else str(v)


class _Query:
    def __init__(self, client, table):
        self.c, self.t = client, table
        self.op, self.values = "select", None
        self.cols = "*"
        self.filters, self.sort, self.n = [], [], None
        self.negate = False

    # operations
    def select(self, cols="*", **_):
        self.cols = cols
        return self

    def insert(self, values):
        self.op, self.values = "insert", values
        return self

    def update(self, values):
        self.op, self.values = "update", values
        return self

    # filters
    def _add(self, test):
        neg, self.negate = self.negate, False
        self.filters.append((lambda r: not test(r)) if neg else test)
        return self

    @property
    def not_(self):
        self.negate = True
        return self

    def eq(self, c, v):  return self._add(lambda r: _str(r.get(c)) == str(v))
    def neq(self, c, v): return self._add(lambda r: r.get(c) is not None and str(r[c]) != str(v))
    def gt(self, c, v):  return self._add(lambda r: r.get(c) is not None and r[c] > v)
    def gte(self, c, v): return self._add(lambda r: r.get(c) is not None and r[c] >= v)
    def in_(self, c, vs): return self._add(lambda r: r.get(c) in set(vs))

    def is_(self, c, v):
        assert v == "null"
        return self._add(lambda r: r.get(c) is None)

    def or_(self, text):
        tests = []
        for part in text.split(","):
            col, op, val = part.split(".", 2)
            assert op in ("eq", "is")
            tests.append((col, None if op == "is" else val))
        return self._add(lambda r: any(_str(r.get(c)) == v for c, v in tests))

    def order(self, c, desc=False):
        self.sort.append((c, desc))
        return self

    def limit(self, n):
        self.n = n
        return self

    def execute(self):
        rows = self.c.tables.setdefault(self.t, [])
        if self.op == "insert":
            self.c.writes.append(("insert", self.t, dict(self.values), []))
            rows.append({"id": f"new-{len(rows):06d}", **self.values})
            return _Result([rows[-1]])
        hit = [r for r in rows if all(f(r) for f in self.filters)]
        if self.op == "update":
            if self.c.fail_writes:
                raise RuntimeError("write refused")
            self.c.writes.append(("update", self.t, dict(self.values), [r["id"] for r in hit]))
            for r in hit:
                r.update(self.values)
            return _Result(hit)
        self.c.selects[self.t] += 1
        if self.c.selects[self.t] >= self.c.fail.get(self.t, float("inf")):
            raise RuntimeError(f"{self.t}: connection reset")
        for c, desc in reversed(self.sort):
            hit.sort(key=lambda r: r[c], reverse=desc)
        hit = copy.deepcopy(hit[:min(self.c.cap, self.n or self.c.cap)])
        if self.cols != "*":
            names = [c.strip() for c in self.cols.split(",")]
            hit = [{k: r.get(k) for k in names} for r in hit]
        if self.c.after_select:
            self.c.after_select(self.t, self.c.selects[self.t])
        return _Result(hit)


class _Result:
    def __init__(self, data):
        self.data = data


class FakeClient:
    def __init__(self, tables=None, cap=1000):
        self.tables = {t: [{"id": f"{i:06d}", **r} for i, r in enumerate(rows)]
                       for t, rows in (tables or {}).items()}
        self.cap = cap
        self.fail: dict[str, int] = {}
        self.fail_writes = False
        self.after_select = None        # hook(table, nth select): change rows mid-read
        self.writes: list[tuple] = []
        self.selects: Counter = Counter()

    def table(self, name):
        return _Query(self, name)
