-- Guards on ourselves and on the day others use the platform (plan step 13: SR11, NR8, NR9).

-- Each time a person decides otherwise than the platform: their own bet or sale, an order declined, an agent's rights changed.
CREATE TABLE IF NOT EXISTS overrides (
    id              BIGSERIAL PRIMARY KEY,
    kind            TEXT NOT NULL CHECK (kind IN ('own_bet', 'own_exit', 'declined', 'agent')),
    client_order_id TEXT UNIQUE,
    detail          JSONB NOT NULL DEFAULT '{}',
    who             TEXT NOT NULL,
    reason          TEXT NOT NULL,
    made_at         TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE INDEX IF NOT EXISTS idx_overrides_time ON overrides (made_at);

-- What the person thought before they saw what the platform thinks. One for each order: a second look is no longer one's own.
CREATE TABLE IF NOT EXISTS order_estimates (
    client_order_id TEXT PRIMARY KEY REFERENCES orders (client_order_id),
    chance          DOUBLE PRECISION NOT NULL CHECK (chance BETWEEN 0 AND 1),
    who             TEXT NOT NULL,
    made_at         TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- Consent of a person for one purpose; the last row counts. Without a row there is none.
CREATE TABLE IF NOT EXISTS consents (
    id          BIGSERIAL PRIMARY KEY,
    person      TEXT NOT NULL,
    purpose     TEXT NOT NULL,
    given       BOOLEAN NOT NULL,
    wording     TEXT NOT NULL CHECK (length(wording) > 0),
    recorded_by TEXT NOT NULL,
    recorded_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE INDEX IF NOT EXISTS idx_consents_person ON consents (person, purpose, id DESC);

-- Duties for each country and service. A change is a new row with the same country, service and duty.
CREATE TABLE IF NOT EXISTS obligations (
    id          BIGSERIAL PRIMARY KEY,
    country     TEXT NOT NULL CHECK (country ~ '^[A-Z]{2}$'),
    service     TEXT NOT NULL,
    duty        TEXT NOT NULL CHECK (length(duty) > 0),
    owner       TEXT NOT NULL CHECK (length(owner) > 0),
    review_on   DATE NOT NULL,
    done        BOOLEAN NOT NULL DEFAULT FALSE,
    note        TEXT,
    recorded_by TEXT NOT NULL,
    recorded_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
-- A lawyer's written answer that a service may be offered in a country. The last row counts; `granted` false takes it back.
CREATE TABLE IF NOT EXISTS clearances (
    id          BIGSERIAL PRIMARY KEY,
    country     TEXT NOT NULL CHECK (country ~ '^[A-Z]{2}$'),
    service     TEXT NOT NULL,
    granted     BOOLEAN NOT NULL,
    signed_by   TEXT NOT NULL CHECK (length(signed_by) > 0),
    signed_on   DATE NOT NULL,
    valid_until DATE NOT NULL,
    document    TEXT NOT NULL CHECK (length(document) > 0),
    recorded_by TEXT NOT NULL,
    recorded_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- No second account without a clearance in force, whoever asks: the rule stands in the database, not only in the page.
CREATE OR REPLACE FUNCTION second_account() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF EXISTS (SELECT 1 FROM users) AND NOT EXISTS (
        SELECT 1 FROM (SELECT DISTINCT ON (country, service) country, service, granted, signed_on, valid_until FROM clearances ORDER BY country, service, id DESC) c
        WHERE c.service = 'accounts' AND c.granted AND CURRENT_DATE BETWEEN c.signed_on AND c.valid_until
          AND NOT EXISTS (SELECT 1 FROM (SELECT DISTINCT ON (country, service, duty) country, service, done, review_on FROM obligations ORDER BY country, service, duty, id DESC) o
                          WHERE o.country = c.country AND o.service = c.service AND (NOT o.done OR o.review_on < CURRENT_DATE))) THEN
        RAISE EXCEPTION 'a second account needs a signed legal clearance on record (Settings, Others)' USING ERRCODE = 'check_violation';
    END IF;
    RETURN NEW;
END $$;
DO $$ BEGIN
    IF to_regclass('public.users') IS NOT NULL THEN
        DROP TRIGGER IF EXISTS second_account ON users;
        CREATE TRIGGER second_account BEFORE INSERT ON users FOR EACH ROW EXECUTE FUNCTION second_account();
    END IF;
END $$;
