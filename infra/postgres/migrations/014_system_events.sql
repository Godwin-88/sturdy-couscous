-- What the platform did, step by step (plan OER2), how each cycle ended (OER4), and the alarms (OER3, GFR2).
-- Idempotent.
CREATE TABLE IF NOT EXISTS system_events (
    id           BIGSERIAL PRIMARY KEY,
    at           TIMESTAMPTZ NOT NULL,          -- when the step began
    trace_id     TEXT NOT NULL,                 -- one for each cycle or request: 32 hex digits, as in OpenTelemetry
    span_id      TEXT NOT NULL,                 -- 16 hex digits
    parent_id    TEXT,
    service      TEXT NOT NULL,                 -- agent or api
    name         TEXT NOT NULL,                 -- cycle, regime, quotes, gate, broker, fill, comparison, request, …
    duration_ms  DOUBLE PRECISION,
    outcome      TEXT NOT NULL CHECK (outcome IN ('ok', 'refused', 'failed', 'unknown')),
    reason       TEXT,
    cause        TEXT,                          -- the reason without names and numbers, so that equal ones count together
    body         JSONB NOT NULL DEFAULT '{}'
);
CREATE INDEX IF NOT EXISTS idx_system_events_trace ON system_events (trace_id, at);
CREATE INDEX IF NOT EXISTS idx_system_events_name ON system_events (name, at DESC);
CREATE INDEX IF NOT EXISTS idx_system_events_at ON system_events (at);
CREATE INDEX IF NOT EXISTS idx_system_events_order ON system_events ((body ->> 'client_order_id')) WHERE body ? 'client_order_id';

CREATE TABLE IF NOT EXISTS system_event_days (
    day        DATE NOT NULL,
    service    TEXT NOT NULL,
    name       TEXT NOT NULL,
    outcome    TEXT NOT NULL,
    n          BIGINT NOT NULL,
    total_ms   DOUBLE PRECISION NOT NULL,
    max_ms     DOUBLE PRECISION NOT NULL,
    PRIMARY KEY (day, service, name, outcome)
);
-- The platform itself may only add events, so this runs with the owner's rights and does nothing else:
-- events older than 90 days become totals for each day.
CREATE OR REPLACE FUNCTION tidy_system_events() RETURNS BIGINT LANGUAGE plpgsql SECURITY DEFINER SET search_path = public, pg_temp AS $$
DECLARE n BIGINT; before TIMESTAMPTZ := date_trunc('day', NOW() - INTERVAL '90 days', 'UTC');
BEGIN
    WITH gone AS (DELETE FROM system_events WHERE at < before RETURNING *),
    days AS (INSERT INTO system_event_days (day, service, name, outcome, n, total_ms, max_ms)
             SELECT (at AT TIME ZONE 'UTC')::date, service, name, outcome, count(*), COALESCE(sum(duration_ms), 0), COALESCE(max(duration_ms), 0)
             FROM gone GROUP BY 1, 2, 3, 4
             ON CONFLICT (day, service, name, outcome) DO UPDATE SET n = system_event_days.n + EXCLUDED.n,
                 total_ms = system_event_days.total_ms + EXCLUDED.total_ms, max_ms = GREATEST(system_event_days.max_ms, EXCLUDED.max_ms))
    SELECT count(*) INTO n FROM gone;
    RETURN n;
END $$;

ALTER TABLE agent_cycle_audit ADD COLUMN IF NOT EXISTS outcome TEXT;
ALTER TABLE agent_cycle_audit ADD COLUMN IF NOT EXISTS error TEXT;

-- The promises as measured a minute ago: the dashboards show the same figures as the app.
CREATE TABLE IF NOT EXISTS promise_state (
    code       TEXT PRIMARY KEY,
    at         TIMESTAMPTZ NOT NULL,
    what       TEXT NOT NULL,
    target     DOUBLE PRECISION NOT NULL,
    events     BIGINT NOT NULL,
    failed     BIGINT NOT NULL,
    allowed    DOUBLE PRECISION NOT NULL,
    level      TEXT
);

-- One row from the moment something is wrong until it is right again.
CREATE TABLE IF NOT EXISTS alarms (
    id          BIGSERIAL PRIMARY KEY,
    code        TEXT NOT NULL,                  -- the rule, e.g. cycles, kill_switch, backup
    urgent      BOOLEAN NOT NULL,
    what        TEXT NOT NULL,                  -- in words, without balances or positions
    done        TEXT,                           -- what the platform has already done
    link        TEXT NOT NULL,                  -- the page that shows it
    detail      JSONB NOT NULL DEFAULT '{}',
    opened_at   TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    seen_at     TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    closed_at   TIMESTAMPTZ
);
CREATE UNIQUE INDEX IF NOT EXISTS idx_alarms_open ON alarms (code) WHERE closed_at IS NULL;

-- Every message, sent or not. subject 'all is well' once after each session.
CREATE TABLE IF NOT EXISTS alarm_messages (
    id          BIGSERIAL PRIMARY KEY,
    alarm_id    BIGINT REFERENCES alarms(id),
    kind        TEXT NOT NULL CHECK (kind IN ('alarm', 'again', 'over', 'well', 'test')),
    session     DATE,
    at          TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    sent        BOOLEAN NOT NULL,
    error       TEXT
);
CREATE INDEX IF NOT EXISTS idx_alarm_messages_alarm ON alarm_messages (alarm_id, id DESC);
