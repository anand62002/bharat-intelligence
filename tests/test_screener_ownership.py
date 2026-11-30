"""
tests/test_screener_ownership.py — screener fields the per-stock institutional score needs.

* get_screener_history now returns quarterly fii_holding_history /
  dii_holding_history (the parser used to stop at the Promoters row).
* Cached screener history written before those keys existed is refetched once
  instead of being served for the rest of its 30-day TTL.
* get_screener_data crashed for loss-making companies: a negative latest EPS
  made the CAGR base negative, x ** (1/3) went complex and round() raised —
  JITFINFRA lost its whole snapshot (2026-11-30).
"""
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from data import fetchers as f  # noqa: E402
from data import fundamentals_cache as fc  # noqa: E402


def test_cagr_is_none_when_either_end_is_not_positive():
    assert f._cagr_pct(20, 10, 3) == 25.99
    assert f._cagr_pct(-5, 10, 3) is None          # loss-making latest year
    assert f._cagr_pct(10, -5, 3) is None
    assert f._cagr_pct(10, 0, 3) is None
    assert f._cagr_pct(None, 10, 3) is None


def _entry(payload, age_days=1):
    ts = datetime.now(timezone.utc).timestamp() - age_days * 86400
    return {"payload": payload, "fetched_at": datetime.fromtimestamp(ts, timezone.utc).isoformat()}


def test_screener_history_without_ownership_keys_is_refetched():
    old = {"years": [2025], "promoter_holding_history": [50.0]}          # screener, pre-2026-11-30
    assert fc.is_fresh(_entry(old), "history") is False
    new = dict(old, fii_holding_history=[10.0], dii_holding_history=[9.0])
    assert fc.is_fresh(_entry(new), "history") is True


def test_fallback_payloads_are_not_refetched_for_missing_keys():
    # trendlyne/yfinance never carry these keys — refetching them every run would only hammer
    tl = {"years": [2025], "data_source": "trendlyne"}
    assert fc.is_fresh(_entry(tl), "history") is True


def test_snapshot_freshness_unchanged():
    assert fc.is_fresh(_entry({"pe": 20}), "snapshot") is True
