"""Plan PAR2: each program has only the rights it needs. The rest of tests/trading_core runs as ga_app
(conftest), so a right that is missing shows there; here is what each login must not be able to do."""

import psycopg2
import pytest
from psycopg2.extensions import make_dsn

ADD_ONLY = ["risk_decisions", "order_events", "fills", "reconciliation_runs", "evidence_entries", "evidence_checks",
            "evidence_store", "cash_entries", "trading_control_log", "connector_log", "risk_forecasts", "risk_results"]


@pytest.fixture
def login(database_url, db):
    open_ = []

    def as_(role):
        conn = psycopg2.connect(make_dsn(database_url, options=f"-c role={role}"))
        conn.autocommit = True
        open_.append(conn)
        return conn.cursor()

    yield as_
    for c in open_:
        c.close()


def refused(cur, sql):
    with pytest.raises(psycopg2.errors.InsufficientPrivilege):
        cur.execute(sql)


@pytest.mark.parametrize("table", ADD_ONLY)
def test_the_platform_cannot_change_the_record(login, table):
    app = login("ga_app")
    app.execute(f"SELECT count(*) FROM {table}")
    app.execute("SELECT has_table_privilege('ga_app', %s, 'INSERT')", (table,))
    assert app.fetchone()[0]
    app.execute("SELECT column_name FROM information_schema.columns WHERE table_name = %s LIMIT 1", (table,))
    col = app.fetchone()[0]
    for sql in (f"UPDATE {table} SET {col} = {col}", f"DELETE FROM {table}", f"TRUNCATE {table}"):
        refused(app, sql)


def test_the_platform_cannot_change_tables_or_logins(login):
    app = login("ga_app")
    for sql in ("CREATE TABLE x (a INT)", "DROP TABLE orders", "ALTER TABLE fills ADD COLUMN x INT",
                "ALTER TABLE orders DISABLE TRIGGER orders_state_machine", "DROP TRIGGER orders_state_machine ON orders",
                "CREATE ROLE x", "ALTER ROLE ga_app SUPERUSER", "GRANT UPDATE ON fills TO ga_app; UPDATE fills SET price = 1",
                "SELECT pg_read_file('/etc/passwd')", "COPY orders TO PROGRAM 'cat'"):
        refused(app, sql)


def test_no_login_is_an_administrator(login, db):
    with db.cursor() as cur:
        cur.execute("SELECT rolname FROM pg_roles WHERE rolname LIKE 'ga\\_%' AND (rolsuper OR rolcreaterole OR rolcreatedb OR rolbypassrls)")
        assert cur.fetchall() == []
        cur.execute("SELECT rolcanlogin FROM pg_roles WHERE rolname = 'ga_owner'")
        assert cur.fetchone() == (False,)
        cur.execute("SELECT relname FROM pg_class WHERE relnamespace = 'public'::regnamespace AND relkind IN ('r', 'S') AND relowner <> 'ga_owner'::regrole")
        assert cur.fetchall() == []


def test_dashboards_see_no_people_and_no_keys(login, db):
    read = login("ga_read")
    for t in ("orders", "positions", "risk_decisions", "agent_cycle_audit", "backup_runs"):
        read.execute(f"SELECT count(*) FROM {t}")
        refused(read, f"DELETE FROM {t}")
    for t in ("broker_credentials", "users", "user_api_keys", "user_risk_prefs", "connector_settings", "connector_choices", "connector_log"):
        refused(read, f"SELECT * FROM {t}")
    with db.cursor() as cur:  # any table with an encrypted or hashed column, also a future one
        cur.execute("""SELECT DISTINCT table_name FROM information_schema.columns WHERE table_schema = 'public'
                       AND column_name ~ '(encrypted|secret|passphrase|password)'""")
        for (t,) in cur.fetchall():
            refused(read, f"SELECT * FROM {t}")


def test_the_backup_reads_everything_and_changes_nothing(login):
    b = login("ga_backup")
    for t in ("orders", "users", "connector_settings", "risk_decisions"):
        b.execute(f"SELECT count(*) FROM {t}")
        refused(b, f"DELETE FROM {t}")
    b.execute("INSERT INTO backup_runs (kind, started_at, ok) VALUES ('dump', NOW(), TRUE)")
    refused(b, "UPDATE backup_runs SET ok = TRUE")
    refused(b, "UPDATE trading_controls SET kill_switch = FALSE")


def test_a_later_table_is_the_owners_open_to_the_platform_and_closed_to_dashboards(login):
    owner, app, read = login("ga_owner"), login("ga_app"), login("ga_read")
    owner.execute("CREATE TABLE later (id BIGSERIAL PRIMARY KEY)")
    try:
        app.execute("INSERT INTO later DEFAULT VALUES")
        refused(read, "SELECT * FROM later")
    finally:
        owner.execute("DROP TABLE later")
