-- The book at market, and a ledger with one writer at a time (plan JR1, PGR1). Idempotent.

-- Cash is exact: rounding it to cents at every fill would drift.
DO $$ BEGIN
    IF (SELECT numeric_scale FROM information_schema.columns WHERE table_schema = current_schema()
        AND table_name = 'portfolio_state' AND column_name = 'cash_balance') < 8 THEN
        ALTER TABLE portfolio_state ALTER COLUMN cash_balance TYPE NUMERIC(26,8);
    END IF;
END $$;
-- Why a row was written: fill, mark, unknown (value could not be relied on), flow. NULL: before this migration.
ALTER TABLE portfolio_state ADD COLUMN IF NOT EXISTS reason TEXT;
-- Capital that came in from outside (deposit, transferred position) or left; never profit or loss.
ALTER TABLE portfolio_state ADD COLUMN IF NOT EXISTS flow NUMERIC(26,8) NOT NULL DEFAULT 0;
CREATE INDEX IF NOT EXISTS idx_portfolio_state_time ON portfolio_state (updated_at);
CREATE INDEX IF NOT EXISTS idx_portfolio_state_flow ON portfolio_state (id) WHERE flow <> 0;
CREATE INDEX IF NOT EXISTS idx_portfolio_state_booked ON portfolio_state (id)
    WHERE reason IS NULL OR reason IN ('fill', 'flow');

-- The last good price of each holding, and a jump that waits for a second reading.
ALTER TABLE positions ADD COLUMN IF NOT EXISTS marked_at TIMESTAMPTZ;
ALTER TABLE positions ADD COLUMN IF NOT EXISTS doubt_price NUMERIC(24,8);
ALTER TABLE positions ADD COLUMN IF NOT EXISTS doubt_at TIMESTAMPTZ;

CREATE TABLE IF NOT EXISTS position_marks (
    id           BIGSERIAL PRIMARY KEY,
    position_id  INT NOT NULL,
    symbol       TEXT NOT NULL,
    status       TEXT NOT NULL CHECK (status IN ('fresh', 'doubt', 'unknown')),
    price        NUMERIC(24,8),     -- used for the value: bid for a long, ask for a short
    bid          NUMERIC(24,8),
    ask          NUMERIC(24,8),
    mid          NUMERIC(24,8),
    source       TEXT,
    quoted_at    TIMESTAMPTZ,
    marked_at    TIMESTAMPTZ NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_position_marks ON position_marks (symbol, marked_at DESC);

-- Every movement of cash as its own row: the balance is their sum.
CREATE TABLE IF NOT EXISTS cash_entries (
    id               BIGSERIAL PRIMARY KEY,
    client_order_id  TEXT,
    fill_id          TEXT,
    amount           NUMERIC(26,8) NOT NULL,
    reason           TEXT NOT NULL,
    created_by       TEXT NOT NULL DEFAULT 'ledger',
    created_at       TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (client_order_id, fill_id, reason)
);
INSERT INTO cash_entries (amount, reason)
SELECT cash_balance, 'opening' FROM portfolio_state
WHERE NOT EXISTS (SELECT 1 FROM cash_entries)
ORDER BY id DESC LIMIT 1;

-- Fills the broker reported while the ledger was busy; booked whole later, never dropped.
CREATE TABLE IF NOT EXISTS pending_fills (
    id               BIGSERIAL PRIMARY KEY,
    client_order_id  TEXT NOT NULL REFERENCES orders(client_order_id),
    cumulative_qty   NUMERIC(24,8) NOT NULL,
    avg_price        NUMERIC(24,8) NOT NULL,
    fee              NUMERIC(18,6) NOT NULL DEFAULT 0,
    attempts         INT NOT NULL DEFAULT 0,
    created_at       TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    booked_at        TIMESTAMPTZ,
    UNIQUE (client_order_id, cumulative_qty)
);
