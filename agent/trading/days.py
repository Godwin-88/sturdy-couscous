"""Why the book made or lost money each day (plan TDR1).

In the last twenty minutes of a session the book is written down once: what is held, its marks, and for an option the price of
the share, the volatility and the rate it was priced with. From one such state to the next the profit of each holding is split by
the engine (`risk/attribution.rs`): direction Δ·dS, movement ½Γ·dS², volatility, time; then dividends, trades of the day (fill price
to the close), costs (fees and the change of the spread), and what none of it explains. The parts add up to the ledger: marks,
fills and cash entries between the two states, each counted once by its number.

On a move beyond 2% or 3 volatility points the four terms are no longer the truth, and the exact split stands beside them.
A missing price is "not available", never zero; when the price is back, the days between are counted together.
"""

from __future__ import annotations

import math
from datetime import date, datetime, timedelta, timezone
from typing import Any, Dict, List, Mapping, Optional

from common import clock
from common.db import connect
from loguru import logger

from . import cases, market, marks, pricing_context as pc
from .db import dict_cursor, jsonb

PARTS = ("delta", "gamma", "vega", "theta", "income", "trades", "costs", "unexplained")
CAPITAL = ("opening", "deposit", "withdrawal", "transfer")      # money that came or went, neither won nor lost
OWN = {"dividend": "income", "interest": "income", "split": "income"}
LINK = "/results/days"
CENT = 0.01


def due(now: float) -> bool:
    place = market._sessions().place
    t = datetime.fromtimestamp(now, timezone.utc)
    return place(t)[1] and not place(t + timedelta(minutes=20))[1]


def keep(conn, quotes: Mapping[str, Any], valuation: Mapping[str, Any], now: float) -> bool:
    """Write the state of this session, in the transaction that has just valued the book (`marks.value`, which holds the
    ledger's lock). False when it is not yet time or already done."""
    if not due(now):
        return False
    day = market.today(now)
    with dict_cursor(conn) as cur:
        cur.execute("SELECT 1 FROM book_days WHERE session = %s", (day,))
        if cur.fetchone():
            return False
        cur.execute("SELECT coalesce(max(id), 0) AS n FROM cash_entries")
        last = cur.fetchone()["n"]
        cur.execute("INSERT INTO book_days (session, taken_at, nav, cash, last_cash) VALUES (%s, to_timestamp(%s), %s, %s, %s)",
                    (day, now, None if valuation.get("unknown") else valuation["equity"], marks.cash(conn), last))
        cur.execute(f"""SELECT ticker, COALESCE(asset_class, '') AS asset_class, quantity::float8 * {marks.SIGN_SQL} AS qty, {marks.MULTIPLIER_SQL} AS mult,
                               current_price::float8 AS price FROM positions WHERE status = 'open' AND quantity <> 0""")
        rows = cur.fetchall()
        fresh = {p["symbol"]: m["status"] == "fresh" for p, m in zip(valuation["request"]["positions"], valuation["marks"])}
        for r in rows:
            q, known = quotes.get(r["ticker"]), fresh.get(r["ticker"], False)
            option = r["asset_class"] == "option"
            cur.execute("""INSERT INTO day_states (session, symbol, asset_class, quantity, multiplier, mark, mid, spot, sigma, pricing)
                           VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
                        (day, r["ticker"], r["asset_class"], r["qty"], r["mult"], r["price"] if known else None, q.mid if known and q and q.mid > 0 else None,
                         q.underlying_price if option and q else None, q.implied_vol if option and q else None, jsonb(dict(q.pricing)) if option and q and q.pricing else None))
    return True


def _states(conn, where: str, args) -> List[Dict[str, Any]]:
    with dict_cursor(conn) as cur:
        cur.execute(f"SELECT s.*, b.taken_at, b.last_cash FROM day_states s JOIN book_days b USING (session) WHERE {where}", args)
        return [dict(r) for r in cur.fetchall()]


def _entries(conn, after: int, upto: int) -> List[Dict[str, Any]]:
    """Every cash entry between two states, with its fill and the symbol it belongs to."""
    with dict_cursor(conn) as cur:
        cur.execute("""SELECT c.id, c.amount::float8 AS amount, c.reason, c.fill_id, o.symbol, o.side, o.asset_class, o.client_order_id,
                              f.quantity::float8 AS quantity, f.price::float8 AS price, f.fee::float8 AS fee
                       FROM cash_entries c LEFT JOIN orders o ON o.client_order_id = c.client_order_id
                       LEFT JOIN fills f ON f.client_order_id = c.client_order_id AND f.fill_id = c.fill_id AND c.reason = 'fill'
                       WHERE c.id > %s AND c.id <= %s ORDER BY c.id""", (after, upto))
        out = [dict(r) for r in cur.fetchall()]
    for e in out:
        if e["reason"] in ("dividend", "split"):
            e["symbol"] = str(e["fill_id"]).split(":")[1]
    return out


def _seen(conn, coid: str, symbol: str) -> Mapping[str, Any]:
    """The option's quote in the decision about this order: with what it was closed."""
    with conn.cursor() as cur:
        cur.execute("""SELECT request->'quotes'->%s FROM risk_decisions WHERE client_order_id = ANY(%s) ORDER BY id DESC LIMIT 1""",
                    (symbol, [coid, coid.split(":leg")[0]]))
        row = cur.fetchone()
    return (row[0] if row else None) or {}


def split(before: Optional[Mapping[str, Any]], after: Optional[Mapping[str, Any]], entries: List[Mapping[str, Any]], days: float,
          closed: Mapping[str, Any] = {}) -> Dict[str, Any]:
    """Profit of one symbol between two states by cause. `closed`: {spot, sigma} of an option that is no longer held."""
    from quant_engine import hedging

    fills = [e for e in entries if e["reason"] == "fill"]
    kind = (after or before or {}).get("asset_class") or (fills[0]["asset_class"] if fills else "")
    mult = float((after or before or {}).get("multiplier") or (100.0 if kind == "option" else 1.0))
    q0, q1 = float(before["quantity"]) if before else 0.0, float(after["quantity"]) if after else 0.0
    m0 = float(before["mark"]) if before else 0.0
    m1 = float(after["mark"]) if after else 0.0
    cash = sum(e["amount"] for e in entries if e["reason"] not in CAPITAL)
    out: Dict[str, Any] = {"pnl": (q1 * m1 - q0 * m0) * mult + cash, **dict.fromkeys(PARTS), "large": False, "exact": None, "why": None}
    signed = [(float(e["quantity"]) * (1 if e["side"] == "buy" else -1), float(e["price"])) for e in fills]
    net = sum(s for s, _ in signed)
    divided = any(e["reason"] == "split" for e in entries)
    if divided and (kind == "option" or not q0):
        return {**out, "why": "the shares were split"}
    ratio = (q1 - net) / q0 if divided else 1.0
    if not divided and abs(q0 + net - q1) > 1e-6 * max(1.0, abs(q0), abs(q1)):
        return {**out, "why": "the holding changed without a trade"}
    held = q0 * ratio
    # The middle of the quote moves by cause; the distance of the mark from it is a cost.
    c0 = (float(before["mid"]) if before and before.get("mid") else m0) / ratio
    if after:
        c1 = float(after["mid"]) if after.get("mid") else m1
    elif signed:
        c1 = m1 = signed[-1][1]             # closed: its last trade is its last price
    else:
        return {**out, "why": "the holding is gone without a trade"}
    p = dict.fromkeys(PARTS, 0.0)
    p["income"] = sum(e["amount"] for e in entries if e["reason"] in OWN)
    p["trades"] = sum(s * (c1 - x) for s, x in signed) * mult
    p["costs"] = -sum(float(e["fee"] or 0) for e in fills) + (q1 * (m1 - c1) - held * (m0 / ratio - c0)) * mult
    if held and kind == "option":
        end = after or closed
        if not (before.get("spot") and before.get("sigma") and before.get("pricing") and end.get("spot") and end.get("sigma")):
            return {**out, "why": "the share's price or the option's volatility is missing at one end"}
        # The contract as it stood at the start; its clock runs from that day.
        c = pc.contract(before["symbol"], float(before["spot"]), float(before["sigma"]), before["pricing"], before["taken_at"].timestamp())
        s = hedging.split(c, float(end["spot"]), float(end["sigma"]), days, held * mult, (c0, c1))
        p.update({k: s[k] for k in ("delta", "gamma", "vega", "theta")})
        out.update(large=s["large"], exact={**s["exact"], "quotes": s["quotes"]})
    elif held:
        p["delta"] = held * (c1 - c0) * mult
        out["large"] = abs(c1 / c0 - 1) > 0.02 if c0 > 0 else False
    p["unexplained"] = out["pnl"] - sum(p.values())
    return {**out, **p}


def settle(conn, session: date) -> List[Dict[str, Any]]:
    """Results of one stored session. A symbol is measured from its last state with a price."""
    with conn.cursor() as cur:
        cur.execute("SELECT last_cash, taken_at FROM book_days WHERE session = %s", (session,))
        upto, at = cur.fetchone()
        cur.execute("SELECT session, last_cash FROM book_days WHERE session < %s ORDER BY session", (session,))
        earlier = cur.fetchall()
    at_cash = dict(earlier)
    if not earlier:
        return []                            # the first state: nothing to compare with
    now = {r["symbol"]: r for r in _states(conn, "session = %s", (session,))}
    prev_day, prev_cash = earlier[-1]
    past: Dict[str, Dict[str, Any]] = {}
    for r in _states(conn, "session < %s AND session > %s ORDER BY session", (session, session - timedelta(days=60))):
        if r["mark"] is not None:            # newest with a price wins
            past[r["symbol"]] = r
    lately = {r["symbol"] for r in _states(conn, "session = %s", (prev_day,))}
    with conn.cursor() as cur:               # symbols whose loss is still to be told: no result since their last state
        cur.execute("SELECT symbol, max(session) FROM day_results GROUP BY symbol")
        told = dict(cur.fetchall())
    entries, out = _entries(conn, prev_cash, upto), []
    traded = {e["symbol"] for e in entries if e["symbol"]}
    open_since = {s for s, r in past.items() if s not in lately and r["session"] >= told.get(s, r["session"]) and s in now}
    for s in sorted({*now, *lately, *traded, *open_since}):
        after = now.get(s)
        if after is not None and after["mark"] is None:
            continue                         # its days are counted together once it has a price again
        before = past.get(s)
        since = before["session"] if before and (told.get(s) is None or before["session"] >= told[s]) else None
        if since is None:
            before = None
        # Not seen with a price before: everything since its last result, or since the record began.
        cash0 = before["last_cash"] if before else at_cash[told[s]] if s in told else earlier[0][1]
        mine = [e for e in (entries if cash0 >= prev_cash else _entries(conn, cash0, upto)) if e["symbol"] == s]
        if before is None and after is None and not mine:
            continue
        if before is None and abs(sum(e["quantity"] * (1 if e["side"] == "buy" else -1) for e in mine if e["reason"] == "fill") - (after["quantity"] if after else 0.0)) > 1e-6:
            continue                         # held since before its first price: its result begins with the next state
        closed: Dict[str, Any] = {}
        if after is None and (o := pc.parse(s)) and mine:
            last = [e for e in mine if e["reason"] == "fill"]
            q = _seen(conn, last[-1]["client_order_id"], s) if last else {}
            closed = {"spot": q.get("underlying_price"), "sigma": q.get("implied_vol")}
        days = (at.date() - before["taken_at"].date()).days if before else 0
        try:
            r = split(before, after, mine, days, closed)
        except ValueError as exc:
            logger.warning(f"{s}: the day's result could not be split: {exc}")
            worth = lambda x: x["quantity"] * x["mark"] * x["multiplier"] if x else 0.0      # noqa: E731
            r = {"pnl": worth(after) - worth(before) + sum(e["amount"] for e in mine if e["reason"] not in CAPITAL),
                 **dict.fromkeys(PARTS), "large": False, "exact": None, "why": str(exc)}
        out.append({"symbol": s, "since": since, "underlying": o.underlying if (o := pc.parse(s)) else s, **r})
    own = sum(e["amount"] for e in entries if not e["symbol"] and e["reason"] not in CAPITAL)
    if own:
        out.append({"symbol": "", "since": prev_day, "underlying": "", "pnl": own, **dict.fromkeys(PARTS, 0.0), "income": own, "large": False, "exact": None, "why": None})
    with conn.cursor() as cur:
        for r in out:
            cur.execute("""INSERT INTO day_results (session, symbol, since, underlying, pnl, delta, gamma, vega, theta, income, trades, costs, unexplained, large, exact, why)
                           VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) ON CONFLICT DO NOTHING""",
                        (session, r["symbol"], r["since"], r["underlying"], r["pnl"], *(r[k] for k in PARTS), r["large"], jsonb(r["exact"]) if r["exact"] else None, r["why"]))
    return out


def odd(rows: List[Mapping[str, Any]]) -> Optional[float]:
    """What no cause explains, when it is above 10% of the day's gross result and $50 on a day without a large move."""
    if not rows or any(r["large"] for r in rows) or any(r["unexplained"] is None for r in rows):
        return None
    left, gross = sum(r["unexplained"] for r in rows), sum(abs(r["pnl"]) for r in rows)
    return left if abs(left) > max(50.0, 0.1 * gross) else None


def run(now: Optional[float] = None) -> List[date]:
    """Results of every stored session that has none, oldest first. Cheap when nothing is due."""
    now = clock.now() if now is None else now
    done = []
    with connect() as conn, conn.cursor() as cur:
        cur.execute("""SELECT session FROM book_days b WHERE session > (SELECT min(session) FROM book_days)
                         AND NOT EXISTS (SELECT 1 FROM day_results r WHERE r.session = b.session)
                         AND (EXISTS (SELECT 1 FROM day_states s WHERE s.session = b.session) OR b.last_cash > (SELECT last_cash FROM book_days p WHERE p.session < b.session ORDER BY session DESC LIMIT 1)
                              OR EXISTS (SELECT 1 FROM day_states s WHERE s.session = (SELECT max(session) FROM book_days p WHERE p.session < b.session)))
                       ORDER BY session""")
        waiting = [r[0] for r in cur.fetchall()]
    for day in waiting:
        with connect() as conn:
            rows = settle(conn, day)
            if left := odd(rows):
                cases.note(conn, "unexplained", f"${abs(left):,.0f} of the result of {day} has no cause: look at the prices of that day", f"{LINK}/{day}", now, key=str(day))
        if rows:
            done.append(day)
    return done


def checked(conn, session: date, rows: List[Mapping[str, Any]]) -> Dict[str, Any]:
    """The day against the ledger: change of net worth without capital, and the difference to the sum of the rows."""
    with conn.cursor() as cur:
        cur.execute("SELECT session, nav, last_cash FROM book_days WHERE session <= %s ORDER BY session DESC LIMIT 2", (session,))
        two = cur.fetchall()
        if len(two) < 2:
            return {"ledger": None, "why": "the first day of the record"}
        (_, nav1, last1), (prev, nav0, last0) = two
        if nav1 is None or nav0 is None:
            return {"ledger": None, "since": prev, "why": "a holding had no price at the start or the end"}
        cur.execute("SELECT coalesce(sum(amount), 0)::float8 FROM cash_entries WHERE id > %s AND id <= %s AND reason = ANY(%s)", (last0, last1, list(CAPITAL)))
        ledger = nav1 - nav0 - cur.fetchone()[0]
    gap = ledger - sum(r["pnl"] for r in rows)
    return {"ledger": ledger, "since": prev, "gap": gap, "adds_up": abs(gap) <= CENT, "why": None}


def _total(rows: List[Mapping[str, Any]]) -> Dict[str, Any]:
    whole = not any(r["unexplained"] is None for r in rows)
    return {"pnl": sum(r["pnl"] for r in rows), **{k: sum(r[k] for r in rows) if whole else None for k in PARTS},
            "why": None if whole else "not available for " + ", ".join(r["symbol"] for r in rows if r["unexplained"] is None)}


def listing(conn, limit: int = 250) -> List[Dict[str, Any]]:
    """Days, newest first, with their total by cause."""
    with dict_cursor(conn) as cur:
        cur.execute("SELECT session, nav FROM book_days ORDER BY session DESC LIMIT %s", (limit,))
        days = [dict(r) for r in cur.fetchall()]
        cur.execute("SELECT * FROM day_results WHERE session = ANY(%s)", ([d["session"] for d in days],))
        rows = [dict(r) for r in cur.fetchall()]
        cur.execute("SELECT session, count(*) AS n FROM day_notes GROUP BY session")
        notes = {r["session"]: r["n"] for r in cur.fetchall()}
    out = []
    for d in days:
        mine = [r for r in rows if r["session"] == d["session"]]
        out.append({"session": d["session"].isoformat(), "worth": d["nav"], "holdings": sum(1 for r in mine if r["symbol"]), "large": any(r["large"] for r in mine),
                    "notes": notes.get(d["session"], 0), "first": d is days[-1] and not mine, **_total(mine)})
    return out


def one(conn, session: date) -> Optional[Dict[str, Any]]:
    with dict_cursor(conn) as cur:
        cur.execute("SELECT taken_at, nav FROM book_days WHERE session = %s", (session,))
        head = cur.fetchone()
        if head is None:
            return None
        cur.execute("SELECT * FROM day_results WHERE session = %s ORDER BY abs(pnl) DESC", (session,))
        rows = [dict(r) for r in cur.fetchall()]
        cur.execute("SELECT symbol FROM day_states WHERE session = %s AND mark IS NULL", (session,))
        silent = [r["symbol"] for r in cur.fetchall()]
        cur.execute("SELECT id, note, written_by, written_at FROM day_notes WHERE session = %s ORDER BY id", (session,))
        notes = [{**r, "written_at": r["written_at"].isoformat()} for r in cur.fetchall()]
        cur.execute("""SELECT o.client_order_id, o.symbol, o.side, o.filled_qty::float8 AS quantity, o.avg_fill_price::float8 AS price, o.agent_name, o.payload->>'strategy' AS source,
                              o.payload->>'rationale' AS rationale, o.payload->>'thesis' AS thesis, o.state FROM orders o
                       WHERE (o.created_at AT TIME ZONE 'America/New_York')::date = %s ORDER BY o.created_at""", (session,))
        orders = [dict(r) for r in cur.fetchall()]
    sides: Dict[str, List[dict]] = {}
    for r in rows:
        sides.setdefault(r["underlying"], []).append(r)
    check = checked(conn, session, rows)
    return {"session": session.isoformat(), "taken_at": head["taken_at"].isoformat(), "worth": head["nav"], "total": _total(rows),
            "check": {**check, "since": check["since"].isoformat() if check.get("since") else None},
            "rows": [{k: (v.isoformat() if isinstance(v, date) else v) for k, v in r.items()} for r in rows],
            "names": [{"underlying": u, **_total(x)} for u, x in sides.items() if u], "no_price": silent, "notes": notes, "orders": orders}


def write(conn, session: date, note: str, who: str, now: float) -> int:
    text = str(note or "").strip()
    if not 1 <= len(text) <= 4000:
        raise ValueError("a note has 1 to 4,000 characters")
    with conn.cursor() as cur:
        cur.execute("INSERT INTO day_notes (session, note, written_by, written_at) VALUES (%s, %s, %s, to_timestamp(%s)) RETURNING id", (session, text, str(who)[:100], now))
        return int(cur.fetchone()[0])


__all__ = ["checked", "due", "keep", "listing", "odd", "one", "run", "settle", "split", "write"]
