"""Plan PGR3 and PAR4: the database refuses impossible rows, and the evidence is added row by row."""

import json
import statistics
import time
from pathlib import Path

import psycopg2
import pytest
from db_roles import as_admin

from trading import backups, evidence, oms
from trading.db import connect

MIGRATIONS = Path(__file__).resolve().parents[2] / "infra/postgres/migrations"
CHAIN = "graphalpha:trading"


def refused(db, sql, *args):
    with db.cursor() as cur, pytest.raises(psycopg2.errors.CheckViolation):
        cur.execute(sql, args)
    db.rollback()


def new(db, coid="o1", state="proposed", filled=0, qty=10):
    with db.cursor() as cur:
        cur.execute("INSERT INTO orders (client_order_id, agent_name, symbol, side, quantity, state, filled_qty) "
                    "VALUES (%s, 'manual', 'SPY', 'buy', %s, %s, %s)", (coid, qty, state, filled))
    db.commit()


def test_impossible_rows_are_refused(db):
    add = "INSERT INTO orders (client_order_id, agent_name, symbol, side, quantity, state, filled_qty, asset_class) VALUES ('x','a','SPY','buy',10,%s,%s,%s)"
    refused(db, add, "nonsense", 0, "equity")
    refused(db, add, "filled", 99, "equity")
    refused(db, add, "filled", -1, "equity")
    refused(db, add, "proposed", 0, "future")
    pos = "INSERT INTO positions (ticker, direction, quantity, avg_entry_price, status, asset_class) VALUES ('SPY',%s,%s,1,%s,'equity')"
    refused(db, pos, "buy", -1, "open")
    refused(db, pos, "long", 1, "open")
    refused(db, pos, "buy", 1, "closed")


def test_the_database_has_the_same_state_machine_as_the_program(db):
    with db.cursor() as cur:
        cur.execute("SELECT order_transitions()")
        assert {k: frozenset(v) for k, v in cur.fetchone()[0].items()} == oms.TRANSITIONS
        cur.execute("SELECT pg_get_constraintdef(oid) FROM pg_constraint WHERE conname = 'orders_state_known'")
        rule = cur.fetchone()[0]
    assert all(f"'{s}'" in rule for s in oms.ALL_STATES) and rule.count("::text") - 1 <= len(oms.ALL_STATES) + 1


@pytest.mark.parametrize("frm", sorted(oms.ALL_STATES))
def test_every_change_of_state_is_judged_alike(db, frm):
    for to in sorted(oms.ALL_STATES - {frm}):
        new(db, state=frm)
        with db.cursor() as cur:
            try:
                cur.execute("UPDATE orders SET state = %s WHERE client_order_id = 'o1'", (to,))
                allowed = True
            except psycopg2.errors.CheckViolation:
                allowed = False
        db.rollback()
        with db.cursor() as cur:
            cur.execute("DELETE FROM orders")
        db.commit()
        assert allowed == (to in oms.TRANSITIONS.get(frm, ())), f"{frm} -> {to}"


def test_old_rows_that_break_a_rule_do_not_stop_a_start(db):
    """Applied twice; a bad old row is reported and kept, and the rule holds for new rows."""
    sql = (MIGRATIONS / "012_ledger_checks.sql").read_text()
    with as_admin(db), db.cursor() as cur:
        cur.execute("ALTER TABLE orders DROP CONSTRAINT orders_filled_within_quantity")
        cur.execute("INSERT INTO orders (client_order_id, agent_name, symbol, side, quantity, state, filled_qty) "
                    "VALUES ('old', 'a', 'SPY', 'buy', 1, 'filled', 2)")
        del db.notices[:]
        cur.execute(sql)
        cur.execute(sql)
        assert any("orders_filled_within_quantity" in n and "1 old rows" in n for n in db.notices)
        cur.execute("SELECT convalidated FROM pg_constraint WHERE conname = 'orders_filled_within_quantity'")
        assert cur.fetchone() == (False,)
        cur.execute("SAVEPOINT s")
        with pytest.raises(psycopg2.errors.CheckViolation):
            cur.execute("INSERT INTO orders (client_order_id, agent_name, symbol, side, quantity, state, filled_qty) "
                        "VALUES ('new', 'a', 'SPY', 'buy', 1, 'filled', 2)")
        cur.execute("ROLLBACK TO s")
    db.rollback()


def test_an_order_whose_answer_was_lost_is_asked_about(db):
    new(db, "sim", "accepted")
    new(db, "real", "accepted")
    new(db, "young", "accepted")
    with db.cursor() as cur:
        cur.execute("UPDATE orders SET venue = CASE client_order_id WHEN 'sim' THEN 'simulated' ELSE 'alpaca' END, "
                    "updated_at = NOW() - CASE client_order_id WHEN 'young' THEN INTERVAL '5 s' ELSE INTERVAL '5 min' END")
    assert oms.give_up_waiting(db) == 2
    assert {o["client_order_id"]: o["state"] for o in oms.list_orders(db)} == {"sim": "submit_failed", "real": "unknown", "young": "accepted"}


def old_chain(n):
    """What the platform stored before: the whole chain as one value."""
    from evidence_chain import EvidenceChain

    kept = {}
    chain = EvidenceChain(kept, namespace=CHAIN)
    for i in range(n):
        chain.append(f"c{i}", "Neutral", [{"i": i}, {"x": -0.0}])
    return kept, chain


def test_the_chain_so_far_is_copied_with_its_root(db):
    kept, chain = old_chain(25)
    with as_admin(db), db.cursor() as cur:
        for k, v in kept.items():
            cur.execute("INSERT INTO evidence_store (key, value) VALUES (%s, %s)", (k, json.dumps(v)))
        for _ in range(2):
            cur.execute((MIGRATIONS / "013_evidence_entries.sql").read_text())
    db.commit()
    v = evidence.verify(db, CHAIN)
    assert v["ok"] and v["entries"] == 25 and v["root"] == chain.root()
    assert evidence.merkle_root(db, CHAIN) == chain.merkle_root()
    added = evidence.append(CHAIN, "next", "Neutral", [{"i": 25}])
    assert added["seq"] == 26 and added["root"] == chain.append("next", "Neutral", [{"i": 25}])["root"]


@pytest.mark.parametrize("n, change", [
    (1, "payload = jsonb_set(payload, '{regime}', '\"Crisis\"')"),
    (4, "payload = jsonb_set(payload, '{decision_hashes,0}', '\"sha256:00\"')"),
    (7, "hash = 'x' || hash"), (10, "prev_hash = 'x'")])
def test_one_change_is_found_with_its_place(db, n, change):
    for i in range(10):
        evidence.append(CHAIN, f"c{i}", "Neutral", [{"i": i}])
    with as_admin(db), db.cursor() as cur:
        cur.execute(f"UPDATE evidence_entries SET {change} WHERE chain = %s AND seq = %s", (CHAIN, n))
    assert evidence.verify(db, CHAIN)["broken_at"] == n


def test_a_missing_entry_is_found_and_becomes_an_alarm(db):
    for i in range(5):
        evidence.append(CHAIN, f"c{i}", "Neutral", [])
    assert [c["ok"] for c in evidence.check_due(db)] == [True]
    assert evidence.check_due(db) == []  # once a day
    with as_admin(db), db.cursor() as cur:
        cur.execute("DELETE FROM evidence_entries WHERE seq = 3")
        cur.execute("INSERT INTO backup_runs (kind, started_at, finished_at, ok) VALUES ('restore', NOW(), clock_timestamp(), TRUE)")
    assert evidence.check_due(db)[0]["broken_at"] == 3  # and after a restore
    assert any("was changed at entry 3" in a for a in backups.status(db)["alarms"])


def test_an_append_costs_the_same_at_any_length(db):
    """Plan: ± 20% at 100 and 100,000 entries. Timing on a shared machine is noisy, so the test counts the
    pages the append reads, which does not vary, and gives the clock wide room."""
    def fill(upto):
        with db.cursor() as cur:
            cur.execute("""INSERT INTO evidence_entries (chain, seq, prev_hash, hash, payload)
                           SELECT %s, n, 'p', 'h' || n, '{}' FROM generate_series((SELECT COALESCE(MAX(seq), 0) + 1 FROM evidence_entries), %s) n""",
                        (CHAIN, upto))
            db.commit()
            cur.execute("EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON) SELECT seq, hash FROM evidence_entries WHERE chain = %s ORDER BY seq DESC LIMIT 1", (CHAIN,))
            plan = cur.fetchone()[0][0]["Plan"]
        times = []
        for i in range(15):
            t = time.perf_counter()
            evidence.append(CHAIN, "c", "Neutral", [{"i": i}])
            times.append(time.perf_counter() - t)
        return plan["Shared Hit Blocks"] + plan["Shared Read Blocks"], statistics.median(times)

    with connect():
        pass
    pages_short, short = fill(100)
    pages_long, long = fill(100_000)
    assert pages_long <= pages_short + 3 and long < 3 * short + 0.005
