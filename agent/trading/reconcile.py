"""Ledger-vs-broker reconciliation (Rust comparison), halting on a break.

With `TRADING_HALT_ON_RECON_BREAK=true` (the default) any break trips the
persisted kill switch: new orders stop until a person has looked.
"""

from __future__ import annotations

import os
import time
from typing import Any, Dict, Iterable, Mapping

from loguru import logger

from . import controls, expiry
from .db import dict_cursor, jsonb
from .quant import gateway


def norm_symbol(symbol: str) -> str:
    """Compare crypto pairs across spellings: BTC/USD, BTC-USD and BTCUSD are one symbol."""
    s = str(symbol or "").upper()
    for sep in ("/", "-"):
        if s.endswith(sep + "USD"):
            return s.replace(sep, "")
    return s


def ledger_positions(conn, venue: str = "alpaca") -> Dict[str, float]:
    with dict_cursor(conn) as cur:
        cur.execute(
            "SELECT ticker, direction, quantity FROM positions WHERE status = 'open' AND venue = %s", (venue,)
        )
        out: Dict[str, float] = {}
        for r in cur.fetchall():
            k = norm_symbol(r["ticker"])
            out[k] = out.get(k, 0.0) + float(r["quantity"]) * (1 if r["direction"] == "buy" else -1)
        return out


def broker_positions(raw: Iterable[Mapping[str, Any]]) -> Dict[str, float]:
    out: Dict[str, float] = {}
    for p in raw:
        k = norm_symbol(p["symbol"])
        out[k] = out.get(k, 0.0) + float(p["qty"])
    return out


def halt_on_break() -> bool:
    return os.getenv("TRADING_HALT_ON_RECON_BREAK", "true").strip().lower() in ("1", "true", "yes", "on")


def run(conn, broker_raw: Iterable[Mapping[str, Any]], venue: str = "alpaca",
        abs_tolerance: float = 1e-6, rel_tolerance: float = 1e-4) -> Dict[str, Any]:
    ledger, broker, awaiting = expiry.split_awaiting(conn, ledger_positions(conn, venue),
                                                     broker_positions(broker_raw), time.time())
    result = gateway.reconcile(ledger, broker, abs_tolerance, rel_tolerance)
    if awaiting:
        logger.warning(f"expired options not settled yet: {[a['symbol'] for a in awaiting]}")
    halted = False
    if not result["ok"] and halt_on_break():
        summary = ", ".join(f"{b['symbol']} {b['kind']} ({b['ledger_qty']:g} vs {b['broker_qty']:g})"
                            for b in result["breaks"][:5])
        controls.trip_kill_switch(conn, f"reconciliation break: {summary}", "reconciliation")
        halted = True
        logger.critical(f"reconciliation break, trading halted: {summary}")
    with conn.cursor() as cur:
        cur.execute("INSERT INTO reconciliation_runs (ok, checked, breaks, halted) VALUES (%s,%s,%s,%s)",
                    (result["ok"], result["checked"], jsonb(result["breaks"]), halted))
    return {**result, "halted": halted, "awaiting_assignment": awaiting}
