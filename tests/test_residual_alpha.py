"""Tests for agents/residual_alpha.py and scripts/residual_alpha_report.py (WP-025)."""
from __future__ import annotations

import math
from datetime import date, timedelta

import numpy as np
import pandas as pd
import pytest

from agents import residual_alpha as ra


# ─────────────────────────────────────────────────────────────────────────────
# Fixtures
# ─────────────────────────────────────────────────────────────────────────────

def _rows(n=240, weeks=24, seed=0, alpha_fn=None, week_shock=0.0, sectors=("IT", "Banks", "FMCG")):
    """Synthetic complete rows spread over `weeks` entry weeks."""
    rng = np.random.default_rng(seed)
    start = date(2026, 1, 5)  # a Monday
    shocks = rng.normal(0, week_shock, weeks) if week_shock else np.zeros(weeks)
    rows = []
    for i in range(n):
        w = i % weeks
        r = {
            "entry": start + timedelta(weeks=w, days=int(rng.integers(0, 5))),
            "beta": float(rng.normal(1.0, 0.3)),
            "rel_mom": float(rng.normal(0, 15)),
            "log_mcap": float(rng.normal(4.5, 0.6)),
            "log_turn": float(rng.normal(1.5, 0.5)),
            "sector": sectors[i % len(sectors)],
            "reason": None,
        }
        base = alpha_fn(r) if alpha_fn else 0.0
        r["alpha"] = base + float(shocks[w]) + float(rng.normal(0, 0.5))
        rows.append(r)
    return rows


def _coef(res, name):
    return next(c for c in res.coefs if c.name == name)


# ─────────────────────────────────────────────────────────────────────────────
# Regression
# ─────────────────────────────────────────────────────────────────────────────

def test_recovers_momentum_coefficient_and_zero_intercept():
    # alpha = 2 × prior return (in pts) → +20 per 10 pts; nothing else.
    res = ra.fit(_rows(alpha_fn=lambda r: 2.0 * r["rel_mom"]))
    assert res.ok
    assert _coef(res, "rel_mom").est == pytest.approx(20.0, abs=0.3)
    assert abs(res.intercept.est) < 0.3
    assert res.intercept.lo < 0 < res.intercept.hi
    assert "not distinguishable from zero" in ra._verdict(res)


def test_recovers_a_genuine_intercept():
    res = ra.fit(_rows(alpha_fn=lambda r: 3.0 + 4.0 * (r["beta"] - 1.0)))
    assert res.intercept.est == pytest.approx(3.0, abs=0.3)
    assert res.intercept.lo > 0
    assert _coef(res, "beta").est == pytest.approx(4.0, abs=0.5)
    assert "positive" in ra._verdict(res)


def test_clustered_errors_wider_than_naive_on_clustered_data():
    rows = _rows(week_shock=5.0, seed=3)
    res = ra.fit(rows)
    clustered_se = (res.intercept.hi - res.intercept.lo) / (2 * ra.t90(res.weeks - 1))
    assert clustered_se > 2 * ra.naive_se(rows)[0]


def test_refuses_below_minimum_rows():
    res = ra.fit(_rows(n=ra.MIN_ROWS - 1, weeks=10))
    assert not res.ok
    assert "insufficient data" in res.reason and f"{ra.MIN_ROWS - 1} complete rows" in res.reason


def test_refuses_below_minimum_weeks():
    res = ra.fit(_rows(n=200, weeks=ra.MIN_WEEKS - 1))
    assert not res.ok and f"{ra.MIN_WEEKS - 1} weeks" in res.reason


def test_incomplete_rows_counted_not_imputed():
    rows = _rows()
    rows[0]["reason"] = "no_market_cap"
    rows[1]["beta"] = None
    rows[2]["alpha"] = float("nan")
    res = ra.fit(rows)
    assert res.ok and res.n == len(rows) - 3
    assert res.dropped == {"no_market_cap": 1, "missing_value": 2}


def test_sector_dummies_identified_when_every_row_is_in_a_large_sector():
    res = ra.fit(_rows(alpha_fn=lambda r: 5.0 if r["sector"] == "IT" else 0.0))
    assert res.ok and not res.rank_deficient
    sector_terms = [c.name for c in res.coefs if c.name.startswith("sector:")]
    assert len(sector_terms) == 2           # three sectors, one left out


def test_small_sectors_get_no_dummy():
    rows = _rows()
    for r in rows[:ra.MIN_SECTOR_ROWS - 1]:
        r["sector"] = "Tiny"
    _, names = ra.design(rows)
    assert "sector:Tiny" not in names
    assert any(n.startswith("sector:") for n in names)


def test_t90_approaches_z():
    assert ra.t90(1000) == pytest.approx(ra.Z90, abs=0.002)
    assert ra.t90(10) == pytest.approx(1.812, abs=0.01)


def test_dedupe_one_call_per_symbol_per_30_days():
    d = date(2026, 3, 1)
    calls = [ra.Call("A.NS", d, 1), ra.Call("A.NS", d + timedelta(days=10), 2),
             ra.Call("A.NS", d + timedelta(days=31), 3), ra.Call("B.NS", d, 4)]
    kept = ra.dedupe(calls)
    assert [(c.symbol, c.alpha) for c in kept] == [("A.NS", 1), ("B.NS", 4), ("A.NS", 3)]


# ─────────────────────────────────────────────────────────────────────────────
# Characteristics
# ─────────────────────────────────────────────────────────────────────────────

def _series(days=300, start=date(2025, 6, 2), drift=0.0, noise=0.01, seed=1, base=100.0):
    rng = np.random.default_rng(seed)
    idx = pd.bdate_range(start, periods=days)
    rets = drift + rng.normal(0, noise, days)
    return idx, base * np.cumprod(1 + rets)


def test_characteristics_beta_momentum_turnover_mcap():
    idx, nifty_px = _series(seed=1)
    nret = pd.Series(nifty_px, index=idx).pct_change().fillna(0).to_numpy()
    stock_px = 100 * np.cumprod(1 + 2.0 * nret)            # beta 2 exactly
    hist = pd.DataFrame({"Close": stock_px, "Volume": 1e6}, index=idx)
    nifty = pd.DataFrame({"Close": nifty_px}, index=idx)
    entry = idx[250].date()
    snap = idx[260].date()
    fund = {"market_cap": 10_000.0, "sector": "IT", "snapshot_date": snap}

    vals, reason = ra.characteristics(ra.Call("X.NS", entry, 1.0), hist, nifty, fund)
    assert reason is None
    assert vals["beta"] == pytest.approx(2.0, abs=1e-6)
    close = hist["Close"]
    s_ret = (close.iloc[249] / close.iloc[249 - 126] - 1) * 100
    n_ret = (nifty["Close"].iloc[249] / nifty["Close"].iloc[249 - 126] - 1) * 100
    assert vals["rel_mom"] == pytest.approx(s_ret - n_ret)
    # turnover: median(close × 1e6) over the last 20 bars before entry, in ₹ Cr
    med = float(np.median(close.iloc[230:250] * 1e6)) / 1e7
    assert vals["log_turn"] == pytest.approx(math.log10(med))
    mcap = 10_000.0 * close.iloc[249] / close.iloc[260]
    assert vals["log_mcap"] == pytest.approx(math.log10(mcap))
    assert vals["sector"] == "IT"


def test_characteristics_use_no_bar_on_or_after_entry():
    idx, px = _series(seed=2)
    hist = pd.DataFrame({"Close": px, "Volume": 1e6}, index=idx)
    nifty = pd.DataFrame({"Close": px}, index=idx)
    entry = idx[250].date()
    fund = {"market_cap": 1e4, "sector": "IT", "snapshot_date": idx[100].date()}
    before, _ = ra.characteristics(ra.Call("X.NS", entry, 0), hist, nifty, fund)
    spiked = hist.copy()
    spiked.iloc[250:, 0] *= 10                               # entry day onwards changes
    after, _ = ra.characteristics(ra.Call("X.NS", entry, 0), spiked, nifty, fund)
    for k in ("beta", "rel_mom", "log_turn"):
        assert before[k] == pytest.approx(after[k])


@pytest.mark.parametrize("hist_len,fund,expected", [
    (0, {"market_cap": 1e4, "snapshot_date": date(2026, 1, 1)}, "no_price_history"),
    (100, {"market_cap": 1e4, "snapshot_date": date(2026, 1, 1)}, "short_history"),
    (300, {"market_cap": None, "snapshot_date": date(2026, 1, 1)}, "no_market_cap"),
    (300, None, "no_market_cap"),
])
def test_characteristics_reasons(hist_len, fund, expected):
    idx, px = _series(days=300)
    nifty = pd.DataFrame({"Close": px}, index=idx)
    hist = pd.DataFrame({"Close": px[:hist_len], "Volume": 1e6}, index=idx[:hist_len])
    vals, reason = ra.characteristics(ra.Call("X.NS", idx[-1].date(), 0), hist, nifty, fund)
    assert vals == {} and reason == expected


# ─────────────────────────────────────────────────────────────────────────────
# Report rendering and the script (acceptance, offline)
# ─────────────────────────────────────────────────────────────────────────────

def test_render_fitted_contains_n_weeks_intercept_interval():
    res = ra.fit(_rows(alpha_fn=lambda r: 1.0))
    md = ra.render("outcomes", 260, 240, res)
    assert "n = 240" in md and "24 entry weeks" in md
    assert "Residual alpha (intercept)" in md
    assert "[" in md and "R²" in md


def test_render_not_fitted_states_reason():
    md = ra.render("candidates", 0, 0, ra.fit([]))
    assert "Not fitted" in md and "insufficient data: 0 complete rows" in md


def test_script_prints_report_for_outcomes(monkeypatch, capsys):
    from scripts import residual_alpha_report as script

    res = ra.fit(_rows(alpha_fn=lambda r: 1.0))
    monkeypatch.setattr(ra, "analyse", lambda client: [("outcomes", 250, 240, res),
                                                       ("paper", 0, 0, ra.fit([])),
                                                       ("candidates", 0, 0, ra.fit([]))])
    assert script.main([], client=object()) == 0
    out = capsys.readouterr().out
    assert "# Residual alpha" in out and "n = 240" in out and "Residual alpha (intercept)" in out


def test_script_without_client_exits_2(monkeypatch, capsys):
    from scripts import residual_alpha_report as script
    import data.candidate_ledger as cl
    monkeypatch.setattr(cl, "get_client", lambda: None)
    assert script.main([]) == 2


def test_architect_pack_has_residual_alpha_section(monkeypatch):
    import scripts.build_architect_pack as pack
    monkeypatch.setattr(ra, "report", lambda client: "REPORT")
    assert pack.section_residual_alpha(object()) == "REPORT"
    src = open(pack.__file__, encoding="utf-8").read()
    assert '("Residual alpha", lambda: section_residual_alpha(client))' in src


def test_analyse_wires_loaders(monkeypatch):
    """analyse() runs end-to-end on mocked loaders, with no network or database."""
    idx, nifty_px = _series(days=400, start=date(2025, 1, 6), seed=5)
    hist = {ra.NIFTY: pd.DataFrame({"Close": nifty_px}, index=idx)}
    calls = []
    for i in range(80):
        sym = f"S{i}.NS"
        _, px = _series(days=400, start=date(2025, 1, 6), seed=100 + i)
        hist[sym] = pd.DataFrame({"Close": px, "Volume": 2e6}, index=idx)
        calls.append(ra.Call(sym, idx[200 + (i % 20) * 5].date(), float(i % 7)))
    fund = {c.symbol: {"market_cap": 5e3, "sector": "IT", "snapshot_date": idx[-1].date()} for c in calls}
    monkeypatch.setattr(ra, "load_datasets", lambda client: {"outcomes": calls, "paper": [], "candidates": []})
    monkeypatch.setattr(ra, "load_fundamentals", lambda client, syms: fund)
    monkeypatch.setattr(ra, "fetch_history", lambda syms, start, end: hist)
    out = {name: (total, ded, res) for name, total, ded, res in ra.analyse(object())}
    total, ded, res = out["outcomes"]
    assert total == 80 and ded == 80 and res.ok and res.n == 80
    assert not out["paper"][2].ok


class _Q:
    def __init__(self, rows):
        self.rows = rows
        self.not_ = self

    def select(self, *_a, **_k): return self
    def is_(self, *_a): return self
    def eq(self, *_a): return self
    def in_(self, *_a): return self
    def range(self, *_a): return self

    def execute(self):
        return type("R", (), {"data": self.rows})()


class _Client:
    def __init__(self, tables):
        self.tables = tables

    def table(self, name):
        return _Q(self.tables.get(name, []))


def test_load_datasets_puts_every_alpha_in_percentage_points():
    client = _Client({
        "recommendation_outcomes": [{"symbol": "A.NS", "action": "BUY", "rec_date": "2026-05-21",
                                     "alpha_t90": 0.26}],
        "paper_portfolio_positions": [{"symbol": "B", "yf_symbol": "B.NS", "entry_date": "2026-05-22",
                                       "alpha_pct": 12.5, "status": "CLOSED"}],
        "candidates": [{"symbol": "C", "yf_symbol": "C.NS", "run_date": "2026-11-20", "alpha_t30": -0.04}],
    })
    data = ra.load_datasets(client)
    assert data["outcomes"][0].alpha == pytest.approx(26.0)      # fraction → points
    assert data["paper"][0].alpha == pytest.approx(12.5)         # already percent
    assert data["candidates"][0].alpha == pytest.approx(-4.0)
    assert data["outcomes"][0].entry == date(2026, 5, 21)


def test_intercept_refers_to_sample_median_size():
    rows = _rows(alpha_fn=lambda r: 2.0 - 3.0 * (r["log_mcap"] - 4.5))
    res = ra.fit(rows)
    med = float(np.median([r["log_mcap"] for r in rows]))
    assert res.ref_mcap_cr == pytest.approx(10 ** med)
    assert _coef(res, "log_mcap").est == pytest.approx(-3.0, abs=0.3)
    assert res.intercept.est == pytest.approx(2.0 - 3.0 * (med - 4.5), abs=0.3)
    assert "sample medians" in ra.render("outcomes", 240, 240, res)


def test_load_fundamentals_converts_rupees_to_crore():
    client = _Client({"fundamentals_cache": [
        {"symbol": "RELIANCE", "payload": {"market_cap": 18158690000000, "sector": "Oil & Gas"},
         "fetched_at": "2026-12-01T10:00:00+00:00"}]})
    fund = ra.load_fundamentals(client, ["RELIANCE.NS"])
    assert fund["RELIANCE.NS"]["market_cap"] == pytest.approx(1_815_869.0)   # ₹18.16 L Cr
    assert fund["RELIANCE.NS"]["snapshot_date"] == date(2026, 12, 1)
