-- What the risk model said and what happened (plan TFR2), and one case for each problem until a person closes it (NR5).
CREATE TABLE IF NOT EXISTS risk_forecasts (
    id             BIGSERIAL PRIMARY KEY,
    session        DATE NOT NULL UNIQUE,      -- the day it speaks of; written before that day opens
    made_at        TIMESTAMPTZ NOT NULL,
    worth          NUMERIC NOT NULL,
    var            DOUBLE PRECISION NOT NULL CHECK (var >= 0),      -- at the limit's confidence, before any raised charge
    confidence     DOUBLE PRECISION NOT NULL,
    var_es         DOUBLE PRECISION NOT NULL CHECK (var_es >= 0),   -- at 97.5%, beside the shortfall at the same level
    es             DOUBLE PRECISION NOT NULL CHECK (es >= 0),
    parts          JSONB NOT NULL,            -- each way it was measured
    engine_version TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS risk_results (
    forecast_id    BIGINT PRIMARY KEY REFERENCES risk_forecasts(id),
    at             TIMESTAMPTZ NOT NULL,
    worth          NUMERIC NOT NULL,
    flow           NUMERIC NOT NULL,          -- money put in or taken out in between
    loss           DOUBLE PRECISION NOT NULL, -- positive: money was lost
    traded         BOOLEAN NOT NULL           -- the book changed in between, so the forecast was of another one
);

CREATE TABLE IF NOT EXISTS risk_cases (
    id         BIGSERIAL PRIMARY KEY,
    kind       TEXT NOT NULL,                 -- the alarm's code, or risk_model, expiry
    key        TEXT NOT NULL DEFAULT '',      -- what it is about, when a kind can have several at once
    urgent     BOOLEAN NOT NULL DEFAULT FALSE,
    what       TEXT NOT NULL,
    link       TEXT NOT NULL,
    evidence   JSONB NOT NULL DEFAULT '{}',
    opened_at  TIMESTAMPTZ NOT NULL,
    seen_at    TIMESTAMPTZ NOT NULL,          -- when the problem was last there
    times      INT NOT NULL DEFAULT 1,        -- how often it came back after it was over
    closed_at  TIMESTAMPTZ,
    closed_by  TEXT,
    reason     TEXT,
    CONSTRAINT case_closed_with_reason CHECK (closed_at IS NULL OR (closed_by IS NOT NULL AND length(btrim(reason)) >= 5))
);
CREATE UNIQUE INDEX IF NOT EXISTS idx_case_open ON risk_cases (kind, key) WHERE closed_at IS NULL;
CREATE INDEX IF NOT EXISTS idx_case_time ON risk_cases (opened_at DESC);
