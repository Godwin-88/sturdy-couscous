-- Comparison with the broker has three results: ok, break, unknown (plan OER1). Idempotent.
-- Rows from before carry no venue, so they prove nothing about any one broker.
DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM information_schema.columns
                   WHERE table_schema = current_schema() AND table_name = 'reconciliation_runs' AND column_name = 'state') THEN
        ALTER TABLE reconciliation_runs ADD COLUMN state TEXT;
        UPDATE reconciliation_runs SET state = CASE WHEN ok THEN 'ok' ELSE 'break' END;
        ALTER TABLE reconciliation_runs ALTER COLUMN state SET NOT NULL, ALTER COLUMN state SET DEFAULT 'unknown';
        ALTER TABLE reconciliation_runs ADD CONSTRAINT reconciliation_runs_state_check CHECK (state IN ('ok', 'break', 'unknown'));
    END IF;
END $$;
ALTER TABLE reconciliation_runs ADD COLUMN IF NOT EXISTS venue TEXT;
ALTER TABLE reconciliation_runs ADD COLUMN IF NOT EXISTS reason TEXT;
CREATE INDEX IF NOT EXISTS idx_reconciliation_runs_venue ON reconciliation_runs (venue, id DESC);
