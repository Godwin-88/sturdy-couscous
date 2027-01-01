-- Volatility and the state of the market (plan step 6). Rows are added, never changed.

-- One hidden Markov model a year, fitted each January on what had ended by then (MAR1).
CREATE TABLE IF NOT EXISTS regime_models (
    year       INT PRIMARY KEY CHECK (year BETWEEN 1990 AND 2200),
    fitted_at  TIMESTAMPTZ NOT NULL,
    first_day  DATE NOT NULL,
    last_day   DATE NOT NULL CHECK (last_day > first_day),
    features   TEXT[] NOT NULL,
    model      JSONB NOT NULL,
    choice     JSONB            -- how the number of states was chosen; NULL for years fitted afterwards
);

-- Probabilities of a session, from data up to that session only and a model fitted before its year.
CREATE TABLE IF NOT EXISTS regime_states (
    session    DATE PRIMARY KEY,
    year       INT NOT NULL REFERENCES regime_models (year),
    p          DOUBLE PRECISION[] NOT NULL CHECK (cardinality(p) BETWEEN 1 AND 4),
    x          DOUBLE PRECISION[] NOT NULL,
    known_at   TIMESTAMPTZ NOT NULL
);

-- One volatility surface for each underlying and day, taken in the last half hour of trading (GR1, GR2, HR5).
CREATE TABLE IF NOT EXISTS iv_surface (
    underlying TEXT NOT NULL,
    day        DATE NOT NULL,
    at         TIMESTAMPTZ NOT NULL,
    spot       DOUBLE PRECISION NOT NULL CHECK (spot > 0),
    surface    JSONB NOT NULL,
    index30    DOUBLE PRECISION CHECK (index30 > 0),
    levels     JSONB NOT NULL,      -- by horizon in sessions: implied volatility at the money and our forecast
    quotes     INT NOT NULL,
    PRIMARY KEY (underlying, day)
);
