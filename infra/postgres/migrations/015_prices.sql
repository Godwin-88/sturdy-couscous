-- Our own price history, as it was known (plan HMR2, BR5).
-- Bars are stored as traded, never adjusted. A correction adds a row and closes the old one, so any
-- past moment can be read again. Adjusted prices are computed from corporate_actions and not stored.

CREATE TABLE IF NOT EXISTS price_bars (
    id          BIGSERIAL PRIMARY KEY,
    symbol      TEXT NOT NULL,
    session     DATE NOT NULL,
    source      TEXT NOT NULL,
    open        DOUBLE PRECISION NOT NULL,
    high        DOUBLE PRECISION NOT NULL,
    low         DOUBLE PRECISION NOT NULL,
    close       DOUBLE PRECISION NOT NULL,
    volume      DOUBLE PRECISION NOT NULL CHECK (volume >= 0),
    known_at    TIMESTAMPTZ NOT NULL,
    replaced_at TIMESTAMPTZ,
    held        TEXT,                     -- why this bar is not used yet; NULL: used
    CONSTRAINT price_bars_order CHECK (low > 0 AND close >= low AND high >= close AND high >= open AND open >= low),
    CONSTRAINT price_bars_time CHECK (replaced_at IS NULL OR replaced_at >= known_at)
);
CREATE UNIQUE INDEX IF NOT EXISTS idx_price_bars_now ON price_bars (symbol, source, session) WHERE replaced_at IS NULL;
CREATE INDEX IF NOT EXISTS idx_price_bars_past ON price_bars (symbol, source, session, known_at);
CREATE INDEX IF NOT EXISTS idx_price_bars_held ON price_bars (symbol) WHERE held IS NOT NULL AND replaced_at IS NULL;

CREATE TABLE IF NOT EXISTS corporate_actions (
    id          BIGSERIAL PRIMARY KEY,
    symbol      TEXT NOT NULL,
    ex_date     DATE NOT NULL,
    source      TEXT NOT NULL,
    kind        TEXT NOT NULL CHECK (kind IN ('split', 'dividend')),
    value       DOUBLE PRECISION NOT NULL CHECK (value > 0),   -- new shares per old one; or dollars a share, as paid
    known_at    TIMESTAMPTZ NOT NULL,
    replaced_at TIMESTAMPTZ,
    CONSTRAINT corporate_actions_time CHECK (replaced_at IS NULL OR replaced_at >= known_at)
);
CREATE UNIQUE INDEX IF NOT EXISTS idx_corporate_actions_now ON corporate_actions (symbol, source, ex_date, kind) WHERE replaced_at IS NULL;

-- What was asked of which source, so that nothing is downloaded twice in a day.
CREATE TABLE IF NOT EXISTS price_loads (
    symbol    TEXT NOT NULL,
    source    TEXT NOT NULL,
    from_date DATE NOT NULL,
    to_date   DATE NOT NULL,
    loaded_at TIMESTAMPTZ NOT NULL,
    full_at   TIMESTAMPTZ NOT NULL,       -- the last time the whole range was read again
    PRIMARY KEY (symbol, source)
);

-- What is wrong with the prices: a refused bar, two sources that differ. Closed when it is no longer so.
CREATE TABLE IF NOT EXISTS price_issues (
    id        BIGSERIAL PRIMARY KEY,
    symbol    TEXT NOT NULL,
    session   DATE NOT NULL,
    source    TEXT NOT NULL,
    kind      TEXT NOT NULL CHECK (kind IN ('bad_bar', 'sources_differ')),
    detail    TEXT NOT NULL,
    seen_at   TIMESTAMPTZ NOT NULL,
    closed_at TIMESTAMPTZ
);
CREATE UNIQUE INDEX IF NOT EXISTS idx_price_issues_open ON price_issues (symbol, session, source, kind) WHERE closed_at IS NULL;

-- A held price that the owner has looked at and found right.
CREATE TABLE IF NOT EXISTS price_confirmations (
    symbol       TEXT NOT NULL,
    session      DATE NOT NULL,
    confirmed_by TEXT NOT NULL,
    reason       TEXT NOT NULL,
    at           TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    PRIMARY KEY (symbol, session)
);

-- A stored price never changes: only `replaced_at` (once) and `held` may.
CREATE OR REPLACE FUNCTION price_rows_stay() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF OLD.replaced_at IS NOT NULL
       OR (to_jsonb(NEW) - 'replaced_at' - 'held') IS DISTINCT FROM (to_jsonb(OLD) - 'replaced_at' - 'held') THEN
        RAISE EXCEPTION 'a stored price is never changed: add a correction' USING ERRCODE = 'check_violation';
    END IF;
    RETURN NEW;
END $$;
DROP TRIGGER IF EXISTS price_bars_stay ON price_bars;
CREATE TRIGGER price_bars_stay BEFORE UPDATE ON price_bars FOR EACH ROW EXECUTE FUNCTION price_rows_stay();
DROP TRIGGER IF EXISTS corporate_actions_stay ON corporate_actions;
CREATE TRIGGER corporate_actions_stay BEFORE UPDATE ON corporate_actions FOR EACH ROW EXECUTE FUNCTION price_rows_stay();
