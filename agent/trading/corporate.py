"""Splits, dividends and interest in our own books (plan BR6).

A real broker books these itself and reconciliation finds them; a simulated book has nobody else, so without this a
split reads as a loss of half the position and a dividend as a loss of its amount. The change of net worth is then

    ΔV = Σ φ (ΔS + D) + B (e^(r Δt) − 1) − costs         (Baxter & Rennie ch. 3 and 4.2: self-financing)

and nothing else; `backtest/loop.py` checks it to the cent every day. Each booking is a row of `cash_entries`
with its reason, never an order."""

from __future__ import annotations

import math
from datetime import date, timezone
from decimal import Decimal
from typing import Any, Dict, Iterable, List, Optional, Tuple

from common import clock
from loguru import logger

from . import marks, oms
from .db import LEDGER, dict_cursor, lock

BORROW_SPREAD = 0.015       # a year, above the bill rate, on money the book owes
SHORT_FEE = 0.0025          # a year, on shares sold short: the engine's own borrow_rate_annual
DAYS = 365.0


def _open(conn, symbol: Optional[str] = None) -> List[Dict[str, Any]]:
    with dict_cursor(conn) as cur:
        cur.execute(f"""SELECT id, ticker, quantity, avg_entry_price, current_price, direction, quantity * {marks.SIGN_SQL} AS signed
                        FROM positions WHERE status = 'open' AND asset_class NOT IN ('option', 'event') AND (%s::text IS NULL OR ticker = %s)
                        ORDER BY ticker""", (symbol, symbol))
        return [dict(r) for r in cur.fetchall()]


def ex_day(conn, symbol: str, day: date, actions: Iterable[Tuple[date, str, float]]) -> float:
    """Book what goes ex on `day` for an open holding: the shares change with a split, a dividend is paid on the shares
    held before the open. Returns the cash. Safe to repeat: an action is booked once per name and day."""
    cash = 0.0
    lock(conn, LEDGER)
    for d, kind, value in sorted(actions):
        if d != day:
            raise ValueError(f"{symbol}: the {kind} of {d} is not one of {day}")
        ref = f"{kind}:{symbol}:{day}"
        with conn.cursor() as cur:
            cur.execute("SELECT 1 FROM cash_entries WHERE fill_id = %s", (ref,))
            if cur.fetchone():
                continue
        for p in _open(conn, symbol):
            if kind == "split":
                with conn.cursor() as cur:
                    cur.execute("UPDATE positions SET quantity = quantity * %s, avg_entry_price = avg_entry_price / %s, current_price = current_price / %s, "
                                "doubt_price = NULL, doubt_at = NULL WHERE id = %s", (value, value, value, p["id"]))
                oms.move_cash(conn, Decimal(0), "split", fill_id=ref, by="corporate", state="corporate")
            else:
                amount = Decimal(str(float(p["signed"]) * value))      # a short pays it
                oms.move_cash(conn, amount, "dividend", fill_id=ref, by="corporate", state="corporate")
                cash += float(amount)
    return cash


def interest(conn, rate: float, days: float, ref: str) -> float:
    """What the cash earned over `days` at the continuous yearly `rate`, what was owed cost, and what borrowed shares cost."""
    if not (math.isfinite(rate) and days >= 0):
        raise ValueError("interest needs a finite rate and days ≥ 0")
    lock(conn, LEDGER)
    with conn.cursor() as cur:
        cur.execute("SELECT 1 FROM cash_entries WHERE fill_id = %s", (ref,))
        if cur.fetchone():
            return 0.0
    balance = marks.cash(conn)
    short = sum(-float(p["signed"]) * float(p["current_price"]) for p in _open(conn) if p["signed"] < 0)
    amount = balance * math.expm1((rate if balance >= 0 else rate + BORROW_SPREAD) * days / DAYS) - short * math.expm1(SHORT_FEE * days / DAYS)
    oms.move_cash(conn, Decimal(str(amount)), "interest", fill_id=ref, by="corporate", state="corporate")
    return amount


def book(conn_factory, now: Optional[float] = None) -> Dict[str, Any]:
    """Once a day for a simulated book in use: everything since the last booking. The agent's cycle calls it."""
    from . import market, pricing_context, prices

    now = clock.now() if now is None else now
    today = market.today(now)
    with conn_factory() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT max(fill_id) FROM cash_entries WHERE reason = 'interest' AND fill_id LIKE 'interest:%%'")
            last = cur.fetchone()[0]
            cur.execute("SELECT min(created_at) FROM cash_entries")
            first = cur.fetchone()[0]
        held = {p["ticker"] for p in _open(conn)}
    since = date.fromisoformat(last.split(":", 1)[1]) if last else first.astimezone(timezone.utc).date() if first else today
    if since >= today:
        return {"cash": 0.0, "interest": 0.0, "days": 0}
    rate = pricing_context.bill_rate(now)
    acts = prices.actions(held, since, today) if held else {}
    out = {"cash": 0.0, "interest": 0.0, "days": (today - since).days}
    with conn_factory() as conn:
        for s, rows in sorted(acts.items()):
            for d in sorted({r[0] for r in rows}):
                with conn.cursor() as cur:          # bought on the day or later: not its holder before the open
                    cur.execute("SELECT opened_at FROM positions WHERE ticker = %s AND status = 'open'", (s,))
                    opened = cur.fetchone()
                if opened and market.today(opened[0].timestamp()) < d:
                    out["cash"] += ex_day(conn, s, d, [r for r in rows if r[0] == d])
        out["interest"] = interest(conn, rate, out["days"], f"interest:{today}")
    logger.info(f"booked for {out['days']} days: interest {out['interest']:+.2f}, dividends {out['cash']:+.2f}")
    return out


__all__ = ["BORROW_SPREAD", "SHORT_FEE", "book", "ex_day", "interest"]
