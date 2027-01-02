"""
tests/test_ticker_url_encoding.py — WP-040.

GVT&D (like M&M) carries an "&". Inside a query string a raw one ends the value,
so NSE would be asked for "GVT"; every URL built from a ticker must carry %26.
"""
import urllib.request
from unittest.mock import MagicMock, patch

import httpx
import pytest
import requests

import api.main as api
from data import fetchers, options_fetcher, trendlyne_analyst_fetcher, trendlyne_fetcher
from data.symbol_map import url_ticker

SYM = "GVT&D.NS"


def _recorder(urls, status=404):
    def get(url, *a, **k):
        urls.append(requests.Request("GET", url, params=k.get("params")).prepare().url)
        return MagicMock(status_code=status, text="", content=b"", headers={})
    return get


def _assert_encoded(urls):
    assert urls
    for u in urls:
        assert "GVT%26D" in u and "GVT&D" not in u, u


def test_url_ticker():
    assert url_ticker("GVT&D") == "GVT%26D"
    assert url_ticker("BAJAJ-AUTO") == "BAJAJ-AUTO" and url_ticker("TCS") == "TCS"


@pytest.mark.parametrize("fn", ["get_screener_data", "get_screener_history"])
def test_screener(fn, monkeypatch):
    urls = []
    session = MagicMock()
    session.get.side_effect = _recorder(urls)
    monkeypatch.setattr(fetchers, "_get_screener_session", lambda: session)
    monkeypatch.setattr(fetchers, "_get_yfinance_fundamentals", lambda *a, **k: None)
    with patch.object(trendlyne_fetcher, "get_trendlyne_fundamentals", return_value=None):
        getattr(fetchers, fn)(SYM)
    _assert_encoded([u for u in urls if "/company/" in u])


def test_trendlyne_pages_and_405_alternatives(monkeypatch):
    url = trendlyne_fetcher._trendlyne_equity_url(SYM)
    _assert_encoded([url] + trendlyne_analyst_fetcher._get_alt_urls(url))

    urls = []
    monkeypatch.setattr(trendlyne_analyst_fetcher, "_fetch_page", lambda u, **k: urls.append(u))
    trendlyne_analyst_fetcher.get_analyst_targets(SYM)
    _assert_encoded(urls)


def test_nse_option_chain(monkeypatch):
    urls = []
    session = MagicMock()
    session.get.side_effect = _recorder(urls)
    monkeypatch.setattr(options_fetcher, "_nse_session", lambda: session)
    assert options_fetcher._fetch_nse_option_chain(SYM) is None
    _assert_encoded(urls)


def test_bse_announcements(monkeypatch):
    urls = []

    def fake_open(req, *a, **k):
        urls.append(req if isinstance(req, str) else req.full_url)
        raise OSError("offline")

    monkeypatch.setattr(urllib.request, "urlopen", fake_open)
    assert fetchers.get_bse_announcements(SYM) == []
    _assert_encoded(urls)


def test_google_news(monkeypatch):
    urls = []
    monkeypatch.setattr(fetchers.feedparser, "parse",
                        lambda u, *a, **k: urls.append(u) or MagicMock(entries=[], bozo=False))
    monkeypatch.setattr(fetchers.requests, "get", _recorder(urls))
    fetchers.get_rss_headlines(SYM)
    _assert_encoded([u for u in urls if "news.google.com" in u])


def test_supabase_filters_encode_the_ampersand():
    """.eq() / .in_() values reach PostgREST as query parameters built by httpx."""
    from postgrest import SyncPostgrestClient
    with SyncPostgrestClient("http://db.invalid") as c:
        for q in (c.from_("t").select("*").eq("symbol", SYM),
                  c.from_("t").select("*").in_("symbol", [SYM, "TCS.NS"])):
            req = getattr(q, "request", q)
            url = str(httpx.Request("GET", "http://db.invalid/t", params=req.params).url)
            _assert_encoded([url])
