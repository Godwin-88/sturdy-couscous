"""Multi-leg option orders (spreads) as packages: one gate decision, one broker
order, one order row and booked fills per leg.

    legs ─> leg rows `<pkg>:leg<i>` (payload.package = pkg) ─> Rust gate on the
         whole package (the spread is charged as one book change) ─> autonomy
         ─> one MLEG order at the broker under client_order_id = pkg
         ─> each leg's fills booked to the ledger from the broker's legs

Before this, legs were checked one at a time against the unchanged book and no
row or fill was recorded, so a filled spread never reached the ledger: delta,
VaR and reconciliation were wrong exactly when the book was most convex.
"""

from __future__ import annotations

from typing import Any, Dict, List, Mapping, Optional

from loguru import logger

from . import controls, gate, oms, option_orders
from .db import Busy, connect, dict_cursor

ACTIVE = ("accepted", "submitted", "partially_filled", "unknown")


def leg_coid(pkg: str, i: int) -> str:
    return f"{pkg}:leg{i}"


def leg_rows(conn, pkg: str) -> List[Dict[str, Any]]:
    with dict_cursor(conn) as cur:
        cur.execute("SELECT * FROM orders WHERE payload->>'package' = %s ORDER BY client_order_id", (pkg,))
        return [dict(r) for r in cur.fetchall()]


def create_legs(conn, pkg: str, agent_name: str, legs: List[Mapping[str, Any]], qty: float, venue: str,
                mode: str, order_type: str, limit_price: Optional[float], meta: Mapping[str, Any]):
    """One order row per leg; quantity = ratio · package quantity. Idempotent on pkg."""
    rows, created_any = [], False
    for i, leg in enumerate(legs):
        ratio = float(leg.get("qty", 1) or 1)
        row, created = oms.create_order(
            conn,
            oms.NewOrder(leg_coid(pkg, i), agent_name, str(leg["symbol"]), str(leg.get("side", "buy")).lower(),
                         ratio * float(qty), "option", order_type, limit_price, venue, mode, None,
                         {**meta, "package": pkg, "leg": i, "ratio": ratio,
                          "position_intent": leg.get("position_intent")}),
        )
        rows.append(row)
        created_any |= created
    return rows, created_any


def book_broker_legs(conn, pkg: str, info: Mapping[str, Any]) -> int:
    """Book each leg's cumulative fill from the broker's view of the package order.

    `info["legs"]` holds {symbol, filled_qty, filled_avg_price, status}; a leg is
    matched by symbol. Returns the number of legs that moved. Package status
    applies to every leg still open.
    """
    by_sym = {str(l.get("symbol")): l for l in info.get("legs") or []}
    moved = 0
    with conn.cursor() as cur:  # all legs before the ledger, always in the same order: no deadlock
        cur.execute("SELECT 1 FROM orders WHERE payload->>'package' = %s ORDER BY client_order_id FOR UPDATE", (pkg,))
    for row in leg_rows(conn, pkg):
        coid = row["client_order_id"]
        if row["state"] not in ACTIVE:
            continue
        b = by_sym.get(row["symbol"])
        if row["state"] == "unknown":
            row = oms.transition(conn, coid, "submitted", {"sync": info.get("status")})
        if b and float(b.get("filled_qty") or 0) > float(row["filled_qty"]) and b.get("filled_avg_price"):
            row, applied = oms.record_cumulative_fill(conn, coid, float(b["filled_qty"]),
                                                      float(b["filled_avg_price"]))
            moved += int(applied)
        end = {"canceled": "cancelled", "expired": "expired", "rejected": "broker_rejected"}.get(
            str(info.get("status")))
        if end and row["state"] in ("submitted", "partially_filled"):
            oms.transition(conn, coid, end, {"sync": info.get("status")})
            moved += 1
    return moved


def _follow(ex, client, pkg, symbol, side, qty, position_intent, order_class, legs, prices) -> None:
    from .executor import background

    async def send(cid, price, left):
        return await client._submit_option(symbol, int(round(left)), side, position_intent or "buy_to_open", "limit",
                                           price, order_class, legs, client_order_id=cid)

    def close(conn, why):
        for r in leg_rows(conn, pkg):
            if r["state"] in ("submitted", "partially_filled"):
                oms.transition(conn, r["client_order_id"], "cancelled", {"reason": why}, reason=why)

    background(option_orders.work(ex.connect, client, pkg, lambda conn: leg_rows(conn, pkg), prices, float(qty),
                                  send, lambda conn, info: book_broker_legs(conn, pkg, info), close))


async def place(ex, client, *, agent_name: str, pkg: str, symbol: str, side: str, qty: float,
                order_type: str, limit_price: Optional[float], position_intent: Optional[str],
                order_class: str, legs: List[Mapping[str, Any]], thesis: Optional[str] = None,
                meta: Optional[Mapping[str, Any]] = None) -> Dict[str, Any]:
    """Gate, record and send one package. Returns {state, reason, legs, broker}."""
    from . import thesis as claims
    from .executor import OrderIntent
    from .live import LiveTradingNotAllowed

    if order_type == "limit" and not limit_price:
        return {"state": "invalid", "reason": "a limit order needs a price"}
    intents = [OrderIntent(agent_name, str(l["symbol"]), str(l.get("side", "buy")).lower(),
                           float(l.get("qty", 1) or 1) * float(qty), "option", "market", None,
                           client_order_id=leg_coid(pkg, i), meta=dict(meta or {}), thesis=thesis) for i, l in enumerate(legs)]
    bad = [f"leg {i}: {'; '.join(p)}" for i, it in enumerate(intents) if (p := it.problems())]
    if bad:
        return {"state": "invalid", "reason": " | ".join(bad)}
    broker = ex.broker_for("alpaca", "option")
    with connect() as conn:
        rows, created = create_legs(conn, pkg, agent_name, legs, qty, "alpaca", ex.mode, order_type,
                                    limit_price, {**(meta or {}), "order_class": order_class, "thesis": thesis})
    if not created:
        return {"state": rows[0]["state"], "reason": "duplicate package id", "legs": rows}
    venue = await ex.compared(broker)
    need_quotes = await ex.quotes_for(intents, broker)
    with connect() as conn:  # one short transaction under the gate's lock (see Executor.submit)
        prices = []
        if order_type == "market":  # never sent as one: the package rests at its net midpoint first
            prices = option_orders.package_ladder(legs, need_quotes)
            if prices:
                order_type, limit_price = "limit", prices[0]
                rows = [option_orders.set_price(conn, r["client_order_id"], 0, prices) for r in rows]
        proposals = [it.proposal() for it in intents]
        d = gate.check(conn, proposals[0], need_quotes, client_order_id=pkg, legs=proposals[1:], now=ex.clock(),
                       loaded=True, venue=venue)
        why = d.reason if not d.approved else claims.refused(conn, thesis, d, pkg, intents, need_quotes, ex.clock())
        if why:
            for r in rows:
                oms.transition(conn, r["client_order_id"], "risk_rejected", {"reason": why}, reason=why)
            conn.commit()
            return {"state": "risk_rejected", "reason": why}
        auto = controls.get_autonomy(conn, agent_name)
        if auto.level == 0 or (auto.level == 1) or (
            auto.level == 2 and not d.risk_reducing and (d.order_notional or 0) > (auto.max_auto_notional or 0)
        ):
            # The approval queue holds single orders; a package waiting there could be
            # approved leg by leg. Until it can hold packages, refuse instead of queueing.
            why = (f"agent {agent_name} is L0 (advisory)" if auto.level == 0 else
                   f"L{auto.level}: a multi-leg order needs approval, which the queue cannot hold yet")
            state = "advisory" if auto.level == 0 else "risk_rejected"
            for r in rows:
                oms.transition(conn, r["client_order_id"], state, {"reason": why}, reason=why)
            conn.commit()
            return {"state": state, "reason": why}
        for r in rows:
            oms.transition(conn, r["client_order_id"], "accepted", {"package": pkg})
    try:
        res = await client._submit_option(symbol, int(qty), side, position_intent or "buy_to_open", order_type,
                                          limit_price, order_class, legs, client_order_id=pkg)
    except LiveTradingNotAllowed as exc:
        res = None
        err, state = str(exc), "submit_failed"
    except Exception as exc:  # state at the broker is unknown: leave it to the sync
        res = None
        err, state = f"broker error: {exc}", "unknown"
    with connect() as conn:
        if res is None or res.status == "error":
            if res is not None:
                err = str(res.raw.get("error", "broker error"))
                state = "unknown" if res.raw.get("unclear") or "client_order_id" in err and "unique" in err.lower() else "submit_failed"
            for r in leg_rows(conn, pkg):
                if r["state"] == "accepted":
                    oms.transition(conn, r["client_order_id"], state, {"reason": err}, reason=err)
            return {"state": state, "reason": err}
        raw = res.raw or {}
        info = {"status": res.status, "legs": [
            {"symbol": l.get("symbol"), "filled_qty": l.get("filled_qty"),
             "filled_avg_price": l.get("filled_avg_price"), "status": l.get("status")}
            for l in (raw.get("legs") or []) if isinstance(l, Mapping)]}
        for r in leg_rows(conn, pkg):
            if r["state"] == "accepted":
                oms.transition(conn, r["client_order_id"], "submitted", {"broker": "alpaca"},
                               broker_order_id=f"{res.order_id}:leg{r['payload'].get('leg')}" if res.order_id else None)
    try:
        with connect() as conn:
            book_broker_legs(conn, pkg, info)
    except Busy as exc:  # the broker keeps reporting the fill: the next sync books it
        logger.warning(f"package {pkg}: fills not booked yet: {exc}")
    with connect() as conn:
        rows = leg_rows(conn, pkg)
    if prices and any(r["state"] in ("submitted", "partially_filled") for r in rows):
        _follow(ex, client, pkg, symbol, side, qty, position_intent, order_class, legs, prices)
    logger.info(f"package {pkg}: {len(rows)} legs gated as one, broker status {res.status}")
    return {"state": "submitted", "reason": None, "legs": rows, "broker": res}
