"""Position changes that happen outside the OMS, booked through it.

`adopt`: positions the broker holds that the ledger does not know (first
connection, a crash between broker fill and booking, a manual trade at the
broker). Each reconciliation break chosen is booked as a filled order of the
difference at the broker's average entry price, as a securities transfer:
the position arrives with its value, so cash does not move. Afterwards the
ledger agrees with the broker and reconciliation is clean.

`settle`: an option expiring or an event contract resolving. The whole open
position closes at the settlement price (0 or the payoff; 0 is allowed here
only), so cash and NAV move as they did at the venue.

Both are admin actions: every booking is an order row with order_events,
an `external` payload naming who did it and why, and an EvidenceChain entry.
"""

from __future__ import annotations

import math
from decimal import Decimal
from typing import Any, Dict, Iterable, List, Mapping, Optional

from common import clock

from loguru import logger

from . import gate, oms, reconcile
from .db import LEDGER, dict_cursor, lock
from .live import trading_mode
from .quant import gateway


def _asset_class(symbol: str) -> str:
    s = str(symbol).upper()
    if s.startswith("EC:"):
        return "event"
    if "/" in s or s.endswith("USD") and len(s) <= 8:
        return "crypto"
    if gate._looks_like_option(s):
        return "option"
    return "equity"


def _evidence(kind: str, payload: Dict[str, Any]) -> None:
    from .executor import evidence_chain_recorder

    evidence_chain_recorder(kind, payload)


def _book(conn, coid: str, who: str, kind: str, symbol: str, side: str, qty: float, price: float,
          asset_class: str, venue: str, extra: Mapping[str, Any], settlement: bool = False) -> Dict[str, Any]:
    row, created = oms.create_order(
        conn, oms.NewOrder(coid, f"{kind}:{who}", symbol, side, qty, asset_class, "market", None, venue,
                           trading_mode(), None, {"external": kind, "by": who, **extra}))
    if not created:
        raise oms.InvalidTransition(f"{coid} already booked")
    oms.transition(conn, coid, "accepted", {"external": kind, "by": who})
    row, _ = oms.record_fill(conn, coid, f"{kind}-1", qty, price, settlement=settlement)
    return row


def adopt(conn, broker_raw: Iterable[Mapping[str, Any]], who: str, venue: str = "alpaca",
          symbols: Optional[Iterable[str]] = None, dry_run: bool = False) -> Dict[str, Any]:
    """Book the broker-vs-ledger difference for the chosen breaks (all if `symbols` is None)."""
    if not dry_run:
        lock(conn, LEDGER)  # before the first read: the difference must still be true when it is booked
    raw = list(broker_raw)
    by_norm = {reconcile.norm_symbol(p["symbol"]): p for p in raw}
    result = gateway.reconcile(reconcile.ledger_positions(conn, venue), reconcile.broker_positions(raw),
                               1e-6, 1e-4)
    want = {reconcile.norm_symbol(s) for s in symbols} if symbols is not None else None
    plan: List[Dict[str, Any]] = []
    for b in result["breaks"]:
        sym = b["symbol"]
        if want is not None and sym not in want:
            continue
        diff = float(b["broker_qty"]) - float(b["ledger_qty"])
        src = by_norm.get(sym)
        price = float((src or {}).get("avg_entry_price") or 0)
        item = {"symbol": (src or {}).get("symbol", sym), "ledger_qty": b["ledger_qty"],
                "broker_qty": b["broker_qty"], "book_qty": diff, "price": price}
        if src is None:
            item["skipped"] = "broker has no position: close it in the ledger with settle, not adopt"
        elif not price > 0:
            item["skipped"] = "broker reports no average entry price"
        plan.append(item)
    if dry_run:
        return {"dry_run": True, "plan": plan}
    stamp = int(clock.now() * 1000)
    for item in plan:
        if "skipped" in item or item["book_qty"] == 0:
            continue
        sym, diff = item["symbol"], item["book_qty"]
        ac = _asset_class(sym)
        coid = f"adopt:{reconcile.norm_symbol(sym)}:{stamp}"
        _book(conn, coid, who, "adopt", sym, "buy" if diff > 0 else "sell", abs(diff), item["price"], ac,
              venue, {"ledger_qty": item["ledger_qty"], "broker_qty": item["broker_qty"]})
        # A transfer, not a trade: put back the cash the fill moved, so NAV rises by the position's value.
        mult = oms.CONTRACT_MULTIPLIER.get(ac, 1.0)
        back = Decimal(str(diff)) * Decimal(str(item["price"])) * Decimal(str(mult))
        oms.move_cash(conn, back, "transfer", coid=coid, fill_id="adopt-1", by=who, flow=back, state="flow")
        item["client_order_id"] = coid
        _evidence("position_adopted", {"client_order_id": coid, "by": who, **item})
        logger.warning(f"adopted {diff:+g} {sym} at {item['price']} ({who})")
    after = gateway.reconcile(reconcile.ledger_positions(conn, venue), reconcile.broker_positions(raw),
                              1e-6, 1e-4)
    return {"dry_run": False, "plan": plan, "reconciled": after["ok"], "remaining_breaks": after["breaks"]}


def settle(conn, symbol: str, price: float, who: str, reason: str) -> Dict[str, Any]:
    """Close the whole open position in `symbol` at its settlement price (≥ 0)."""
    if not (isinstance(price, (int, float)) and price >= 0 and price == price and price != float("inf")):
        raise ValueError("settlement price must be a finite number >= 0")
    ac = _asset_class(symbol)
    if ac == "event" and price not in (0, 1):
        raise ValueError("an event contract settles at 0 or 1")
    if not str(reason or "").strip():
        raise ValueError("a settlement needs a reason (expiry, resolution, assignment, ...)")
    lock(conn, LEDGER)
    with dict_cursor(conn) as cur:
        cur.execute("SELECT direction, quantity, venue, asset_class FROM positions "
                    "WHERE ticker = %s AND status = 'open'", (symbol,))
        pos = cur.fetchone()
    if pos is None:
        raise KeyError(symbol)
    qty = float(pos["quantity"])
    side = "sell" if pos["direction"] == "buy" else "buy"
    coid = f"settle:{symbol}:{int(clock.now() * 1000)}"
    row = _book(conn, coid, who, "settle", symbol, side, qty, float(price), pos["asset_class"] or ac,
                pos["venue"] or "alpaca", {"reason": reason, "settlement_price": float(price)},
                settlement=True)
    _evidence("position_settled", {"client_order_id": coid, "by": who, "symbol": symbol, "price": price,
                                   "quantity": qty, "reason": reason})
    return {"client_order_id": coid, "symbol": symbol, "closed_qty": qty, "price": float(price),
            "state": row["state"]}


def move_capital(conn, amount: float, who: str, reason: str) -> Dict[str, Any]:
    """Money put in (> 0) or taken out (< 0). Not a profit or a loss: the high-water mark and
    the day's start move with it."""
    if not (isinstance(amount, (int, float)) and math.isfinite(amount) and amount != 0):
        raise ValueError("the amount must be a finite number other than 0")
    if not str(reason or "").strip():
        raise ValueError("a deposit or withdrawal needs a reason")
    lock(conn, LEDGER)
    from . import marks

    if marks.cash(conn) + amount < 0:
        raise ValueError("the withdrawal is larger than the cash balance")
    d = Decimal(str(amount))
    oms.move_cash(conn, d, "deposit" if amount > 0 else "withdrawal", by=f"{who}: {reason}"[:200], flow=d, state="flow")
    out = {"amount": amount, "cash": marks.cash(conn), "by": who, "reason": reason}
    _evidence("capital_moved", out)
    return out
