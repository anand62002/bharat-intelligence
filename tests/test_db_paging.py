"""tests/test_db_paging.py — every row or an exception (WP-032)."""

from types import SimpleNamespace

import pytest

from data.db_paging import fetch_all
from tests.fake_postgrest import FakeClient


def _client(n, **kw):
    return FakeClient({"t": [{"v": i} for i in range(n)]}, **kw)


@pytest.mark.parametrize("n", [0, 1, 999, 1000, 1001, 2500])
def test_returns_every_row_once(n):
    c = _client(n)
    rows = fetch_all(lambda: c.table("t").select("id,v"))
    assert [r["v"] for r in rows] == list(range(n))


def test_server_cap_below_the_page_size_is_not_taken_for_the_end():
    c = _client(1200, cap=500)
    assert len(fetch_all(lambda: c.table("t").select("id"))) == 1200


def test_filters_apply_to_every_page():
    c = _client(2500)
    rows = fetch_all(lambda: c.table("t").select("id,v").gte("v", 1000))
    assert [r["v"] for r in rows] == list(range(1000, 2500))


def test_a_failed_later_page_raises_instead_of_returning_a_partial_list():
    c = _client(2500)
    c.fail["t"] = 2
    with pytest.raises(RuntimeError, match="connection reset"):
        fetch_all(lambda: c.table("t").select("id"))


def test_rows_leaving_the_filter_while_paging_do_not_hide_others():
    """With offset paging, 400 rows resolved after page 1 made page 2 skip 400 others."""
    c = FakeClient({"t": [{"state": "PENDING"} for _ in range(2500)]})

    def resolve(_table, nth):
        if nth == 1:
            for r in c.tables["t"][:400]:
                r["state"] = "HIT"
    c.after_select = resolve
    rows = fetch_all(lambda: c.table("t").select("id,state").eq("state", "PENDING"))
    assert len({r["id"] for r in rows}) == len(rows) == 2500


def test_select_without_the_key_is_an_error():
    c = _client(3)
    with pytest.raises(ValueError, match="key column 'id'"):
        fetch_all(lambda: c.table("t").select("v"))


def _stuck(data):
    class Q:
        gt = order = limit = lambda self, *a: self
        execute = lambda self: SimpleNamespace(data=data)
    return Q


def test_a_page_that_repeats_is_an_error_not_an_endless_loop():
    with pytest.raises(RuntimeError, match="did not advance"):
        fetch_all(_stuck([{"id": "a"}]))


def test_a_page_without_data_is_an_error():
    with pytest.raises(RuntimeError, match="without data"):
        fetch_all(_stuck(None))
