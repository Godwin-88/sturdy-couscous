"""Each choice an automatic part makes among several, and what came of it: what a learner needs (plan SBR1, T181, T185).

A step says what was seen, what could have been done, what was done and **with which probability**; a fixed rule has
probability 1. Without the probability nothing can be learned about the choices that were not made (Sutton & Barto ch. 5),
so a step without one is refused. The reward of a step is its change of net value after cost, less (γ/2)·change² with
γ = 10/equity (engine `learning.rewards`; the same risk aversion as SR3). Activity, forecasts and good manners earn nothing.
"""

from __future__ import annotations

import math
import re
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence

from loguru import logger

from . import marks
from .db import connect, dict_cursor, jsonb


_OCC = re.compile(r"([A-Z]{1,6})\s*\d{6}[CP]\d{8}")


def root(symbol: str) -> Optional[str]:
    """The name an option is on."""
    m = _OCC.fullmatch(symbol)
    return m.group(1) if m else None


class Refused(ValueError):
    """The step cannot be learned from. The text says why."""


def _rewards(change: float, cost: float, equity: float) -> Dict[str, Any]:
    from quant_engine import learning
    return learning.rewards([change], [cost], equity)


def choose(conn, decision: str, *, policy: str, version: str, state: Mapping[str, Any], allowed: Sequence[str], action: str, probability: Optional[float],
           worth: float = 0.0, fees: float = 0.0) -> int:
    """Write down one choice before its outcome is known. `worth` and `fees`: where the ledger stands for it now."""
    if probability is None or not math.isfinite(probability) or not 0 < probability <= 1:
        raise Refused("a choice needs its probability; a fixed rule has 1")
    if action not in allowed:
        raise Refused(f"{action} was not among the choices")
    with conn.cursor() as cur:
        cur.execute("""INSERT INTO decision_steps (decision, step, policy, version, state, allowed, action, probability)
                       SELECT %s, coalesce(max(step), 0) + 1, %s, %s, %s, %s, %s, %s FROM decision_steps WHERE decision = %s RETURNING id""",
                    (decision, policy, version, jsonb({**state, "ledger": {"worth": worth, "fees": fees}}), jsonb(list(allowed)), action, probability, decision))
        return int(cur.fetchone()[0])


def settle(conn, decision: str, worth: float, fees: float, equity: float) -> Optional[float]:
    """The reward of the last step of this decision, from the ledger before and after it. None when it has one already."""
    with dict_cursor(conn) as cur:
        cur.execute("""SELECT s.id, s.state FROM decision_steps s LEFT JOIN decision_results r ON r.step_id = s.id
                       WHERE s.decision = %s AND r.step_id IS NULL ORDER BY s.step DESC LIMIT 1""", (decision,))
        row = cur.fetchone()
        if row is None:
            return None
        before = row["state"]["ledger"]
        change, cost = worth - before["worth"], fees - before["fees"]
        r = _rewards(change, cost, equity)
        cur.execute("INSERT INTO decision_results (step_id, reward, parts) VALUES (%s, %s, %s)", (row["id"], r["rewards"][0], jsonb({"change": change, "cost": cost, "equity": equity})))
        return float(r["rewards"][0])


def book(conn, symbols: Iterable[str]) -> Dict[str, float]:
    """(worth, fees) of these names in the ledger: holdings at their marks plus everything received for them less everything paid."""
    names = list(symbols)
    with conn.cursor() as cur:
        cur.execute(f"SELECT coalesce(sum(quantity * {marks.SIGN_SQL} * current_price * {marks.MULTIPLIER_SQL}), 0)::float8 FROM positions WHERE status = 'open' AND ticker = ANY(%s)", (names,))
        held = cur.fetchone()[0]
        cur.execute("""SELECT coalesce(sum(CASE WHEN o.side = 'buy' THEN -1 ELSE 1 END * f.quantity * f.price * CASE WHEN o.asset_class = 'option' THEN 100 ELSE 1 END), 0)::float8,
                              coalesce(sum(f.fee), 0)::float8 FROM fills f JOIN orders o USING (client_order_id) WHERE o.symbol = ANY(%s)""", (names,))
        cash, fees = cur.fetchone()
    return {"worth": held + cash, "fees": fees}


# ── option orders moving through the quote (`option_orders.work`) ────────────
class OrderSteps:
    """One option order at each of its prices. Its fills are valued at the midpoint it began from, so what a fill cost
    against that is the change. Keeping this record never holds up or changes an order."""

    def __init__(self, coid: str, prices: Sequence[float], quantity: float, connect_=connect):
        self.coid, self.prices, self.quantity, self.connect = coid, [f"{p:g}" for p in prices], quantity, connect_
        self.mid = float(prices[0]) if prices else 0.0

    def _ledger(self, conn, rows: List[Mapping[str, Any]], units: float) -> Dict[str, float]:
        mid = self.mid * (-1 if len(rows) == 1 and rows[0]["side"] == "sell" else 1)        # a package has the sign in its price
        with conn.cursor() as cur:
            cur.execute("""SELECT coalesce(sum(CASE WHEN o.side = 'buy' THEN 1 ELSE -1 END * f.quantity * f.price * 100), 0)::float8, coalesce(sum(f.fee), 0)::float8
                           FROM fills f JOIN orders o USING (client_order_id) WHERE o.client_order_id = ANY(%s)""", ([r["client_order_id"] for r in rows],))
            paid, fees = cur.fetchone()
        return {"worth": units * mid * 100 - paid, "fees": fees}

    def note(self, rows, units: float, k: Optional[int]) -> None:
        """Reward the price just tried, then record the choice of price `k` (None: it is over)."""
        try:
            with self.connect() as conn:
                at = self._ledger(conn, rows(conn), units)
                settle(conn, self.coid, at["worth"], at["fees"], marks.portfolio(conn)["nav"])
                if k is not None:
                    choose(conn, self.coid, policy="ladder", version="1", state={"step": k, "left": self.quantity - units, "prices": self.prices}, allowed=[*self.prices[k:], "stop"],
                           action=self.prices[k], probability=1.0, **at)
        except Exception as exc:
            logger.warning(f"the steps of {self.coid} were not kept: {type(exc).__name__}: {exc}")


# ── the delta hedge (`hedge_agent.hedge_state`) ──────────────────────────────
def hedges(conn, state: Mapping[str, Any]) -> int:
    """One step for each name with options in our book: hedge or wait, by the band. Returns how many were kept."""
    with conn.cursor() as cur:
        cur.execute("SELECT DISTINCT ticker FROM positions WHERE status = 'open' AND asset_class = 'option'")
        options = [r[0] for r in cur.fetchall()]
    equity, n = marks.portfolio(conn)["nav"], 0
    for h in state.get("hedges") or []:
        name = h["symbol"]
        mine = [o for o in options if root(o) == name]
        if not mine or h.get("net_delta") is None:
            continue
        with conn.cursor() as cur:      # every option ever held in the name: one that was closed has its profit in the ledger
            cur.execute("SELECT DISTINCT symbol FROM orders WHERE asset_class = 'option' AND filled_qty > 0")
            ever = {r[0] for r in cur.fetchall() if root(r[0]) == name}
        at, decision = book(conn, {*mine, *ever, name}), f"hedge:{name}"
        settle(conn, decision, at["worth"], at["fees"], equity)
        choose(conn, decision, policy="delta_band", version="1", state={k: h.get(k) for k in ("net_delta", "gamma", "spot", "trade", "reason")} | {"band": state.get("band_shares"), "regime": state.get("regime")},
               allowed=["wait", "hedge"], action="hedge" if h.get("trade") else "wait", probability=1.0, **at)
        n += 1
    return n


__all__ = ["OrderSteps", "Refused", "book", "choose", "hedges", "settle"]
