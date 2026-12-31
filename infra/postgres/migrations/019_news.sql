-- News that can be tested later (plan TUR3): each item once, with the moment we first saw it. A forecast
-- test may use `first_seen_at` only. Rows are added, never changed.
CREATE TABLE IF NOT EXISTS news_items (
    id            TEXT PRIMARY KEY,
    first_seen_at TIMESTAMPTZ NOT NULL,
    published_at  TIMESTAMPTZ,                      -- NULL: unknown, without a time zone, or later than first seen
    feed          TEXT NOT NULL,
    link          TEXT NOT NULL,
    title         TEXT NOT NULL,
    tickers       TEXT[] NOT NULL,                  -- names of the asset register
    concepts      TEXT[] NOT NULL,
    event         TEXT,                             -- one of common/reader.EVENTS, read by the model
    tone          DOUBLE PRECISION CHECK (tone BETWEEN -1 AND 1),   -- NULL: it says nothing good or bad
    tone_words    DOUBLE PRECISION CHECK (tone_words BETWEEN -1 AND 1),
    reader        TEXT NOT NULL CHECK (reader IN ('off', 'ok', 'failed')),
    model         TEXT,
    word_list     TEXT NOT NULL,
    novelty       DOUBLE PRECISION NOT NULL CHECK (novelty BETWEEN 0 AND 1),
    copy_of       TEXT REFERENCES news_items(id)    -- the first report of the same story
);
CREATE INDEX IF NOT EXISTS news_items_seen ON news_items (first_seen_at DESC);
CREATE INDEX IF NOT EXISTS news_items_tickers ON news_items USING gin (tickers);

CREATE TABLE IF NOT EXISTS news_feeds (
    feed        TEXT PRIMARY KEY,
    since       TIMESTAMPTZ NOT NULL,
    last_answer TIMESTAMPTZ,
    last_new    TIMESTAMPTZ,
    problem     TEXT
);
