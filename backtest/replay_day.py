"""Live and backtest, side by side, after each session (plan CR3).

Every cycle of the day is decided again by the backtest's way of working, and its result is changed into the live one a
step at a time. What each step changes is that part of the difference, so the parts add up to all of it:

    data     the prices as our store has them now              → as it had them at that moment
    signal   the signals worked out again                      → the ones the live agent made
    size     the sizer run again on the same signals and book  → the live sizes
    gate     the stored requests decided again                 → what the live gate and the desk let through
    price    the price of the decision, all of it filled       → the price on arrival, and what was filled
    cost     the modelled spread, impact and fee               → what the fills cost against the price on arrival

Each cycle begins with the book that the live one had; holdings of the evening before are the same in both and drop out.
With the same data, other signals, sizes or directions are a bug: one case, which names the setting that differs."""

from __future__ import annotations

import asyncio
import math
import sys
from bisect import bisect_right
from datetime import date, timedelta
from typing import Any, Dict, List, Mapping, Optional, Tuple

from common import clock, db
from common.db import connect
from loguru import logger

from agent.agency import combiner, sessions, step
from agent.trading import cases, costs, cycle_inputs, market, prices, vol
from agent.trading._compat import agent_module
from agent.trading.db import dict_cursor, jsonb
from agent.trading.past import Past
from agent.trading.quant import gateway

from . import loop

PARTS = ("data", "signal", "size", "gate", "price", "cost")
STOPPED = ("proposed", "advisory", "risk_rejected", "pending_approval", "declined")        # by the gate or by the desk
ONE_WORKER = 7240816
BACK = 10                       # days that are still made up for when the computer was off
SESSION_S = 23_400.0
SAME = 1e-6                     # of a size: the sizer rounds to a millionth of a share


def due(now: float) -> List[date]:
    """Sessions whose prices are final and that have inputs, but no comparison yet."""
    last = min(prices.last_final(market.MARKET, now), prices.last_final("BTC/USD", now))
    with connect() as conn, conn.cursor() as cur:
        cur.execute("""SELECT DISTINCT session FROM cycle_inputs c WHERE session <= %s AND session > %s AND NOT EXISTS (SELECT 1 FROM replay_days r WHERE r.session = c.session)
                       ORDER BY session""", (last, last - timedelta(days=BACK)))
        return [r[0] for r in cur.fetchall()]


# ── the day as it was ────────────────────────────────────────────────────────
def _live(session: date) -> Tuple[List[dict], Dict[str, List[dict]]]:
    """(cycles with their inputs, orders of each cycle with what the gate was asked and what was filled)."""
    with connect() as conn, dict_cursor(conn) as cur:
        cur.execute("SELECT cycle_id, extract(epoch FROM at)::float8 AS at, inputs FROM cycle_inputs WHERE session = %s ORDER BY at, cycle_id", (session,))
        cycles = [dict(r) for r in cur.fetchall()]
        cur.execute("""SELECT o.client_order_id, o.cycle_id, o.symbol, o.asset_class, o.side, o.quantity::float8 AS quantity, o.state, o.reason, extract(epoch FROM o.created_at)::float8 AS at,
                              d.request, f.q, f.p, f.fee, f.at AS filled_at
                       FROM orders o
                       LEFT JOIN LATERAL (SELECT request FROM risk_decisions WHERE client_order_id = o.client_order_id AND request IS NOT NULL ORDER BY id LIMIT 1) d ON TRUE
                       LEFT JOIN LATERAL (SELECT sum(quantity)::float8 AS q, (sum(quantity * price) / sum(quantity))::float8 AS p, sum(fee)::float8 AS fee, extract(epoch FROM max(filled_at))::float8 AS at
                                          FROM fills WHERE client_order_id = o.client_order_id) f ON TRUE
                       WHERE o.cycle_id = ANY(%s) AND o.asset_class IN ('equity', 'crypto') ORDER BY o.created_at, o.client_order_id""", ([c["cycle_id"] for c in cycles],))
        orders: Dict[str, List[dict]] = {}
        for r in cur.fetchall():
            orders.setdefault(r["cycle_id"], []).append(dict(r))
    return cycles, orders


def _changes(session: date, now: float) -> List[float]:
    """When our store of prices changed on that day: two moments between the same changes saw the same prices."""
    with connect() as conn, conn.cursor() as cur:
        cur.execute("""SELECT DISTINCT extract(epoch FROM t)::float8 FROM (SELECT known_at AS t FROM price_bars UNION SELECT replaced_at FROM price_bars
                       UNION SELECT known_at FROM corporate_actions UNION SELECT replaced_at FROM corporate_actions) x WHERE t >= %s AND t <= to_timestamp(%s) ORDER BY 1""", (session, now))
        return [r[0] for r in cur.fetchall()]


# ── the decision again ───────────────────────────────────────────────────────
class _Graph:
    """The knowledge graph, each question asked once a day."""

    def __init__(self, graph):
        self.graph, self.kept = graph, {}

    def execute_and_fetch(self, query: str, params: Optional[Mapping[str, Any]] = None) -> List[dict]:
        key = (query, repr(sorted((params or {}).items())))
        if key not in self.kept:
            self.kept[key] = [dict(r) for r in self.graph.execute_and_fetch(query, dict(params or {}))]
        return [dict(r) for r in self.kept[key]]


async def _signals(inputs: Mapping[str, Any], cycle_id: str, graph) -> List[dict]:
    regime, seen = inputs["regime"]["regime"], inputs["regime"]
    agent, kg = agent_module("signal_agent").SignalAgent(), agent_module("kg_signal_generator").KGSignalGenerator()
    agent.db = kg.db = graph
    got = [*await agent.run(regime=regime, active_strategies=seen.get("active_strategies") or []), *(await kg.run(regime=regime, tickers=inputs["names"]))]
    return step.contract(got, cycle_id, clock.utc().isoformat())


async def _size(signals: List[dict], inputs: Mapping[str, Any], cycle_id: str) -> Dict[str, float]:
    """Signed quantity by name: the live weighing and sizing, on the record, the book and the running prices that the live ones had."""
    w = dict(inputs["weighed"])
    ensemble = step.overlay(combiner.build_ensemble(signals, inputs["regime"]["regime"], **w), inputs.get("pre_event"))
    held = bool(inputs.get("held"))
    sizer = inputs["sizer"]

    class Again(agent_module("risk_agent").RiskAgent):
        async def get_portfolio_state(self):
            return sizer["book"]

        def _names(self, *_):
            return set(sizer["allowed"]), dict(sizer["sectors"])

        def _fetch_recent_prices(self, tickers):
            out = super()._fetch_recent_prices(tickers)
            for t, x in out.items():
                day, last = sizer["last"].get(t, (None, None))
                if day and last:            # the running price of that minute; of a finished day, our close
                    stamp = type(x.index[-1])(day)
                    if stamp > x.index[-1]:
                        x.loc[stamp] = last
            return out

    orders = await Again().run(signals=[] if held else [e for e in ensemble if e["direction"] in ("buy", "sell")], cycle_id=cycle_id, hold=held or not ensemble)
    return {o["ticker"]: o["quantity"] * (1 if o["direction"] == "buy" else -1) for o in orders}


def _gate(q: Mapping[str, float], asked: Mapping[str, dict]) -> Dict[str, float]:
    """What the gate lets through: the stored request of that minute with this quantity. Without one there is nothing to ask."""
    out = {}
    for s, n in q.items():
        r = (asked.get(s) or {}).get("request")
        if r:
            order = {**r["order"], "side": "buy" if n > 0 else "sell", "quantity": abs(n)}
            if not gateway.evaluate_request({**r, "order": order}).approved:
                n = 0.0
        out[s] = n
    return out


def _mid(order: Mapping[str, Any]) -> Optional[float]:
    q = ((order.get("request") or {}).get("quotes") or {}).get(order["symbol"]) or {}
    return (q["bid"] + q["ask"]) / 2 if q.get("bid") and q.get("ask") else None


def _steps(feed: Past, name: str, qs: List[Mapping[str, float]], order: Optional[Mapping[str, Any]], decided: float, close: float) -> Tuple[Dict[str, float], Dict[str, Any]]:
    """The six parts for one name of one cycle, in dollars, and what is shown of it. `qs`: quantity after each of the first
    five states (replay, live data, live signals, live size, live gate)."""
    canon = prices.canonical(name)
    bars = feed.load([canon], market.today(clock.now()) - timedelta(days=120), None, clock.now()).get(canon)
    v, adv = costs.inputs(bars["Close"], bars["Volume"]) if bars is not None else (None, None)

    def model(q: float) -> float:
        if not q:
            return 0.0
        c = costs.trade(canon, decided, abs(q), "buy" if q > 0 else "sell", vol=v, adv=adv)
        return abs(q) * decided * (c.half_spread + c.impact + c.fees)

    worth = [q.get(name, 0.0) * (close - decided) - model(q.get(name, 0.0)) for q in qs]
    passed = qs[-1].get(name, 0.0)
    sign = 1 if (order or {}).get("side") == "buy" else -1
    filled, paid, fee = sign * float((order or {}).get("q") or 0.0), (order or {}).get("p"), float((order or {}).get("fee") or 0.0)
    arrival = (_mid(order) if order else None) or decided
    live = filled * (close - paid) - fee if filled else 0.0
    parts = {k: b - a for k, a, b in zip(PARTS, worth, worth[1:])}
    parts["price"] = passed * (decided - arrival) + (filled - passed) * (close - arrival)
    cost = (filled * (paid - arrival) + fee) if filled else 0.0
    parts["cost"] = model(passed) - cost
    wait = max(1.0, (order["filled_at"] - order["at"])) if filled and order.get("filled_at") else 0.0
    return parts, {"symbol": canon, "replayed": qs[0].get(name, 0.0), "live": filled, "sized": qs[3].get(name, 0.0), "passed": passed, "decided": decided, "arrival": arrival, "price": paid,
                   "close": close, "cost": cost, "model": model(passed), "chance": abs(filled) * arrival * (v or 0.0) * math.sqrt(min(1.0, wait / SESSION_S)),
                   "state": (order or {}).get("state"), "reason": (order or {}).get("reason"), "gain": {"replayed": worth[0], "live": live}, "parts": parts}


def _far(a: Mapping[str, float], b: Mapping[str, float]) -> List[str]:
    return sorted(s for s in {*a, *b} if abs(a.get(s, 0.0) - b.get(s, 0.0)) > SAME * max(1.0, abs(a.get(s, 0.0)), abs(b.get(s, 0.0))) * 2)


def _scores(signals: List[dict]) -> Dict[str, float]:
    return {f"{s['strategy']} on {s['ticker']}": float(s["score"]) for s in signals}


def replay(session: date, now: float, graph=None) -> Dict[str, Any]:
    cycles, live = _live(session)
    if not cycles:
        raise loop.TestFailed(f"no cycle of {session} kept its inputs")
    from common.graph import get_db
    graph = _Graph(graph or get_db())
    names = sorted({*loop.names_needed([n for c in cycles for n in c["inputs"]["names"]], graph), *(prices.canonical(t) for c in cycles for t in c["inputs"]["sizer"]["last"])})
    past = Past.stored(names, vol.START, now)
    changes = _changes(session, now)
    versions = {c["cycle_id"]: bisect_right(changes, c["at"]) for c in cycles}
    known: Dict[int, Past] = {}
    for c in cycles:
        v = versions[c["cycle_id"]]
        if v not in known:
            known[v] = Past.stored(names, vol.START, c["at"], as_of=c["at"])
    spec = loop.Spec(session, session + timedelta(days=1), tuple(cycles[0]["inputs"]["names"]))
    total, rows, found, problems = dict.fromkeys(PARTS, 0.0), [], [], []
    mine = cycle_inputs.settings()

    async def run() -> None:
        for c in cycles:
            i, cid = c["inputs"], c["cycle_id"]
            clock.set_time(c["at"])
            other = {k: (v, mine.get(k)) for k, v in i["settings"].items() if v != mine.get(k)}
            made, sized = {}, {}
            for which, feed in (("replay", past), ("known", known[versions[cid]])):
                clock.feed = feed
                loop._forget()
                made[which] = await _signals(i, cid, graph)
                sized[which] = await _size(made[which], i, cid)
            given = await _size(i["signals"], i, cid)                       # still on the data of that minute
            wanted = {o["ticker"]: o["quantity"] * (1 if o["direction"] == "buy" else -1) for o in i["sized"]}
            canon = {t: prices.canonical(t) for t in {*wanted, *given, *sized["replay"], *sized["known"]}}
            orders = {o["symbol"]: o for o in live.get(cid, [])}
            by_name = {t: orders[s] for t, s in canon.items() if s in orders}
            passed = {t: (o["quantity"] * (1 if o["side"] == "buy" else -1) if o["state"] not in STOPPED else 0.0) for t, o in by_name.items()}
            qs = [_gate(sized["replay"], by_name), _gate(sized["known"], by_name), _gate(given, by_name), _gate(wanted, by_name), passed]
            a, b = _scores(made["known"]), _scores(i["signals"])
            if far := sorted(k for k in {*a, *b} if abs(a.get(k, 0.0) - b.get(k, 0.0)) > 1e-9):
                found.append({"cycle_id": cid, "part": "signal", "what": f"{far[0]} was {b.get(far[0], 0.0):+.4f} live and is {a.get(far[0], 0.0):+.4f} on the same prices", "more": len(far) - 1, "settings": other})
            if far := _far(given, wanted):
                s = far[0]
                found.append({"cycle_id": cid, "part": "size", "what": f"{s}: {wanted.get(s, 0.0):+,.4f} live and {given.get(s, 0.0):+,.4f} on the same signals and book", "more": len(far) - 1, "settings": other})
            for t in sorted(canon):
                bar = past.traded(canon[t], session)
                if bar is None:
                    problems.append(f"{canon[t]} has no close of {session}")
                    continue
                last = i["sizer"]["last"].get(t) or i["sizer"]["last"].get(canon[t])
                parts, row = _steps(known[versions[cid]], t, qs, by_name.get(t), float(last[1]) if last else bar["Close"], bar["Close"])
                rows.append({"cycle_id": cid, "at": c["at"], **row})
                for k in PARTS:
                    total[k] += parts[k]

    with loop.world(spec, past, session):
        asyncio.run(run())
    live_, again = math.fsum(r["gain"]["live"] for r in rows), math.fsum(r["gain"]["replayed"] for r in rows)
    gap = live_ - again - math.fsum(total.values())
    if abs(gap) > 0.01:
        problems.append(f"${gap:.4f} is not explained")
    chance = math.sqrt(math.fsum(r["chance"] ** 2 for r in rows))
    return {"live": live_, "replayed": again, "parts": total, "found": found, "orders": rows, "problem": "; ".join(dict.fromkeys(problems)) or None,
            "expected": {"cost": math.fsum(r["model"] for r in rows), "chance": chance, "paid": math.fsum(r["cost"] for r in rows), "cycles": len(cycles)}}


def says(f: Mapping[str, Any]) -> str:
    """The case in one sentence, with the setting that differs when there is one."""
    other = "; ".join(f"the {k} is {a} live and {b} in the test" for k, (a, b) in f["settings"].items())
    return f"Live and its replay differ in the {f['part']}: " + (other or f["what"])


def store(conn, session: date, r: Mapping[str, Any], now: float) -> None:
    with conn.cursor() as cur:
        cur.execute("""INSERT INTO replay_days (session, live, replayed, parts, expected, found, orders, problem) VALUES (%s,%s,%s,%s,%s,%s,%s,%s)
                       ON CONFLICT (session) DO UPDATE SET at = now(), live = EXCLUDED.live, replayed = EXCLUDED.replayed, parts = EXCLUDED.parts, expected = EXCLUDED.expected,
                         found = EXCLUDED.found, orders = EXCLUDED.orders, problem = EXCLUDED.problem""",
                    (session, r["live"], r["replayed"], jsonb(r["parts"]), jsonb(r["expected"]), jsonb(r["found"]), jsonb(r["orders"]), r["problem"]))
    if r["found"]:
        first = next((f for f in r["found"] if f["settings"]), r["found"][0])
        cases.note(conn, "replay", says(first)[:300], f"/results/live/{session}", now, evidence={"session": str(session), **first, "differences": len(r["found"])})


def fills_agree(conn, days: int = 20) -> Tuple[bool, str]:
    """Do the last fills cost what the model says, within chance? Training in a simulator stops when they do not (SBR2)."""
    with conn.cursor() as cur:
        cur.execute("SELECT (expected->>'cost')::float8, (expected->>'paid')::float8, (expected->>'chance')::float8 FROM replay_days ORDER BY session DESC LIMIT %s", (days,))
        rows = [r for r in cur.fetchall() if None not in r]
    model, paid, chance = sum(r[0] for r in rows), sum(r[1] for r in rows), math.sqrt(sum(r[2] ** 2 for r in rows))
    if not rows or (not model and not paid):
        return True, "no fills to compare yet"
    off = paid - model
    return abs(off) <= 2 * chance + 0.5 * model, f"fills cost ${paid:,.2f}; the model says ${model:,.2f}, and chance moves it by ${2 * chance:,.2f}"


def main(only: Optional[str] = None) -> int:
    import psycopg2

    logger.remove()
    logger.add(sys.stderr, level="WARNING")
    mine = psycopg2.connect(db.dsn())
    with mine.cursor() as cur:
        cur.execute("SELECT pg_try_advisory_lock(%s)", (ONE_WORKER,))
        if not cur.fetchone()[0]:
            return 0
    mine.commit()
    now = clock.now()
    for session in [date.fromisoformat(only)] if only else due(now):
        try:
            r = replay(session, now)
        except Exception as exc:
            logger.exception(f"{session} could not be run again")
            r = {"live": None, "replayed": None, "parts": {}, "expected": None, "found": [], "orders": [], "problem": f"{type(exc).__name__}: {exc}"}
        with connect() as conn:
            store(conn, session, r, now)
    return 0


if __name__ == "__main__":
    sys.exit(main(*sys.argv[1:2]))
