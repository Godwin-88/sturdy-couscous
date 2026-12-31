-- US Treasury par yields, one row for each day and term, as published (plan BR3). Options are priced with them:
-- the last curve we know is kept, so that a silent website does not stop pricing for up to 3 sessions.
CREATE TABLE IF NOT EXISTS yield_curve (
    day      DATE NOT NULL,
    term     TEXT NOT NULL,
    years    DOUBLE PRECISION NOT NULL CHECK (years > 0),
    percent  DOUBLE PRECISION NOT NULL CHECK (percent > -5 AND percent < 25),
    known_at TIMESTAMPTZ NOT NULL,
    PRIMARY KEY (day, term)
);
