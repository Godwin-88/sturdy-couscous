"""One idea of a person, from the sentence to the lesson (Research, Ideas), and the one thing to do next.

  written   what should happen to which name, why, what would refute it, and when to get out. It can be written again until the
            first test or order is there; after that it stands (no claim is fitted to its result).
  test      a backtest. One made before the idea was written may have given the idea, so it is shown but proves nothing for it.
  order     an order made after the idea was written. An order belongs to one idea.
  closed    what came of it and what was learned. Ideas given up stay and count as attempts.

Nothing here sends, sizes or changes an order, and no signal reads it: an idea has no weight anywhere. The next step follows from
fixed rules (`next_step`), not from a model. Each step is a new row."""

from __future__ import annotations

import math
import re
import uuid
from datetime import timedelta
from typing import Any, Dict, List, Mapping, Optional

from common import clock
from common.db import connect
from loguru import logger

from . import market, prices
from ._compat import agent_module
from .db import dict_cursor, jsonb
from .oms import CONTRACT_MULTIPLIER
from .reconcile import norm_symbol

VIEWS = ("up", "down", "other")
ENDS = ("right", "wrong", "unclear", "dropped")
DEAD = ("advisory", "risk_rejected", "declined", "expired", "cancelled", "broker_rejected", "submit_failed")
SHORT, LONG = 3, 2000                  # shortest and longest text of a person
EPS = 1e-9


class Refused(ValueError):
    """What was asked does not fit the record of this idea; the text says why."""


def _text(x: Any, name: str, need: bool = True) -> Optional[str]:
    t = str(x or "").strip()
    if not t and not need:
        return None
    if not SHORT <= len(t) <= LONG:
        raise Refused(f"{name}: write {SHORT} to {LONG:,} characters")
    return t


def _level(x: Any, name: str) -> Optional[float]:
    if x in (None, ""):
        return None
    v = float(x)
    if not math.isfinite(v) or v <= 0:
        raise Refused(f"{name} must be a price above zero")
    return v


def claim(body: Mapping[str, Any]) -> Dict[str, Any]:
    """The checked text of an idea."""
    symbol = str(body.get("symbol") or "").strip().upper()
    if not re.fullmatch(r"[A-Z0-9][A-Z0-9./-]{0,14}", symbol):
        raise Refused("name one stock, fund or coin, for example SPY or BTC/USD")
    view = body.get("view")
    if view not in VIEWS:
        raise Refused("say whether you expect it to rise, to fall, or something else")
    sessions = int(body.get("sessions") or 0)
    if not 1 <= sessions <= 750:
        raise Refused("the time must be 1 to 750 trading days")
    stop, target = _level(body.get("stop"), "The price at which you are wrong"), _level(body.get("target"), "The price at which you are done")
    if view == "other" and (stop or target):
        raise Refused("a stop and a target need a direction: choose rise or fall")
    if stop and target and (stop >= target if view == "up" else stop <= target):
        raise Refused("the price at which you are wrong and the one at which you are done are the wrong way round")
    return {"symbol": prices.canonical(symbol), "view": view, "claim": _text(body.get("claim"), "What you expect"), "why": _text(body.get("why"), "Why"),
            "refute": _text(body.get("refute"), "What would prove you wrong"), "sessions": sessions, "stop": stop, "target": target}


# ── The next step ────────────────────────────────────────────────────────────


def rule_reached(c: Mapping[str, Any], price: Optional[float], days: Optional[int]) -> Optional[str]:
    """Which of the person's own rules for the end is met, or None."""
    sign = {"up": 1, "down": -1}.get(c["view"])
    if price is not None and sign:
        if c["stop"] and sign * (price - c["stop"]) <= 0:
            return f"{c['symbol']} closed at {price:,.2f}, past {c['stop']:,.2f}, where you said you would be wrong"
        if c["target"] and sign * (price - c["target"]) >= 0:
            return f"{c['symbol']} closed at {price:,.2f} and reached your target of {c['target']:,.2f}"
    if days is not None and days >= c["sessions"]:
        return f"{days} trading days have passed; you gave it {c['sessions']}"
    return None


def next_step(c: Mapping[str, Any], tests: List[Mapping[str, Any]], orders: List[Mapping[str, Any]], book: Mapping[str, Any], price: Optional[float],
              days: Optional[int], closed: bool) -> Dict[str, Any]:
    """{do, what, why, ref, rank, wait}: the one thing to do for this idea. A lower rank is more urgent; `wait` means nothing is asked of the person."""
    def say(rank: int, do: str, what: str, why: str, ref: Optional[str] = None, wait: bool = False) -> Dict[str, Any]:
        return {"rank": rank, "do": do, "what": what, "why": why, "ref": ref, "wait": wait}

    if closed:
        return say(9, "none", "This idea is finished", "Its result and your lesson stay on record.", wait=True)
    ask = next((o for o in orders if o["state"] == "pending_approval"), None)
    if ask:
        return say(1, "approve", "Decide about your order", f"{ask['side'].capitalize()} {ask['symbol']} waits for your approval.", ask["id"])
    way = next((o for o in orders if o["state"] not in DEAD and o["state"] != "filled"), None)
    if way:
        return say(8, "order", "Wait for your order", f"{way['side'].capitalize()} {way['symbol']} is on its way and not filled yet.", way["id"], wait=True)
    if book["held"]:
        if book["apart"]:
            return say(2, "link", "Link the order that ended the position", "The book no longer holds what this idea bought. Until the order is linked, the result is not known.")
        met = rule_reached(c, price, days)
        if met:
            return say(0, "sell", "Your own rule says: get out", met + ".")
        left = None if days is None else c["sessions"] - days
        return say(8, "hold", "Hold, and leave the plan alone", (f"{left} trading days are left. " if left else "") + ("None of your rules is met." if price is not None or not (c["stop"] or c["target"])
                   else "The last price is not known, so your stop and target could not be checked."), wait=True)
    if book["traded"]:
        return say(3, "close", "Write down what you learned", "The position is closed. Say whether the idea was right, before you look for the next one.")
    if orders:
        return say(4, "refused", "Read why your order was not carried out", "Nothing was bought. Try again with another size or price, or give the idea up.", orders[-1]["id"])
    own = [t for t in tests if not t["before"]]
    if not own:
        return say(6, "test", f"Test signals on {c['symbol']}", "A test runs the platform's signals on old prices of this name. It does not read your sentence, but shows whether anything has worked there after costs."
                   + (" The linked test is older than the idea, so it proves nothing for it." if tests else ""))
    last = own[-1]
    if last["state"] in ("waiting", "running"):
        return say(8, "see_test", "Wait for the test", f"It is {round(100 * (last['progress'] or 0))}% done.", last["id"], wait=True)
    if last["state"] != "done" or not last["verdict"]:
        return say(5, "see_test", "See why the test did not finish", last["error"] or "It was stopped.", last["id"])
    return say(5, "decide", "Decide: trade it on paper, or give it up", f"The test says: {last['verdict']['word']}. {last['verdict']['says']}", last["id"])


# ── Reading ──────────────────────────────────────────────────────────────────


def _book(cur, orders: List[Mapping[str, Any]]) -> Dict[str, Any]:
    """What the linked orders hold together and what they brought, fees taken off. `result` is None while it is not known."""
    net: Dict[str, float] = {}
    cash = 0.0
    for o in orders:
        for f in o["fills"]:
            sign, mult = 1 if o["side"] == "buy" else -1, CONTRACT_MULTIPLIER.get(o["asset_class"], 1.0)
            net[o["symbol"]] = net.get(o["symbol"], 0.0) + sign * f["quantity"]
            cash -= sign * f["quantity"] * f["price"] * mult + f["fee"]
    held = {s: q for s, q in net.items() if abs(q) > EPS}
    out = {"traded": any(o["fills"] for o in orders), "held": [{"symbol": s, "quantity": q} for s, q in held.items()], "apart": False, "result": None, "final": False, "why": None}
    if not out["traded"]:
        return out
    if not held:
        return {**out, "result": cash, "final": True}
    cur.execute("SELECT ticker, CASE direction WHEN 'sell' THEN -quantity ELSE quantity END::float8 AS quantity FROM positions WHERE status = 'open'")
    have = {norm_symbol(r["ticker"]): r["quantity"] for r in cur.fetchall()}
    if any(q * have.get(norm_symbol(s), 0.0) <= 0 or abs(have[norm_symbol(s)]) < abs(q) - 1e-6 for s, q in held.items()):
        return {**out, "apart": True, "why": "the book holds less than these orders bought"}
    cur.execute("SELECT DISTINCT ON (symbol) symbol, status, price::float8 AS price FROM position_marks WHERE symbol = ANY(%s) ORDER BY symbol, marked_at DESC", (list(held),))
    marks = {r["symbol"]: r["price"] for r in cur.fetchall() if r["status"] == "fresh" and r["price"] is not None}
    if set(marks) != set(held):
        return {**out, "why": "no fresh price for what is held"}
    kind = {o["symbol"]: CONTRACT_MULTIPLIER.get(o["asset_class"], 1.0) for o in orders}
    return {**out, "result": cash + sum(q * marks[s] * kind[s] for s, q in held.items())}


def _load(conn, idea: Optional[str] = None) -> List[Dict[str, Any]]:
    with dict_cursor(conn) as cur:
        cur.execute("SELECT i.id::text AS idea, i.made_at, s.id, s.kind, s.ref, s.body, s.at FROM ideas i JOIN idea_steps s ON s.idea_id = i.id WHERE %s IS NULL OR i.id = %s::uuid ORDER BY i.made_at DESC, s.id", (idea, idea))
        by: Dict[str, Dict[str, Any]] = {}
        for r in cur.fetchall():
            by.setdefault(r["idea"], {"id": r["idea"], "made_at": r["made_at"], "steps": []})["steps"].append(dict(r))
        refs = lambda kind: [s["ref"] for x in by.values() for s in x["steps"] if s["kind"] == kind]     # noqa: E731
        cur.execute("""SELECT run_id::text AS id, name, state, progress::float8 AS progress, error, created_at, start_date, end_date, result->'verdict' AS verdict
                       FROM backtest_runs WHERE run_id::text = ANY(%s)""", (refs("test"),))
        tests = {r["id"]: dict(r) for r in cur.fetchall()}
        cur.execute("""SELECT client_order_id AS id, symbol, asset_class, side, quantity::float8 AS quantity, state, reason, filled_qty::float8 AS filled, avg_fill_price::float8 AS price, created_at
                       FROM orders WHERE client_order_id = ANY(%s)""", (refs("order"),))
        orders = {r["id"]: {**r, "fills": []} for r in cur.fetchall()}
        cur.execute("SELECT client_order_id, quantity::float8 AS quantity, price::float8 AS price, fee::float8 AS fee, filled_at FROM fills WHERE client_order_id = ANY(%s) ORDER BY filled_at, id", (list(orders),))
        for f in cur.fetchall():
            orders[f["client_order_id"]]["fills"].append(dict(f))
        out = []
        for x in by.values():
            steps = x["steps"]
            last = [s for s in steps if s["kind"] == "written"][-1]
            mine = sorted((orders[s["ref"]] for s in steps if s["kind"] == "order" and s["ref"] in orders), key=lambda o: o["created_at"])
            ran = sorted(({**tests[s["ref"]], "before": tests[s["ref"]]["created_at"] < x["made_at"]} for s in steps if s["kind"] == "test" and s["ref"] in tests), key=lambda t: t["created_at"])
            end = next((s for s in steps if s["kind"] == "closed"), None)
            out.append({"id": x["id"], "made_at": x["made_at"], **last["body"], "written_at": last["at"], "fixed": _fixed(steps), "tests": ran, "orders": mine, "book": _book(cur, mine),
                        "notes": [{"id": s["id"], "text": s["body"]["text"], "at": s["at"]} for s in steps if s["kind"] == "note"],
                        "closed": None if end is None else {**end["body"], "at": end["at"]}})
    return out


def _fixed(steps: List[Mapping[str, Any]]) -> bool:
    return any(s["kind"] == "closed" or s["kind"] == "order" or (s["kind"] == "test" and not s["body"].get("before")) for s in steps)


def _last_price(symbols: List[str], now: float) -> Dict[str, float]:
    """The last finished close as it was traded, for the rules of the ideas that hold something. What is not known is left out."""
    out = {}
    for s in dict.fromkeys(symbols):
        try:
            f = prices.load([s], market.today(now) - timedelta(days=12), adjusted=False, now=now).get(s)
            c = None if f is None else f["Close"].dropna()
            if c is not None and len(c):
                out[s] = float(c.iloc[-1])
        except Exception as exc:                                     # an unknown price is said in the next step, never guessed
            logger.warning(f"ideas: no last price for {s}: {exc}")
    return out


def _finish(rows: List[Dict[str, Any]], now: float) -> List[Dict[str, Any]]:
    """Each idea with its next step. Prices are read outside the connection to the database."""
    sessions = agent_module("agency.sessions")
    last = _last_price([r["symbol"] for r in rows if r["book"]["held"] and not r["closed"]], now)
    for r in rows:
        first = min((f["filled_at"] for o in r["orders"] for f in o["fills"]), default=None)
        days = None if first is None else sessions.number(market.today(now)) - sessions.number(market.today(first.timestamp()))
        r["price"], r["days"] = last.get(r["symbol"]), days
        r["next"] = next_step(r, r["tests"], r["orders"], r["book"], r["price"], days, r["closed"] is not None)
    return rows


def listing() -> Dict[str, Any]:
    with connect() as conn:
        rows = _load(conn)
    rows = _finish(rows, clock.now())
    ended = [r["closed"]["end"] for r in rows if r["closed"]]
    return {"ideas": rows, "count": {"open": len(rows) - len(ended), **{k: ended.count(k) for k in ENDS}}}


def first(rows: List[Mapping[str, Any]]) -> Optional[Mapping[str, Any]]:
    """The open idea whose next step is the most urgent; the older one first."""
    mine = [r for r in rows if not r["closed"]]
    return min(mine, key=lambda r: (r["next"]["rank"], r["made_at"])) if mine else None


def one(idea: str) -> Optional[Dict[str, Any]]:
    with connect() as conn:
        rows = _load(conn, _id(idea))
        if not rows:
            return None
        found = {} if rows[0]["closed"] else _candidates(conn, rows[0])
    return {**_finish(rows, clock.now())[0], "candidates": found or {"orders": [], "tests": []}}


def _candidates(conn, r: Mapping[str, Any]) -> Dict[str, Any]:
    """Orders and tests of the same name that no idea has yet."""
    with dict_cursor(conn) as cur:
        cur.execute(r"""SELECT client_order_id AS id, symbol, side, quantity::float8 AS quantity, state, created_at FROM orders o
                       WHERE (replace(replace(symbol, '/', ''), '-', '') = %(n)s OR (asset_class = 'option' AND symbol ~ ('^' || %(u)s || '[0-9]{6}[CP][0-9]{8}$'))) AND created_at >= %(t)s
                         AND NOT EXISTS (SELECT 1 FROM idea_steps s WHERE s.kind = 'order' AND s.ref = o.client_order_id) ORDER BY created_at DESC LIMIT 20""",
                    {"n": norm_symbol(r["symbol"]), "u": re.escape(r["symbol"]), "t": r["made_at"]})
        orders = [dict(x) for x in cur.fetchall()]
        cur.execute("""SELECT run_id::text AS id, name, state, created_at FROM backtest_runs WHERE spec->'names' ? %s AND NOT run_id::text = ANY(%s) ORDER BY created_at DESC LIMIT 20""",
                    (r["symbol"], [t["id"] for t in r["tests"]]))
        return {"orders": orders, "tests": [{**x, "before": x["created_at"] < r["made_at"]} for x in map(dict, cur.fetchall())]}


# ── Writing ──────────────────────────────────────────────────────────────────


def _id(idea: str) -> str:
    try:
        return str(uuid.UUID(str(idea)))
    except ValueError:
        raise LookupError("no such idea") from None


def _add(conn, idea: str, kind: str, body: Mapping[str, Any], ref: Optional[str] = None) -> int:
    with conn.cursor() as cur:
        cur.execute("INSERT INTO idea_steps (idea_id, kind, ref, body, at) VALUES (%s, %s, %s, %s, to_timestamp(%s)) RETURNING id", (idea, kind, ref, jsonb(dict(body)), clock.now()))
        return int(cur.fetchone()[0])


def _open(conn, idea: str) -> Dict[str, Any]:
    """The idea, held for this transaction, or why it cannot be changed."""
    idea = _id(idea)
    with conn.cursor() as cur:
        cur.execute("SELECT pg_advisory_xact_lock(hashtext('idea'), hashtext(%s))", (idea,))
    rows = _load(conn, idea)
    if not rows:
        raise LookupError("no such idea")
    if rows[0]["closed"]:
        raise Refused("this idea is finished; write a new one")
    return rows[0]


def write(body: Mapping[str, Any]) -> str:
    c, idea = claim(body), str(uuid.uuid4())
    with connect() as conn, conn.cursor() as cur:
        cur.execute("INSERT INTO ideas (id, made_at) VALUES (%s, to_timestamp(%s))", (idea, clock.now()))
        _add(conn, idea, "written", c)
    return idea


def rewrite(idea: str, body: Mapping[str, Any]) -> None:
    c = claim(body)
    with connect() as conn:
        r = _open(conn, idea)
        if r["fixed"]:
            raise Refused("a test or an order rests on this text, so it stays as it is; write a new idea")
        _add(conn, r["id"], "written", c)


def note(idea: str, text: str) -> None:
    t = _text(text, "The note")
    with connect() as conn:
        _add(conn, _open(conn, idea)["id"], "note", {"text": t})


def link(idea: str, kind: str, ref: str) -> None:
    """Tie a test or an order to the idea. The same link twice is one link."""
    with connect() as conn:
        r = _open(conn, idea)
        if ref in [x["id"] for x in r["tests" if kind == "test" else "orders"]]:
            return
        with dict_cursor(conn) as cur:
            if kind == "test":
                cur.execute("SELECT created_at FROM backtest_runs WHERE run_id::text = %s", (ref,))
            else:
                cur.execute("SELECT created_at, symbol, asset_class FROM orders WHERE client_order_id = %s", (ref,))
            x = cur.fetchone()
            if x is None:
                raise LookupError(f"no such {kind}")
            before = x["created_at"] < r["made_at"]
            if kind == "order":
                under = re.sub(r"\d{6}[CP]\d{8}$", "", x["symbol"]) if x["asset_class"] == "option" else x["symbol"]
                if norm_symbol(under) != norm_symbol(r["symbol"]):
                    raise Refused(f"this order is in {x['symbol']}, the idea is about {r['symbol']}")
                if before:
                    raise Refused("this order was made before the idea was written down")
                cur.execute("SELECT 1 FROM idea_steps WHERE kind = 'order' AND ref = %s", (ref,))
                if cur.fetchone():
                    raise Refused("this order belongs to another idea")
        _add(conn, r["id"], kind, {"before": before} if kind == "test" else {}, ref)


def close(idea: str, end: str, lesson: str) -> None:
    if end not in ENDS:
        raise Refused("say whether the idea was right, wrong, unclear or given up")
    t = _text(lesson, "What you learned")
    with connect() as conn:
        r = _open(conn, idea)
        if any(o["state"] not in DEAD and o["state"] != "filled" for o in r["orders"]):
            raise Refused("an order of this idea is still open")
        if r["book"]["held"]:
            raise Refused("link the order that ended the position first" if r["book"]["apart"] else "the position is still open; its result is not known yet")
        if end != "dropped" and not r["book"]["traded"] and not any(t["state"] == "done" and not t["before"] for t in r["tests"]):
            raise Refused("nothing was tested or traded, so it can only be given up")
        _add(conn, r["id"], "closed", {"end": end, "lesson": t, "result": r["book"]["result"]})


__all__ = ["Refused", "claim", "close", "first", "link", "listing", "next_step", "note", "one", "rewrite", "rule_reached", "write"]
