-- One asset register in place of five fixed lists, and universes with dated members (plan AR2).
CREATE TABLE IF NOT EXISTS assets (
    symbol        TEXT PRIMARY KEY,                      -- one spelling: SPY, BRK.B, BTC/USD
    name          TEXT NOT NULL,
    class         TEXT NOT NULL CHECK (class IN ('stock', 'fund', 'crypto')),
    exchange      TEXT,
    currency      TEXT NOT NULL,
    multiplier    DOUBLE PRECISION NOT NULL DEFAULT 1 CHECK (multiplier > 0),
    sector        TEXT,
    tradable      BOOLEAN,                               -- at the broker; NULL: the broker was not asked
    shortable     BOOLEAN,
    fractionable  BOOLEAN,
    calendar      TEXT NOT NULL CHECK (calendar IN ('nyse', 'every_day')),
    dollar_volume DOUBLE PRECISION CHECK (dollar_volume >= 0),   -- median of the last 20 days
    first_price   DATE,
    source        TEXT NOT NULL,
    updated_at    TIMESTAMPTZ NOT NULL,
    profile_at    TIMESTAMPTZ                            -- when its class and sector were last looked up
);
CREATE INDEX IF NOT EXISTS idx_assets_volume ON assets (dollar_volume DESC NULLS LAST);

CREATE TABLE IF NOT EXISTS universes (
    id         SERIAL PRIMARY KEY,
    name       TEXT NOT NULL UNIQUE CHECK (length(name) BETWEEN 1 AND 60),
    filter     JSONB,                                    -- NULL: a list kept by hand
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- A member from `from_date` up to, not including, `to_date`; so a past day can be asked for.
CREATE TABLE IF NOT EXISTS universe_members (
    universe_id INTEGER NOT NULL REFERENCES universes (id),
    symbol      TEXT NOT NULL,
    from_date   DATE NOT NULL,
    to_date     DATE CHECK (to_date >= from_date),
    changed_by  TEXT NOT NULL,
    PRIMARY KEY (universe_id, symbol, from_date)
);
CREATE UNIQUE INDEX IF NOT EXISTS idx_universe_members_now ON universe_members (universe_id, symbol) WHERE to_date IS NULL;

-- What the agent may take new positions in. It starts with the five funds it had before.
DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM universes WHERE name = 'Agent') THEN
        INSERT INTO universes (name) VALUES ('Agent');
        INSERT INTO universe_members (universe_id, symbol, from_date, changed_by)
        SELECT id, s, DATE '2026-12-01', 'start' FROM universes, unnest(ARRAY['SPY', 'QQQ', 'XLF', 'XLE', 'GLD']) s WHERE name = 'Agent';
    END IF;
END $$;
