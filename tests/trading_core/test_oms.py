"""OMS on Postgres: idempotency, the state machine, exactly-once fills, the ledger."""

import pytest

from trading import oms


def new(coid="c1:AAPL:0", side="buy", qty=10.0, symbol="AAPL", asset_class="equity"):
    return oms.NewOrder(coid, "manual", symbol, side, qty, asset_class)


def position(db, symbol="AAPL"):
    with db.cursor() as cur:
        cur.execute("SELECT direction, quantity, avg_entry_price FROM positions WHERE ticker=%s AND status='open'",
                    (symbol,))
        r = cur.fetchone()
    return None if r is None else (r[0], float(r[1]), float(r[2]))


def cash(db):
    with db.cursor() as cur:
        cur.execute("SELECT cash_balance FROM portfolio_state ORDER BY id DESC LIMIT 1")
        return float(cur.fetchone()[0])


def accepted(db, **kw):
    oms.create_order(db, new(**kw))
    return oms.transition(db, kw.get("coid", "c1:AAPL:0"), "accepted")


def test_client_order_id_is_deterministic_and_bounded():
    assert oms.client_order_id("cyc", "AAPL", 2) == "cyc:AAPL:2"
    with pytest.raises(ValueError):
        oms.client_order_id("x" * 130, "AAPL", 0)


def test_create_is_idempotent(db):
    row, created = oms.create_order(db, new())
    assert created and row["state"] == "proposed"
    row2, created2 = oms.create_order(db, new(qty=999))
    assert not created2 and float(row2["quantity"]) == 10  # the original is kept


@pytest.mark.parametrize("path,bad", [
    (["advisory"], "accepted"),
    (["risk_rejected"], "accepted"),
    (["accepted", "submitted", "filled"], "cancelled"),
    (["pending_approval", "declined"], "accepted"),
    ([], "filled"),
])
def test_state_machine_rejects_illegal_moves(db, path, bad):
    oms.create_order(db, new())
    for s in path:
        oms.transition(db, "c1:AAPL:0", s)
    with pytest.raises(oms.InvalidTransition):
        oms.transition(db, "c1:AAPL:0", bad)


def test_every_transition_is_logged(db):
    oms.create_order(db, new())
    oms.transition(db, "c1:AAPL:0", "accepted")
    oms.transition(db, "c1:AAPL:0", "submitted", broker_order_id="b-1")
    h = oms.order_history(db, "c1:AAPL:0")
    assert [(e["from_state"], e["to_state"]) for e in h["events"]] == [
        (None, "proposed"), ("proposed", "accepted"), ("accepted", "submitted")]


def test_fill_applied_exactly_once(db):
    accepted(db)
    oms.transition(db, "c1:AAPL:0", "submitted")
    o, applied = oms.record_fill(db, "c1:AAPL:0", "f1", 4, 100.0, fee=1.0)
    assert applied and o["state"] == "partially_filled"
    o, applied = oms.record_fill(db, "c1:AAPL:0", "f1", 4, 100.0, fee=1.0)  # duplicate report
    assert not applied and float(o["filled_qty"]) == 4
    o, _ = oms.record_fill(db, "c1:AAPL:0", "f2", 6, 110.0)
    assert o["state"] == "filled" and float(o["avg_fill_price"]) == pytest.approx(106.0)
    assert position(db) == ("buy", 10.0, pytest.approx(106.0))
    assert cash(db) == pytest.approx(1_000_000 - 400 - 660 - 1)


def test_overfill_is_refused(db):
    accepted(db)
    with pytest.raises(oms.InvalidTransition):
        oms.record_fill(db, "c1:AAPL:0", "f1", 11, 100.0)


def test_cumulative_reports_are_idempotent(db):
    accepted(db)
    oms.transition(db, "c1:AAPL:0", "submitted")
    oms.record_cumulative_fill(db, "c1:AAPL:0", 4, 100.0)
    oms.record_cumulative_fill(db, "c1:AAPL:0", 4, 100.0)
    o, _ = oms.record_cumulative_fill(db, "c1:AAPL:0", 10, 106.0)
    assert float(o["filled_qty"]) == 10
    fills = oms.order_history(db, "c1:AAPL:0")["fills"]
    assert [float(f["quantity"]) for f in fills] == [4, 6]
    assert float(fills[1]["price"]) == pytest.approx(110.0)  # increment price from the average


def test_ledger_handles_reduce_close_and_flip(db):
    for i, (side, qty, px) in enumerate([("buy", 10, 100.0), ("sell", 4, 120.0), ("sell", 10, 90.0), ("buy", 4, 80.0)]):
        coid = f"c:{i}"
        accepted(db, coid=coid, side=side, qty=qty)
        oms.record_fill(db, coid, "f", qty, px)
        if i == 0:
            assert position(db) == ("buy", 10.0, 100.0)
        if i == 1:
            assert position(db) == ("buy", 6.0, 100.0)  # reducing keeps the average
        if i == 2:
            assert position(db) == ("sell", 4.0, 90.0)  # flipped short at the fill price
    assert position(db) is None  # bought back to flat


def test_option_fill_uses_contract_multiplier(db):
    accepted(db, coid="o:0", symbol="SPY261218C00500000", asset_class="option", qty=2)
    oms.record_fill(db, "o:0", "f", 2, 15.0)
    assert cash(db) == pytest.approx(1_000_000 - 2 * 15 * 100)
