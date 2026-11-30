-- ============================================================================
-- Stock-level institutional activity from NSE's public archive files (2026-11-30)
-- ============================================================================
-- The institutional agent scored every holding from MARKET-wide FII/DII flows
-- (24/24 holdings scored 85 STRONG_BUY on 2026-11-30): the NSE bulk-deal API it
-- used for stock-level data is blocked, and its yfinance fallback reports 0 %
-- institutional ownership for Indian stocks. NSE's archive files need no
-- session cookie and carry the stock-level data:
--
--   content/equities/bulk.csv, block.csv           named-client deals, latest day only
--   products/content/sec_bhavdata_full_DDMMYYYY.csv  delivery % for every stock, any date
--
-- data/nse_archives.py loads them daily at 18:45 IST (worker job nse_archives).
-- Bulk/block history starts the day the job first runs (NSE keeps no dated
-- copies); delivery can be backfilled: python -m data.nse_archives --backfill-delivery 365
--
-- client_type is assigned in code (data/nse_archives.py::classify_client):
--   FII | MF | INSURANCE | BANK | PROP (HFT/prop desks) | OTHER
-- round_trip = the same client bought AND sold the symbol that day (intraday
-- churn; excluded from net institutional buying).
--
-- Rollback: DROP TABLE bulk_block_deals; DROP TABLE stock_delivery_daily;
-- ============================================================================

CREATE TABLE IF NOT EXISTS bulk_block_deals (
    id            UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    deal_date     DATE        NOT NULL,
    kind          TEXT        NOT NULL CHECK (kind IN ('BULK','BLOCK')),
    symbol        TEXT        NOT NULL,
    security_name TEXT,
    client_name   TEXT        NOT NULL,
    client_type   TEXT        NOT NULL CHECK (client_type IN ('FII','MF','INSURANCE','BANK','PROP','OTHER')),
    side          TEXT        NOT NULL CHECK (side IN ('BUY','SELL')),
    quantity      BIGINT      NOT NULL,
    price         NUMERIC     NOT NULL,
    value_cr      NUMERIC     NOT NULL,          -- quantity × price / 1e7
    round_trip    BOOLEAN     NOT NULL DEFAULT FALSE,
    created_at    TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT uq_bulk_block_deal UNIQUE (deal_date, kind, symbol, client_name, side, quantity, price)
);
CREATE INDEX IF NOT EXISTS idx_bbd_symbol_date ON bulk_block_deals (symbol, deal_date);

CREATE TABLE IF NOT EXISTS stock_delivery_daily (
    trade_date    DATE        NOT NULL,
    symbol        TEXT        NOT NULL,
    series        TEXT        NOT NULL,
    close         NUMERIC,
    traded_qty    BIGINT,
    deliv_qty     BIGINT,
    deliv_pct     NUMERIC,
    turnover_lacs NUMERIC,
    created_at    TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    PRIMARY KEY (trade_date, symbol, series)
);
CREATE INDEX IF NOT EXISTS idx_sdd_symbol_date ON stock_delivery_daily (symbol, trade_date);

-- Public market data only; service_role bypasses RLS but still needs privileges.
ALTER TABLE bulk_block_deals     DISABLE ROW LEVEL SECURITY;
ALTER TABLE stock_delivery_daily DISABLE ROW LEVEL SECURITY;
GRANT ALL ON bulk_block_deals     TO service_role;
GRANT ALL ON stock_delivery_daily TO service_role;
