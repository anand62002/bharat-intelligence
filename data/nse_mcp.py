"""
data/nse_mcp.py — NSE's official MCP servers, called directly over HTTPS.

NSE publishes two read-only Model Context Protocol servers (no key, no
session cookie, free; informational use only per NSE's terms):

  bhavcopy  https://mcp.nseindia.in/bhavcopy/cm/mcp   daily OHLCV for ~5,000
            NSE equities back to 2021, index snapshots with P/E, P/B, yield,
            breadth, VIX mood, bulk quotes (50+ symbols per call)
  cmmkt     https://mcp.nseindia.in/cmmkt/mcp         live quotes (1–3 min
            delay), live indices, gainers/losers, market wrap

MCP over HTTP is JSON-RPC: one POST per tool call ("tools/call"), and the tool
result is JSON text inside the first content block of the result. No SDK is needed. The server
may answer as plain JSON or as a one-event SSE stream; both are handled.

NSE MCP has no service guarantee, so every caller must keep another source.
Prices are NOT adjusted for splits/bonuses — do not compute indicators on them.

Failures raise NSEMCPError (callers log at WARNING and fall back).
"""
from __future__ import annotations

import json
import logging
import math
import time
from typing import Any, Optional
from urllib.error import URLError
from urllib.request import Request, urlopen

log = logging.getLogger(__name__)

SERVERS = {
    "bhavcopy": "https://mcp.nseindia.in/bhavcopy/cm/mcp",
    "cmmkt":    "https://mcp.nseindia.in/cmmkt/mcp",
}
TIMEOUT_S = 15
_HEADERS = {"Content-Type": "application/json",
            "Accept": "application/json, text/event-stream",
            "User-Agent": "bharat-intelligence/1.0"}


class NSEMCPError(RuntimeError):
    """The call failed, the tool reported an error, or the reply was unreadable."""


def _parse_reply(raw: str) -> dict:
    raw = raw.strip()
    if not raw.startswith("{"):                       # SSE: take the last data: line
        data = [ln[5:].strip() for ln in raw.splitlines() if ln.startswith("data:")]
        if not data:
            raise NSEMCPError(f"unreadable reply: {raw[:120]!r}")
        raw = data[-1]
    try:
        return json.loads(raw)
    except ValueError as exc:
        raise NSEMCPError(f"reply is not JSON: {raw[:120]!r}") from exc


def call_tool(server: str, tool: str, arguments: Optional[dict] = None,
              timeout: float = TIMEOUT_S) -> Any:
    """Call one tool and return its decoded JSON result. Raises NSEMCPError."""
    from data.source_health import record
    started = time.monotonic()
    try:
        payload = _call_tool(server, tool, arguments, timeout)
    except NSEMCPError as exc:
        record("nse_mcp", False, f"{tool}: {exc}", (time.monotonic() - started) * 1000)
        raise
    record("nse_mcp", True, latency_ms=(time.monotonic() - started) * 1000)
    return payload


def _call_tool(server: str, tool: str, arguments: Optional[dict], timeout: float) -> Any:
    url = SERVERS[server]
    body = json.dumps({"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                       "params": {"name": tool, "arguments": arguments or {}}}).encode()
    try:
        with urlopen(Request(url, body, _HEADERS), timeout=timeout) as resp:
            reply = _parse_reply(resp.read().decode("utf-8", "replace"))
    except (URLError, TimeoutError, OSError) as exc:
        raise NSEMCPError(f"{server}/{tool}: {exc}") from exc

    if "error" in reply:
        raise NSEMCPError(f"{server}/{tool}: {reply['error'].get('message')} "
                          f"({reply['error'].get('data')})")
    result = reply.get("result") or {}
    text = ((result.get("content") or [{}])[0]).get("text", "")
    if result.get("isError"):
        raise NSEMCPError(f"{server}/{tool}: tool error: {text[:200]}")
    try:
        payload = json.loads(text)
    except ValueError as exc:
        raise NSEMCPError(f"{server}/{tool}: result is not JSON: {text[:120]!r}") from exc
    if isinstance(payload, dict) and payload.get("error"):
        raise NSEMCPError(f"{server}/{tool}: {payload['error']}")
    return payload


# ── live prices ──────────────────────────────────────────────────────────────

PRICE_TOLERANCE_PCT = 1.0      # yfinance vs NSE disagreement worth recording


def live_price(symbol: str) -> Optional[float]:
    """
    NSE last traded price (1–3 min delayed) for an NSE-listed stock, or None
    (BSE-only, unknown, or the call failed — failures are logged and recorded in
    source health). Outside market hours LTP is the last close.
    """
    from data.symbol_map import nse_ticker
    sym = nse_ticker(symbol)
    if not sym:
        return None
    try:
        q = (call_tool("cmmkt", "cm_get_stock_quote", {"symbol": sym}) or {}).get("stock") or {}
    except NSEMCPError as exc:
        log.warning("NSE MCP quote for %s failed: %s", sym, exc)
        return None
    for key in ("lastTradedPrice", "preClosePrice"):
        try:
            px = float(q.get(key) or 0)
        except (TypeError, ValueError):
            px = 0.0
        if px > 0:
            return round(px, 2)
    return None


def checked_price(symbol: str, yf_price: Optional[float]) -> tuple[Optional[float], str]:
    """
    The price to use for a holding: NSE's own quote when NSE answers,
    yfinance otherwise. Returns (price, source), source "nse_mcp" | "yfinance"
    | "none". When both exist, a gap above PRICE_TOLERANCE_PCT is recorded as a
    failed "price_crosscheck" in source health (the run's daily_runs row).

    Why NSE first, not just on disagreement: on 2026-12-01 yfinance still had a
    NaN close for the whole 30 Nov session hours after the market shut, so its
    "latest" price was 27 Nov's for every holding. A tolerance cannot detect
    staleness — TITAN's real move that day was 0.8 %, inside a 1 % band — while
    NSE's quote matched the exchange's own 30 Nov delivery file. NSE's quote is
    also fresher intraday (1–3 min delay). yfinance remains the fallback, since
    NSE MCP has no service guarantee and does not cover BSE-only stocks.
    """
    from data.source_health import record
    nse = live_price(symbol)
    if yf_price is not None and not math.isfinite(yf_price):
        yf_price = None                       # NaN / inf is "no price", never a price
    if yf_price is not None and yf_price <= 0:
        yf_price = None
    if nse is None:
        return (yf_price, "yfinance") if yf_price is not None else (None, "none")
    if yf_price is None:
        record("price_fallback_nse", True)
    else:
        gap = abs(yf_price - nse) / nse * 100
        ok = gap <= PRICE_TOLERANCE_PCT
        record("price_crosscheck", ok,
               None if ok else f"{symbol}: yfinance {yf_price} vs NSE {nse} ({gap:.1f}%)")
        if not ok:
            log.warning("price gap %s: yfinance %.2f vs NSE %.2f (%.1f%%) — using NSE",
                        symbol, yf_price, nse, gap)
    return nse, "nse_mcp"


# ── index valuation ──────────────────────────────────────────────────────────

_INDEX_PE_TTL_S = 6 * 3600
_index_pe_cache: dict[str, float] = {}
_index_pe_cache_exp = 0.0


def index_pes() -> dict[str, float]:
    """
    {"NIFTY IT": 28.4, …} — P/E of every NSE index from the latest bhavcopy
    snapshot (index names upper-cased to match NSE's allIndices API). Cached
    6 h. Raises NSEMCPError when nothing usable comes back.
    """
    global _index_pe_cache, _index_pe_cache_exp
    if _index_pe_cache and time.time() < _index_pe_cache_exp:
        return dict(_index_pe_cache)
    snap = call_tool("bhavcopy", "get_index_snapshot", {})
    out: dict[str, float] = {}
    for row in (snap or {}).get("indices") or []:
        # MCP writes "Nifty Oil & Gas"; the allIndices API (and our sector map) "NIFTY OIL AND GAS"
        name = str(row.get("indexName") or "").strip().upper().replace(" & ", " AND ")
        try:
            pe = float(row.get("pe"))
        except (TypeError, ValueError):
            continue
        if name and pe > 0:
            out[name] = round(pe, 2)
    if not out:
        raise NSEMCPError("get_index_snapshot returned no index P/E values")
    _index_pe_cache, _index_pe_cache_exp = out, time.time() + _INDEX_PE_TTL_S
    log.info("NSE MCP: P/E for %d indices (snapshot %s)", len(out), (snap or {}).get("date"))
    return dict(out)
