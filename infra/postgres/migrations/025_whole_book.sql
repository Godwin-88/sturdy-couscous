-- The whole book decided at once: what was asked, the answer with its proof, and what the old rule would have held (plan GOR1,
-- GOR5, MAR2, step 9). Kept 90 days, and one row of each session for good: the last one (whole_book.store).
CREATE TABLE IF NOT EXISTS book_plans (
    id            BIGSERIAL PRIMARY KEY,
    cycle_id      TEXT NOT NULL UNIQUE,
    at            TIMESTAMPTZ NOT NULL,
    session       DATE NOT NULL,
    nav           DOUBLE PRECISION NOT NULL CHECK (nav > 0),
    status        TEXT NOT NULL CHECK (status IN ('solved', 'restored', 'no proof')),
    why           TEXT,
    request       JSONB NOT NULL,
    answer        JSONB,
    alone         JSONB NOT NULL,                     -- share of each name when sized by itself, the rule until step 9
    without       JSONB NOT NULL DEFAULT '{}',        -- by source: the weights, value and risk of the book without it
    volatility    DOUBLE PRECISION,                   -- daily, as forecast, without the optimiser's own charge
    CHECK ((status = 'no proof') = (answer IS NULL))
);
CREATE INDEX IF NOT EXISTS book_plans_session ON book_plans (session, id);

-- Portfolios that a person builds (AR3). A change is a new version; the old ones stay.
CREATE TABLE IF NOT EXISTS portfolios (
    id          BIGSERIAL PRIMARY KEY,
    name        TEXT NOT NULL CHECK (length(name) BETWEEN 1 AND 80),
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    closed_at   TIMESTAMPTZ
);
CREATE UNIQUE INDEX IF NOT EXISTS portfolios_name ON portfolios (lower(name)) WHERE closed_at IS NULL;
CREATE TABLE IF NOT EXISTS portfolio_versions (
    id            BIGSERIAL PRIMARY KEY,
    portfolio_id  BIGINT NOT NULL REFERENCES portfolios (id),
    version       INTEGER NOT NULL,
    at            TIMESTAMPTZ NOT NULL DEFAULT now(),
    request       JSONB NOT NULL,                     -- names, method, limits and amount, as chosen
    answer        JSONB NOT NULL,                     -- weights and proof
    UNIQUE (portfolio_id, version)
);
-- Each time its orders were proposed: what was asked and what became of each order is in `orders` (cycle_id = 'portfolio:<id>').
CREATE TABLE IF NOT EXISTS portfolio_proposals (
    id            BIGSERIAL PRIMARY KEY,
    version_id    BIGINT NOT NULL REFERENCES portfolio_versions (id),
    at            TIMESTAMPTZ NOT NULL DEFAULT now(),
    targets       JSONB NOT NULL
);
