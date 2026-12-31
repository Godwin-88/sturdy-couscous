-- Rules the database keeps by itself (plan PGR3), a second line behind oms.py. Idempotent.
-- NOT VALID first, so an old row never blocks a start; then each rule is validated, and the rows that
-- break it are counted in a warning.

-- The state machine of agent/trading/oms.py; tests/trading_core/test_ledger_rules.py keeps the two equal.
CREATE OR REPLACE FUNCTION order_transitions() RETURNS jsonb LANGUAGE sql IMMUTABLE AS $$
SELECT '{
  "proposed": ["advisory", "risk_rejected", "pending_approval", "accepted"],
  "pending_approval": ["accepted", "declined", "risk_rejected", "expired"],
  "accepted": ["submitted", "submit_failed", "unknown", "filled", "partially_filled", "broker_rejected"],
  "submitted": ["partially_filled", "filled", "cancelled", "expired", "broker_rejected", "unknown"],
  "partially_filled": ["partially_filled", "filled", "cancelled", "expired"],
  "unknown": ["submitted", "partially_filled", "filled", "cancelled", "expired", "broker_rejected", "submit_failed"]
}'::jsonb $$;

CREATE OR REPLACE FUNCTION refuse_wrong_transition() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF NEW.state IS DISTINCT FROM OLD.state AND NOT COALESCE(order_transitions() -> OLD.state ? NEW.state, FALSE) THEN
        RAISE EXCEPTION 'order %: % -> % is not allowed', OLD.client_order_id, OLD.state, NEW.state USING ERRCODE = 'check_violation';
    END IF;
    RETURN NEW;
END $$;
CREATE OR REPLACE TRIGGER orders_state_machine BEFORE UPDATE OF state ON orders
    FOR EACH ROW EXECUTE FUNCTION refuse_wrong_transition();

DO $$
DECLARE r RECORD; bad BIGINT;
BEGIN
    FOR r IN SELECT * FROM (VALUES
        ('orders', 'orders_state_known', $c$state IN ('proposed', 'advisory', 'risk_rejected', 'pending_approval', 'declined',
            'accepted', 'submitted', 'partially_filled', 'filled', 'cancelled', 'expired', 'broker_rejected', 'submit_failed', 'unknown')$c$),
        ('orders', 'orders_filled_within_quantity', 'filled_qty >= 0 AND filled_qty <= quantity'),
        ('orders', 'orders_asset_class_known', $c$asset_class IN ('equity', 'option', 'crypto', 'event')$c$),
        ('positions', 'positions_direction_known', $c$direction IN ('buy', 'sell')$c$),
        ('positions', 'positions_status_known', $c$status IN ('open', 'closed')$c$),
        ('positions', 'positions_quantity_fits_status', $c$quantity >= 0 AND (status <> 'closed' OR quantity = 0)$c$),
        ('positions', 'positions_asset_class_known', $c$asset_class IN ('equity', 'equity_xstock', 'option', 'crypto', 'event')$c$)
    ) AS t(tbl, name, rule)
    LOOP
        IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = r.name AND conrelid = r.tbl::regclass) THEN
            EXECUTE format('ALTER TABLE %I ADD CONSTRAINT %I CHECK (%s) NOT VALID', r.tbl, r.name, r.rule);
        END IF;
        IF EXISTS (SELECT 1 FROM pg_constraint WHERE conname = r.name AND conrelid = r.tbl::regclass AND NOT convalidated) THEN
            EXECUTE format('SELECT count(*) FROM %I WHERE NOT (%s)', r.tbl, r.rule) INTO bad;
            IF bad = 0 THEN
                EXECUTE format('ALTER TABLE %I VALIDATE CONSTRAINT %I', r.tbl, r.name);
            ELSE
                RAISE WARNING '% old rows of % break the rule %: %', bad, r.tbl, r.name, r.rule;
            END IF;
        END IF;
    END LOOP;
END $$;
