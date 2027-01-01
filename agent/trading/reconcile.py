"""Ledger-vs-broker reconciliation (Rust comparison), halting on a break.

With `TRADING_HALT_ON_RECON_BREAK=true` (the default) any break trips the
persisted kill switch: new orders stop until a person has looked. A broker that could
not be read gives `unknown` (comparison.py): no break, no kill switch, and no check either.
"""

from __future__ import annotations

import os
from typing import Any, Dict, Iterable, Mapping, Optional

from common import clock

from loguru import logger

from . import comparison, controls, expiry
from .db import dict_cursor, jsonb
from .oms import ON_THE_WAY
from .quant import gateway


def norm_symbol(symbol: str) -> str:
    """Compare crypto pairs across spellings: BTC/USD, BTC-USD and BTCUSD are one symbol."""
    s = str(symbol or "").upper()
    for sep in ("/", "-"):
        if s.endswith(sep + "USD"):
            return s.replace(sep, "")
    return s


def ledger_positions(conn, venue: str = "alpaca") -> Dict[str, float]:
    with dict_cursor(conn) as cur:
        cur.execute(
            "SELECT ticker, direction, quantity FROM positions WHERE status = 'open' AND venue = %s", (venue,)
        )
        out: Dict[str, float] = {}
        for r in cur.fetchall():
            k = norm_symbol(r["ticker"])
            out[k] = out.get(k, 0.0) + float(r["quantity"]) * (1 if r["direction"] == "buy" else -1)
        return out


def broker_positions(raw: Iterable[Mapping[str, Any]]) -> Dict[str, float]:
    out: Dict[str, float] = {}
    for p in raw:
        k = norm_symbol(p["symbol"])
        out[k] = out.get(k, 0.0) + float(p["qty"])
    return out


def halt_on_break() -> bool:
    return os.getenv("TRADING_HALT_ON_RECON_BREAK", "true").strip().lower() in ("1", "true", "yes", "on")


def _store(conn, state: str, venue: str, now: Optional[float], checked: int = 0, breaks=(), halted: bool = False,
           reason: Optional[str] = None) -> None:
    with conn.cursor() as cur:
        cur.execute("""INSERT INTO reconciliation_runs (ok, state, venue, reason, checked, breaks, halted, created_at)
                       VALUES (%s,%s,%s,%s,%s,%s,%s,to_timestamp(%s))""",
                    (state == "ok", state, venue, reason, checked, jsonb(list(breaks)), halted,
                     now if now is not None else clock.now()))


def unknown(conn, venue: str, reason: str, now: Optional[float] = None, awaiting=()) -> Dict[str, Any]:
    """The comparison could not be made. The kill switch stays as it was."""
    _store(conn, "unknown", venue, now, reason=reason[:500])
    return {"ok": False, "state": "unknown", "venue": venue, "reason": reason, "checked": 0, "breaks": [],
            "halted": False, "awaiting_assignment": list(awaiting)}


FILLING = "are still being filled"
FILLING_SECONDS = 300.0   # one cycle; after that the same difference stops trading


def _being_filled(conn, venue: str, breaks, tolerance: float, now: Optional[float]) -> bool:
    """Every difference is a fill that the broker has and the ledger does not have yet: it lies between zero and
    what the open orders in that symbol can still fill. Seen on the first paper sale, which tripped the switch."""
    low: Dict[str, float] = {}
    high: Dict[str, float] = {}
    with conn.cursor() as cur:
        cur.execute("SELECT symbol, side, (quantity - filled_qty)::float8 FROM orders WHERE venue = %s AND state = ANY(%s)",
                    (venue, list(ON_THE_WAY)))
        for symbol, side, left in cur.fetchall():
            k = norm_symbol(symbol)
            if side == "buy":
                high[k] = high.get(k, 0.0) + left
            else:
                low[k] = low.get(k, 0.0) - left
        for b in breaks:
            k, gap = norm_symbol(b["symbol"]), float(b["broker_qty"]) - float(b["ledger_qty"])
            if not low.get(k, 0.0) - tolerance <= gap <= high.get(k, 0.0) + tolerance:
                return False
        cur.execute("""SELECT EXTRACT(EPOCH FROM MIN(created_at))::float8 FROM reconciliation_runs WHERE venue = %s AND state = 'unknown'
                       AND reason LIKE %s AND id > COALESCE((SELECT MAX(id) FROM reconciliation_runs WHERE venue = %s AND state <> 'unknown'), 0)""",
                    (venue, f"%{FILLING}", venue))
        since = cur.fetchone()[0]
    return since is None or 0 <= (now if now is not None else clock.now()) - since < FILLING_SECONDS


def run(conn, broker_raw: Iterable[Mapping[str, Any]], venue: str = "alpaca",
        abs_tolerance: float = 1e-6, rel_tolerance: float = 1e-4, now: Optional[float] = None,
        while_ordering: bool = False) -> Dict[str, Any]:
    """Compare and record. `while_ordering`: called just before an order, when a fill may be known on
    one side only; a difference in such a symbol is then unknown, and the next cycle decides. In a cycle only
    differences that open orders explain by their size are unknown, and for `FILLING_SECONDS` at most."""
    ledger, broker, awaiting = expiry.split_awaiting(conn, ledger_positions(conn, venue),
                                                     broker_positions(broker_raw), clock.now())
    result = gateway.reconcile(ledger, broker, abs_tolerance, rel_tolerance)
    if awaiting:
        logger.warning(f"expired options not settled yet: {[a['symbol'] for a in awaiting]}")
    if while_ordering and not result["ok"]:
        busy = {norm_symbol(s) for s in comparison.moving(conn, venue)} & {norm_symbol(b["symbol"]) for b in result["breaks"]}
        if busy:
            return unknown(conn, venue, f"orders in {', '.join(sorted(busy))} {FILLING}", now, awaiting)
    elif not result["ok"] and _being_filled(conn, venue, result["breaks"], abs_tolerance, now):
        names = ", ".join(sorted(b["symbol"] for b in result["breaks"]))
        return unknown(conn, venue, f"orders in {names} {FILLING}", now, awaiting)
    halted = False
    if not result["ok"] and halt_on_break():
        summary = ", ".join(f"{b['symbol']} {b['kind']} ({b['ledger_qty']:g} vs {b['broker_qty']:g})"
                            for b in result["breaks"][:5])
        controls.trip_kill_switch(conn, f"reconciliation break: {summary}", "reconciliation")
        halted = True
        logger.critical(f"reconciliation break, trading halted: {summary}")
    state = "ok" if result["ok"] else "break"
    _store(conn, state, venue, now, result["checked"], result["breaks"], halted)
    return {**result, "state": state, "venue": venue, "reason": None, "halted": halted, "awaiting_assignment": awaiting}
