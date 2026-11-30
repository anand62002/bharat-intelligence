"""
tests/test_news_freshness.py — news agents score only recent headlines.

Found 2026-11-30: Google News ranks by relevance, so the sentiment agent was fed
headlines weeks to years old (2023-08-08, 2025-09-15 …). Its 2–48 h decay then
weighted each one ~0, so every holding scored a flat 50 NEUTRAL — "Read 84
recent headlines — 0 bullish, 0 bearish" on 24/24 holdings for four days —
while the classifier had actually called 18 of 42 bullish. The macro agent's
36-hour news window had the same hole: Google News items were never date-checked.
"""
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from agents import sentiment as s  # noqa: E402
from data import fetchers as f  # noqa: E402


def _ago(hours: float, with_time: bool = True) -> str:
    dt = datetime.now(timezone.utc) - timedelta(hours=hours)
    return dt.strftime("%Y-%m-%d %H:%M" if with_time else "%Y-%m-%d")


def test_stale_headlines_are_dropped_recent_and_undated_kept():
    hs = [{"title": "fresh", "published": _ago(3)},
          {"title": "edge", "published": _ago(s.NEWS_MAX_AGE_HOURS - 1)},
          {"title": "old", "published": _ago(24 * 30)},
          {"title": "ancient", "published": "2023-08-08"},
          {"title": "undated", "published": ""}]
    kept, dropped = s._drop_stale_headlines(hs)
    assert [h["title"] for h in kept] == ["fresh", "edge", "undated"]
    assert dropped == 2


def test_date_only_stamp_gets_a_day_of_allowance():
    # "YYYY-MM-DD" reads as midnight UTC; yesterday's date must not be dropped
    kept, _ = s._drop_stale_headlines([{"title": "y", "published": _ago(s.NEWS_MAX_AGE_HOURS - 2, False)}])
    assert len(kept) == 1


def _run(headlines, classified_score=85):
    cls = [{"event_class": "EARNINGS_SURPRISE", "score": classified_score, "key_claim": "",
            "sentiment": "bullish", "fallback": False} for _ in headlines]
    with patch.object(s, "get_rss_headlines", return_value=headlines), \
         patch.object(s, "get_bse_announcements", return_value=[]), \
         patch.object(s, "_fetch_newsapi", return_value=[]), \
         patch.object(s, "_ner_filter_headlines", side_effect=lambda h, _sym: h), \
         patch.object(s, "_batch_classify_headlines", side_effect=lambda h, _sym: cls[:len(h)]), \
         patch.object(s, "_call_finbert_hf", return_value=None), \
         patch.object(s, "get_promoter_signal", return_value={"signal": "NEUTRAL"}), \
         patch.object(s, "get_nse_fii_dii", return_value=None), \
         patch.object(s, "_write_agent_performance", lambda *a, **k: None), \
         patch("data.fetchers.get_hindi_headlines", return_value=[]), \
         patch.dict("os.environ", {"ANTHROPIC_API_KEY": "dummy"}):
        return s.analyse("TEST.NS")


def test_only_stale_news_reports_no_data_not_neutral():
    out = _run([{"title": f"old {i}", "published": "2025-09-15", "source": "Google News"} for i in range(5)])
    assert out["signal"] == "NO_DATA"
    assert out["detail"]["stale_headlines_dropped"] == 5
    assert "older ones ignored" in out["detail"]["error"]


def test_fresh_bullish_news_is_not_flattened_to_neutral():
    out = _run([{"title": f"beat {i}", "published": _ago(1), "source": "Google News"} for i in range(4)]
               + [{"title": "stale beat", "published": "2024-01-01", "source": "Google News"}])
    assert out["detail"]["headlines_analysed"] == 4
    assert out["detail"]["stale_headlines_dropped"] == 1
    assert out["detail"]["sentiment_breakdown"]["bullish"] == 4
    assert out["score"] > 55


def test_feed_entries_keep_time_of_day_in_utc():
    entry = {"published_parsed": time.struct_time((2026, 11, 29, 23, 15, 0, 6, 333, 0)), "published": "x"}
    assert f._entry_published(entry) == "2026-11-29 23:15"
    assert f._entry_published({"published": "Sun, 29 Nov"}) == "Sun, 29 Nov"


def test_google_news_queries_ask_for_recent_items():
    assert "when:7d" in f._GOOGLE_NEWS_RSS_TMPL
    assert "when:7d" in f._HINDI_GOOGLE_NEWS_TMPL


def test_macro_news_ignores_google_items_older_than_window():
    from agents import macro

    def ts(hours):
        return (datetime.now(timezone.utc) - timedelta(hours=hours)).timetuple()

    class Feed:
        bozo = False
        entries = [{"title": "RBI cuts repo rate today", "published_parsed": ts(5), "link": "a"},
                   {"title": "Budget tax cut announced", "published_parsed": ts(24 * 300), "link": "b"}]

    with patch("feedparser.parse", return_value=Feed()), patch.dict("os.environ", {}, clear=False) as env:
        env.pop("NEWSAPI_KEY", None); env.pop("NEWS_API_KEY", None)
        out = macro._fetch_india_macro_news(hours=36)
    titles = {h["title"] for h in out}
    assert "RBI cuts repo rate today" in titles
    assert "Budget tax cut announced" not in titles
