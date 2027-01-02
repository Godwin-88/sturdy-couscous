-- Four logins in place of one superuser (plan PAR2). Run by an administrator, before and after the
-- numbered migrations on every start; idempotent, one transaction.
--
--   ga_owner   owns the tables; the migrations run in its name. Nobody can log in with it.
--   ga_app     the API and the agent: read and write, but audit tables only take new rows.
--   ga_read    dashboards: read, without users, keys or connector settings.
--   ga_backup  copies the database and records its runs.
--   ga_test    a test over the past: reads here, writes only in a schema of its own (agent/trading/sandbox.py). Nobody logs in
--              with it; ga_app puts it on.
--
-- Passwords are set by start.sh, never here.
\set ON_ERROR_STOP on
BEGIN;
DO $$
DECLARE r RECORD;
BEGIN
    FOR r IN SELECT * FROM (VALUES ('ga_owner', 'NOLOGIN'), ('ga_test', 'NOLOGIN'), ('ga_app', 'LOGIN'), ('ga_read', 'LOGIN'), ('ga_backup', 'LOGIN REPLICATION')) t(name, opts)
    LOOP
        IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = r.name) THEN
            BEGIN
                EXECUTE format('CREATE ROLE %I %s NOSUPERUSER NOCREATEDB NOCREATEROLE', r.name, r.opts);
            EXCEPTION WHEN duplicate_object OR unique_violation THEN NULL;  -- another database of this server did it just now
            END;
        END IF;
    END LOOP;
    IF NOT pg_has_role('ga_backup', 'pg_read_all_data', 'MEMBER') THEN
        GRANT pg_read_all_data TO ga_backup;
    END IF;
END $$;

-- Everything belongs to ga_owner, also what an older start created as the administrator.
GRANT USAGE, CREATE ON SCHEMA public TO ga_owner;
DO $$
DECLARE r RECORD;
BEGIN
    FOR r IN SELECT c.relname, c.relkind FROM pg_class c WHERE c.relnamespace = 'public'::regnamespace AND c.relkind IN ('r', 'v', 'p', 'm')
             AND c.relowner <> 'ga_owner'::regrole
             AND NOT EXISTS (SELECT 1 FROM pg_depend d WHERE d.objid = c.oid AND d.deptype = 'e') ORDER BY 1
    LOOP
        EXECUTE format('ALTER TABLE public.%I OWNER TO ga_owner', r.relname);   -- its sequences follow
    END LOOP;
    FOR r IN SELECT c.relname FROM pg_class c WHERE c.relnamespace = 'public'::regnamespace AND c.relkind = 'S' AND c.relowner <> 'ga_owner'::regrole
    LOOP
        EXECUTE format('ALTER SEQUENCE public.%I OWNER TO ga_owner', r.relname);
    END LOOP;
    FOR r IN SELECT p.oid::regprocedure AS f FROM pg_proc p WHERE p.pronamespace = 'public'::regnamespace AND p.proowner <> 'ga_owner'::regrole
             AND NOT EXISTS (SELECT 1 FROM pg_depend d WHERE d.objid = p.oid AND d.deptype = 'e')   -- not those of an extension
    LOOP
        EXECUTE format('ALTER FUNCTION %s OWNER TO ga_owner', r.f);
    END LOOP;
END $$;

-- Which statements cost the most (docs/runbook_alarms.md); collected once the server has loaded the library.
DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM pg_available_extensions WHERE name = 'pg_stat_statements') THEN
        CREATE EXTENSION IF NOT EXISTS pg_stat_statements;
    END IF;
END $$;

-- ga_app
GRANT USAGE ON SCHEMA public TO ga_app, ga_read, ga_backup;
REVOKE CREATE ON SCHEMA public FROM PUBLIC;
GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO ga_app;
GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO ga_app;
ALTER DEFAULT PRIVILEGES FOR ROLE ga_owner IN SCHEMA public GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO ga_app;
ALTER DEFAULT PRIVILEGES FOR ROLE ga_owner IN SCHEMA public GRANT USAGE, SELECT ON SEQUENCES TO ga_app;
GRANT EXECUTE ON FUNCTION pg_ls_archive_statusdir() TO ga_app;   -- is the change log archived? (trading/backups.py)

-- The record of what was decided and done: rows are added, never changed. A correction is a new row.
DO $$
DECLARE t TEXT;
BEGIN
    FOREACH t IN ARRAY ARRAY['risk_decisions', 'order_events', 'fills', 'reconciliation_runs', 'evidence_entries', 'evidence_checks',
                             'evidence_store', 'cash_entries', 'trading_control_log', 'connector_log', 'system_events', 'system_event_days', 'yield_curve', 'news_items',
                             'regime_models', 'regime_states', 'iv_surface', 'risk_forecasts', 'risk_results', 'trial_log', 'locked_looks', 'loss_plans', 'decision_steps', 'decision_results',
                             'relative_scores', 'universe_reviews', 'signal_studies', 'model_cards', 'factor_fits', 'agent_runs', 'agent_tests', 'book_days', 'day_states', 'day_results', 'day_notes', 'trade_journal', 'journal_results', 'ideas', 'idea_steps', 'edge_checks', 'premium_results', 'event_forecasts', 'event_results', 'overrides', 'order_estimates', 'consents', 'obligations', 'clearances', 'learned_rules', 'rule_gates', 'rule_days', 'research_proposals', 'team_tests']
    LOOP
        IF to_regclass('public.' || t) IS NOT NULL THEN
            EXECUTE format('REVOKE UPDATE, DELETE, TRUNCATE ON public.%I FROM ga_app', t);
        END IF;
    END LOOP;
END $$;

DO $$
BEGIN
    IF to_regprocedure('public.tidy_system_events()') IS NOT NULL THEN
        REVOKE ALL ON FUNCTION tidy_system_events() FROM PUBLIC;
        GRANT EXECUTE ON FUNCTION tidy_system_events() TO ga_app;
    END IF;
END $$;

-- Prices: a correction closes the old row, so changing is allowed (a trigger limits it) but not deleting.
DO $$
DECLARE t TEXT;
BEGIN
    FOREACH t IN ARRAY ARRAY['price_bars', 'corporate_actions', 'graph_edges']
    LOOP
        IF to_regclass('public.' || t) IS NOT NULL THEN
            EXECUTE format('REVOKE DELETE, TRUNCATE ON public.%I FROM ga_app', t);
        END IF;
    END LOOP;
END $$;

-- ga_read: everything but people and keys. A new table is closed to it until the next start has looked at its name.
DO $$
DECLARE t TEXT;
BEGIN
    FOR t IN SELECT tablename FROM pg_tables WHERE schemaname = 'public'
    LOOP
        IF t ~ '(user|consent|credential|connector|secret|password|token|api_key)' THEN
            EXECUTE format('REVOKE ALL ON public.%I FROM ga_read', t);
        ELSE
            EXECUTE format('GRANT SELECT ON public.%I TO ga_read', t);
        END IF;
    END LOOP;
END $$;

-- ga_test: reads what ga_read does, and may make a schema in this database. ga_app does not inherit any of it.
GRANT USAGE ON SCHEMA public TO ga_test;
DO $$
DECLARE t TEXT;
BEGIN
    EXECUTE format('GRANT CREATE, TEMPORARY ON DATABASE %I TO ga_test', current_database());
    EXECUTE 'GRANT ga_test TO ga_app WITH INHERIT FALSE, SET TRUE';
    FOR t IN SELECT tablename FROM pg_tables WHERE schemaname = 'public'
    LOOP
        IF t ~ '(user|consent|credential|connector|secret|password|token|api_key)' THEN
            EXECUTE format('REVOKE ALL ON public.%I FROM ga_test', t);
        ELSE
            EXECUTE format('GRANT SELECT ON public.%I TO ga_test', t);
        END IF;
    END LOOP;
END $$;

-- ga_backup: a base backup (REPLICATION), a dump (pg_read_all_data), the end of a log file, its own record.
GRANT EXECUTE ON FUNCTION pg_switch_wal() TO ga_backup;
DO $$
BEGIN
    IF to_regclass('public.backup_runs') IS NOT NULL THEN
        GRANT INSERT ON backup_runs TO ga_backup;
        GRANT USAGE ON SEQUENCE backup_runs_id_seq TO ga_backup;
    END IF;
END $$;
COMMIT;
