"""What kind of trade an order is, and the test of that claim (plan BR7).

    bet        a view on the price. An agent's bet needs its evidence; a person's is recorded as their own judgement.
    exit       less of what is held, never the other side of it.
    hedge      the VaR of the book or the size of its dollar delta in this underlying falls.
    arbitrage  the smallest payoff over every price at expiry, discounted, less price and costs, is above 0
               (Baxter & Rennie § 1; Hull ch. 11), and nothing sold can be exercised without its own cover.

An order that names none of them is refused before it is recorded. The test runs after the gate's, on the same stored request."""

from __future__ import annotations

import math
from typing import Any, Dict, List, Mapping, Optional, Sequence

from . import market
from .quant import gateway

KINDS = ("bet", "exit", "hedge", "arbitrage")
OWN_JUDGEMENT = ("manual",)
TINY = 1e-6          # a request needs an order: the book without one is the book with a millionth of it


def problem(thesis: Any, agent: str, meta: Mapping[str, Any]) -> Optional[str]:
    if thesis not in KINDS:
        return f"an order says what it is: {', '.join(KINDS)}" + (f", not {thesis!r}" if thesis else "")
    if thesis == "bet" and agent not in OWN_JUDGEMENT and not meta.get("evidence") and not meta.get("rationale"):
        return f"a bet of {agent} needs its evidence"
    return None


def _risk(request: Mapping[str, Any], underlying: str) -> Dict[str, Optional[float]]:
    """VaR of the whole book and the dollar delta in one underlying, after the order of this request."""
    whole = gateway.evaluate_request(request)
    pf = dict(request["portfolio"])
    mine = lambda h: (h["instrument"].get("option") or {}).get("underlying", h["instrument"]["symbol"]) == underlying      # noqa: E731
    pf["holdings"] = [h for h in pf["holdings"] if mine(h)]
    pf["open_orders"] = [h for h in pf.get("open_orders") or [] if mine(h)]
    part = gateway.evaluate_request({**request, "portfolio": pf})
    value = lambda d, name: next((c.value for c in d.checks if c.name == name and c.value is not None and math.isfinite(c.value)), None)      # noqa: E731
    return {"var": value(whole, "var_budget"), "delta": value(part, "dollar_delta")}


def _small(request: Mapping[str, Any]) -> Dict[str, Any]:
    return {**request, "order": {**request["order"], "quantity": request["order"]["quantity"] * TINY},
            "legs": [{**x, "quantity": x["quantity"] * TINY} for x in request.get("legs") or []]}


def hedges(request: Mapping[str, Any]) -> Dict[str, Any]:
    """{falls, before, after}: whether the order of a stored request lowers VaR or |delta| in its underlying."""
    i = request["order"]["instrument"]
    name = (i.get("option") or {}).get("underlying", i["symbol"])
    before, after = _risk(_small(request), name), _risk(request, name)
    less = lambda k: before[k] is not None and after[k] is not None and abs(after[k]) < abs(before[k]) * (1 - 1e-4)      # noqa: E731
    return {"falls": [k for k in ("delta", "var") if less(k)], "before": before, "after": after}


def riskless(legs: Sequence[Mapping[str, Any]], spot: float, rate: float, years: float, cost: float = 0.0, *, shares: float = 0.0,
             dividends: float = 0.0, american: bool = True) -> Dict[str, Any]:
    """{profit, least, problem} in $ today. `legs`: {strike, is_call, quantity, multiplier, price, expiry}, quantity below 0 for
    sold. `dividends`: cash a share before expiry, owed by whoever is short of it when a sold call is exercised."""
    bought, spare = [dict(x, left=float(x["quantity"])) for x in legs if x["quantity"] > 0], max(shares, 0.0)
    if american:
        # A sold American option may be exercised on any day. It is harmless only if one of ours gives at least as much that day.
        for s in (x for x in legs if x["quantity"] < 0):
            need = -float(s["quantity"])
            covers = [b for b in bought if b["is_call"] == s["is_call"] and b["expiry"] >= s["expiry"] and b["multiplier"] == s["multiplier"]
                      and (b["strike"] <= s["strike"] if s["is_call"] else b["strike"] >= s["strike"])]
            for b in sorted(covers, key=lambda b: abs(b["strike"] - s["strike"])):
                take = min(b["left"], need)
                b["left"] -= take
                need -= take
            if s["is_call"] and spare > 0:
                take = min(spare / s["multiplier"], need)
                spare -= take * s["multiplier"]
                need -= take
            if need > 1e-9:
                return {"profit": None, "least": None, "problem": f"the sold {'call' if s['is_call'] else 'put'} at {s['strike']:g} can be exercised early and nothing of ours pays for it"}
    # The least payoff is the largest loss of the opposite position, whose best result the engine gives without a floor.
    other = gateway.payoff_bounds([{**{k: x[k] for k in ("strike", "is_call", "multiplier", "expiry")}, "quantity": -float(x["quantity"]), "price": 0.0} for x in legs],
                                  spot, shares=-shares, share_cost=0.0)["max_profit"]
    if other is None:
        return {"profit": None, "least": None, "problem": "its loss has no limit"}
    least = -other - dividends * sum(-x["quantity"] * x["multiplier"] for x in legs if x["quantity"] < 0 and x["is_call"])
    price = sum(x["quantity"] * x["multiplier"] * x["price"] for x in legs) + shares * spot
    return {"profit": least * math.exp(-rate * years) - price - cost, "least": least, "problem": None}


def _arbitrage(intents: Sequence[Any], quotes: Mapping[str, Any], now: float) -> Optional[str]:
    from . import costs, pricing_context as pc

    legs, cost, paid = [], 0.0, 0.0
    found = [pc.parse(i.symbol) for i in intents]
    if len(intents) < 2 or None in found:
        return "an arbitrage needs all its option legs in one order"
    if len({(o.underlying, o.expiry) for o in found}) > 1:
        return "the legs of an arbitrage must be on one name and end on one day"
    spot = quotes.get(found[0].underlying)
    for o, i in zip(found, intents):
        q = quotes.get(i.symbol)
        if q is None or spot is None:
            return f"no quote for {i.symbol if q is None else o.underlying}"
        sign = 1 if i.side == "buy" else -1
        legs.append({"strike": o.strike, "is_call": o.right == "call", "quantity": sign * float(i.quantity), "multiplier": 100,
                     "price": q.ask if sign > 0 else q.bid, "expiry": o.expiry.isoformat()})      # what it fills at, not the midpoint
        cost += float(i.quantity) * costs.OPTION_FEE
    days = [d for d in pc.dividends([found[0].underlying], [found[0].expiry], now).get(found[0].underlying, []) if d.ex_date <= found[0].expiry]
    got = riskless(legs, spot.mid, pc.rate(found[0].expiry, now), pc.years(found[0].expiry, now), cost, dividends=sum(d.amount for d in days))
    return got["problem"] or (None if got["profit"] > 0 else f"not an arbitrage: in the worst case it loses ${-got['profit']:,.2f} after costs")


def refused(conn, thesis: str, decision, coid: str, intents: Sequence[Any], quotes: Mapping[str, Any], now: float) -> Optional[str]:
    """Why an order that the gate approved is not what it says it is."""
    try:
        if thesis == "exit":
            return None if decision.risk_reducing else "it is called an exit, but it is not less of what is held"
        if thesis == "hedge" and not decision.risk_reducing:
            with conn.cursor() as cur:
                cur.execute("SELECT request FROM risk_decisions WHERE client_order_id = %s ORDER BY id DESC LIMIT 1", (coid,))
                got = hedges(cur.fetchone()[0])
            return None if got["falls"] else "it is called a hedge, but neither the VaR of the book nor the delta of this underlying falls"
        return _arbitrage(intents, quotes, now) if thesis == "arbitrage" else None
    except Exception as exc:      # an untested claim is no claim
        return f"its claim to be a {thesis} could not be tested: {exc}"


def results(conn) -> List[Dict[str, Any]]:
    """What each kind of order earned: every fill from its price to the last price of its name, less its fee. The kinds add up to
    the result of the book. An exit's figure is what was saved (or missed) by leaving."""
    from .db import dict_cursor

    with dict_cursor(conn) as cur:
        cur.execute("""SELECT COALESCE(o.payload->>'thesis', 'not said') AS thesis, o.client_order_id AS id, o.symbol, o.asset_class AS kind, f.filled_at AS at,
                              (CASE o.side WHEN 'buy' THEN 1 ELSE -1 END * f.quantity)::float8 AS q, f.price::float8 AS price, f.fee::float8 AS fee
                       FROM fills f JOIN orders o USING (client_order_id) ORDER BY f.id""")
        fills = cur.fetchall()
        cur.execute("SELECT DISTINCT ON (symbol) symbol, price::float8 AS price, marked_at AS at FROM position_marks WHERE price IS NOT NULL ORDER BY symbol, marked_at DESC")
        last = {r["symbol"]: (r["at"], r["price"]) for r in cur.fetchall()}
        cur.execute("SELECT DISTINCT ON (symbol, ex_date, kind) symbol, ex_date, kind, value FROM corporate_actions WHERE replaced_at IS NULL AND symbol = ANY(%s) ORDER BY symbol, ex_date, kind, id",
                    (sorted({r["symbol"] for r in fills}),))
        actions: Dict[str, List[Any]] = {}
        for a in cur.fetchall():
            actions.setdefault(a["symbol"], []).append(a)
    for r in fills:
        if r["symbol"] not in last or r["at"] > last[r["symbol"]][0]:
            last[r["symbol"]] = (r["at"], r["price"])
    out: Dict[str, Dict[str, Any]] = {}
    for r in fills:
        at, price = last[r["symbol"]]
        shares, paid = 1.0, 0.0           # what one share of then has become, and what it was paid
        for a in actions.get(r["symbol"], []) if r["kind"] == "equity" else []:
            if market.today(r["at"].timestamp()) < a["ex_date"] <= market.today(at.timestamp()):
                shares, paid = (shares * a["value"], paid) if a["kind"] == "split" else (shares, paid + shares * a["value"])
        k = out.setdefault(r["thesis"], {"thesis": r["thesis"], "ids": set(), "result": 0.0})
        k["ids"].add(r["id"])
        k["result"] += r["q"] * (100 if r["kind"] == "option" else 1) * (shares * price + paid - r["price"]) - r["fee"]
    order = [*KINDS, "not said"]
    return [{"thesis": k["thesis"], "orders": len(k["ids"]), "result": k["result"]} for k in sorted(out.values(), key=lambda k: order.index(k["thesis"]))]


__all__ = ["KINDS", "hedges", "problem", "refused", "results", "riskless"]
