-- GraphAlpha trading core: one pre-trade gate (Rust quant_engine), idempotent
-- orders, deduplicated fills, persisted controls, autonomy and approvals.
-- Idempotent: safe to run on a fresh database (init.sql includes it) and on an
-- existing one (psql -f infra/postgres/migrations/002_trading_core.sql).

-- ── Controls ─────────────────────────────────────────────────────────────────
-- Single-row table. The kill switch survives restarts; only an admin clears it.
CREATE TABLE IF NOT EXISTS trading_controls (
    id                  SMALLINT PRIMARY KEY DEFAULT 1 CHECK (id = 1),
    kill_switch         BOOLEAN NOT NULL DEFAULT FALSE,
    kill_switch_reason  TEXT,
    changed_by          TEXT NOT NULL DEFAULT 'system',
    changed_at          TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
INSERT INTO trading_controls (id) VALUES (1) ON CONFLICT DO NOTHING;

CREATE TABLE IF NOT EXISTS trading_control_log (
    id          BIGSERIAL PRIMARY KEY,
    kill_switch BOOLEAN NOT NULL,
    reason      TEXT,
    changed_by  TEXT NOT NULL,
    changed_at  TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- Risk limits for the gateway. `limits` holds only the overrides; the
-- engine's defaults fill the rest. Every change is a new version row.
CREATE TABLE IF NOT EXISTS risk_config (
    id          BIGSERIAL PRIMARY KEY,
    name        TEXT NOT NULL DEFAULT 'default',
    limits      JSONB NOT NULL DEFAULT '{}'::jsonb,
    changed_by  TEXT NOT NULL DEFAULT 'system',
    changed_at  TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE INDEX IF NOT EXISTS idx_risk_config_name ON risk_config(name, id DESC);
INSERT INTO risk_config (name, limits, changed_by)
SELECT 'default', '{}'::jsonb, 'migration'
WHERE NOT EXISTS (SELECT 1 FROM risk_config WHERE name = 'default');

-- ── Autonomy ─────────────────────────────────────────────────────────────────
-- L0 advisory (record only) · L1 every order needs approval · L2 auto within
-- max_auto_notional, else approval · L3 auto within the risk gateway.
-- Agents with no row are L0.
CREATE TABLE IF NOT EXISTS agent_config (
    agent_name         TEXT PRIMARY KEY,
    autonomy_level     SMALLINT NOT NULL DEFAULT 0 CHECK (autonomy_level BETWEEN 0 AND 3),
    max_auto_notional  NUMERIC(18,2),
    enabled            BOOLEAN NOT NULL DEFAULT TRUE,
    changed_by         TEXT NOT NULL DEFAULT 'system',
    changed_at         TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
-- A person placing an order in the UI is approving it; the gate still applies.
INSERT INTO agent_config (agent_name, autonomy_level, changed_by)
VALUES ('manual', 3, 'migration') ON CONFLICT DO NOTHING;
-- The orchestrator's cycle starts human-in-the-loop: its orders wait for approval.
INSERT INTO agent_config (agent_name, autonomy_level, changed_by)
VALUES ('orchestrator', 1, 'migration') ON CONFLICT DO NOTHING;

-- ── Orders ───────────────────────────────────────────────────────────────────
-- client_order_id is deterministic (cycle:ticker:n for agents) and is also
-- sent to the broker, so a retried cycle can never double-submit.
CREATE TABLE IF NOT EXISTS orders (
    client_order_id   TEXT PRIMARY KEY,
    cycle_id          TEXT,
    agent_name        TEXT NOT NULL,
    symbol            TEXT NOT NULL,
    asset_class       TEXT NOT NULL DEFAULT 'equity',
    side              TEXT NOT NULL CHECK (side IN ('buy', 'sell')),
    quantity          NUMERIC(24,8) NOT NULL CHECK (quantity > 0),
    order_type        TEXT NOT NULL DEFAULT 'market',
    limit_price       NUMERIC(24,8),
    venue             TEXT NOT NULL DEFAULT 'alpaca',
    mode              TEXT NOT NULL DEFAULT 'paper' CHECK (mode IN ('paper', 'live')),
    state             TEXT NOT NULL,
    broker_order_id   TEXT,
    filled_qty        NUMERIC(24,8) NOT NULL DEFAULT 0,
    avg_fill_price    NUMERIC(24,8),
    fees              NUMERIC(18,6) NOT NULL DEFAULT 0,
    reason            TEXT,
    payload           JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_at        TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at        TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE INDEX IF NOT EXISTS idx_orders_state   ON orders(state);
CREATE INDEX IF NOT EXISTS idx_orders_created ON orders(created_at DESC);
CREATE INDEX IF NOT EXISTS idx_orders_cycle   ON orders(cycle_id);
CREATE UNIQUE INDEX IF NOT EXISTS idx_orders_broker_id ON orders(broker_order_id) WHERE broker_order_id IS NOT NULL;

CREATE TABLE IF NOT EXISTS order_events (
    id               BIGSERIAL PRIMARY KEY,
    client_order_id  TEXT NOT NULL REFERENCES orders(client_order_id),
    from_state       TEXT,
    to_state         TEXT NOT NULL,
    detail           JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_at       TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE INDEX IF NOT EXISTS idx_order_events_order ON order_events(client_order_id, id);

-- A fill is applied to the ledger exactly once, keyed by the broker's id.
CREATE TABLE IF NOT EXISTS fills (
    id               BIGSERIAL PRIMARY KEY,
    client_order_id  TEXT NOT NULL REFERENCES orders(client_order_id),
    fill_id          TEXT NOT NULL,
    quantity         NUMERIC(24,8) NOT NULL CHECK (quantity > 0),
    price            NUMERIC(24,8) NOT NULL CHECK (price > 0),
    fee              NUMERIC(18,6) NOT NULL DEFAULT 0,
    filled_at        TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (client_order_id, fill_id)
);

-- Every gateway decision with its full input, so it can be replayed exactly.
CREATE TABLE IF NOT EXISTS risk_decisions (
    id               BIGSERIAL PRIMARY KEY,
    client_order_id  TEXT,
    approved         BOOLEAN NOT NULL,
    reason           TEXT NOT NULL,
    engine_version   TEXT NOT NULL,
    request          JSONB NOT NULL,
    decision         JSONB NOT NULL,
    created_at       TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE INDEX IF NOT EXISTS idx_risk_decisions_order ON risk_decisions(client_order_id);

-- Orders waiting for a person (autonomy L1/L2).
CREATE TABLE IF NOT EXISTS order_approvals (
    client_order_id  TEXT PRIMARY KEY REFERENCES orders(client_order_id),
    requested_at     TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    status           TEXT NOT NULL DEFAULT 'pending' CHECK (status IN ('pending', 'approved', 'declined', 'expired')),
    decided_by       TEXT,
    decided_at       TIMESTAMPTZ,
    note             TEXT
);
CREATE INDEX IF NOT EXISTS idx_order_approvals_status ON order_approvals(status);

-- Ledger-vs-broker reconciliation runs.
CREATE TABLE IF NOT EXISTS reconciliation_runs (
    id          BIGSERIAL PRIMARY KEY,
    ok          BOOLEAN NOT NULL,
    checked     INT NOT NULL,
    breaks      JSONB NOT NULL DEFAULT '[]'::jsonb,
    halted      BOOLEAN NOT NULL DEFAULT FALSE,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- Store for the EvidenceChain (hash-chained decision ledger): key -> JSON.
CREATE TABLE IF NOT EXISTS evidence_store (
    key         TEXT PRIMARY KEY,
    value       JSONB NOT NULL,
    updated_at  TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
