"""
GET /api/portfolio/alerts returns the NEWEST unresolved alerts.

Nothing resolves alerts, so ~9,850 unresolved rows had built up by Dec 2026.
The query had no ORDER BY, and PostgREST caps a response at 1,000 rows, so the
endpoint returned an arbitrary 1,000 of them: none of the 564 raised in the last
two weeks (found while building WP-031's portfolio-review skill).
"""
import asyncio
import sys
from unittest.mock import MagicMock, patch


def _api():
    if "api.main" in sys.modules:
        return sys.modules["api.main"]
    with patch("supabase.create_client", return_value=MagicMock()):
        import api.main as m
    return m


def test_orders_newest_first_before_the_cap_then_by_severity():
    m = _api()
    db = MagicMock()
    q = db.table.return_value.select.return_value.eq.return_value
    q.order.return_value.limit.return_value.execute.return_value.data = [
        {"severity": "INFO", "created_at": "2026-12-16T10:00"},
        {"severity": "CRITICAL", "created_at": "2026-12-15T10:00"},
        {"severity": "INFO", "created_at": "2026-12-14T10:00"},
        {"severity": "CRITICAL", "created_at": "2026-12-01T10:00"},
    ]
    with patch.object(m, "_db", return_value=db):
        out = asyncio.run(m.get_portfolio_alerts(_=None))
    q.order.assert_called_once_with("created_at", desc=True)
    q.order.return_value.limit.assert_called_once_with(1000)
    assert [(r["severity"], r["created_at"][:10]) for r in out] == [
        ("CRITICAL", "2026-12-15"), ("CRITICAL", "2026-12-01"),
        ("INFO", "2026-12-16"), ("INFO", "2026-12-14")]
