-- Tests over the past with the live code (plan HMR1, BR6, CR1-CR3, JR2, JR3, TUR4, SBR1). Idempotent.
ALTER TABLE backtest_runs
    ADD COLUMN IF NOT EXISTS name         TEXT,
    ADD COLUMN IF NOT EXISTS state        TEXT NOT NULL DEFAULT 'done',
    ADD COLUMN IF NOT EXISTS spec         JSONB,
    ADD COLUMN IF NOT EXISTS family       TEXT,               -- the signals it tests: attempts are counted by it
    ADD COLUMN IF NOT EXISTS progress     REAL NOT NULL DEFAULT 0,
    ADD COLUMN IF NOT EXISTS message      TEXT,
    ADD COLUMN IF NOT EXISTS result       JSONB,
    ADD COLUMN IF NOT EXISTS error        TEXT,
    ADD COLUMN IF NOT EXISTS engine       TEXT,
    ADD COLUMN IF NOT EXISTS made_by      TEXT,
    ADD COLUMN IF NOT EXISTS started_at   TIMESTAMPTZ,
    ADD COLUMN IF NOT EXISTS seen_at      TIMESTAMPTZ,        -- the worker's last sign of life
    ADD COLUMN IF NOT EXISTS finished_at  TIMESTAMPTZ;
DO $$ BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'backtest_runs_state_known') THEN
        ALTER TABLE backtest_runs ADD CONSTRAINT backtest_runs_state_known CHECK (state IN ('waiting', 'running', 'done', 'failed', 'stopped'));
    END IF;
END $$;
CREATE INDEX IF NOT EXISTS idx_backtest_runs_made ON backtest_runs (created_at DESC);

CREATE TABLE IF NOT EXISTS backtest_days (
    run_id     UUID NOT NULL REFERENCES backtest_runs (run_id) ON DELETE CASCADE,
    variant    INTEGER NOT NULL,
    day        DATE NOT NULL,
    worth      DOUBLE PRECISION NOT NULL,
    cash       DOUBLE PRECISION NOT NULL,
    benchmark  DOUBLE PRECISION,                    -- the market, dividends reinvested, from the same start
    bills      DOUBLE PRECISION,                    -- the same money in three-month bills
    invested   DOUBLE PRECISION NOT NULL,           -- holdings, longs plus shorts, in dollars
    traded     DOUBLE PRECISION NOT NULL,
    costs      DOUBLE PRECISION NOT NULL,
    interest   DOUBLE PRECISION NOT NULL,
    dividends  DOUBLE PRECISION NOT NULL,
    regime     TEXT,
    signals    INTEGER NOT NULL,
    silent     INTEGER NOT NULL,
    PRIMARY KEY (run_id, variant, day)
);
CREATE TABLE IF NOT EXISTS backtest_orders (
    run_id     UUID NOT NULL REFERENCES backtest_runs (run_id) ON DELETE CASCADE,
    variant    INTEGER NOT NULL,
    n          INTEGER NOT NULL,
    day        DATE NOT NULL,
    symbol     TEXT NOT NULL,
    side       TEXT NOT NULL,
    quantity   DOUBLE PRECISION NOT NULL,
    filled     DOUBLE PRECISION NOT NULL,
    reference  DOUBLE PRECISION,                    -- the price the decision was made on
    opened     DOUBLE PRECISION,                    -- the price the next session opened at
    price      DOUBLE PRECISION,
    cost       DOUBLE PRECISION,                    -- spread, impact and fee, in dollars
    state      TEXT NOT NULL,
    reason     TEXT,
    why        TEXT,
    sources    JSONB,
    PRIMARY KEY (run_id, variant, n)
);

-- Every variant ever tried, the abandoned ones too: luck is judged on all of them (JR2, CR2). Rows are only added.
CREATE TABLE IF NOT EXISTS trial_log (
    id         BIGSERIAL PRIMARY KEY,
    at         TIMESTAMPTZ NOT NULL DEFAULT now(),
    family     TEXT NOT NULL,
    run_id     UUID,
    params     JSONB NOT NULL,
    first_day  DATE NOT NULL,
    last_day   DATE NOT NULL,
    days       INTEGER NOT NULL,
    sharpe     DOUBLE PRECISION
);
CREATE INDEX IF NOT EXISTS idx_trial_log_family ON trial_log (family, id);

-- The last fifth of the days is looked at once for each family (JR2).
CREATE TABLE IF NOT EXISTS locked_looks (
    family     TEXT PRIMARY KEY,
    at         TIMESTAMPTZ NOT NULL DEFAULT now(),
    run_id     UUID NOT NULL,
    first_day  DATE NOT NULL,
    last_day   DATE NOT NULL,
    result     JSONB NOT NULL
);

-- What a strategy may lose before it is halved and stopped, fixed before it trades (TUR4). The newest row counts.
CREATE TABLE IF NOT EXISTS loss_plans (
    id         BIGSERIAL PRIMARY KEY,
    source     TEXT NOT NULL,
    at         TIMESTAMPTZ NOT NULL DEFAULT now(),
    halve_at   DOUBLE PRECISION NOT NULL CHECK (halve_at > 0 AND halve_at < stop_at),
    stop_at    DOUBLE PRECISION NOT NULL CHECK (stop_at <= 1),
    plan       JSONB NOT NULL,
    run_id     UUID,
    made_by    TEXT NOT NULL,
    reason     TEXT NOT NULL CHECK (length(btrim(reason)) > 0)
);
CREATE INDEX IF NOT EXISTS idx_loss_plans_source ON loss_plans (source, id DESC);

-- What each live cycle decided on, so that its day can be run again (CR3). Older than 90 days: removed.
CREATE TABLE IF NOT EXISTS cycle_inputs (
    cycle_id   TEXT PRIMARY KEY,
    at         TIMESTAMPTZ NOT NULL,
    session    DATE NOT NULL,
    inputs     JSONB NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_cycle_inputs_session ON cycle_inputs (session, at);

-- Live against the same day run again (CR3), one row for each session.
CREATE TABLE IF NOT EXISTS replay_days (
    session    DATE PRIMARY KEY,
    at         TIMESTAMPTZ NOT NULL DEFAULT now(),
    live       DOUBLE PRECISION,                    -- profit of the day, in dollars
    replayed   DOUBLE PRECISION,
    parts      JSONB NOT NULL,                      -- data, signal, size, gate, price, cost: they add up to live - replayed
    expected   JSONB,                               -- what costs should have been, and how far chance moves them
    found      JSONB NOT NULL DEFAULT '[]',         -- differences that only a bug explains
    orders     JSONB NOT NULL,
    problem    TEXT
);

-- Each choice an automatic part made among several, with its chance: what a learner needs (SBR1). Rows are only added.
CREATE TABLE IF NOT EXISTS decision_steps (
    id          BIGSERIAL PRIMARY KEY,
    decision    TEXT NOT NULL,                      -- the order or hedge it belongs to
    step        INTEGER NOT NULL,
    at          TIMESTAMPTZ NOT NULL DEFAULT now(),
    policy      TEXT NOT NULL,
    version     TEXT NOT NULL,
    state       JSONB NOT NULL,
    allowed     JSONB NOT NULL,
    action      TEXT NOT NULL,
    probability DOUBLE PRECISION NOT NULL CHECK (probability > 0 AND probability <= 1),
    UNIQUE (decision, step),
    CHECK (jsonb_typeof(allowed) = 'array' AND allowed ? action)
);
CREATE TABLE IF NOT EXISTS decision_results (
    step_id    BIGINT PRIMARY KEY REFERENCES decision_steps (id),
    at         TIMESTAMPTZ NOT NULL DEFAULT now(),
    reward     DOUBLE PRECISION NOT NULL,
    parts      JSONB NOT NULL
);

-- Their work is done by the tables above. Dropped only when nothing was ever kept in them.
DO $$
DECLARE t TEXT; n BIGINT;
BEGIN
    FOREACH t IN ARRAY ARRAY['shadow_comparison', 'live_validation_discrepancy', 'backtest_templates'] LOOP
        IF to_regclass(t) IS NOT NULL THEN
            EXECUTE format('SELECT count(*) FROM %I', t) INTO n;
            IF n = 0 THEN EXECUTE format('DROP TABLE %I', t); END IF;
        END IF;
    END LOOP;
END $$;
