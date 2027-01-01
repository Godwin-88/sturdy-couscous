-- Event contracts (plan step 12): what we said about each market before its end, and what happened.

CREATE TABLE IF NOT EXISTS event_forecasts (
    market_id   TEXT PRIMARY KEY,
    asset       TEXT NOT NULL,
    window_key  TEXT NOT NULL,             -- asset and end: contracts of one window win and lose together
    strike      DOUBLE PRECISION NOT NULL CHECK (strike > 0),
    closes_at   TIMESTAMPTZ NOT NULL,
    made_at     TIMESTAMPTZ NOT NULL,
    time_left   DOUBLE PRECISION NOT NULL CHECK (time_left > 0),   -- share of the contract's life
    spot        DOUBLE PRECISION NOT NULL CHECK (spot > 0),
    sigma       DOUBLE PRECISION NOT NULL CHECK (sigma > 0),       -- per year of 365 days
    sigma_error DOUBLE PRECISION NOT NULL,
    fair        DOUBLE PRECISION NOT NULL CHECK (fair BETWEEN 0 AND 1),   -- chance of "up"
    up_ask      DOUBLE PRECISION,
    down_ask    DOUBLE PRECISION,
    bought      TEXT CHECK (bought IN ('up', 'down')),             -- what the rule would have bought; NULL: nothing
    paid        DOUBLE PRECISION CHECK (paid > 0 AND paid < 1),    -- ask with costs
    edge        DOUBLE PRECISION,
    CHECK (made_at < closes_at)
);
CREATE INDEX IF NOT EXISTS event_forecasts_closes ON event_forecasts (closes_at);

CREATE TABLE IF NOT EXISTS event_results (
    market_id   TEXT PRIMARY KEY REFERENCES event_forecasts (market_id),
    price       DOUBLE PRECISION NOT NULL CHECK (price > 0),       -- last price of the minute in which it ended
    up          BOOLEAN NOT NULL,
    source      TEXT NOT NULL,
    resolved_at TIMESTAMPTZ NOT NULL
);
