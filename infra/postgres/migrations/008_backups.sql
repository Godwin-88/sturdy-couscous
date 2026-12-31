-- Every backup, restore test and restore (plan PAR1). Written by infra/postgres/backup/backup.sh. Idempotent.
CREATE TABLE IF NOT EXISTS backup_runs (
    id          BIGSERIAL PRIMARY KEY,
    kind        TEXT NOT NULL CHECK (kind IN ('base', 'dump', 'restore_test', 'restore')),
    started_at  TIMESTAMPTZ NOT NULL,
    finished_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    ok          BOOLEAN NOT NULL,
    detail      JSONB NOT NULL DEFAULT '{}'::jsonb,
    sample      JSONB,      -- restored decisions, waiting for the agent to replay them
    replayed    JSONB       -- {"n": 20, "different": []}
);
CREATE INDEX IF NOT EXISTS idx_backup_runs ON backup_runs (kind, finished_at DESC);
