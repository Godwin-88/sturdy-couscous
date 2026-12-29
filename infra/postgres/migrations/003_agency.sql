-- Agency layer: what each signal source predicted, what happened, and which
-- strategies have earned which status. Skill and calibration are recomputed
-- from these rows by the Rust engine (quant_engine.alpha), so they replay.

CREATE TABLE IF NOT EXISTS signal_outcomes (
    id             BIGSERIAL PRIMARY KEY,
    cycle_id       TEXT NOT NULL,
    source         TEXT NOT NULL,            -- strategy name, 'news_sentiment', or 'ensemble'
    regime         TEXT NOT NULL,
    ticker         TEXT NOT NULL,
    score          DOUBLE PRECISION NOT NULL CHECK (score <> 0 AND score BETWEEN -1 AND 1),
    win_prob       DOUBLE PRECISION,         -- calibrated P(win) used for sizing (ensemble rows)
    score_bin      SMALLINT,                 -- |score| calibration bin
    horizon_days   INTEGER NOT NULL CHECK (horizon_days > 0),
    entry_price    DOUBLE PRECISION NOT NULL CHECK (entry_price > 0),
    created_at     TIMESTAMPTZ NOT NULL,
    due_at         TIMESTAMPTZ NOT NULL,
    exit_price     DOUBLE PRECISION CHECK (exit_price > 0),
    fwd_return     DOUBLE PRECISION,
    won            BOOLEAN,
    resolved_at    TIMESTAMPTZ,
    UNIQUE (cycle_id, source, ticker)
);
CREATE INDEX IF NOT EXISTS signal_outcomes_due ON signal_outcomes (due_at) WHERE resolved_at IS NULL;
CREATE INDEX IF NOT EXISTS signal_outcomes_source ON signal_outcomes (source, regime, resolved_at);

CREATE TABLE IF NOT EXISTS strategy_status (
    strategy    TEXT PRIMARY KEY,
    status      TEXT NOT NULL CHECK (status IN ('shadow', 'paper', 'live')),
    changed_by  TEXT NOT NULL,
    changed_at  TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    decision_id BIGINT
);

CREATE TABLE IF NOT EXISTS strategy_promotions (
    id              BIGSERIAL PRIMARY KEY,
    strategy        TEXT NOT NULL,
    current_status  TEXT NOT NULL,
    requested       TEXT NOT NULL,
    approved        BOOLEAN NOT NULL,
    reason          TEXT NOT NULL,
    request         JSONB NOT NULL,
    decision        JSONB NOT NULL,
    engine_version  TEXT NOT NULL,
    requested_by    TEXT NOT NULL,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
