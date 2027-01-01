-- Plan step 14: what was learned, how it was examined, and the proposals of the research team. Rows are only added.

-- A learned correction to theory (SBR3): constants for one use, the range of its training, and its card. The last one of each use counts.
CREATE TABLE IF NOT EXISTS learned_rules (
    id          BIGSERIAL PRIMARY KEY,
    use         TEXT NOT NULL CHECK (use IN ('hedge_band', 'option_order')),
    rule        JSONB NOT NULL,
    fingerprint TEXT NOT NULL UNIQUE,
    card        JSONB NOT NULL,
    made_at     TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- Each gate that it was asked to pass (SBR4), with everything the answer rests on. 'stopped' ends a rule for good.
CREATE TABLE IF NOT EXISTS rule_gates (
    id       BIGSERIAL PRIMARY KEY,
    rule_id  BIGINT NOT NULL REFERENCES learned_rules (id),
    gate     TEXT NOT NULL CHECK (gate IN ('simulator', 'replay', 'shadow', 'paper', 'live', 'stopped')),
    request  JSONB NOT NULL,
    decision JSONB NOT NULL,
    passed   BOOLEAN NOT NULL,
    who      TEXT NOT NULL,
    at       TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE INDEX IF NOT EXISTS idx_rule_gates_rule ON rule_gates (rule_id, id);

-- Once a session, for each name with options: the hedge by the rule and by theory, both followed from the first day on.
-- `gain`: the rule's reward less theory's since the session before; NULL on the first day.
CREATE TABLE IF NOT EXISTS rule_days (
    rule_id BIGINT NOT NULL REFERENCES learned_rules (id),
    name    TEXT NOT NULL,
    session DATE NOT NULL,
    stage   TEXT NOT NULL,
    gain    DOUBLE PRECISION,
    parts   JSONB NOT NULL,
    at      TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    PRIMARY KEY (rule_id, name, session)
);

-- Proposals of the research team (AIR6), the refused ones too. One that is kept is a candidate at weight 0 and nothing more.
CREATE TABLE IF NOT EXISTS research_proposals (
    id       BIGSERIAL PRIMARY KEY,
    at       TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    team     TEXT NOT NULL CHECK (team IN ('team', 'single')),
    question TEXT NOT NULL,
    proposal JSONB NOT NULL,
    refused  TEXT,
    result   JSONB
);

-- Twenty past questions, the team beside one researcher (AIR6). The team works only while the last row says that it is better.
CREATE TABLE IF NOT EXISTS team_tests (
    id     BIGSERIAL PRIMARY KEY,
    at     TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    model  TEXT NOT NULL,
    result JSONB NOT NULL,
    better BOOLEAN NOT NULL
);
