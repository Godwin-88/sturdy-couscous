"""Where paper orders go: the owner's choice on the Settings page.

Shares, funds and options take one route, crypto another. A route changes only while nothing of
that kind is held or on its way, because the ledger is compared with the broker it names.
Live trading ignores this: it needs the two switches in .env and goes where it always went.
"""

from __future__ import annotations

import os
from datetime import datetime, timezone
from typing import Any, Dict, Optional

from .db import GATE, LEDGER, dict_cursor, lock

STOCKS = ("simulated", "alpaca", "tradier")
CRYPTO = ("simulated", "alpaca", "binance_testnet", "bybit_testnet", "okx_demo")
OPTIONS = {"stocks": STOCKS, "crypto": CRYPTO}
OPEN_STATES = ("proposed", "pending_approval", "accepted", "submitted", "partially_filled", "unknown")


class RouteBusy(RuntimeError):
    pass


def kind(asset_class: str) -> str:
    return "crypto" if asset_class == "crypto" else "stocks"


def current(conn, share_lock: bool = False) -> Optional[Dict[str, Any]]:
    """The choice, or None when the owner has not made one (then .env decides, as before)."""
    with dict_cursor(conn) as cur:
        cur.execute("SELECT to_regclass('connector_choices') IS NOT NULL AS there")
        if not cur.fetchone()["there"]:
            return None
        cur.execute("SELECT value FROM connector_choices WHERE name = 'orders'" + (" FOR SHARE" if share_lock else ""))
        row = cur.fetchone()
    return dict(row["value"]) if row and row["value"] else None


def effective(chosen: Optional[Dict[str, Any]]) -> Dict[str, str]:
    """The broker each kind of paper order reaches now."""
    if chosen:
        return {k: chosen[k] for k in OPTIONS}
    real = os.getenv("ALPACA_PAPER_REAL_FILLS", "0").lower() in ("1", "true", "yes")
    return dict.fromkeys(OPTIONS, "alpaca" if real else "simulated")


def busy(conn, which: str) -> Dict[str, int]:
    crypto = "asset_class = 'crypto'" if which == "crypto" else "asset_class IS DISTINCT FROM 'crypto' AND asset_class IS DISTINCT FROM 'event'"
    with dict_cursor(conn) as cur:
        cur.execute(f"SELECT COUNT(*) AS n FROM positions WHERE status = 'open' AND {crypto}")
        held = cur.fetchone()["n"]
        cur.execute(f"SELECT COUNT(*) AS n FROM orders WHERE state = ANY(%s) AND {crypto}", (list(OPEN_STATES),))
        return {"held": held, "open_orders": cur.fetchone()["n"]}


def choose(conn, stocks: str, crypto: str, baselines: Dict[str, Dict[str, float]], who: str) -> Dict[str, Any]:
    """Store both routes; a kind that changes must be empty. `baselines` holds what each practice
    account contained before the first order."""
    from common.connectors import store

    new = {"stocks": stocks, "crypto": crypto}
    for k, v in new.items():
        if v not in OPTIONS[k]:
            raise ValueError(f"{v} cannot carry {k} orders")
    with conn.cursor() as cur:  # an order being created holds this row (Executor.submit)
        cur.execute("SELECT 1 FROM connector_choices WHERE name = 'orders' FOR UPDATE")
    lock(conn, GATE)
    lock(conn, LEDGER)
    old = current(conn) or {}
    before = effective(old)
    for k, v in new.items():
        b = busy(conn, k)
        if v != before[k] and any(b.values()):
            raise RouteBusy(f"You have {b['held']} {k} position(s) and {b['open_orders']} open order(s). "
                            f"Close them before {k} orders go somewhere else.")
        if any(b.values()):  # the route stays, but orders from before the first choice carry the old name
            crypto_only = "=" if k == "crypto" else "<>"
            with conn.cursor() as cur:
                for table, where in (("positions", "status = 'open'"), ("orders", "state = ANY(%(open)s)")):
                    cur.execute(f"UPDATE {table} SET venue = %(v)s WHERE {where} AND asset_class {crypto_only} 'crypto' "
                                "AND asset_class <> 'event'", {"v": v, "open": list(OPEN_STATES)})
    value: Dict[str, Any] = {**new, "baseline": {}, "since": {}}
    for k in new:
        kept = new[k] == before[k] and k in (old.get("since") or {})
        value["since"][k] = old["since"][k] if kept else datetime.now(timezone.utc).isoformat()
        value["baseline"][k] = old["baseline"][k] if kept else baselines.get(k, {})
    store.set_choice(conn, "orders", value, who)
    return value


def renew(conn, which: str, baseline: Dict[str, float], who: str) -> None:
    """The route stays but its account is a new one: what it holds now is the new starting point."""
    from common.connectors import store

    value = current(conn)
    if value:
        value["baseline"][which], value["since"][which] = baseline, datetime.now(timezone.utc).isoformat()
        store.set_choice(conn, "orders", value, who)
