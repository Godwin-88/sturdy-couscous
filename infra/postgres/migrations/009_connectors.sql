-- Connectors set up on the Settings page instead of .env. Idempotent.
-- `secrets` is one encrypted token (Fernet, key CREDENTIALS_MASTER_KEY in .env), so a copy of
-- the database or of a backup is useless without that key.
CREATE TABLE IF NOT EXISTS connector_settings (
    id          TEXT PRIMARY KEY,
    values      JSONB NOT NULL DEFAULT '{}'::jsonb,   -- fields that are not secret
    secrets     TEXT,                                  -- encrypted JSON of the secret fields
    account     TEXT,                                  -- which account the keys open, from the last check
    updated_by  TEXT NOT NULL,
    updated_at  TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    checked_at  TIMESTAMPTZ,
    check_ok    BOOLEAN,
    check_note  TEXT
);

-- What the owner chose: {"provider": ...} for AI, {"stocks": ..., "crypto": ...} for orders.
CREATE TABLE IF NOT EXISTS connector_choices (
    name        TEXT PRIMARY KEY,
    value       JSONB NOT NULL,
    updated_by  TEXT NOT NULL,
    updated_at  TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- Who changed what and when. Field names only, never a value of a secret.
CREATE TABLE IF NOT EXISTS connector_log (
    id          BIGSERIAL PRIMARY KEY,
    subject     TEXT NOT NULL,
    action      TEXT NOT NULL,
    detail      JSONB NOT NULL DEFAULT '{}'::jsonb,
    who         TEXT NOT NULL,
    at          TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- No choice yet: .env decides, as before. The row exists so that a change and an order can wait for each other.
INSERT INTO connector_choices (name, value, updated_by) VALUES ('orders', '{}', 'migration') ON CONFLICT (name) DO NOTHING;
