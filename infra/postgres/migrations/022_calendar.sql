-- Scheduled events (plan HR11): company results and the large economic reports. A date that moved is closed
-- and the new one added, so that a test can ask what was announced at a moment.
CREATE TABLE IF NOT EXISTS calendar_events (
    id         BIGSERIAL PRIMARY KEY,
    name       TEXT NOT NULL,             -- a symbol, or US for the whole market
    kind       TEXT NOT NULL CHECK (kind IN ('results', 'macro')),
    title      TEXT NOT NULL CHECK (length(title) BETWEEN 1 AND 120),
    day        DATE NOT NULL,             -- New York
    at         TEXT CHECK (at IN ('before', 'during', 'after')),   -- of the session; NULL: not known
    estimated  BOOLEAN NOT NULL DEFAULT FALSE,
    source     TEXT NOT NULL,
    known_at   TIMESTAMPTZ NOT NULL,
    dropped_at TIMESTAMPTZ CHECK (dropped_at >= known_at)
);
CREATE UNIQUE INDEX IF NOT EXISTS idx_calendar_now ON calendar_events (name, title, day) WHERE dropped_at IS NULL;
CREATE INDEX IF NOT EXISTS idx_calendar_day ON calendar_events (day) WHERE dropped_at IS NULL;

CREATE TABLE IF NOT EXISTS calendar_loads (
    name       TEXT NOT NULL,
    source     TEXT NOT NULL,
    loaded_at  TIMESTAMPTZ NOT NULL,
    until      DATE,                      -- how far ahead the source reaches; NULL: only the next event
    PRIMARY KEY (name, source)
);
