-- One scored forecast per source, ticker and trading session (plan DR1).
-- The agent forecasts every few minutes; those repeats are kept for audit but are not
-- evidence. `session` and `due_session` are New York trading dates: the outcome is the
-- return from the close of the first to the close of the second. `sigma_h` is the
-- volatility over that horizon known at forecast time, filled when the row resolves.
-- Rows from before this migration are placed by the agent (store.adopt_legacy).
ALTER TABLE signal_outcomes ADD COLUMN IF NOT EXISTS session DATE;
ALTER TABLE signal_outcomes ADD COLUMN IF NOT EXISTS due_session DATE;
ALTER TABLE signal_outcomes ADD COLUMN IF NOT EXISTS scored BOOLEAN NOT NULL DEFAULT FALSE;
ALTER TABLE signal_outcomes ADD COLUMN IF NOT EXISTS sigma_h DOUBLE PRECISION CHECK (sigma_h IS NULL OR sigma_h > 0);
CREATE UNIQUE INDEX IF NOT EXISTS signal_outcomes_once ON signal_outcomes (source, ticker, session) WHERE scored;
CREATE INDEX IF NOT EXISTS signal_outcomes_pending ON signal_outcomes (due_at) WHERE scored AND resolved_at IS NULL;
