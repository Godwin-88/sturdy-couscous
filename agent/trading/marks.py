"""What the book is worth now (plan JR1): quotes → Rust `risk::valuation` → ledger.

Before this, net worth was written only when an order filled, so the loss limits could
not see a loss. Now every cycle and every gate decision prices each holding at the side
where it could be closed, stores the mark, and writes net worth to `portfolio_state`.

Net worth never carries a guess: without a good quote for 15 minutes of market hours, or
after a jump over 20% seen only once, the value is `unknown`. The breaker then waits and
the gate refuses new risk; exits pass.

The high-water mark is the highest net worth at a fill or at the end of a day, and the
day's start is the last value before the day began, both corrected for capital that came
from outside, so that a deposit is not a profit and one bad quote sets no peak.
"""

from __future__ import annotations

from datetime import datetime, time, timezone
from typing import Any, Dict, Mapping, Optional

from loguru import logger

from ._compat import agent_module
from .db import LEDGER, dict_cursor, lock
from .quant import gateway

MULTIPLIER_SQL = "CASE WHEN asset_class = 'option' THEN 100 ELSE 1 END"
SIGN_SQL = "CASE WHEN direction = 'buy' THEN 1 ELSE -1 END"


def _market(now: float) -> tuple:
    """(whether the stock market is open, close of the last finished session)."""
    s = agent_module("agency.sessions")
    t = datetime.fromtimestamp(now, tz=timezone.utc)
    local = t.astimezone(s.NEW_YORK)
    day = local.date()
    if not (s.is_session(day) and local.time() >= s.CLOSE):
        day = s.add(day, -1)
    return s.place(t)[1], datetime.combine(day, time(16), tzinfo=s.NEW_YORK).timestamp()


def _epoch(t) -> Optional[float]:
    return t.timestamp() if t is not None else None


def _at(ts: float) -> datetime:
    return datetime.fromtimestamp(ts, tz=timezone.utc)


def cash(conn) -> float:
    """The balance. Read it under the ledger lock when something will be written from it."""
    with conn.cursor() as cur:
        cur.execute("SELECT cash_balance FROM portfolio_state ORDER BY id DESC LIMIT 1")
        row = cur.fetchone()
    return float(row[0]) if row else 0.0


def write_state(conn, balance, reason: str, flow=0, nav: Optional[float] = None, now: Optional[float] = None) -> None:
    """One `portfolio_state` row; net worth from the holdings' last marks unless given."""
    with conn.cursor() as cur:
        cur.execute(
            f"""INSERT INTO portfolio_state (cash_balance, nav, reason, flow, updated_at)
                SELECT %s, COALESCE(%s, %s + COALESCE(SUM(quantity * current_price * {SIGN_SQL} * {MULTIPLIER_SQL}), 0)),
                       %s, %s, COALESCE(%s, NOW()) FROM positions WHERE status = 'open'""",
            (balance, nav, balance, reason, flow, _at(now) if now is not None else None),
        )


def value(conn, quotes: Mapping[str, "gateway.Quote"], now: float) -> Dict[str, Any]:
    """Price every holding, store the marks and net worth. Returns the engine's answer plus
    its `request`, so the same quotes and the same value stand in the recorded decision."""
    lock(conn, LEDGER)
    with dict_cursor(conn) as cur:
        cur.execute(
            f"""SELECT id, ticker, COALESCE(asset_class, '') AS asset_class, quantity * {SIGN_SQL} AS qty,
                       {MULTIPLIER_SQL} AS mult, current_price, COALESCE(marked_at, opened_at) AS marked_at,
                       doubt_price, doubt_at
                FROM positions WHERE status = 'open' ORDER BY ticker"""
        )
        rows = cur.fetchall()
    from . import gate

    is_open, last_close = _market(now)
    positions = []
    for r in rows:
        q = quotes.get(r["ticker"])
        # A price of 0 before the first mark means "none yet", except for an option worth nothing.
        known = float(r["current_price"]) > 0 or r["asset_class"] == "option"
        positions.append({
            "symbol": r["ticker"], "asset_class": gate._ledger_asset_class(r["asset_class"], r["ticker"]),
            "quantity": float(r["qty"]), "multiplier": float(r["mult"]), "quote": q.to_dict() if q else None,
            "last": {"price": float(r["current_price"]), "ts": _epoch(r["marked_at"])} if known else None,
            "doubt": {"price": float(r["doubt_price"]), "ts": _epoch(r["doubt_at"])}
            if r["doubt_price"] is not None else None,
        })
    balance = cash(conn)
    request = {"cash": balance, "positions": positions, "now": now, "market_open": is_open,
               "last_close": last_close}
    v = gateway.value_book(request)
    with conn.cursor() as cur:
        for r, m in zip(rows, v["marks"]):
            q, st, d = quotes.get(r["ticker"]), m["status"], m["doubt"]
            if st == "fresh":
                cur.execute("UPDATE positions SET current_price = %s, marked_at = %s, doubt_price = NULL, "
                            "doubt_at = NULL WHERE id = %s", (m["price"], _at(m["ts"]), r["id"]))
            elif st == "doubt":
                cur.execute("UPDATE positions SET doubt_price = %s, doubt_at = %s WHERE id = %s",
                            (d["price"], _at(d["ts"]), r["id"]))
            if st != "held":
                cur.execute(
                    """INSERT INTO position_marks (position_id, symbol, status, price, bid, ask, mid, source,
                                                   quoted_at, marked_at) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
                    (r["id"], r["ticker"], st, m["price"], *((q.bid, q.ask, q.mid, q.source or None) if q else [None] * 4),
                     _at(q.ts) if q and isinstance(q.ts, (int, float)) and q.ts > 0 else None, _at(now)))
    write_state(conn, balance, "unknown" if v["unknown"] else "mark", nav=v["equity"], now=now)
    if v["unknown"]:
        logger.critical(f"the value of the book is not known, new risk is refused: {v['unknown']}")
    return {**v, "request": request}


def net_worth(conn) -> float:
    """The last known net worth; LookupError when the book has no value now. Nothing assumes a starting capital."""
    with conn.cursor() as cur:
        cur.execute("SELECT nav, reason FROM portfolio_state ORDER BY id DESC LIMIT 1")
        row = cur.fetchone()
    if row is None or row[0] is None or row[1] == "unknown":
        raise LookupError("the value of the book is not known now")
    return float(row[0])


def equity_series(conn, now: float) -> Dict[str, Optional[float]]:
    """Last net worth, high-water mark and start of the day, corrected for outside capital."""
    day = _at(now).replace(hour=0, minute=0, second=0, microsecond=0)
    with dict_cursor(conn) as cur:
        cur.execute(
            """WITH f AS (SELECT id, flow FROM portfolio_state WHERE flow <> 0),
                    first AS (SELECT MIN(updated_at) AS t FROM portfolio_state),
                    ends AS (  -- the last known value of each finished day, by index: one row read per day
                      SELECT e.id, e.nav FROM first,
                        generate_series(date_trunc('day', first.t, 'UTC') + INTERVAL '1 day', %(day)s, INTERVAL '1 day') d,
                        LATERAL (SELECT id, nav FROM portfolio_state p WHERE p.updated_at < d
                                 AND p.reason IS DISTINCT FROM 'unknown' ORDER BY p.updated_at DESC, p.id DESC LIMIT 1) e),
                    seen AS (
                      SELECT id, nav FROM portfolio_state WHERE reason IS NULL OR reason IN ('fill', 'flow')
                      UNION ALL SELECT id, nav FROM ends),
                    start AS (
                      SELECT id, nav FROM (
                        (SELECT id, nav, 1 AS o FROM portfolio_state WHERE updated_at < %(day)s
                           AND reason IS DISTINCT FROM 'unknown' ORDER BY updated_at DESC, id DESC LIMIT 1)
                        UNION ALL
                        (SELECT id, nav, 2 FROM portfolio_state WHERE updated_at >= %(day)s
                           AND reason IS DISTINCT FROM 'unknown' ORDER BY updated_at, id LIMIT 1)) x ORDER BY o LIMIT 1)
               SELECT (SELECT nav FROM portfolio_state ORDER BY id DESC LIMIT 1) AS last,
                      (SELECT MAX(nav + COALESCE((SELECT SUM(flow) FROM f WHERE f.id > seen.id), 0)) FROM seen) AS peak,
                      (SELECT nav + COALESCE((SELECT SUM(flow) FROM f WHERE f.id > start.id), 0) FROM start) AS day_start""",
            {"day": day},
        )
        r = cur.fetchone()
    return {k: float(x) if x is not None else None for k, x in r.items()}


def portfolio(conn) -> Dict[str, Any]:
    """Cash, holdings and net worth from the last marks, for sizing and display."""
    with dict_cursor(conn) as cur:
        cur.execute(
            f"""SELECT ticker, direction, quantity::float8, avg_entry_price::float8, current_price::float8,
                       (quantity * current_price * {MULTIPLIER_SQL})::float8 AS notional,
                       (quantity * (current_price - avg_entry_price) * {SIGN_SQL} * {MULTIPLIER_SQL})::float8 AS pnl
                FROM positions WHERE status = 'open'"""
        )
        positions = {r["ticker"]: dict(r) for r in cur.fetchall()}
    balance = cash(conn)
    signed = sum(p["notional"] * (1 if p["direction"] == "buy" else -1) for p in positions.values())
    return {"nav": balance + signed, "cash": balance, "positions": positions,
            "unrealised_pnl_usd": sum(p["pnl"] for p in positions.values())}


def opened_by(conn, agent: str) -> Dict[str, Any]:
    """`own`: what an agent's own fills left open, signed, never more than the book holds (a person may have sold some).
    `waiting`: names with an order of the agent that is not finished. After a split the book's share count is right and
    the sum of the fills is not, so the agent's part is its share of all fills of the open position."""
    with dict_cursor(conn) as cur:
        cur.execute(
            f"""WITH p AS (SELECT ticker, quantity * {SIGN_SQL} AS qty, opened_at FROM positions WHERE status = 'open'),
                     f AS (SELECT o.symbol, SUM(CASE WHEN o.side = 'buy' THEN o.filled_qty ELSE -o.filled_qty END) AS total,
                                  SUM(CASE WHEN o.agent_name = %(a)s THEN CASE WHEN o.side = 'buy' THEN o.filled_qty ELSE -o.filled_qty END ELSE 0 END) AS own
                           FROM orders o JOIN p ON p.ticker = o.symbol AND o.updated_at >= p.opened_at - INTERVAL '1 minute'
                           WHERE o.filled_qty > 0 GROUP BY 1)
                SELECT p.ticker, (p.qty * LEAST(1, GREATEST(0, f.own / NULLIF(f.total, 0))))::float8 AS own FROM p JOIN f ON f.symbol = p.ticker""", {"a": agent})
        own = {r["ticker"]: r["own"] for r in cur.fetchall() if r["own"]}
        cur.execute("SELECT DISTINCT symbol FROM orders WHERE agent_name = %s AND state IN ('proposed', 'pending_approval', 'accepted', 'submitted', 'partially_filled', 'unknown')", (agent,))
        return {"own": own, "waiting": {r["symbol"] for r in cur.fetchall()}}
