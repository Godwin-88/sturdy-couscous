"""A ledger of its own for a test over the past (plan HMR1).

The same code must run, so the same tables must be there: a schema with empty copies of everything a cycle writes, in
front of `public` on the search path. What is not copied is read from `public` and cannot be written: the process works as
`ga_test`, which may only read there. `now()` inside the schema is the day of the test."""

from __future__ import annotations

import re
import secrets
from contextlib import contextmanager
from datetime import datetime, timezone
from typing import Any, Dict, Iterable, Iterator, Mapping

from common import clock, db
from psycopg2 import sql

from .db import jsonb

ROLE = "ga_test"
# Everything a cycle writes. A table that is missing here is not silently written in `public`: the role refuses it.
OWN = ("orders", "order_events", "order_approvals", "fills", "pending_fills", "positions", "position_marks", "portfolio_state", "cash_entries",
       "risk_decisions", "risk_config", "owner_settings", "trading_controls", "trading_control_log", "agent_config", "reconciliation_runs",
       "signal_outcomes", "strategy_status", "strategy_promotions", "risk_forecasts", "risk_results", "risk_cases", "evidence_entries",
       "universes", "universe_members", "loss_plans", "decision_steps", "trade_journal")


def name() -> str:
    return f"bt_{secrets.token_hex(6)}"


def prepare(schema: str):
    """What every connection of the process does first (`common.db.sandbox`)."""
    if not re.fullmatch(r"bt_[0-9a-f]{12}", schema):
        raise ValueError("not the schema of a test")

    def run(conn) -> None:
        with conn.cursor() as cur:
            cur.execute(f"SET ROLE {ROLE}; SET search_path = {schema}, pg_catalog, public; SET synchronous_commit = off; SELECT set_config('ga.clock', %s, FALSE)",
                        (repr(clock.now()),))
    return run


def _copy(cur, schema: str) -> None:
    for t in OWN:
        cur.execute(sql.SQL("CREATE UNLOGGED TABLE {0} (LIKE public.{1} INCLUDING ALL)").format(sql.Identifier(schema, t), sql.Identifier(t)))
    # Numbers and times of its own: LIKE copies a default as it is, with the sequence and the clock of `public`.
    cur.execute("""SELECT c.relname, a.attname, pg_get_expr(d.adbin, d.adrelid) FROM pg_attrdef d JOIN pg_class c ON c.oid = d.adrelid
                   JOIN pg_attribute a ON a.attrelid = d.adrelid AND a.attnum = d.adnum
                   WHERE c.relnamespace = %s::regnamespace AND a.attgenerated = ''""", (schema,))
    for table, column, default in cur.fetchall():
        target = sql.SQL("ALTER TABLE {} ALTER COLUMN {} SET DEFAULT ").format(sql.Identifier(schema, table), sql.Identifier(column))
        if "nextval(" in default:
            seq = sql.Identifier(schema, f"{table}_{column}_s")
            cur.execute(sql.SQL("CREATE SEQUENCE {} OWNED BY {}").format(seq, sql.Identifier(schema, table, column)))
            cur.execute(target + sql.SQL("nextval({}::regclass)").format(sql.Literal(f"{schema}.{table}_{column}_s")))
        elif re.search(r"\bnow\(\)|CURRENT_TIMESTAMP", default):
            cur.execute(target + sql.SQL("{}.now()").format(sql.Identifier(schema)))
    cur.execute("""SELECT pg_get_triggerdef(t.oid), c.relname FROM pg_trigger t JOIN pg_class c ON c.oid = t.tgrelid
                   WHERE c.relnamespace = 'public'::regnamespace AND c.relname = ANY(%s) AND NOT t.tgisinternal""", (list(OWN),))
    for definition, table in cur.fetchall():
        cur.execute(definition.replace(f" ON public.{table} ", f" ON {schema}.{table} "))
    cur.execute("""SELECT c.relname, k.conname, pg_get_constraintdef(k.oid), f.relname FROM pg_constraint k JOIN pg_class c ON c.oid = k.conrelid
                   JOIN pg_class f ON f.oid = k.confrelid
                   WHERE k.contype = 'f' AND c.relnamespace = 'public'::regnamespace AND c.relname = ANY(%s) AND f.relname = ANY(%s)""", (list(OWN), list(OWN)))
    for table, constraint, definition, other in cur.fetchall():
        cur.execute(sql.SQL("ALTER TABLE {} ADD CONSTRAINT {} ").format(sql.Identifier(schema, table), sql.Identifier(constraint))
                    + sql.SQL(re.sub(rf"REFERENCES (public\.)?{other}\b", f"REFERENCES {schema}.{other}", definition)))


@contextmanager
def ledger(capital: float, names: Iterable[str], limits: Mapping[str, Any], settings: Mapping[str, Any], agent: str = "orchestrator") -> Iterator[str]:
    """Create the schema with its starting state, put this process into it, and remove it at the end, whatever happened."""
    from . import prices, register

    schema, at = name(), datetime.fromtimestamp(clock.now(), tz=timezone.utc)
    with db.outside(), db.connect(60) as conn, conn.cursor() as cur:
        cur.execute(f"SET LOCAL ROLE {ROLE}; SET LOCAL search_path = public; CREATE SCHEMA {schema}")
        cur.execute(f"CREATE FUNCTION {schema}.now() RETURNS timestamptz LANGUAGE sql STABLE AS $$ SELECT to_timestamp(current_setting('ga.clock')::float8) $$")
        _copy(cur, schema)
        cur.execute("SELECT attname FROM pg_attribute WHERE attrelid = 'public.assets'::regclass AND attnum > 0 AND NOT attisdropped ORDER BY attnum")
        columns = [r[0] for r in cur.fetchall()]
        # The register is today's: a name that was later renamed or taken off the market is not in it (said on the page).
        cur.execute(f"CREATE VIEW {schema}.assets AS SELECT " + ", ".join(
            f"{schema}.now() AS {c}" if c in ("updated_at", "profile_at") else f'"{c}"' for c in columns) + " FROM public.assets")
        cur.execute(f"SET LOCAL search_path = {schema}, pg_catalog, public; SELECT set_config('ga.clock', %s, TRUE)", (repr(clock.now()),))
        cur.execute("INSERT INTO portfolio_state (cash_balance, nav, reason, updated_at) VALUES (%s, %s, 'flow', %s)", (capital, capital, at))
        cur.execute("INSERT INTO cash_entries (amount, reason, created_at) VALUES (%s, 'opening', %s)", (capital, at))
        cur.execute("INSERT INTO trading_controls (id, kill_switch, changed_by) VALUES (1, FALSE, 'test')")
        cur.execute("INSERT INTO risk_config (name, limits, changed_by) VALUES ('default', %s, 'test')", (jsonb(dict(limits)),))
        cur.execute("INSERT INTO agent_config (agent_name, autonomy_level, changed_by) VALUES (%s, 3, 'test')", (agent,))
        for k, v in settings.items():
            cur.execute("INSERT INTO owner_settings (name, value, reason, changed_by) VALUES (%s, %s, 'as on the platform', 'test')", (k, jsonb(v)))
        cur.execute("INSERT INTO universes (name) VALUES (%s) RETURNING id", (register.AGENT,))
        uid = cur.fetchone()[0]
        for s in sorted({prices.canonical(n) for n in names}):
            cur.execute("INSERT INTO universe_members (universe_id, symbol, from_date, changed_by) VALUES (%s, %s, '1990-01-01', 'test')", (uid, s))
    db.sandbox(prepare(schema))
    try:
        yield schema
    finally:
        db.sandbox(None)
        drop(schema)


def drop(schema: str) -> None:
    prepare(schema)                 # refuses any other name
    with db.outside(), db.connect(60) as conn, conn.cursor() as cur:
        cur.execute(f"SET LOCAL ROLE {ROLE}; SET LOCAL client_min_messages = warning; DROP SCHEMA IF EXISTS {schema} CASCADE")


def left_over(keep: Iterable[str] = ()) -> int:
    """Remove the schemas of tests whose process died. Returns how many."""
    with db.outside(), db.connect() as conn, conn.cursor() as cur:
        cur.execute("SELECT nspname FROM pg_namespace WHERE nspname ~ '^bt_[0-9a-f]{12}$' AND nspowner = (SELECT oid FROM pg_roles WHERE rolname = %s)", (ROLE,))
        old = [r[0] for r in cur.fetchall() if r[0] not in set(keep)]
    for s in old:
        drop(s)
    return len(old)


def owner_state() -> Dict[str, Any]:
    """The platform's own limits and decisions, which a test starts from."""
    from . import controls

    with db.connect() as conn:
        return {"limits": controls.get_limit_overrides(conn), "settings": {k: v["value"] for k, v in controls.get_settings(conn).items() if v["changed_at"]}}
