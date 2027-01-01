"""The only path from an order intent to a broker (integration plan Step 2, option A).

    intent ─> idempotent order row ─> Rust risk gate ─> autonomy policy
           ─> (approval queue) ─> broker ─> exactly-once fills ─> ledger

Every step is recorded in Postgres (orders, order_events, risk_decisions,
fills) and each decision is appended to the EvidenceChain.
"""

from __future__ import annotations

import asyncio
import math
import os
from dataclasses import dataclass, field
from typing import Any, Awaitable, Callable, Dict, Mapping, Optional

from common import clock, events
from loguru import logger

from . import assets, comparison, controls, days, gate, market, marks, oms, option_orders, pricing_context, routes, thesis
from .brokers import AlpacaBroker, Broker, BrokerResult, KrakenBroker, SimulatedBroker
from .db import Busy, connect
from .live import LiveTradingNotAllowed, trading_mode
from .quant import engine_build, engine_version, gateway

QuoteFn = Callable[[Mapping[str, str]], Awaitable[Dict[str, "gateway.Quote"]]]
CONFIRM_SECONDS = 31.0  # the engine wants the second reading at least 30 s after the first
EvidenceFn = Callable[[str, Dict[str, Any]], None]


@dataclass
class OrderIntent:
    agent_name: str
    symbol: str
    side: str
    quantity: float
    asset_class: str = "equity"
    order_type: str = "market"
    limit_price: Optional[float] = None
    venue: str = "alpaca"
    cycle_id: Optional[str] = None
    client_order_id: Optional[str] = None
    sector: Optional[str] = None
    meta: Dict[str, Any] = field(default_factory=dict)
    thesis: Optional[str] = None          # bet, exit, hedge or arbitrage (thesis.py); without it the order is refused

    def problems(self) -> list:
        """Reasons this intent cannot even be recorded as an order."""
        out = []
        try:
            q = float(self.quantity)
        except (TypeError, ValueError):
            q = float("nan")
        if not (math.isfinite(q) and 0 < q < 1e12):
            out.append(f"quantity must be a positive finite number, got {self.quantity!r}")
        if self.side not in ("buy", "sell"):
            out.append(f"side must be buy or sell, got {self.side!r}")
        if self.asset_class not in ("equity", "option", "crypto", "event"):
            out.append(f"unsupported asset class {self.asset_class!r}")
        else:
            # The symbol says what it is; a caller cannot declare a future to be a share.
            actual, why = assets.resolve(self.symbol, self.asset_class)
            if why:
                out.append(why)
            else:
                self.asset_class = actual
        if self.order_type not in ("market", "limit"):
            out.append(f"unsupported order type {self.order_type!r}")
        if self.order_type == "limit" and not (
            isinstance(self.limit_price, (int, float)) and math.isfinite(self.limit_price) and self.limit_price > 0
        ):
            out.append("limit orders need a positive finite limit_price")
        if not str(self.symbol or "").strip() or len(str(self.symbol)) > 32:
            out.append("symbol must be 1-32 characters")
        if not str(self.agent_name or "").strip():
            out.append("agent_name is required")
        if why := thesis.problem(self.thesis, self.agent_name, self.meta):
            out.append(why)
        return out

    def proposal(self) -> "gateway.OrderProposal":
        inst = gate.instrument_for(self.symbol, self.asset_class, self.sector)
        return gateway.OrderProposal(inst, self.side, float(self.quantity), self.order_type, self.limit_price,
                                     source=self.agent_name)


@dataclass
class ExecutionResult:
    client_order_id: str
    state: str
    created: bool
    approved: Optional[bool] = None
    reason: Optional[str] = None
    broker_order_id: Optional[str] = None
    filled_qty: float = 0.0
    avg_fill_price: Optional[float] = None
    order: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        d = dict(self.__dict__)
        d.pop("order", None)
        return d


_tasks: set = set()


def background(coro) -> None:
    """Run on the current loop, keeping a reference so the task is not collected."""
    t = asyncio.get_running_loop().create_task(coro)
    _tasks.add(t)
    t.add_done_callback(_tasks.discard)


def paper_broker(name: str) -> Broker:
    """The broker of a route chosen on the Settings page."""
    if name == "alpaca":
        return AlpacaBroker()
    if name == "simulated":
        return SimulatedBroker()
    from .practice import PracticeBroker

    return PracticeBroker(name)


def default_broker(venue: str, mode: str, chosen: Optional[Mapping[str, Any]] = None,
                   asset_class: str = "equity") -> Broker:
    if chosen and mode != "live" and venue != "dreamdex":
        return paper_broker(chosen[routes.kind(asset_class)])
    real_paper = os.getenv("ALPACA_PAPER_REAL_FILLS", "0").lower() in ("1", "true", "yes")
    if venue == "alpaca" and (mode == "live" or real_paper):
        return AlpacaBroker()
    if venue == "kraken" and mode == "live":
        return KrakenBroker()
    if venue == "dreamdex":  # the relay itself is paper (DRY_RUN) or live
        from .events import DreamdexBroker

        return DreamdexBroker()
    return SimulatedBroker()


async def default_quotes(symbols: Mapping[str, str], broker: Broker,
                         chosen: Optional[Mapping[str, Any]] = None) -> Dict[str, "gateway.Quote"]:
    """Quotes for every symbol the gate needs; event contracts always come from the relay book.
    With routes chosen, each kind is priced where it trades: an exchange's own book for its crypto,
    Alpaca for shares and options at a broker, the last close in the simulation."""
    from . import events, quotes

    if chosen:
        out: Dict[str, gateway.Quote] = events.event_quotes(ev) if (ev := [s for s, a in symbols.items() if a == "event"]) else {}
        for kind in routes.OPTIONS:
            mine = {s: a for s, a in symbols.items() if a != "event" and routes.kind(a) == kind}
            if not mine:
                continue
            if chosen[kind] == "simulated":
                out.update(quotes.close_proxy_quotes(mine))
            elif chosen[kind] in ("alpaca", "tradier"):
                out.update(quotes.alpaca_quotes(mine))
            else:
                out.update(await paper_broker(chosen[kind]).quotes(mine))
        return out

    ev = [s for s, ac in symbols.items() if ac == "event"]
    rest = {s: ac for s, ac in symbols.items() if ac != "event"}
    out: Dict[str, gateway.Quote] = events.event_quotes(ev) if ev else {}
    if rest:
        if broker.name == "dreamdex":  # held stocks/options: broker quotes if configured, else the close proxy
            got = quotes.alpaca_quotes(rest)
            missing = [s for s in rest if s not in got]
            out.update(got)
            if missing:
                out.update(quotes.close_proxy_quotes(missing))
        else:
            out.update(quotes.alpaca_quotes(rest) if broker.real else quotes.close_proxy_quotes(rest))
    return out


def evidence_chain_recorder(kind: str, payload: Dict[str, Any]) -> None:
    """Append a trading decision to the EvidenceChain (Postgres); never blocks trading:
    the decision is already in orders / order_events / risk_decisions."""
    try:
        from . import evidence

        evidence.append("graphalpha:trading", payload.get("cycle_id") or payload.get("client_order_id") or "trading",
                        kind, [payload])
    except Exception as exc:
        logger.warning(f"EvidenceChain append failed (decision is still in Postgres): {exc}")


class Executor:
    def __init__(
        self,
        broker: Optional[Broker] = None,
        quote_fn: Optional[QuoteFn] = None,
        conn_factory=connect,
        mode: Optional[str] = None,
        evidence: Optional[EvidenceFn] = evidence_chain_recorder,
        clock: Callable[[], float] = clock.now,
    ):
        self.mode = mode or trading_mode()
        self._broker = broker
        self._quote_fn = quote_fn
        self.connect = conn_factory
        self.evidence = evidence
        self.clock = clock

    def chosen(self, conn, share_lock: bool = False) -> Optional[Dict[str, Any]]:
        """The owner's routes for paper orders; none in live mode or with a broker given to us."""
        return None if self._broker or self.mode == "live" else routes.current(conn, share_lock)

    def broker_for(self, venue: str, asset_class: str = "equity") -> Broker:
        if self._broker:
            return self._broker
        with self.connect() as conn:
            return default_broker(venue, self.mode, self.chosen(conn), asset_class)

    async def quotes_for(self, intents, broker: Broker) -> Dict[str, "gateway.Quote"]:
        """Quotes for the orders, their underlyings, every holding and every order on its way.

        Fetched with no transaction open, and the price history with them, so nobody waits for
        the network behind the gate's lock. A failure gives no quotes, which the gate refuses."""
        need: Dict[str, str] = {}

        def add(sym: str, ac: str) -> None:
            need.setdefault(sym, ac)
            inst = gate.instrument_for(sym, ac)
            if inst.option:
                need.setdefault(inst.underlying, "equity")

        for it in intents:
            add(it.symbol, it.asset_class)
        with self.connect() as conn:
            snap = gate.snapshot(conn, self.clock())
            limits = controls.load_limits(conn)
            chosen = self.chosen(conn)
        book = [*snap.holdings, *snap.open_orders]
        for h in book:
            add(h.instrument.symbol, h.instrument.asset_class)
        with events.span("quotes", symbols=sorted(need), asked=len(need), venue=broker.name, step="order" if intents else "valuation") as ev:
            try:
                quotes = await (self._quote_fn(need) if self._quote_fn is not None else default_quotes(need, broker, chosen) if chosen else default_quotes(need, broker))
            except Exception as exc:
                logger.error(f"quotes unavailable: {exc}")
                quotes = {}
                ev.failed(f"{type(exc).__name__}: {exc}")
            wanted = {it.symbol for it in intents} or set(need)
            missing = sorted(s for s in need if s not in quotes)
            ev.set(got=len(quotes), missing=missing, sources=sorted({q.source for q in quotes.values() if q.source}))
            if ev.outcome == "ok" and wanted & set(missing):
                ev.unknown("no quote for " + ", ".join(sorted(wanted & set(missing))))
        market.context([it.proposal() for it in intents], book, self.clock(), limits)
        return pricing_context.price(quotes, self.clock(), [it.symbol for it in intents])

    async def compared(self, broker: Broker) -> Optional[str]:
        """The real broker's name for the gate, with one fresh comparison if the last good one is too old."""
        if not comparison.needed(broker):
            return None
        with self.connect() as conn:
            chosen = self.chosen(conn)
        return await comparison.refresh(self.connect, broker, chosen, self.clock())

    def real_brokers(self, venue: str = "alpaca") -> list:
        """Each outside account that orders go to now, once."""
        found = {}
        for asset_class in ("equity", "option", "crypto"):
            b = self.broker_for(venue, asset_class)
            if comparison.needed(b):
                found.setdefault(b.name, b)
        return list(found.values())

    async def mark_book(self, venue: str = "alpaca") -> Dict[str, Any]:
        """Price every holding now. A jump is read again after half a minute before it counts."""
        for attempt in (0, 1):
            quotes = await self.quotes_for([], self.broker_for(venue))
            with self.connect() as conn:
                v = marks.value(conn, quotes, self.clock())
                days.keep(conn, quotes, v, self.clock())
            if attempt or not any(m["status"] == "doubt" for m in v["marks"]):
                return v
            await asyncio.sleep(CONFIRM_SECONDS)
        return v

    @staticmethod
    def _price_option(conn, intent: OrderIntent, quotes: Mapping[str, "gateway.Quote"], coid: str) -> None:
        """An option order without a price rests at the midpoint first (option_orders). The gate
        still sees it as a market order, so it is approved at the far side of the quote."""
        q = quotes.get(intent.symbol)
        if intent.asset_class != "option" or intent.order_type != "market" or q is None:
            return  # without a quote the gate refuses it
        prices = option_orders.ladder(q.bid, q.ask, intent.side)
        if prices:
            option_orders.set_price(conn, coid, prices[0], prices)

    def _follow(self, order: Dict[str, Any], broker: Broker) -> None:
        """Move a resting option order towards the far side in the background."""
        prices = (order.get("payload") or {}).get("ladder")
        client = getattr(broker, "client", None)
        if not prices or not broker.real or client is None or order["state"] not in ("submitted", "partially_filled"):
            return
        coid = order["client_order_id"]

        async def send(cid, price, qty):
            return await client._submit_option(
                order["symbol"], int(round(qty)), order["side"],
                order["payload"].get("position_intent") or ("buy_to_open" if order["side"] == "buy" else "sell_to_close"),
                "limit", price, client_order_id=cid)

        def book(conn, info):
            oms.record_cumulative_fill(conn, coid, float(info["filled_qty"]), float(info["filled_avg_price"]))

        def close(conn, why):
            row = oms.get_order(conn, coid, for_update=True)
            if row["state"] in ("submitted", "partially_filled"):
                oms.transition(conn, coid, "cancelled", {"reason": why}, reason=why)

        background(option_orders.work(self.connect, client, coid, lambda conn: [oms.get_order(conn, coid)], prices,
                                      float(order["quantity"]), send, book, close))

    def _record(self, kind: str, payload: Dict[str, Any]) -> None:
        if self.evidence:
            self.evidence(kind, payload)

    async def submit(
        self,
        intent: OrderIntent,
    ) -> ExecutionResult:
        """Run one intent through the whole pipeline. Idempotent on client_order_id."""
        coid = intent.client_order_id or oms.client_order_id(
            intent.cycle_id or f"manual-{int(self.clock() * 1000)}", intent.symbol, 0
        )
        with events.span("order", client_order_id=coid, symbol=intent.symbol, side=intent.side, quantity=intent.quantity,
                         asset_class=intent.asset_class, order_type=intent.order_type, agent=intent.agent_name, mode=self.mode) as ev:
            res = await self._submit(intent, coid)
            self._tell(ev, res).set(venue=intent.venue)
        return res

    @staticmethod
    def _tell(ev: "events.Span", res: ExecutionResult) -> "events.Span":
        """How the order's step ended, in the event's four words."""
        ev.set(state=res.state, filled_qty=res.filled_qty)
        if res.state in ("risk_rejected", "invalid"):
            return ev.refused(res.reason)
        if res.state in ("submit_failed", "broker_rejected"):
            return ev.failed(res.reason)
        return ev.unknown(res.reason) if res.state == "unknown" else ev

    def _gate(self, conn, intent: OrderIntent, quotes, coid: str, venue: Optional[str]) -> "gateway.RiskDecision":
        q = quotes.get(intent.symbol)
        with events.span("gate", client_order_id=coid, symbol=intent.symbol, venue=venue, engine_version=engine_version(),
                         engine_build=engine_build()) as ev:
            if q is not None:
                ev.set(price=q.mid, price_source=q.source,
                       price_age_s=self.clock() - (q.ts if isinstance(q.ts, (int, float)) else q.ts.timestamp()))
            decision = gate.check(conn, intent.proposal(), quotes, client_order_id=coid,
                                  sectors={intent.symbol: intent.sector} if intent.sector else None,
                                  now=self.clock(), loaded=True, venue=venue)
            ev.set(notional=decision.order_notional)
            if not decision.approved:
                ev.refused(decision.reason)
        return decision

    async def _submit(self, intent: OrderIntent, coid: str) -> ExecutionResult:
        problems = intent.problems()
        if problems:
            why = "; ".join(problems)
            logger.warning(f"invalid order intent {coid} from {intent.agent_name}: {why}")
            self._record("order_invalid", {"client_order_id": coid, "agent": intent.agent_name, "reason": why})
            return ExecutionResult(coid, "invalid", False, False, why)
        broker = self.broker_for(intent.venue, intent.asset_class)
        if getattr(broker, "practice", False):  # the size the exchange can take, before the gate sees it
            why = f"{broker.name} takes shares and funds only, not options" if intent.asset_class == "option" else None
            if not why:
                try:
                    intent.quantity = await broker.round_qty(intent.symbol, float(intent.quantity))
                except Exception as exc:
                    why = f"{broker.name} does not know {intent.symbol}: {exc}"
                if not why and intent.quantity <= 0:
                    why = f"below the smallest order {broker.name} takes"
            if why:
                self._record("order_invalid", {"client_order_id": coid, "agent": intent.agent_name, "reason": why})
                return ExecutionResult(coid, "invalid", False, False, why)
        with self.connect() as conn:
            # The route cannot change while this order is being written (routes.choose waits for the row).
            chosen = self.chosen(conn, share_lock=True)
            if chosen and intent.venue != "dreamdex":
                intent.venue = chosen[routes.kind(intent.asset_class)]
                if intent.venue != broker.name:
                    return ExecutionResult(coid, "invalid", False, False, "the order route just changed: send it again")
            row, created = oms.create_order(
                conn,
                oms.NewOrder(coid, intent.agent_name, intent.symbol, intent.side, float(intent.quantity),
                             intent.asset_class, intent.order_type, intent.limit_price, intent.venue, self.mode,
                             intent.cycle_id, {**intent.meta, "sector": intent.sector, "thesis": intent.thesis}),
            )
        if not created:
            logger.info(f"order {coid} already exists in state {row['state']}: not resubmitted")
            return ExecutionResult(coid, row["state"], False, reason="duplicate client_order_id", order=row)
        venue = await self.compared(broker)
        quotes = await self.quotes_for([intent], broker)
        # One short transaction: read the book and the orders on their way, decide, accept. The
        # gate's lock is held until it commits, so the next order sees this one.
        with self.connect() as conn:
            autonomy = controls.get_autonomy(conn, intent.agent_name)
            self._price_option(conn, intent, quotes, coid)
            decision = self._gate(conn, intent, quotes, coid, venue)
            base = {"client_order_id": coid, "cycle_id": intent.cycle_id, "agent": intent.agent_name,
                    "symbol": intent.symbol, "side": intent.side, "quantity": float(intent.quantity),
                    "autonomy_level": autonomy.level, "approved": decision.approved, "reason": decision.reason}
            if not decision.approved:
                oms.transition(conn, coid, "risk_rejected", {"reason": decision.reason}, reason=decision.reason)
                conn.commit()
                self._record("order_risk_rejected", base)
                return ExecutionResult(coid, "risk_rejected", True, False, decision.reason)

            if not_so := thesis.refused(conn, intent.thesis, decision, coid, [intent], quotes, self.clock()):
                oms.transition(conn, coid, "risk_rejected", {"reason": not_so}, reason=not_so)
                conn.commit()
                self._record("order_risk_rejected", {**base, "approved": False, "reason": not_so})
                return ExecutionResult(coid, "risk_rejected", True, False, not_so)

            if autonomy.level == 0:
                why = f"agent {intent.agent_name} is L0 (advisory)"
                oms.transition(conn, coid, "advisory", {"reason": why}, reason=why)
                conn.commit()
                self._record("order_advisory", base)
                return ExecutionResult(coid, "advisory", True, True, why)

            notional = decision.order_notional or 0.0
            needs_approval = autonomy.level == 1 or (
                autonomy.level == 2 and not decision.risk_reducing and notional > (autonomy.max_auto_notional or 0)
            )
            if needs_approval:
                why = f"L{autonomy.level}: needs approval (notional {notional:,.2f})"
                oms.transition(conn, coid, "pending_approval", {"reason": why}, reason=why)
                with conn.cursor() as cur:
                    cur.execute("INSERT INTO order_approvals (client_order_id) VALUES (%s) ON CONFLICT DO NOTHING",
                                (coid,))
                conn.commit()
                self._record("order_pending_approval", base)
                return ExecutionResult(coid, "pending_approval", True, True, why)

            row = oms.transition(conn, coid, "accepted", {"autonomy_level": autonomy.level})
        self._record("order_accepted", base)
        return await self._send(row, broker, decision.reference_price)

    async def _send(self, order: Dict[str, Any], broker: Broker, reference_price: Optional[float]) -> ExecutionResult:
        """Submit an accepted order and record the outcome. The accepted state is committed first,
        so a crash here leaves a visible in-flight order for reconciliation, never a silent one."""
        coid = order["client_order_id"]
        with events.span("broker", client_order_id=coid, symbol=order["symbol"], broker=broker.name) as ev:
            try:
                res = await broker.submit(order, reference_price)
            except LiveTradingNotAllowed as exc:
                res = BrokerResult("submit_failed", reason=str(exc))
            except Exception as exc:
                logger.error(f"broker submit raised for {coid}: {exc}")
                res = BrokerResult("unknown", reason=f"broker error: {exc}")
            ev.set(state=res.state)
            if res.state in ("submit_failed", "broker_rejected"):
                ev.failed(res.reason)
            elif res.state == "unknown":
                ev.unknown(res.reason)
        for attempt in range(5):  # the broker has answered: a busy moment must not lose the answer
            try:
                with self.connect() as conn:
                    if res.state in ("submit_failed", "broker_rejected", "unknown"):
                        row = oms.transition(conn, coid, res.state, {"reason": res.reason, "raw": res.raw},
                                             reason=res.reason, broker_order_id=res.broker_order_id)
                    else:
                        row = oms.transition(conn, coid, "submitted", {"broker": broker.name},
                                             broker_order_id=res.broker_order_id)
                break
            except Busy as exc:
                logger.error(f"{coid}: the broker's answer ({res.state}) is not stored yet: {exc}")
                if attempt == 4:  # stays `accepted`: counted as on its way, and the next sync asks the broker
                    raise
                await asyncio.sleep(0.5)
        # "submitted" is committed first: the fill is booked on its own, and kept if the ledger is busy.
        if row["state"] == "submitted" and res.filled_qty > 0 and res.avg_price:
            with events.span("fill", client_order_id=coid, symbol=order["symbol"], broker=broker.name, filled_qty=res.filled_qty) as ev:
                booked = oms.book_reported(self.connect, coid, res.filled_qty, res.avg_price, res.fee)
                row = booked or row
                if booked is None:
                    ev.failed("the ledger was busy; the fill waits")
        self._follow(row, broker)
        self._record("order_" + row["state"], {"client_order_id": coid, "broker": broker.name,
                                               "broker_order_id": row.get("broker_order_id"),
                                               "filled_qty": float(row["filled_qty"]), "reason": res.reason})
        return ExecutionResult(coid, row["state"], True, True, res.reason, row.get("broker_order_id"),
                               float(row["filled_qty"]),
                               float(row["avg_fill_price"]) if row.get("avg_fill_price") is not None else None,
                               row)

    async def approve(self, coid: str, approver: str, note: Optional[str] = None) -> ExecutionResult:
        """A person approves a pending order. The gate runs again on current state first."""
        with events.span("approval", client_order_id=coid) as ev:
            res = await self._approve(coid, approver, note)
            self._tell(ev, res)
        return res

    async def _approve(self, coid: str, approver: str, note: Optional[str]) -> ExecutionResult:
        with self.connect() as conn:
            row = oms.get_order(conn, coid)
            if row is None or row["state"] != "pending_approval":
                raise oms.InvalidTransition(f"{coid} is not pending approval")
            intent = OrderIntent(row["agent_name"], row["symbol"], row["side"], float(row["quantity"]),
                                 row["asset_class"], row["order_type"],
                                 float(row["limit_price"]) if row["limit_price"] is not None else None,
                                 row["venue"], row["cycle_id"], coid, (row["payload"] or {}).get("sector"), row["payload"] or {},
                                 (row["payload"] or {}).get("thesis") or "bet")       # older orders did not say
        broker = self.broker_for(row["venue"], row["asset_class"])
        venue = await self.compared(broker)
        quotes = await self.quotes_for([intent], broker)
        with self.connect() as conn:
            row = oms.get_order(conn, coid, for_update=True)
            if row["state"] != "pending_approval":  # decided by someone else meanwhile
                raise oms.InvalidTransition(f"{coid} is not pending approval")
            if (row["payload"] or {}).get("ladder"):  # an option sent without a price: priced again now
                intent.order_type, intent.limit_price = "market", None
                self._price_option(conn, intent, quotes, coid)
            decision = self._gate(conn, intent, quotes, coid, venue)
            not_so = thesis.refused(conn, intent.thesis, decision, coid, [intent], quotes, self.clock()) if decision.approved else None
            approved, reason = decision.approved and not not_so, not_so or decision.reason
            with conn.cursor() as cur:
                cur.execute(
                    "UPDATE order_approvals SET status = %s, decided_by = %s, decided_at = NOW(), note = %s "
                    "WHERE client_order_id = %s",
                    ("approved" if approved else "declined", approver, note, coid),
                )
            payload = {"client_order_id": coid, "approver": approver, "note": note,
                       "approved": approved, "reason": reason}
            if not approved:
                oms.transition(conn, coid, "risk_rejected", {"approver": approver, "reason": reason}, reason=reason)
                conn.commit()
                self._record("approval_risk_rejected", payload)
                return ExecutionResult(coid, "risk_rejected", False, False, reason)
            row = oms.transition(conn, coid, "accepted", {"approver": approver, "note": note})
        self._record("approval_granted", payload)
        return await self._send(row, broker, decision.reference_price)

    def decline(self, coid: str, approver: str, note: Optional[str] = None) -> ExecutionResult:
        with self.connect() as conn:
            row = oms.get_order(conn, coid, for_update=True)
            if row is None or row["state"] != "pending_approval":
                raise oms.InvalidTransition(f"{coid} is not pending approval")
            with conn.cursor() as cur:
                cur.execute(
                    "UPDATE order_approvals SET status = 'declined', decided_by = %s, decided_at = NOW(), note = %s "
                    "WHERE client_order_id = %s",
                    (approver, note, coid),
                )
            oms.transition(conn, coid, "declined", {"approver": approver, "note": note}, reason=note)
        self._record("approval_declined", {"client_order_id": coid, "approver": approver, "note": note})
        return ExecutionResult(coid, "declined", False, False, note)


def list_pending(conn) -> list:
    from .db import dict_cursor

    with dict_cursor(conn) as cur:
        cur.execute(
            """SELECT o.*, a.requested_at FROM order_approvals a JOIN orders o USING (client_order_id)
               WHERE a.status = 'pending' ORDER BY a.requested_at"""
        )
        return [dict(r) for r in cur.fetchall()]
