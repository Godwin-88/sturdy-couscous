"""The trade journal: what each order was expected to bring, and what it brought (plan SR9).

One row is written with every order, before its outcome can be known. An order that the gate refused or a person declined is
scored as if it had been taken: otherwise nobody learns whether saying no was right. Bets, and the sales a person made themselves
(against having kept it, see `overrides`); any other exit or hedge has no forecast.

  result   signed quantity × (price at the end of the forecast's sessions − price of entry), less the expected way there and back.
           Entry is the average fill, or the far side of the quote in the decision. An option ends at its expiry, at its payoff.
  error    of the forecast, kept apart from the money: a right forecast can lose, and a wrong one can win (Sinclair ch. 5).

For options held, once a session: what is still to be earned at our forecast and today's prices against what closing costs. Less
than that, and a close is proposed; nobody sends it."""

from __future__ import annotations

import math
from datetime import date, datetime, timedelta, timezone
from typing import Any, Dict, List, Mapping, Optional

from common import clock
from common.db import connect
from loguru import logger

from . import cases, market, overrides, pricing_context as pc
from ._compat import agent_module
from .db import dict_cursor, jsonb

NOT_TAKEN = ("risk_rejected", "declined", "advisory")
OVER = ("filled", "cancelled", "expired", "broker_rejected", "submit_failed")
LINK = "/results/days"


def _number(x: Any) -> Optional[float]:
    try:
        x = float(x)
    except (TypeError, ValueError):
        return None
    return x if x == x and abs(x) != float("inf") else None


def write(conn, order: Mapping[str, Any]) -> None:
    """The row of an order, in the transaction that creates it (`oms.create_order`)."""
    p = order["payload"] or {}
    thesis, option = p.get("thesis"), pc.parse(order["symbol"]) if order["asset_class"] == "option" else None
    horizon = agent_module("agency.config").HORIZON_DAYS
    own_exit = thesis == "exit" and order["agent_name"] == "manual"        # scored against keeping what was sold
    v = p.get("value") or {}
    if thesis != "bet":
        ends = {"exit": "It ends a holding.", "hedge": "When the delta is back inside its band.", "arbitrage": "At expiry."}.get(thesis, "Not stated.")
    elif option:
        ends = f"At expiry on {option.expiry}, or when less is left to earn than closing costs."
    else:
        ends = f"After {horizon} sessions, or when the forecast no longer pays for its costs."
    with conn.cursor() as cur:
        cur.execute("""INSERT INTO trade_journal (client_order_id, written_at, thesis, horizon_days, win_prob, expected_edge, expected_cost, volatility, ends_when)
                       VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s) ON CONFLICT DO NOTHING""",
                    (order["client_order_id"], datetime.fromtimestamp(clock.now(), timezone.utc), thesis, None if option or not (thesis == "bet" or own_exit) else horizon,
                     _number(p.get("win_prob")), _number(p.get("expected_edge")), _number(p.get("round_trip_cost")),
                     jsonb({"implied": v.get("implied"), "forecast": v.get("sigma"), "edge": v.get("edge"), "models": v.get("models")}) if v else None, ends))
    overrides.own_order(conn, order, thesis)


def _entry(conn, o: Mapping[str, Any]) -> Optional[float]:
    """What the order was filled at, or what it would have been: the far side of the quote the gate saw."""
    if o["filled_qty"] and o["avg_fill_price"]:
        return float(o["avg_fill_price"])
    with conn.cursor() as cur:
        cur.execute("SELECT request->'quotes'->%s FROM risk_decisions WHERE client_order_id = ANY(%s) ORDER BY id DESC LIMIT 1",
                    (o["symbol"], [o["client_order_id"], o["client_order_id"].split(":leg")[0]]))
        row = cur.fetchone()
    q = (row[0] if row else None) or {}
    return _number(q.get("ask" if o["side"] == "buy" else "bid")) or None


def resolve(now: float) -> int:
    """Results of the bets whose sessions are over. Without a price there is none yet; it is asked again."""
    from . import costs, prices

    s, last = market._sessions(), market.last_session(now)
    with connect() as conn, dict_cursor(conn) as cur:
        cur.execute("""SELECT o.client_order_id, o.symbol, o.side, o.asset_class, o.state, o.quantity::float8 AS quantity, o.filled_qty::float8 AS filled_qty,
                              o.avg_fill_price::float8 AS avg_fill_price, o.created_at, j.horizon_days, j.expected_edge, j.expected_cost
                       FROM trade_journal j JOIN orders o USING (client_order_id) LEFT JOIN journal_results r USING (client_order_id)
                       WHERE r.client_order_id IS NULL AND (j.thesis = 'bet' OR j.thesis = 'exit' AND o.agent_name = 'manual' AND (o.asset_class = 'option' OR j.horizon_days IS NOT NULL)) AND o.asset_class <> 'event' AND (o.state = ANY(%s) OR o.filled_qty > 0) ORDER BY o.created_at LIMIT 500""",
                    (list(NOT_TAKEN) + list(OVER),))
        rows = [dict(r) for r in cur.fetchall()]
        due = []
        for o in rows:
            opt = pc.parse(o["symbol"]) if o["asset_class"] == "option" else None
            taken = o["filled_qty"] > 0
            if not taken and o["state"] not in NOT_TAKEN:
                continue                     # never filled for another reason: nothing was decided against
            day = s.place(o["created_at"])[0]
            until = opt.expiry if opt else s.add(day, o["horizon_days"])
            if until <= last and (e := _entry(conn, o)):
                due.append((o, opt, taken, until, e))
    done = 0
    for o, opt, taken, until, entry in due:
        name = opt.underlying if opt else o["symbol"]
        try:
            c = prices.closes([name], until - timedelta(days=10), until, now=now)[name]
            end = float(c[until]) if until in c.index else None
            first = market.today(o["created_at"].timestamp()) + timedelta(days=1)
            acts = prices.actions({name}, first, until).get(name, []) if o["asset_class"] != "crypto" and first <= until else []
        except Exception as exc:
            logger.info(f"journal: no price of {name} on {until} ({type(exc).__name__})")
            end = None
        if end is None:
            continue
        shares = math.prod(v for _, kind, v in acts if kind == "split")      # one share then is so many now
        if opt and shares != 1:
            continue                         # the contract was changed: what it pays is not known here
        mult, qty = (100.0 if opt else 1.0), (o["filled_qty"] if taken else o["quantity"]) * (1 if o["side"] == "buy" else -1)
        if opt:
            end = max(end - opt.strike if opt.right == "call" else opt.strike - end, 0.0)
        else:
            end = end * shares + sum(v for _, kind, v in acts if kind == "dividend")
        notional = abs(qty) * entry * mult
        cost = abs(qty) * costs.OPTION_FEE if opt else (o["expected_cost"] or 0.0) * notional
        with connect() as conn, conn.cursor() as cur:
            cur.execute("""INSERT INTO journal_results (client_order_id, taken, entry, exit, until, notional, result, expected, resolved_at)
                           VALUES (%s,%s,%s,%s,%s,%s,%s,%s,to_timestamp(%s)) ON CONFLICT DO NOTHING""",
                        (o["client_order_id"], taken, entry, end, until, notional, qty * mult * (end - entry) - cost,
                         o["expected_edge"] * notional if o["expected_edge"] is not None else None, now))
            done += cur.rowcount
    return done


def left(legs: List[Mapping[str, Any]], sigma: float, now: float) -> Dict[str, float]:
    """What a held option structure may still earn at our volatility (`edge`, before closing), and what closing it now costs.
    legs: {symbol, quantity, quote}; the quote with bid, ask, implied_vol, underlying_price, pricing. Pure."""
    from . import costs
    from .quant import options

    edge = closing = 0.0
    for l in legs:
        q = l["quote"]
        now_, ours = options.greeks([pc.contract(l["symbol"], q.underlying_price, v, q.pricing, now) for v in (q.implied_vol, sigma)])
        if not now_ or not ours:
            raise ValueError(f"{l['symbol']} cannot be priced")
        edge += l["quantity"] * 100 * (ours["price"] - now_["price"])
        closing += abs(l["quantity"]) * (100 * (q.ask - q.bid) / 2 + costs.OPTION_FEE)
    return {"edge": edge, "closing": closing}


def check(now: float, quotes=None) -> int:
    """Each option structure held, once a session while the market is open: is enough left to earn? (Sinclair ch. 7: leave when
    the edge is gone, not at a loss of some size)"""
    from . import expiry, gate, vol

    if not market.is_open(now):
        return 0
    day = market.today(now)
    with connect() as conn:
        held = [h for h in gate.snapshot(conn, now).holdings if h.instrument.option and h.quantity and h.instrument.option.expiry > day]
        with conn.cursor() as cur:
            cur.execute("SELECT underlying, expiry FROM edge_checks WHERE session = %s", (day,))
            have = set(cur.fetchall())
    groups: Dict[tuple, list] = {}
    for h in held:
        o = h.instrument.option
        if (o.underlying, o.expiry) not in have:
            groups.setdefault((o.underlying, o.expiry), []).append(h)
    if not groups:
        return 0
    quotes = pc.price(quotes if quotes is not None else expiry.quotes_for([h.instrument for g in groups.values() for h in g]), now)
    edges = agent_module("trading.option_edge")
    for (name, end), hs in groups.items():
        legs, got, why = [{"symbol": h.instrument.symbol, "quantity": h.quantity} for h in hs], {"edge": None, "closing": None}, None
        try:
            full = [{**l, "quote": quotes.get(l["symbol"])} for l in legs]
            if bad := next((l["symbol"] for l in full if l["quote"] is None or l["quote"].problem or not (l["quote"].implied_vol and l["quote"].pricing and l["quote"].underlying_price)), None):
                raise ValueError(f"{bad} has no usable quote")
            got = left(full, vol.forecast(name, edges.sessions_to(end, now), now)["vol"], now)
        except (ValueError, LookupError) as exc:
            why = str(exc)
        propose = got["edge"] is not None and got["edge"] < got["closing"]
        with connect() as conn:
            with conn.cursor() as cur:
                cur.execute("""INSERT INTO edge_checks (session, underlying, expiry, edge, closing, legs, propose, why) VALUES (%s,%s,%s,%s,%s,%s,%s,%s) ON CONFLICT DO NOTHING""",
                            (day, name, end, got["edge"], got["closing"], jsonb(legs), propose, why))
            if propose:
                cases.note(conn, "edge_gone", f"{name} options of {end}: ${got['edge']:,.0f} is left to earn at our forecast and closing costs ${got['closing']:,.0f}. Close them?",
                           f"{LINK}/journal", now, key=f"{name}:{end}")
    return len(groups)


def run(now: Optional[float] = None) -> None:
    now = clock.now() if now is None else now
    for work in (resolve, check):
        try:
            if n := work(now):
                logger.info(f"journal: {n} {'results' if work is resolve else 'option structures weighed'}")
        except Exception as exc:
            logger.warning(f"journal: {work.__name__} failed: {type(exc).__name__}: {exc}")


def view(conn, limit: int = 300) -> Dict[str, Any]:
    """Orders with what was expected and what came, and the sums for taken and not taken bets."""
    with dict_cursor(conn) as cur:
        cur.execute("""SELECT o.client_order_id, o.symbol, o.side, o.state, o.agent_name, o.quantity::float8 AS quantity, o.filled_qty::float8 AS filled, o.reason, j.written_at, j.thesis,
                              j.horizon_days, j.win_prob, j.expected_edge, j.expected_cost, j.volatility, j.ends_when, r.taken, r.entry, r.exit, r.until, r.notional, r.result, r.expected
                       FROM trade_journal j JOIN orders o USING (client_order_id) LEFT JOIN journal_results r USING (client_order_id) ORDER BY j.written_at DESC LIMIT %s""", (limit,))
        rows = [{k: v.isoformat() if isinstance(v, (date, datetime)) else v for k, v in r.items()} for r in cur.fetchall()]
        cur.execute("""SELECT r.taken, count(*) AS n, avg(r.result / NULLIF(r.notional, 0)) AS mean, stddev_samp(r.result / NULLIF(r.notional, 0)) AS sd, sum(r.result) AS result, sum(r.expected) AS expected,
                              count(r.expected) AS foretold, avg((r.result > 0)::int)::float8 AS won, avg(j.win_prob) AS said,
                              avg(abs(r.result - r.expected) / NULLIF(r.notional, 0)) AS miss
                       FROM journal_results r JOIN trade_journal j USING (client_order_id) WHERE j.thesis = 'bet' GROUP BY r.taken""")
        groups = {("taken" if r["taken"] else "not_taken"): {"n": r["n"], "result": r["result"], "expected": r["expected"] if r["foretold"] else None, "mean": r["mean"],
                  "error": r["sd"] / r["n"] ** 0.5 if r["sd"] is not None and r["n"] > 1 else None, "won": r["won"], "said": r["said"], "miss": r["miss"]} for r in cur.fetchall()}
        cur.execute("SELECT DISTINCT ON (underlying, expiry) session, underlying, expiry, edge, closing, legs, propose, why FROM edge_checks ORDER BY underlying, expiry, session DESC")
        held = {r[0] for r in _held(conn)}
        checks = [{**r, "session": r["session"].isoformat(), "expiry": r["expiry"].isoformat()} for r in cur.fetchall() if any(l["symbol"] in held for l in r["legs"])]
    return {"orders": rows, "groups": groups, "checks": checks}


def _held(conn) -> list:
    with conn.cursor() as cur:
        cur.execute("SELECT ticker FROM positions WHERE status = 'open' AND quantity <> 0")
        return cur.fetchall()


__all__ = ["check", "left", "resolve", "run", "view", "write"]
