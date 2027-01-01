"""Options are never bought or sold at the market (plan TDR7).

An option order without a price becomes a limit at the midpoint, then moves to the far
side of the quote in 4 steps over 2 minutes, then is cancelled and the person is asked.
The gate prices the order at the far side, so no step costs more than what it approved.

Each step cancels the resting order, waits for its final fill, and sends the remainder
as a new broker order `<id>~<k>`. The order's fill is the sum over its attempts, so a
fill that lands during a step is neither lost nor counted twice. If this process stops,
the last limit order simply rests until the close and the normal sync books it.
"""

from __future__ import annotations

import asyncio
import math
from typing import Any, Awaitable, Callable, Dict, List, Mapping, Optional, Sequence

from loguru import logger

from . import controls
from .db import jsonb

STEPS = 4
STEP_SECONDS = 30.0
GONE = ("canceled", "expired", "rejected", "filled")


def tick(price: float) -> float:
    return 0.01 if abs(price) < 3 else 0.05


def ladder(bid: float, ask: float, side: str) -> List[float]:
    """Midpoint to far side in STEPS equal moves, on the option price grid, never past the far side."""
    if not (math.isfinite(bid) and math.isfinite(ask) and 0 < bid <= ask):
        return []
    mid, far = (bid + ask) / 2, ask if side == "buy" else bid
    out: List[float] = []
    for i in range(STEPS + 1):
        p = mid + (far - mid) * i / STEPS
        t = tick(p)
        # Rounded towards our own side; the last step is the quote itself.
        p = far if i == STEPS else (math.floor(p / t + 1e-9) if side == "buy" else math.ceil(p / t - 1e-9)) * t
        p = round(p, 2)
        if p > 0 and (not out or p != out[-1]):
            out.append(p)
    return out


def package_ladder(legs: Sequence[Mapping[str, Any]], quotes: Mapping[str, Any]) -> List[float]:
    """Net prices for one package: positive is paid, negative is received (Alpaca's sign)."""
    mid = far = 0.0
    for l in legs:
        q = quotes.get(str(l["symbol"]))
        if q is None or not (0 < q.bid <= q.ask):
            return []
        sign = 1 if str(l.get("side", "buy")).lower() == "buy" else -1
        ratio = float(l.get("qty", 1) or 1)
        mid += sign * ratio * (q.bid + q.ask) / 2
        far += sign * ratio * (q.ask if sign > 0 else q.bid)
    out: List[float] = []
    for i in range(STEPS + 1):
        p = round(math.floor((mid + (far - mid) * i / STEPS) * 100 + 1e-6) / 100, 2)
        if p != 0 and (not out or p != out[-1]):
            out.append(p)
    return out


def attempt_id(coid: str, k: int) -> str:
    return coid if k == 0 else f"{coid}~{k}"


def set_price(conn, coid: str, price: float, prices: Sequence[float]) -> Dict[str, Any]:
    """Turn a recorded market order into the first limit of its ladder."""
    from . import oms

    with conn.cursor() as cur:
        cur.execute("UPDATE orders SET order_type = 'limit', limit_price = %s, payload = payload || %s "
                    "WHERE client_order_id = %s AND state IN ('proposed', 'pending_approval')",
                    (price if price > 0 else None, jsonb({"ladder": list(prices), "attempts": 1}), coid))
    return oms.get_order(conn, coid)


async def combined(client, coid: str, attempts: int) -> Optional[Dict[str, Any]]:
    """The broker's view over all attempts: summed fills, average price, last known status."""
    infos = [i for k in range(max(1, attempts))
             if (i := await client.get_order_by_client_id(attempt_id(coid, k))) is not None]
    if len(infos) < 2:
        return infos[0] if infos else None

    def total(rows: Sequence[Mapping[str, Any]]) -> Dict[str, Any]:
        q = sum(float(r.get("filled_qty") or 0) for r in rows)
        v = sum(float(r.get("filled_qty") or 0) * float(r.get("filled_avg_price") or 0) for r in rows)
        return {"filled_qty": q, "filled_avg_price": v / q if q else None}

    by_leg: Dict[str, List[Mapping[str, Any]]] = {}
    for i in infos:
        for l in i.get("legs") or []:
            by_leg.setdefault(str(l["symbol"]), []).append(l)
    return {**infos[-1], **total(infos), "legs": [{"symbol": s, **total(r)} for s, r in by_leg.items()]}


async def work(
    connect,
    client,
    coid: str,
    rows: Callable[[Any], List[Dict[str, Any]]],
    prices: Sequence[float],
    quantity: float,
    send: Callable[[str, float, float], Awaitable[Any]],
    book: Callable[[Any, Mapping[str, Any]], Any],
    close: Callable[[Any, str], Any],
    step_seconds: float = STEP_SECONDS,
    sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
) -> str:
    """Move one resting option order (or package) along its prices. Returns how it ended."""
    def remember(n: int) -> None:
        with connect() as conn, conn.cursor() as cur:
            for r in rows(conn):
                cur.execute("UPDATE orders SET payload = payload || %s WHERE client_order_id = %s",
                            (jsonb({"attempts": n}), r["client_order_id"]))

    from . import steps
    seen, units = steps.OrderSteps(coid, prices, quantity, connect), 0.0
    seen.note(rows, units, 0)
    try:
        for k in range(1, len(prices) + 1):
            await sleep(step_seconds)
            info = await combined(client, coid, k)
            if info is None:
                return "unknown"
            if info["status"] not in GONE:
                await client.cancel_by_client_id(attempt_id(coid, k - 1))
                for _ in range(10):  # the fill is final only once the broker says so
                    info = await combined(client, coid, k)
                    if info and info["status"] in GONE:
                        break
                    await sleep(1.0)
                else:
                    return "unknown"
            left = quantity - float(info["filled_qty"] or 0)
            with connect() as conn:
                if float(info["filled_qty"] or 0) > 0:
                    book(conn, {**info, "status": "filled" if left <= 1e-9 else "partially_filled"})
                halted = controls.get_kill_switch(conn).on
            units = float(info["filled_qty"] or 0)
            seen.note(rows, units, None if left <= 1e-9 or halted or k == len(prices) else k)
            if left <= 1e-9:
                return "filled"
            if halted or k == len(prices):
                why = ("trading is halted" if halted else
                       f"not filled at {prices[-1]:g}, the far side of the quote: check the price and send it again")
                with connect() as conn:
                    close(conn, why)
                logger.warning(f"option order {coid}: {why}")
                return "stopped"
            remember(k + 1)
            res = await send(attempt_id(coid, k), prices[k], left)
            if getattr(res, "status", None) == "error" and res.raw.get("unclear"):
                raise ConnectionError(res.raw.get("error"))  # it may be there: the sync asks by its id
            if getattr(res, "status", None) == "error":
                with connect() as conn:
                    close(conn, f"broker refused the new price: {res.raw.get('error')}")
                return "stopped"
        return "stopped"
    except Exception as exc:  # the resting order stays; the sync books whatever happens to it
        logger.error(f"option order {coid}: repricing stopped: {exc}")
        return "unknown"
