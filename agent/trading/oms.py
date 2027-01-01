"""Order management: idempotent orders, a strict state machine, exactly-once fills.

States
    proposed ─┬─> advisory                       (L0: recorded, never sent)
              ├─> risk_rejected                  (gateway said no)
              ├─> pending_approval ─┬─> accepted (a person approved; re-gated)
              │                     ├─> declined
              │                     ├─> risk_rejected (failed the re-check)
              │                     └─> expired
              └─> accepted ─┬─> submitted ─┬─> partially_filled ─> filled
                            │              ├─> filled
                            │              ├─> cancelled / expired
                            │              └─> broker_rejected
                            ├─> submit_failed (broker refused before acknowledging)
                            └─> unknown       (outcome unclear; reconciliation decides)

A client_order_id is deterministic (`cycle:ticker:n` for agent cycles) and is
sent to the broker, so re-running a cycle cannot submit an order twice.
Fills are keyed by (client_order_id, fill_id) and applied to the ledger in
the same transaction that records them, so each fill moves positions and
cash exactly once.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Any, Dict, Iterable, List, Optional, Tuple

from common import clock, events
from loguru import logger
from psycopg2.errors import LockNotAvailable

from . import journal
from .db import LEDGER, Busy, dict_cursor, jsonb, lock

TRANSITIONS: Dict[str, frozenset] = {
    "proposed": frozenset({"advisory", "risk_rejected", "pending_approval", "accepted"}),
    "pending_approval": frozenset({"accepted", "declined", "risk_rejected", "expired"}),
    "accepted": frozenset({"submitted", "submit_failed", "unknown", "filled", "partially_filled", "broker_rejected"}),
    "submitted": frozenset({"partially_filled", "filled", "cancelled", "expired", "broker_rejected", "unknown"}),
    "partially_filled": frozenset({"partially_filled", "filled", "cancelled", "expired"}),
    "unknown": frozenset({"submitted", "partially_filled", "filled", "cancelled", "expired", "broker_rejected", "submit_failed"}),
}
TERMINAL = frozenset(
    {"advisory", "risk_rejected", "declined", "expired", "filled", "cancelled", "broker_rejected", "submit_failed"}
)
ALL_STATES = frozenset(TRANSITIONS) | TERMINAL
# States that count toward the gateway's order-rate limit.
# States in which an order may still fill: the gateway counts them in every limit.
ON_THE_WAY = ("accepted", "submitted", "partially_filled", "unknown")
RATE_COUNTED = ("accepted", "submitted", "partially_filled", "filled", "unknown", "cancelled", "broker_rejected")

CONTRACT_MULTIPLIER = {"option": 100.0}


class InvalidTransition(RuntimeError):
    pass


def client_order_id(cycle_id: str, ticker: str, n: int) -> str:
    """Deterministic id of the n-th order of a cycle (Alpaca allows 128 chars)."""
    coid = f"{cycle_id}:{ticker}:{n}"
    if len(coid) > 128:
        raise ValueError("client_order_id longer than 128 characters")
    return coid


@dataclass(frozen=True)
class NewOrder:
    client_order_id: str
    agent_name: str
    symbol: str
    side: str
    quantity: float
    asset_class: str = "equity"
    order_type: str = "market"
    limit_price: Optional[float] = None
    venue: str = "alpaca"
    mode: str = "paper"
    cycle_id: Optional[str] = None
    payload: Optional[Dict[str, Any]] = None


def create_order(conn, o: NewOrder) -> Tuple[Dict[str, Any], bool]:
    """Insert in state `proposed`. Returns (row, created); created is False if it already existed."""
    with dict_cursor(conn) as cur:
        cur.execute(
            """INSERT INTO orders (client_order_id, cycle_id, agent_name, symbol, asset_class, side, quantity,
                                   order_type, limit_price, venue, mode, state, payload)
               VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,'proposed',%s)
               ON CONFLICT (client_order_id) DO NOTHING
               RETURNING *""",
            (
                o.client_order_id, o.cycle_id, o.agent_name, o.symbol, o.asset_class, o.side, o.quantity,
                o.order_type, o.limit_price, o.venue, o.mode, jsonb(o.payload or {}),
            ),
        )
        row = cur.fetchone()
        if row is not None:
            cur.execute(
                "INSERT INTO order_events (client_order_id, from_state, to_state) VALUES (%s, NULL, 'proposed')",
                (o.client_order_id,),
            )
            journal.write(conn, row)
            return dict(row), True
    return get_order(conn, o.client_order_id, for_update=True), False


def get_order(conn, coid: str, for_update: bool = False) -> Optional[Dict[str, Any]]:
    with dict_cursor(conn) as cur:
        try:
            cur.execute(
                "SELECT * FROM orders WHERE client_order_id = %s" + (" FOR UPDATE" if for_update else ""),
                (coid,),
            )
        except LockNotAvailable as exc:
            raise Busy(f"order {coid} was being changed by someone else") from exc
        row = cur.fetchone()
    return dict(row) if row else None


def transition(conn, coid: str, to_state: str, detail: Optional[Dict[str, Any]] = None, **fields) -> Dict[str, Any]:
    """Move an order to `to_state` (row-locked); raises InvalidTransition if not allowed."""
    if to_state not in ALL_STATES:
        raise InvalidTransition(f"unknown state {to_state!r}")
    row = get_order(conn, coid, for_update=True)
    if row is None:
        raise InvalidTransition(f"no order {coid}")
    frm = row["state"]
    if to_state not in TRANSITIONS.get(frm, frozenset()):
        raise InvalidTransition(f"{coid}: {frm} -> {to_state} is not allowed")
    allowed = {"broker_order_id", "reason", "filled_qty", "avg_fill_price", "fees"}
    bad = set(fields) - allowed
    if bad:
        raise ValueError(f"cannot set {sorted(bad)} in a transition")
    sets = ", ".join(f"{k} = %s" for k in fields)
    with dict_cursor(conn) as cur:
        cur.execute(
            f"UPDATE orders SET state = %s, updated_at = NOW(){', ' + sets if sets else ''} "
            "WHERE client_order_id = %s RETURNING *",
            (to_state, *fields.values(), coid),
        )
        new = dict(cur.fetchone())
        cur.execute(
            "INSERT INTO order_events (client_order_id, from_state, to_state, detail) VALUES (%s,%s,%s,%s)",
            (coid, frm, to_state, jsonb(detail or {})),
        )
    return new


def move_cash(conn, amount: Decimal, reason: str, *, coid: Optional[str] = None, fill_id: Optional[str] = None,
              by: str = "ledger", flow: Decimal = Decimal(0), state: str = "fill") -> None:
    """Book one cash movement: its own row, and the new balance with net worth. The caller holds the ledger lock."""
    from . import marks

    amount = amount.quantize(Decimal("1e-8"))
    with conn.cursor() as cur:
        cur.execute("INSERT INTO cash_entries (client_order_id, fill_id, amount, reason, created_by) "
                    "VALUES (%s,%s,%s,%s,%s)", (coid, fill_id, amount, reason, by))
        cur.execute("SELECT cash_balance FROM portfolio_state ORDER BY id DESC LIMIT 1")
        row = cur.fetchone()
    marks.write_state(conn, (row[0] if row else Decimal(0)) + amount, state, flow)


def _apply_to_ledger(conn, order: Dict[str, Any], qty: float, price: float, fee: float, fill_id: str) -> None:
    """Move the open position and cash by one fill (signed, supports shorts).

    One booking at a time: the lock comes before the first read, or two fills at the same
    moment would both start from the same balance and one would be lost (plan PGR1)."""
    lock(conn, LEDGER)
    symbol = order["symbol"]
    asset_class = order["asset_class"]
    mult = CONTRACT_MULTIPLIER.get(asset_class, 1.0)
    signed = qty if order["side"] == "buy" else -qty
    with dict_cursor(conn) as cur:
        cur.execute(
            "SELECT id, direction, quantity, avg_entry_price FROM positions "
            "WHERE ticker = %s AND status = 'open' FOR UPDATE",
            (symbol,),
        )
        pos = cur.fetchone()
        if pos is None:
            if signed != 0:
                cur.execute(
                    """INSERT INTO positions (ticker, direction, quantity, avg_entry_price, current_price,
                                              venue, asset_class, status, opened_at, marked_at)
                       VALUES (%s, %s, %s, %s, %s, %s, %s, 'open', NOW(), NOW())""",
                    (symbol, "buy" if signed > 0 else "sell", abs(signed), price, price, order["venue"], asset_class),
                )
        else:
            old = float(pos["quantity"]) * (1 if pos["direction"] == "buy" else -1)
            new = old + signed
            avg = float(pos["avg_entry_price"])
            if abs(new) < 1e-12:
                cur.execute(
                    "UPDATE positions SET status = 'closed', quantity = 0, current_price = %s, closed_at = NOW() "
                    "WHERE id = %s",
                    (price, pos["id"]),
                )
            else:
                if old * new < 0:  # flipped through zero: new position at the fill price
                    avg = price
                elif abs(new) > abs(old):  # added to the position
                    avg = (abs(old) * avg + abs(signed) * price) / abs(new)
                cur.execute(
                    "UPDATE positions SET direction = %s, quantity = %s, avg_entry_price = %s, current_price = %s, "
                    "marked_at = NOW(), doubt_price = NULL, doubt_at = NULL "
                    "WHERE id = %s",
                    ("buy" if new > 0 else "sell", abs(new), avg, price, pos["id"]),
                )
    # Cash moves by the traded value and the fee; net worth is re-marked at the fill price.
    amount = -Decimal(str(signed)) * Decimal(str(price)) * Decimal(str(mult)) - Decimal(str(fee))
    move_cash(conn, amount, "fill", coid=order["client_order_id"], fill_id=fill_id)


def record_fill(
    conn, coid: str, fill_id: str, quantity: float, price: float, fee: float = 0.0,
    *, settlement: bool = False,
) -> Tuple[Dict[str, Any], bool]:
    """Record one fill exactly once and apply it to the ledger.

    Returns (order, applied); applied is False for a duplicate fill_id. Only a
    settlement (an option expiring worthless, an event contract resolving
    against us) may book at a price of 0.
    """
    if not (quantity > 0 and (price > 0 or (settlement and price == 0))):
        raise ValueError("fill quantity must be positive and price positive (0 only for a settlement)")
    order = get_order(conn, coid, for_update=True)
    if order is None:
        raise InvalidTransition(f"no order {coid}")
    with conn.cursor() as cur:
        cur.execute(
            """INSERT INTO fills (client_order_id, fill_id, quantity, price, fee)
               VALUES (%s,%s,%s,%s,%s) ON CONFLICT (client_order_id, fill_id) DO NOTHING RETURNING id""",
            (coid, fill_id, quantity, price, fee),
        )
        if cur.fetchone() is None:
            return order, False
    filled_before = float(order["filled_qty"])
    filled = filled_before + quantity
    total = float(order["quantity"])
    if filled > total * (1 + 1e-9):
        raise InvalidTransition(f"{coid}: fills ({filled}) exceed order quantity ({total})")
    filled = min(filled, total)  # rounding only
    avg_before = float(order["avg_fill_price"] or 0.0)
    avg = (filled_before * avg_before + quantity * price) / filled if filled > 0 else 0.0
    _apply_to_ledger(conn, order, quantity, price, fee, fill_id)
    state = "filled" if filled >= total * (1 - 1e-9) else "partially_filled"
    fees = float(order["fees"]) + fee
    new = transition(
        conn, coid, state, {"fill_id": fill_id, "quantity": quantity, "price": price},
        filled_qty=filled, avg_fill_price=avg, fees=fees,
    )
    return new, True


def record_cumulative_fill(conn, coid: str, cumulative_qty: float, avg_price: float, fee: float = 0.0):
    """Apply a broker's cumulative fill report (e.g. a polled order status).

    The increment since the last report is recorded under fill_id
    `cum:<cumulative_qty>`, so the same report twice is applied once.
    """
    order = get_order(conn, coid, for_update=True)
    if order is None:
        raise InvalidTransition(f"no order {coid}")
    before = float(order["filled_qty"])
    inc = cumulative_qty - before
    if inc <= 1e-12:
        return order, False
    prev_avg = float(order["avg_fill_price"] or 0.0)
    # Price of the increment from the change in the average.
    px = (cumulative_qty * avg_price - before * prev_avg) / inc if before else avg_price
    return record_fill(conn, coid, f"cum:{cumulative_qty:.8f}", inc, px if px > 0 else avg_price, fee)


def book_reported(connect, coid: str, cumulative_qty: float, avg_price: float, fee: float = 0.0,
                  tries: int = 3) -> Optional[Dict[str, Any]]:
    """Book what the broker reported, whole or not at all. If the ledger stays busy the report is
    kept in `pending_fills` for the next cycle: a fill is never dropped, the broker never asked again."""
    for n in range(tries):
        try:
            with connect() as conn:
                return record_cumulative_fill(conn, coid, cumulative_qty, avg_price, fee)[0]
        except Busy as exc:
            logger.warning(f"fill of {coid} not booked yet ({exc}), try {n + 1} of {tries}")
    with connect() as conn, conn.cursor() as cur:
        cur.execute(
            """INSERT INTO pending_fills (client_order_id, cumulative_qty, avg_price, fee, attempts)
               VALUES (%s,%s,%s,%s,%s) ON CONFLICT (client_order_id, cumulative_qty)
               DO UPDATE SET attempts = pending_fills.attempts + EXCLUDED.attempts""",
            (coid, cumulative_qty, avg_price, fee, tries))
    logger.critical(f"fill of {coid} ({cumulative_qty:g} at {avg_price:g}) waits in pending_fills: the ledger is busy")
    return None


def book_pending(connect) -> int:
    """Book the fills that waited. Fill ids make a second booking impossible."""
    with connect() as conn, dict_cursor(conn) as cur:
        cur.execute("SELECT * FROM pending_fills WHERE booked_at IS NULL ORDER BY id")
        rows = cur.fetchall()
    booked = 0
    for r in rows:
        try:
            with connect() as conn:
                record_cumulative_fill(conn, r["client_order_id"], float(r["cumulative_qty"]), float(r["avg_price"]),
                                       float(r["fee"]))
                with conn.cursor() as cur:
                    cur.execute("UPDATE pending_fills SET booked_at = NOW() WHERE id = %s", (r["id"],))
            booked += 1
            waited = clock.now() - r["created_at"].timestamp()
            events.event("fill", client_order_id=r["client_order_id"], filled_qty=float(r["cumulative_qty"]), attempt=r["attempts"],
                         lag_s=waited, duration_ms=waited * 1000)
        except Exception as exc:
            logger.critical(f"waiting fill of {r['client_order_id']} still not booked: {exc}")
            with connect() as conn, conn.cursor() as cur:
                cur.execute("UPDATE pending_fills SET attempts = attempts + 1 WHERE id = %s", (r["id"],))
    return booked


def give_up_waiting(conn, older_than: int = 120) -> int:
    """Orders accepted here whose answer from the broker was never stored (a crash in between). The next
    sync asks the broker; a simulated order never left the platform, so it simply failed."""
    with dict_cursor(conn) as cur:
        cur.execute("""SELECT client_order_id, venue FROM orders WHERE state = 'accepted' AND payload->>'package' IS NULL
                       AND updated_at < NOW() - make_interval(secs => %s) ORDER BY client_order_id""", (older_than,))
        rows = cur.fetchall()
    for r in rows:
        why = "no answer from the broker was stored"
        transition(conn, r["client_order_id"], "submit_failed" if r["venue"] == "simulated" else "unknown", {"reason": why}, reason=why)
    return len(rows)


def on_the_way(conn) -> List[Dict[str, Any]]:
    """Orders that may still fill, with what is left of them."""
    with dict_cursor(conn) as cur:
        cur.execute(
            """SELECT client_order_id, symbol, asset_class, side, quantity - filled_qty AS left_qty, limit_price, payload
               FROM orders WHERE state = ANY(%s) AND quantity > filled_qty ORDER BY client_order_id""",
            (list(ON_THE_WAY),))
        return [dict(r) for r in cur.fetchall()]


def recent_order_times(conn, seconds: int = 60) -> List[float]:
    with conn.cursor() as cur:
        cur.execute(
            "SELECT EXTRACT(EPOCH FROM created_at) FROM orders "
            "WHERE created_at > NOW() - make_interval(secs => %s) AND state = ANY(%s)",
            (seconds, list(RATE_COUNTED)),
        )
        return [float(r[0]) for r in cur.fetchall()]


def list_orders(conn, states: Optional[Iterable[str]] = None, limit: int = 100) -> List[Dict[str, Any]]:
    with dict_cursor(conn) as cur:
        if states:
            cur.execute(
                "SELECT * FROM orders WHERE state = ANY(%s) ORDER BY created_at DESC LIMIT %s",
                (list(states), limit),
            )
        else:
            cur.execute("SELECT * FROM orders ORDER BY created_at DESC LIMIT %s", (limit,))
        return [dict(r) for r in cur.fetchall()]


def order_steps(conn, coid: str) -> List[Dict[str, Any]]:
    """What was done for an order and how long each step took, oldest first (plan OER5): its own events and the ones
    made inside them, such as asking for its quote."""
    with dict_cursor(conn) as cur:
        cur.execute("""WITH own AS (SELECT * FROM system_events WHERE body ->> 'client_order_id' = %s)
                       SELECT at, name, duration_ms, outcome, reason, body FROM own
                       UNION ALL SELECT e.at, e.name, e.duration_ms, e.outcome, e.reason, e.body FROM system_events e
                       WHERE e.parent_id IN (SELECT span_id FROM own) AND e.trace_id IN (SELECT trace_id FROM own)
                         AND e.body ->> 'client_order_id' IS NULL
                       ORDER BY at LIMIT 200""", (coid,))
        return [dict(r) for r in cur.fetchall() if r["name"] != "order"]


def order_history(conn, coid: str) -> Dict[str, Any]:
    with dict_cursor(conn) as cur:
        cur.execute("SELECT * FROM order_events WHERE client_order_id = %s ORDER BY id", (coid,))
        events = [dict(r) for r in cur.fetchall()]
        cur.execute("SELECT * FROM fills WHERE client_order_id = %s ORDER BY id", (coid,))
        fills = [dict(r) for r in cur.fetchall()]
        cur.execute(
            "SELECT id, approved, reason, engine_version, created_at FROM risk_decisions "
            "WHERE client_order_id = %s ORDER BY id",
            (coid,),
        )
        decisions = [dict(r) for r in cur.fetchall()]
    return {"order": get_order(conn, coid), "events": events, "fills": fills, "risk_decisions": decisions}
