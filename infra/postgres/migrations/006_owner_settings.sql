-- The owner's decisions (plan 14.4, NR2): append-only, each with a name, time and reason.
-- A refused attempt is kept too, with why.
CREATE TABLE IF NOT EXISTS owner_settings (
    id          BIGSERIAL PRIMARY KEY,
    name        TEXT NOT NULL,
    value       JSONB NOT NULL,
    reason      TEXT NOT NULL,
    changed_by  TEXT NOT NULL,
    changed_at  TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    refused     TEXT
);
CREATE INDEX IF NOT EXISTS idx_owner_settings_name ON owner_settings (name, id DESC);
ALTER TABLE risk_config ADD COLUMN IF NOT EXISTS reason TEXT;
