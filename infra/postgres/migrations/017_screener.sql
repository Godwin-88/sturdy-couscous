-- The whole asset list, measured once a day, and where each crypto pair can be traded (plan AR2, the Assets page).
-- For choosing and comparing only. Orders, sizing and the risk check load their own prices (market.context).
CREATE TABLE IF NOT EXISTS asset_stats (
    symbol        TEXT PRIMARY KEY,
    session       DATE NOT NULL,                  -- the last finished day the figures describe
    price         DOUBLE PRECISION NOT NULL CHECK (price > 0),
    day           DOUBLE PRECISION,               -- returns as fractions, adjusted for splits and dividends
    month         DOUBLE PRECISION,
    quarter       DOUBLE PRECISION,
    year          DOUBLE PRECISION,
    volatility    DOUBLE PRECISION CHECK (volatility >= 0),          -- of the last 60 returns, per year
    drawdown      DOUBLE PRECISION CHECK (drawdown BETWEEN -1 AND 0), -- worst fall from a high in the last year
    beta          DOUBLE PRECISION,               -- against SPY, one year of daily returns
    from_high     DOUBLE PRECISION,               -- last close against the highest close of the year
    dollar_volume DOUBLE PRECISION,               -- median of the last 20 days
    trend         REAL[] NOT NULL DEFAULT '{}',   -- about 26 closes over the last half year
    days          INTEGER NOT NULL,
    source        TEXT NOT NULL,
    updated_at    TIMESTAMPTZ NOT NULL
);

CREATE TABLE IF NOT EXISTS asset_venues (
    symbol       TEXT NOT NULL,
    venue        TEXT NOT NULL,
    venue_symbol TEXT NOT NULL,
    quoted_in    TEXT NOT NULL,                   -- USD, USDT or USDC
    updated_at   TIMESTAMPTZ NOT NULL,
    PRIMARY KEY (symbol, venue, quoted_in)
);

-- When each part of the daily job last succeeded.
CREATE TABLE IF NOT EXISTS screener_runs (
    part     TEXT PRIMARY KEY,
    done_at  TIMESTAMPTZ,
    tried_at TIMESTAMPTZ NOT NULL,
    note     TEXT
);
