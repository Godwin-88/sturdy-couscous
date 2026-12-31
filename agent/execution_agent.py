"""
Execution Agent — hands risk-sized orders to the trading core.

Every order goes through agent/trading: an idempotent order row
(client_order_id = cycle:ticker:n), the Rust pre-trade risk gateway, the
agent's autonomy level (approval queue below L3), then the broker. Fills are
booked to the ledger exactly once. This agent no longer talks to brokers
itself, and there is no other submission path.

Brokers: simulated fills in paper mode (default); real Alpaca paper with
ALPACA_PAPER_REAL_FILLS=true; live only with ALPACA_LIVE=true *and*
TRADING_ALLOW_LIVE=true (see agent/trading/live.py).
"""

from __future__ import annotations

import os
from datetime import datetime, timezone
from typing import Any

from loguru import logger

try:  # imported as agent.execution_agent (API) or execution_agent (agent container)
    from agent.trading import oms, option_orders, packages, practice, reconcile, routes
    from agent.trading.db import connect
    from agent.trading.executor import Executor, OrderIntent
    from agent.trading.live import trading_mode
except ModuleNotFoundError as _e:
    if _e.name not in ("agent", "agent.trading"):
        raise
    from trading import oms, option_orders, packages, practice, reconcile, routes
    from trading.db import connect
    from trading.executor import Executor, OrderIntent
    from trading.live import trading_mode

DEFAULT_VENUE = os.getenv("DEFAULT_VENUE", "alpaca")
AGENT_NAME = os.getenv("EXECUTION_AGENT_NAME", "orchestrator")

# The signal schema's asset classes, in the executor's vocabulary. A class that is not
# listed passes through unchanged, so the executor still refuses what it does not know.
_ASSET_CLASS = {"equity_xstock": "equity"}

_ALPACA_TERMINAL = {"canceled": "cancelled", "cancelled": "cancelled", "expired": "expired",
                    "rejected": "broker_rejected", "broker_rejected": "broker_rejected"}


PRACTICE = ("tradier", "binance_testnet", "bybit_testnet", "okx_demo")


def _reported(order: dict, got: dict | None) -> dict | None:
    """A practice broker's answer in the words of `_book`."""
    if got is None:
        return None
    return {"id": f"{order['venue']}:{got['id']}", "status": got["end"] or "open", "filled_qty": got["qty"],
            "filled_avg_price": got["price"], "fee": got["fee"]}


class ExecutionAgent:
    def __init__(self, mode: str | None = None, venue: str = DEFAULT_VENUE, executor: Executor | None = None):
        self.mode = mode or trading_mode()
        self.venue = venue
        self.executor = executor or Executor(mode=self.mode)
        logger.info(f"ExecutionAgent in [{self.mode}] mode on [{self.venue}] (gated, autonomy per agent)")

    async def run(self, orders: list[dict], cycle_id: str = "") -> list[dict]:
        """Submit a cycle's risk-sized orders. Re-running the same cycle submits nothing twice."""
        results = []
        cycle = cycle_id or "adhoc"
        for n, order in enumerate(orders):
            ticker = order.get("ticker", "")
            asset_class = order.get("asset_class", "crypto" if ticker.upper().endswith("-USD") else "equity")
            intent = OrderIntent(
                agent_name=order.get("agent_name") or AGENT_NAME,
                symbol=order.get("venue_symbol") or ticker,
                side=order.get("direction", "buy"),
                quantity=order.get("quantity", 0),
                asset_class=_ASSET_CLASS.get(asset_class, asset_class),
                venue=order.get("venue", self.venue),
                cycle_id=cycle,
                client_order_id=oms.client_order_id(cycle, ticker, n),
                sector=order.get("sector"),
                meta={k: order.get(k) for k in ("strategy", "score", "kelly_fraction", "var_contribution",
                                                "kraken_pair", "win_prob", "agreement", "rationale",
                                                "components", "evidence", "confidence", "expected_edge", "regime",
                                                "round_trip_cost", "cost_detail")
                      if order.get(k) is not None},
            )
            res = await self.executor.submit(intent)
            logger.info(f"{res.client_order_id}: {res.state} ({res.reason or 'ok'})")
            results.append(res.to_dict())
        return results

    @staticmethod
    def _being_priced(o: dict) -> bool:
        """An option order still moving along its prices belongs to that task: between a cancel
        and the next attempt the broker's view would read as cancelled."""
        n = len((o.get("payload") or {}).get("ladder") or [])
        age = (datetime.now(timezone.utc) - o["created_at"]).total_seconds()
        return n > 0 and age < (n + 1) * (option_orders.STEP_SECONDS + 10)

    async def sync_open_orders(self) -> int:
        """Book fills that waited for the ledger, then poll the broker for orders still open."""
        oms.book_pending(self.executor.connect)
        with self.executor.connect() as conn:
            open_orders = oms.list_orders(conn, ["submitted", "partially_filled", "unknown"], limit=500)
        updated = 0
        for o in [o for o in open_orders if o["venue"] in PRACTICE]:
            try:
                updated += self._book(o["client_order_id"], _reported(o, await practice.PracticeBroker(o["venue"]).lookup(o)))
            except Exception as exc:  # asked again next cycle; the others go on
                logger.warning(f"order sync failed for {o['client_order_id']}: {exc}")
        broker = self._alpaca()
        if broker is None:
            return updated
        open_orders = [o for o in open_orders if o["venue"] not in (*PRACTICE, "simulated")]
        packages_seen = set()
        for o in open_orders:
            coid = o["client_order_id"]
            pkg = (o.get("payload") or {}).get("package")
            if self._being_priced(o):
                continue
            if pkg:  # a spread leg: the broker knows the package, which reports every leg
                if pkg in packages_seen:
                    continue
                packages_seen.add(pkg)
                updated += await self._sync_package(broker, pkg, o["payload"].get("attempts", 1))
                continue
            try:
                info = await option_orders.combined(broker.client, coid, (o.get("payload") or {}).get("attempts", 1))
            except Exception as exc:
                logger.warning(f"order sync failed for {coid}: {exc}")
                continue
            try:
                updated += self._book(coid, info)
            except Exception as exc:  # the broker reports it again next cycle; the others go on
                logger.error(f"fill of {coid} not booked: {exc}")
        return updated

    @staticmethod
    def _book(coid: str, info: dict | None) -> int:
        with connect() as conn:
            row = oms.get_order(conn, coid, for_update=True)
            if info is None:
                if row["state"] != "unknown":
                    return 0
                oms.transition(conn, coid, "submit_failed", {"sync": "not found at broker"},
                               reason="not found at broker")  # the broker never got it
                return 1
            updated = 0
            if row["state"] == "unknown":
                row = oms.transition(conn, coid, "submitted", {"sync": info["status"]}, broker_order_id=info["id"])
            if info["filled_qty"] > float(row["filled_qty"]) and info["filled_avg_price"]:
                row, applied = oms.record_cumulative_fill(conn, coid, info["filled_qty"], info["filled_avg_price"],
                                                          max(float(info.get("fee") or 0) - float(row["fees"] or 0), 0.0))
                updated += int(applied)
            end = _ALPACA_TERMINAL.get(info["status"])
            if end and row["state"] in ("submitted", "partially_filled"):
                oms.transition(conn, coid, end, {"sync": info["status"]})
                updated += 1
            return updated

    async def _sync_package(self, broker, pkg: str, attempts: int = 1) -> int:
        try:
            info = await option_orders.combined(broker.client, pkg, attempts)
        except Exception as exc:
            logger.warning(f"package sync failed for {pkg}: {exc}")
            return 0
        with connect() as conn:
            if info is None:
                n = 0
                for r in packages.leg_rows(conn, pkg):
                    if r["state"] == "unknown":
                        oms.transition(conn, r["client_order_id"], "submit_failed",
                                       {"sync": "not found at broker"}, reason="not found at broker")
                        n += 1
                return n
            try:
                return packages.book_broker_legs(conn, pkg, info)
            except Exception as exc:
                conn.rollback()
                logger.error(f"fills of package {pkg} not booked: {exc}")
                return 0

    async def mark_book(self) -> dict[str, Any]:
        """Net worth at today's prices, before anything is decided (plan JR1)."""
        return await self.executor.mark_book(self.venue)

    async def reconcile(self) -> dict[str, Any] | None:
        """Compare the ledger with the broker; a break trips the kill switch. Real brokers only."""
        runs = []
        with self.executor.connect() as conn:
            chosen = self.executor.chosen(conn) or {}
        for kind in routes.OPTIONS:
            name = chosen.get(kind)
            if name in PRACTICE:
                with self.executor.connect() as conn:
                    held = await practice.PracticeBroker(name).positions(conn, chosen["baseline"][kind], chosen["since"][kind])
                    runs.append(reconcile.run(conn, held, venue=name))
        broker = self._alpaca()
        if broker is not None:
            positions = await broker.client.get_positions()
            with self.executor.connect() as conn:
                runs.append(reconcile.run(conn, positions, venue="alpaca"))
        if not runs:
            return None
        return {"ok": all(r["ok"] for r in runs), "checked": sum(r["checked"] for r in runs),
                "breaks": [b for r in runs for b in r["breaks"]], "halted": any(r["halted"] for r in runs),
                "awaiting_assignment": [a for r in runs for a in r["awaiting_assignment"]]}

    def _alpaca(self):
        """The Alpaca broker if any kind of order goes there, else None."""
        for asset_class in ("equity", "crypto"):
            b = self.executor.broker_for(self.venue, asset_class)
            if b.real and getattr(b, "name", "") == "alpaca":
                return b
        return None
