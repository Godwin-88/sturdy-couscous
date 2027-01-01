-- Forecasts of 200 stocks against market and sector, made without any order, and what each source's record proves so far
-- (plan QMR1, SR7, FR1, HMR3, QMR4, TUR1, TUR2, step 10).

-- Each review of the universe: the rule, and the names it chose with their figure. Members with their dates are in universe_members.
CREATE TABLE IF NOT EXISTS universe_reviews (
    universe    TEXT NOT NULL,
    day         DATE NOT NULL,
    rule        JSONB NOT NULL,
    chosen      JSONB NOT NULL,                       -- {symbol: median dollars traded a day}
    refused     JSONB NOT NULL DEFAULT '{}',          -- {symbol: why}, of those that were large enough
    PRIMARY KEY (universe, day)
);

-- One row for each name and session: what market and sector explain of it, and what was left five sessions later.
-- Written after the close of `session`; what is known then can be traded from the close of `entry_session`.
CREATE TABLE IF NOT EXISTS relative_days (
    session        DATE NOT NULL,
    symbol         TEXT NOT NULL,
    fund           TEXT,
    beta           DOUBLE PRECISION NOT NULL,
    gamma          DOUBLE PRECISION,
    beta_sector    DOUBLE PRECISION,
    sigma_h        DOUBLE PRECISION NOT NULL CHECK (sigma_h > 0),     -- of what is left, over the horizon
    residual       DOUBLE PRECISION NOT NULL,                         -- of the session itself
    cost           DOUBLE PRECISION NOT NULL CHECK (cost >= 0),       -- there and back, both legs, share of the position
    horizon_days   INTEGER NOT NULL CHECK (horizon_days > 0),
    made_at        TIMESTAMPTZ NOT NULL,
    entry_session  DATE NOT NULL,
    due_session    DATE NOT NULL,
    outcome        DOUBLE PRECISION,
    excluded       TEXT,
    resolved_at    TIMESTAMPTZ,
    PRIMARY KEY (session, symbol),
    CHECK (session < entry_session AND entry_session < due_session),
    CHECK ((fund IS NULL) = (gamma IS NULL) AND (fund IS NULL) = (beta_sector IS NULL))
);
CREATE INDEX IF NOT EXISTS relative_days_open ON relative_days (due_session) WHERE resolved_at IS NULL;

CREATE TABLE IF NOT EXISTS relative_scores (
    source   TEXT NOT NULL,
    session  DATE NOT NULL,
    symbol   TEXT NOT NULL,
    score    DOUBLE PRECISION NOT NULL CHECK (score <> 0 AND score BETWEEN -1 AND 1),
    PRIMARY KEY (source, session, symbol),
    FOREIGN KEY (session, symbol) REFERENCES relative_days (session, symbol)
);

-- What the records prove, worked out once after each session; the page reads the newest.
CREATE TABLE IF NOT EXISTS evidence_reports (
    session  DATE PRIMARY KEY,
    at       TIMESTAMPTZ NOT NULL,
    body     JSONB NOT NULL
);

-- The same signals over past years. The names are today's large ones, all of which survived: a study can rule a signal out, never in.
CREATE TABLE IF NOT EXISTS signal_studies (
    id      BIGSERIAL PRIMARY KEY,
    at      TIMESTAMPTZ NOT NULL,
    spec    JSONB NOT NULL,
    result  JSONB NOT NULL
);

-- A model may record forecasts only with an admitted card (agency/promotion.may_record).
CREATE TABLE IF NOT EXISTS model_cards (
    id          BIGSERIAL PRIMARY KEY,
    source      TEXT NOT NULL,
    at          TIMESTAMPTZ NOT NULL,
    request     JSONB NOT NULL,
    card        JSONB NOT NULL,
    admitted    BOOLEAN NOT NULL,
    engine      TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS model_cards_source ON model_cards (source, id DESC);
