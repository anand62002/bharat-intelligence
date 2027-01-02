"""
tests/test_symbol_alias_resolution.py

Every module that turns an NSE symbol into a yfinance ticker must consult
YF_SYMBOL_MAP. Naively appending ".NS" is wrong for brand-name aliases, and the
failure is silent: yfinance answers "No data found, symbol may be delisted",
the caller turns that into None, and the row is skipped forever.

Found in the Railway worker log for 2026-09-09, where a batch download asked for
['IHCL.NS', 'HITACHIENERGYINDIA.NS', 'BHARATSEAT.NS'] — all three invalid.
"""

import pytest

from agents.outcome_tracker import _resolve_yf_symbol as resolve_outcome
from agents.paper_portfolio import _resolve_yf_symbol as resolve_paper
import api.main as api
from data.symbol_map import (YF_SYMBOL_MAP, canonical_ticker, resolve_screener,
                             resolve_yf, ticker_variants)

RESOLVERS = [
    pytest.param(resolve_outcome, id="outcome_tracker"),
    pytest.param(resolve_paper,   id="paper_portfolio"),
]

ALIASES = [
    ("IHCL",               "INDHOTEL.NS"),
    ("BHARATSEAT",         "BHARATSE.NS"),
    ("HITACHIENERGYINDIA", "POWERINDIA.NS"),
    ("GEVERNOVA",          "GVT&D.NS"),
    ("GE VERNOVA",         "GVT&D.NS"),
    ("GETDINDIA",          "GVT&D.NS"),
]


@pytest.mark.parametrize("resolve", RESOLVERS)
@pytest.mark.parametrize("plain,expected", ALIASES)
def test_brand_aliases_resolve(resolve, plain, expected):
    assert resolve(plain) == expected


@pytest.mark.parametrize("resolve", RESOLVERS)
@pytest.mark.parametrize("plain,expected", ALIASES)
def test_already_suffixed_wrong_form_is_corrected(resolve, plain, expected):
    """A stored 'IHCL.NS' must still map to INDHOTEL.NS, not pass through."""
    assert resolve(f"{plain}.NS") == expected


@pytest.mark.parametrize("resolve", RESOLVERS)
def test_ordinary_symbols_unchanged(resolve):
    assert resolve("RELIANCE") == "RELIANCE.NS"
    assert resolve("TCS.NS") == "TCS.NS"


@pytest.mark.parametrize("resolve", RESOLVERS)
def test_index_and_suffixed_symbols_pass_through(resolve):
    assert resolve("^NSEI") == "^NSEI"
    assert resolve("500325.BO") == "500325.BO"


@pytest.mark.parametrize("resolve", RESOLVERS + [pytest.param(api._resolve_yf_symbol, id="api"),
                                                 pytest.param(resolve_yf, id="symbol_map")])
@pytest.mark.parametrize("stored", ["GEVERNOVA", "GE VERNOVA", "GETDINDIA", "522275.BO", "GVT&D.NS"])
def test_ge_vernova_names_and_retired_code_reach_the_nse_listing(resolve, stored, monkeypatch):
    """WP-040: 522275.BO returns no prices, and rows are still stored under it."""
    monkeypatch.setattr(api, "_symbol_cache", {})
    monkeypatch.setattr(api.yf, "Ticker", lambda *a: pytest.fail("needed a live probe"))
    assert resolve(stored) == "GVT&D.NS"


def test_canonical_ticker_folds_every_stored_form_of_a_stock():
    for s in ("GEVERNOVA", "GVT&D", "GVT&D.NS", "522275.BO", "gevernova"):
        assert canonical_ticker(s) == "GVT&D"
    assert canonical_ticker("IHCL.NS") == canonical_ticker("INDHOTEL.NS") == "INDHOTEL"
    assert canonical_ticker("ELFORGE.BO") == "ELFORGE"
    assert canonical_ticker("IDEA.NS") == "IDEA"            # excluded, but still comparable
    assert canonical_ticker(None) == canonical_ticker("") == ""


def test_ticker_variants_cover_old_and_new_codes_only_for_that_stock():
    v = ticker_variants("GVT&D.NS")
    assert {"GVT&D.NS", "522275.BO", "GEVERNOVA.NS"} <= v
    assert ticker_variants("TCS.NS") == {"TCS.NS", "TCS.BO"}


def test_screener_slug_for_every_ge_vernova_name():
    for s in ("GEVERNOVA", "GE VERNOVA", "GETDINDIA", "522275.BO", "GVT&D.NS"):
        assert resolve_screener(s) == "GVT&D"


@pytest.mark.parametrize("resolve", RESOLVERS)
def test_every_map_alias_is_honoured(resolve):
    """Guard the whole map, not just the three that happened to fail."""
    for plain, expected in YF_SYMBOL_MAP.items():
        if not isinstance(plain, str) or not isinstance(expected, str):
            continue
        assert resolve(plain) == expected, f"{plain} did not resolve to {expected}"
