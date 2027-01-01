-- Meaning of each concept and principle as a vector, so that a start of the API need not work them all out again (plan AIR2).
CREATE TABLE IF NOT EXISTS theory_vectors (
    id      TEXT PRIMARY KEY,
    sha     TEXT NOT NULL,              -- of the model's name and the text
    vector  REAL[] NOT NULL
);

-- One row for each question to the chat agent (plan AIR5).
CREATE TABLE IF NOT EXISTS agent_runs (
    id          UUID PRIMARY KEY,
    at          TIMESTAMPTZ NOT NULL,
    screen      TEXT NOT NULL,
    question    TEXT NOT NULL,
    provider    TEXT,
    model       TEXT,
    prompt      TEXT NOT NULL,          -- version of the instructions and tools
    stop_reason TEXT NOT NULL,
    answered    BOOLEAN NOT NULL,
    steps       JSONB NOT NULL,         -- [{tool, ok, ms, source_id}]
    attempts    JSONB NOT NULL,         -- [{model, ms, tokens_in, tokens_out, error}]
    tokens_in   INTEGER NOT NULL,
    tokens_out  INTEGER NOT NULL,
    cost        DOUBLE PRECISION,       -- USD; NULL: the price of the model is not known
    numbers     INTEGER NOT NULL,       -- in the answer
    unconfirmed INTEGER NOT NULL,
    duration_ms DOUBLE PRECISION NOT NULL
);
CREATE INDEX IF NOT EXISTS agent_runs_at ON agent_runs (at DESC);

-- What a model and a prompt reached in the tests (evals/fe_agent_eval.py --keep).
CREATE TABLE IF NOT EXISTS agent_tests (
    id       BIGSERIAL PRIMARY KEY,
    at       TIMESTAMPTZ NOT NULL,
    provider TEXT NOT NULL,
    model    TEXT NOT NULL,
    prompt   TEXT NOT NULL,
    passed   INTEGER NOT NULL,
    cases    INTEGER NOT NULL,
    hostile_failed INTEGER NOT NULL,
    result   JSONB NOT NULL
);
