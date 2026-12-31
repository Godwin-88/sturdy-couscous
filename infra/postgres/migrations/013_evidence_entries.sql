-- One row for each evidence entry (plan PAR4): an append reads the last row alone. Idempotent.
CREATE TABLE IF NOT EXISTS evidence_entries (
    chain       TEXT NOT NULL,
    seq         BIGINT NOT NULL CHECK (seq > 0),
    prev_hash   TEXT NOT NULL,
    hash        TEXT NOT NULL,
    payload     JSONB NOT NULL,      -- cycle_id, regime, ts, decision_hashes
    created_at  TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    PRIMARY KEY (chain, seq)
);
-- The chains so far, with their hashes unchanged. The old values stay where they are.
INSERT INTO evidence_entries (chain, seq, prev_hash, hash, payload, created_at)
SELECT left(s.key, length(s.key) - length(':entries')), t.n, t.e ->> 'prev_root', t.e ->> 'root',
       t.e - 'prev_root' - 'root', to_timestamp((t.e ->> 'ts')::float8)
FROM evidence_store s, jsonb_array_elements(s.value) WITH ORDINALITY AS t(e, n)
WHERE s.key LIKE '%:entries' AND jsonb_typeof(s.value) = 'array'
ON CONFLICT (chain, seq) DO NOTHING;

-- Each full check of a chain: every night and after a restore.
CREATE TABLE IF NOT EXISTS evidence_checks (
    id          BIGSERIAL PRIMARY KEY,
    chain       TEXT NOT NULL,
    ok          BOOLEAN NOT NULL,
    entries     BIGINT NOT NULL,
    broken_at   BIGINT,
    root        TEXT NOT NULL,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE INDEX IF NOT EXISTS idx_evidence_checks_chain ON evidence_checks (chain, id DESC);
