-- Invented records in the form of real ones, for scripts/rehearse_migrations.sh.
INSERT INTO orders (client_order_id, agent_name, symbol, side, quantity, state, filled_qty, venue)
SELECT 'sample-' || n, 'manual', (ARRAY['SPY', 'QQQ', 'GLD'])[1 + n % 3], CASE n % 2 WHEN 0 THEN 'buy' ELSE 'sell' END, 10 + n,
       (ARRAY['risk_rejected', 'filled', 'cancelled', 'pending_approval', 'submitted'])[1 + n % 5], CASE n % 5 WHEN 1 THEN 10 + n ELSE 0 END, 'simulated'
FROM generate_series(1, 200) n;
INSERT INTO risk_decisions (client_order_id, approved, reason, engine_version, request, decision)
SELECT 'sample-' || n, n % 5 <> 0, 'sample', '0.2.0', jsonb_build_object('n', n, 'price', 100.25 + n), jsonb_build_object('approved', n % 5 <> 0)
FROM generate_series(1, 200) n;
INSERT INTO positions (ticker, direction, quantity, avg_entry_price, status, asset_class)
VALUES ('SPY', 'buy', 11, 500.5, 'open', 'equity'), ('GLD', 'buy', 0, 200, 'closed', 'equity');
