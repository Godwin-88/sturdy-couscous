"""
GraphAlpha Orchestrator
Runs the main agent loop: every AGENT_LOOP_INTERVAL_SECONDS it
coordinates all sub-agents and enforces hard risk limits.

Signal sources per cycle:
  1. RegimeAgent         — market regime classification
  2. SignalAgent         — price/vol-based technical signals
  3. NewsAgent           — RSS sentiment → ticker & concept scores
  4. MacroCalendarAgent  — upcoming events → pre-event size modifiers
  5. KGSignalGenerator   — KG Formula node evaluation
  6. HedgeAgent          — paper-options delta hedge advisor (human-gated)
  7. RiskAgent           — sizes orders (half-Kelly, incremental VaR; Rust quant_engine)
  8. ExecutionAgent      — the single gated path to a broker (agent/trading)
  9. DreamDEXAgent       — Somnia/DreamDEX Event-Contract candidates (P9)
 10. CreditGraphAgent    — Attestcoin × Creditcoin attested credit intents (P10)
 11. DeFiAgent           — EVM/Sepolia + EC DeFi strategies D1-D8 (P11)
 12. EvidenceChain       — U25/U26 signed hash-chain ledger (per cycle)
"""

import asyncio
import json
import os
import time
import uuid
from datetime import datetime
from typing import Any

import psycopg2.extras
import redis.asyncio as aioredis
from dotenv import load_dotenv
from loguru import logger
from prometheus_client import Counter, Gauge, start_http_server

from regime_agent import UNKNOWN, RegimeAgent
from signal_agent import SignalAgent
from alpaca_data import provider
from execution_agent import ExecutionAgent
from research_agent import ResearchAgent
from news_agent import NewsAgent
from macro_calendar import MacroCalendarAgent, not_known
from kg_signal_generator import KGSignalGenerator
from common import events
from common.db import connect
from hedge_agent import HedgeAgent
from trading import costs as trading_costs, edges, news as news_items, regimes, register, screener, vol
from dreamdex_agent import DreamDEXAgent
from creditgraph_agent import CreditGraphAgent
from defi_agent import DeFiAgent
from common.graph import get_db
from common.schema_validator import validate_signal
from jsonschema import ValidationError as SchemaValidationError
from common.versioning import validate_schema_version
from common.redis_publisher import publish_signal_batch, publish_heartbeat

load_dotenv()

# ── Metrics ───────────────────────────────────────────────────────────────────
LOOP_COUNTER    = Counter("agent_loop_total", "Agent cycles by how they ended", ["outcome"])
SIGNAL_GAUGE    = Gauge("active_signals", "Number of active signals this cycle")
PNL_GAUGE       = Gauge("portfolio_pnl_usd", "Current unrealised PnL in USD")
PNL_GAUGE.set(float("nan"))   # not known is not zero
DRAWDOWN_GAUGE  = Gauge("portfolio_drawdown_pct", "Current drawdown from peak")
DATA_SOURCE_GAUGE = Gauge(
    "market_data_source",
    "Market data source in use (1=alpaca, 0=yfinance)",
)

# ── Config ────────────────────────────────────────────────────────────────────
LOOP_INTERVAL   = int(os.getenv("AGENT_LOOP_INTERVAL_SECONDS", 300))
MAX_DRAWDOWN    = float(os.getenv("AGENT_MAX_DRAWDOWN_HALT", 0.10))
TRADING_MODE    = os.getenv("TRADING_MODE", os.getenv("KRAKEN_TRADING_MODE", "paper"))
DEFAULT_VENUE   = os.getenv("DEFAULT_VENUE", "alpaca")

# How often to run each slower sub-cycle (in main loop ticks)
NEWS_EVERY      = int(os.getenv("NEWS_CYCLE_TICKS", 1))       # every tick (~5 min)
MACRO_EVERY     = int(os.getenv("MACRO_CYCLE_TICKS", 12))     # every ~1 hour
RESEARCH_EVERY  = int(os.getenv("RESEARCH_CYCLE_TICKS", 12))  # every ~1 hour

DATA_SOURCE_GAUGE.set(1 if provider.is_enabled() else 0)
logger.info(
    f"Market data source: {provider.source_name()} "
    f"(Alpaca enabled={provider.is_enabled()})"
)


class Orchestrator:
    def __init__(self):
        self.regime_agent    = RegimeAgent()
        self.signal_agent    = SignalAgent()
        self.execution_agent = ExecutionAgent(venue=DEFAULT_VENUE)
        self.research_agent  = ResearchAgent()
        self.news_agent      = NewsAgent()
        self.macro_agent     = MacroCalendarAgent()
        self.kg_signals      = KGSignalGenerator()
        self.hedge_agent     = HedgeAgent()
        self.dreamdex_agent  = DreamDEXAgent()
        self.creditgraph_agent = CreditGraphAgent()
        self.defi_agent = DeFiAgent()
        self.portfolio_peak  = 0.0
        self.halted          = False
        self._tick           = 0
        self._tidied         = float("-inf")
        self._screened       = float("-inf")
        self._screening      = None
        self._storing        = None
        self._macro: dict    = not_known("the calendar has not been read yet")
        self._last_news: dict = {}   # NewsAgent runs every NEWS_EVERY ticks; reuse between runs

    async def _get_portfolio_state(self) -> dict:
        """Open positions and net worth at the last marks. Raises when they cannot be read: an
        assumed net worth would size real orders."""
        from risk_agent import _marks

        with connect() as conn:
            return _marks().portfolio(conn)

    async def run_cycle(self) -> dict:
        """One full agent cycle. Returns a structured audit record, with how it ended."""
        from trading import market
        from trading.quant import engine_build, engine_version

        cycle_id, now = str(uuid.uuid4()), time.time()
        with events.trace(cycle_id), events.span("cycle", tick=self._tick + 1, mode=TRADING_MODE, in_session=market.is_open(now),
                                                 interval_s=LOOP_INTERVAL, engine_version=engine_version(), engine_build=engine_build()) as ev:
            audit = await self._cycle(cycle_id)
            old = await asyncio.to_thread(market.problem, now)
            audit["outcome"], audit["error"] = self._ended(audit, old)
            getattr(ev, audit["outcome"], lambda _: None)(audit["error"])
            ev.set(regime=audit.get("regime"), confidence=audit.get("regime_confidence"), fresh=old is None,
                   signals=len(audit.get("signals") or []), sized=len(audit.get("sized_orders") or []),
                   orders=len(audit.get("executed") or []), step=audit.get("failed_step"))
        LOOP_COUNTER.labels(audit["outcome"]).inc()
        if audit["outcome"] != "ok":
            logger.error(f"cycle {cycle_id} {audit['outcome']}: {audit['error']}")
        await self._persist_cycle_audit(audit, cycle_id)
        return audit

    # Without these a cycle decided or traded on nothing, whatever else worked.
    NEEDED = ("Valuation", "Agency", "ExecutionAgent")

    def _ended(self, audit: dict, old_prices: str | None) -> tuple[str, str | None]:
        """failed: an error, or a step that everything rests on; unknown: finished on prices that are not current."""
        if audit.get("error"):
            return "failed", audit["error"]
        for s in audit["steps"]:
            if s.get("status") == "error" and s["agent"] in self.NEEDED:
                audit["failed_step"] = s["agent"]
                return "failed", f"{s['agent']}: {s.get('error')}"
        return ("unknown", old_prices) if old_prices else ("ok", None)

    async def _cycle(self, cycle_id: str) -> dict:
        cycle_start = time.time()
        self._tick += 1
        audit = {"timestamp": datetime.utcnow().isoformat(), "steps": [], "tick": self._tick}
        signals: list[dict] = []
        defi_candidates: list[dict] = []

        # ── Step 0: What the book is worth now, and the loss limits ───────────
        # Before anything can fail or be decided: a loss counts even when nothing trades.
        await self._mark_and_check(audit)

        try:
            # ── Step 1: Regime classification ─────────────────────────────────
            with events.span("regime") as ev:
                regime_result = await self.regime_agent.run()
                ev.set(regime=regime_result["regime"], confidence=regime_result["confidence"])
            regime        = regime_result["regime"]
            audit["regime"]            = regime
            audit["regime_confidence"] = regime_result["confidence"]
            audit["steps"].append({"agent": "RegimeAgent", "status": "ok",
                                   "result": regime_result})
            provider_data = {
                "source": provider.source_name(),
                "alpaca_enabled": provider.is_enabled(),
            }
            audit["market_data"] = provider_data
            logger.info(f"Regime: {regime} ({regime_result['why'] or regime_result['probabilities']}) "
                        f"data={provider.source_name()}")

            # ── Step 2a: News sentiment ────────────────────────────────────────
            news_result: dict = {}
            if self._tick % NEWS_EVERY == 0:
                try:
                    with events.span("news") as ev:
                        news_result = await self.news_agent.run()
                        ev.set(articles=news_result.get("articles", 0), failed=news_result.get("reader_failed", 0))
                    await self._cache_news(news_result)
                    audit["steps"].append({"agent": "NewsAgent", "status": "ok",
                                           "articles": news_result.get("articles", 0)})
                    logger.info(f"NewsAgent: {news_result.get('articles', 0)} articles")
                except Exception as e:
                    logger.warning(f"NewsAgent failed: {e}")
                    self._last_news = {}     # yesterday's news is not today's forecast

            # ── Step 2b: Macro calendar (slower cycle) ─────────────────────────
            if self._tick % MACRO_EVERY == 0:
                with events.span("macro") as ev:
                    self._macro = await self._read_macro()
                    ev.set(events=self._macro["events"])
                audit["steps"].append({"agent": "MacroCalendarAgent", "status": "ok" if not self._macro["why"] else "unknown",
                                       "events": self._macro["events"]})
            macro_result = self._macro          # it holds until the next reading, not for one cycle only

            # ── Step 2c: KG Formula signals ────────────────────────────────────
            kg_signals: list[dict] = []
            try:
                names = register.agent_names()   # the owner's universe "Agent" in the asset register
                with events.span("graph_signals", symbols=names) as ev:
                    kg_signals = await self.kg_signals.run(
                        regime=regime, tickers=names
                    )
                    ev.set(signals=len(kg_signals))
                audit["steps"].append({"agent": "KGSignalGenerator", "status": "ok",
                                       "signals": len(kg_signals)})
            except Exception as e:
                logger.warning(f"KGSignalGenerator failed: {e}")

            # ── Step 2d: DreamDEX Event-Contract candidates (self-disabling) ─
            ec_candidates: list[dict] = []
            try:
                ec_candidates = await self.dreamdex_agent.run(
                    regime=regime, signals=kg_signals
                )
                audit["steps"].append(
                    {"agent": "DreamDEXAgent", "status": "ok",
                     "candidates": len(ec_candidates)}
                )
                if ec_candidates:
                    logger.info(f"DreamDEXAgent: {len(ec_candidates)} EC candidates")
            except Exception as e:
                logger.warning(f"DreamDEXAgent failed: {e}")

            # ── Step 2e: CreditGraph candidates (self-disabling, per-chain) ──
            credit_candidates: list[dict] = []
            try:
                credit_candidates = await self.creditgraph_agent.run(
                    regime=regime, signals=kg_signals
                )
                audit["steps"].append(
                    {"agent": "CreditGraphAgent", "status": "ok",
                     "candidates": len(credit_candidates)}
                )
                if credit_candidates:
                    logger.info(f"CreditGraphAgent: {len(credit_candidates)} credit intents")
            except Exception as e:
                logger.warning(f"CreditGraphAgent failed: {e}")

            # ── Step 2f: DeFiAgent (self-disabling, per-chain venues) ──
            defi_candidates: list[dict] = []
            try:
                defi_candidates = await self.defi_agent.run(
                    regime=regime, signals=kg_signals
                )
                audit["steps"].append(
                    {"agent": "DeFiAgent", "status": "ok",
                     "candidates": len(defi_candidates)}
                )
                if defi_candidates:
                    logger.info(f"DeFiAgent: {len(defi_candidates)} DeFi candidates")
            except Exception as e:
                logger.warning(f"DeFiAgent failed: {e}")

            # ── Step 3: Price/vol signal generation ───────────────────────────
            timestamp = datetime.utcnow().isoformat()
            with events.span("signals") as ev:
                signals = await self.signal_agent.run(
                    regime=regime,
                    active_strategies=regime_result["active_strategies"]
                )
                ev.set(signals=len(signals))

            # Merge KG formula signals into the main signal list. Each signal is
            # one source's forecast; nothing is sized from it directly.
            signals = signals + kg_signals
            signals = self._inject_schema_v1(signals, cycle_id, timestamp)
            if news_result.get("ticker_sentiment") is not None:
                self._last_news = news_result
            audit["signals"] = signals
            audit["steps"].append({"agent": "SignalAgent", "status": "ok",
                                   "signal_count": len(signals)})
            SIGNAL_GAUGE.set(len(signals))
            logger.info(f"Total signals this cycle: {len(signals)}")

            # Cache signals for the API WebSocket
            await self._cache_signals(signals)

            # Publish signals on the Redis feed (UI / downstream consumers)
            publish_task = asyncio.create_task(self._publish_signals(signals, cycle_id))

            # ── Step 3b: Agency — score past forecasts, weigh sources by skill,
            # one calibrated bet per instrument (agent/agency, Rust alpha layer).
            # Fail closed: if the agency store is unavailable nothing is sized.
            ensemble: list[dict] = []
            try:
                with events.span("weighing", signals=len(signals)) as ev:
                    ensemble, agency_audit = await asyncio.to_thread(
                        self._agency_step, signals, regime, regime_result, cycle_id
                    )
                    ev.set(tradable=sum(e.get("direction") in ("buy", "sell") for e in ensemble))
                audit["agency"] = agency_audit
                audit["steps"].append({"agent": "Agency", "status": "ok", **agency_audit})
            except Exception as e:
                logger.exception(f"Agency step failed, no orders this cycle: {e}")
                audit["steps"].append({"agent": "Agency", "status": "error", "error": str(e)})

            # Imminent macro events cut size (a risk weight, not a score change).
            if macro_result.get("pre_event_signals"):
                ensemble = self._apply_macro_overlay(ensemble, macro_result["pre_event_signals"])
            audit["ensemble"] = [{k: e.get(k) for k in ("ticker", "score", "direction", "win_prob",
                                                       "agreement", "rationale", "risk_weight")}
                                 for e in ensemble]
            tradable = [e for e in ensemble if e.get("direction") in ("buy", "sell")]
            if regime == UNKNOWN and tradable:      # an unknown market is not a neutral one (plan MAR1)
                logger.warning(f"{len(tradable)} bets not made: {regime_result['why']}")
                audit["steps"].append({"agent": "RiskAgent", "status": "no_regime", "error": regime_result["why"]})
                tradable = []

            # ── Step 4: Risk sizing (Python + Rust quant_engine) ──────────────
            from risk_agent import RiskAgent
            risk_agent = RiskAgent()
            with events.span("sizing", tradable=len(tradable)) as ev:
                approved_orders = await risk_agent.run(signals=tradable, cycle_id=cycle_id)
                ev.set(sized=len(approved_orders))
            audit["sized_orders"] = approved_orders
            audit["steps"].append({"agent": "RiskAgent", "status": "ok",
                                   "approved": len(approved_orders),
                                   "rejected": len(tradable) - len(approved_orders)})
            logger.info(f"Risk sizing: {len(approved_orders)}/{len(tradable)} ensemble signals sized")

            # Persist cycle status for the /agent/status API endpoint
            await self._write_status(
                regime_result, signals, approved_orders,
                time.time() - cycle_start
            )

            # Publish heartbeat so ops can distinguish quiet cycles from stalls
            asyncio.create_task(publish_heartbeat(
                cycle_id,
                f"cycle_complete:{len(signals)}_signals:{len(approved_orders)}_orders"
            ))

            # ── Step 5: Execution through the single pre-trade gate ───────────
            # Book fills of earlier orders, reconcile with the broker (a break
            # trips the persisted kill switch), then submit this cycle's orders:
            # Rust risk gateway -> autonomy level -> broker. The kill switch is
            # enforced inside the gate, so a halt needs no flag here.
            try:
                synced = await self.execution_agent.sync_open_orders()
                recon = await self.execution_agent.reconcile()
                if recon is not None:
                    audit["reconciliation"] = {"ok": recon["ok"], "state": recon["state"],
                                               "unknown": recon["unknown"], "breaks": len(recon["breaks"]),
                                               "halted": recon["halted"]}
                executed = await self.execution_agent.run(
                    orders=approved_orders, cycle_id=cycle_id,
                ) if approved_orders else []
                audit["executed"] = executed
                audit["steps"].append({"agent": "ExecutionAgent", "status": "ok",
                                       "orders": len(executed), "synced_fills": synced,
                                       "states": [e["state"] for e in executed]})
                logger.info(f"Execution [{TRADING_MODE}]: "
                            f"{[(e['client_order_id'], e['state']) for e in executed]}")
            except Exception as e:
                logger.exception(f"ExecutionAgent failed: {e}")
                audit["executed"] = []
                audit["steps"].append({"agent": "ExecutionAgent", "status": "error", "error": str(e)})

            # ── Step 5b: HedgeAgent advisor (paper-options protection) ───────
            # Dynamic delta hedge + tail sleeve + option P&L, human-in-the-loop
            # (dry-run by default; never trades without explicit confirm).
            try:
                hedge_state = await self.hedge_agent.hedge_state()
                option_pnl  = await self.hedge_agent.option_pnl()
                audit["hedge"] = {
                    "regime": hedge_state.get("regime"),
                    "needs_rebalance": hedge_state.get("needs_rebalance"),
                    "proposals": hedge_state.get("proposals"),
                    "greeks": hedge_state.get("greeks"),
                    "tail_sleeve": hedge_state.get("tail_sleeve"),
                    "net_premium_usd": option_pnl.get("net_premium_usd"),
                    "net_option_pnl_usd": option_pnl.get("net_option_pnl_usd"),
                    "contracts": option_pnl.get("contracts"),
                }
                audit["steps"].append({"agent": "HedgeAgent", "status": "ok",
                                       "needs_rebalance": hedge_state.get("needs_rebalance"),
                                       "net_option_pnl_usd": option_pnl.get("net_option_pnl_usd")})
                logger.info(
                    f"HedgeAgent: needs_rebalance={hedge_state.get('needs_rebalance')} "
                    f"delta={hedge_state.get('greeks', {}).get('delta')} "
                    f"net_premium={option_pnl.get('net_premium_usd')} "
                    f"option_pnl={option_pnl.get('net_option_pnl_usd')}"
                )
            except Exception as e:
                logger.warning(f"HedgeAgent failed: {e}")
                audit["steps"].append({"agent": "HedgeAgent", "status": "error",
                                       "error": str(e)})

            # ── Step 6: Circuit breaker check ─────────────────────────────────
            portfolio = await self._get_portfolio_state()
            pnl       = portfolio.get("unrealised_pnl_usd")
            PNL_GAUGE.set(pnl if pnl is not None else float("nan"))

            # The breaker's own figures: the high-water mark survives a restart, and a deposit
            # or withdrawal is neither a gain nor a loss.
            book = (audit.get("breakers") or {}).get("portfolio") or {}
            self.portfolio_peak = book.get("peak") or 0.0
            drawdown = book.get("drawdown") or 0.0
            DRAWDOWN_GAUGE.set(drawdown)

            if drawdown > MAX_DRAWDOWN and not self.halted:
                self.halted = True
                logger.critical(f"HALT: drawdown {drawdown:.1%} > {MAX_DRAWDOWN:.1%} limit")
                try:  # persist the halt: it survives restarts and blocks every order path
                    from trading import controls
                    from trading.db import connect
                    with connect() as conn:
                        controls.trip_kill_switch(
                            conn, f"drawdown {drawdown:.1%} > {MAX_DRAWDOWN:.1%}", "orchestrator")
                except Exception as exc:
                    logger.error(f"could not persist the kill switch: {exc}")
                await self._notify_halt(drawdown)

        except Exception as e:
            logger.exception(f"Cycle error: {e}")
            audit["error"] = str(e)

        audit["cycle_duration_s"] = round(time.time() - cycle_start, 2)

        # ── EvidenceChain (P11 U25/U26): signed hash-chain of this cycle ──
        try:
            from trading import evidence
            res = evidence.append(
                "graphalpha:evidence",
                cycle_id,
                audit.get("regime", "?"),
                [{"agents": [step.get("agent") for step in audit.get("steps", [])],
                  "signals": len(signals),
                  "defi_candidates": len(defi_candidates)}],
            )
            audit["evidence_chain"] = {"root": res["root"], "seq": res["seq"]}
        except Exception as e:
            logger.warning(f"EvidenceChain append failed (non-fatal): {e}")

        # Persist to Postgres for research endpoints
        try:
            asyncio.create_task(self._persist_signal_archive(signals, cycle_id))
            asyncio.create_task(self._persist_kg_edge_snapshots(audit))
        except Exception as e:
            logger.warning(f"Cycle persistence error: {e}")

        return audit

    def _inject_schema_v1(self, signals, cycle_id, timestamp):
        from backtest.universe import lookup as _lookup
        from common.versioning import validate_schema_version
        validate_schema_version(1)
        out = []
        for sig in signals:
            ticker = sig.get("ticker", "")
            try:
                u = _lookup(ticker)
            except KeyError:
                continue
            payload = {
                "schema_version": 1,
                "cycle_id": cycle_id,
                "timestamp": timestamp,
                "regime": sig.get("regime", ""),
                "strategy": sig.get("strategy", ""),
                "ticker": ticker,
                "venue": u.venue,
                "venue_symbol": u.venue_symbol,
                "asset_class": u.asset_class,
                "direction": sig.get("direction", "hold"),
                "score": float(sig.get("score", 0.0)),
                "quant_score": float(sig.get("quant_score", 0.0)),
                "sentiment_score": float(sig.get("sentiment_score", 0.0)),
                "news_overlay": float(sig.get("news_sentiment", sig.get("news_overlay", 0.0))),
                "macro_overlay": float(sig.get("macro_reduction", sig.get("macro_overlay", 0.0))),
                "kg_formula_contribution": float(sig.get("kg_formula_contribution", 0.0)),
                "graph_path": sig.get("graph_path", []),
                "contradiction_blocked": bool(sig.get("contradiction_blocked", False)),
            }
            try:
                validate_signal(payload)
            except (ValueError, SchemaValidationError) as exc:
                logger.error(f"Signal validation failed for {ticker}: {exc} — skipping publish")
                continue
            out.append(payload)
        return out


    # ── Signal overlay helpers ─────────────────────────────────────────────────

    def _apply_macro_overlay(
        self, signals: list[dict], pre_event_signals: dict[str, float]
    ) -> list[dict]:
        """Cut position size ahead of imminent macro events.

        The most restrictive modifier m ∈ (−1, 0) scales each signal's risk
        weight by (1 + m); Kelly sizing multiplies the fraction by it. (The old
        overlay edited a `signal_score` field the sizer never read.)
        """
        if not pre_event_signals:
            return signals
        max_reduction = min(pre_event_signals.values())
        if not (-1.0 < max_reduction < 0):
            return signals
        out = []
        for sig in signals:
            new_sig = dict(sig)
            rw = sig.get("risk_weight")
            base = float(rw) if isinstance(rw, (int, float)) and 0 < rw <= 1 else 1.0
            new_sig["risk_weight"] = round(base * (1 + max_reduction), 6)
            new_sig["macro_reduction"] = round(max_reduction, 3)
            out.append(new_sig)
        logger.info(f"MacroOverlay: {max_reduction:.0%} size reduction")
        return out

    async def _mark_and_check(self, audit: dict) -> None:
        """Book waiting fills, price the holdings, then the kill switches: the portfolio breaker
        latches the kill switch, and a strategy losing money after costs is demoted."""
        try:
            await self.execution_agent.sync_open_orders()
        except Exception as exc:
            logger.error(f"fills not synced before the valuation: {exc}")
        try:
            with events.span("valuation") as ev:
                valuation = await self.execution_agent.mark_book()
                if valuation.get("unknown"):
                    ev.unknown(valuation["unknown"])
        except Exception as exc:
            logger.exception(f"the book could not be valued: {exc}")
            valuation = {"equity": None, "unknown": f"valuation failed: {exc}"}
            audit["steps"].append({"agent": "Valuation", "status": "error", "error": str(exc)})
        audit["valuation"] = {k: valuation.get(k) for k in ("equity", "unknown")}
        audit["breakers"] = self._run_breakers(valuation)
        try:
            from trading import backups
            from trading.db import connect

            with connect() as conn:
                audit["backups"] = backups.check(conn)
        except Exception as exc:
            logger.critical(f"the backups could not be checked: {exc}")
            audit["backups"] = {"error": str(exc)}

    def _run_breakers(self, valuation: dict | None = None) -> dict:
        try:
            from agent.trading import monitor
            from agent.trading.db import connect
        except ModuleNotFoundError as e:
            if e.name not in ("agent", "agent.trading"):
                raise
            from trading import monitor
            from trading.db import connect
        try:
            with connect() as conn:
                return monitor.run(conn, valuation)
        except Exception as exc:
            # The breakers could not run: say so loudly. Orders still pass the
            # gate, which checks drawdown and daily loss itself.
            logger.exception(f"breaker monitor failed: {exc}")
            return {"error": str(exc)}

    def _agency_step(self, signals: list[dict], regime: str, regime_result: dict,
                     cycle_id: str) -> tuple[list[dict], dict]:
        """Resolve due forecasts, weigh sources by skill, build the ensemble, record it."""
        try:
            from agent.agency import combiner, feedback, store
            from agent.trading.db import connect
        except ModuleNotFoundError as e:
            if e.name not in ("agent", "agent.agency", "agent.trading"):
                raise
            from agency import combiner, feedback, store
            from trading.db import connect
        from datetime import timezone

        now = datetime.now(timezone.utc)
        tickers = sorted({s["ticker"] for s in signals if s.get("ticker")})
        prices: dict[str, float] = {}

        def price(tk: str):
            if tk not in prices:
                try:
                    ser = provider.get_close_series(tk, days=10, today=True)
                    prices[tk] = float(ser.dropna().iloc[-1]) if ser is not None and len(ser.dropna()) else None
                except Exception as exc:
                    logger.warning(f"Agency price for {tk} unavailable: {exc}")
                    prices[tk] = None
            return prices[tk]

        market: dict[str, tuple] = {}

        def cost(tk: str, px: float, score: float):
            """Round-trip cost of trading the prediction at the reference size (Rust cost model)."""
            if tk not in market:
                vol = adv = None
                try:
                    df = provider.get_ohlcv(tk, days=90)
                    if df is not None and "Close" in df:
                        r = df["Close"].pct_change().dropna().tail(60)
                        vol = float(r.std(ddof=1)) if len(r) >= 20 else None
                    if df is not None and "Volume" in df:
                        v = df["Volume"].dropna().tail(20)
                        adv = float(v.mean()) if len(v) >= 5 and float(v.mean()) > 0 else None
                except Exception as exc:
                    logger.debug(f"cost inputs for {tk} unavailable: {exc}")
                market[tk] = (vol, adv)
            vol, adv = market[tk]
            agency_config = store.config
            c = trading_costs.trade(
                tk, px, agency_config.COST_REF_NOTIONAL / px, "buy" if score > 0 else "sell",
                adv=adv, vol=vol, holding_days=agency_config.HORIZON_DAYS, opens_short=score < 0)
            return c.round_trip

        news = (self._last_news or {}).get("ticker_sentiment") or {}
        sources = {s["strategy"] for s in signals if s.get("strategy")} | {"news_sentiment"}
        with connect() as conn:
            store.adopt_legacy(conn)
            resolved = store.resolve_due(conn, now, lambda tk: provider.get_close_series(tk, days=400))
            states = {regimes.GRAPH[s]: p for s, p in (regime_result.get("probabilities") or {}).items() if s in regimes.GRAPH and p >= 0.01}
            evidence = store.evidence(conn, sources, regime, now, states=states)
            statuses = store.statuses(conn)
        ensemble = combiner.build_ensemble(
            signals, regime, evidence=evidence, statuses=statuses,
            mode=TRADING_MODE, news_sentiment=news, regime_confidence=regime_result.get("confidence"),
            state_weights={s["name"]: s["state_weight"] for s in regime_result.get("active_strategies") or [] if "state_weight" in s},
        )
        raw = [(c["source"], e["ticker"], c["score"]) for e in ensemble for c in e["components"]]
        with connect() as conn:
            recorded = store.record_predictions(conn, cycle_id, regime, now, raw, ensemble, price, cost=cost)
            # Does news go on or turn around? Both are recorded; neither has weight before its outcomes show skill (TUR3).
            for source, days, tk, z in news_items.forecasts({k: {"score": v} for k, v in news.items()}):
                recorded += store.record_predictions(conn, cycle_id, regime, now, [(source, tk, z)], [], price, horizon_days=days, cost=cost)
        skills = {src: combiner.skill_for(evidence[src]) for src in sources}
        kg_written = feedback.write_skills(get_db(write=True), regime, skills, now.isoformat())
        for e in ensemble:
            logger.info(f"Ensemble {e['ticker']}: {e['rationale']}")
        return ensemble, {"tickers": len(tickers), "ensemble": len(ensemble), "resolved": resolved,
                          "recorded": recorded, "kg_skills_written": kg_written,
                          "proven_sources": sorted(s for s, sk in skills.items() if sk["weight"] > 0)}

    # ── Background cycles ──────────────────────────────────────────────────────

    async def run_research_cycle(self):
        try:
            result = await self.research_agent.run()
            logger.info(f"Research cycle: {result.get('nodes_added', 0)} new nodes, "
                        f"{result.get('edges_added', 0)} new edges")
        except Exception as e:
            logger.exception(f"Research cycle error: {e}")

    # ── Redis helpers ──────────────────────────────────────────────────────────

    def _redis_url(self) -> str:
        return (f"redis://{os.getenv('REDIS_HOST', 'redis')}:"
                f"{os.getenv('REDIS_PORT', 6379)}")

    async def _publish_signals(self, signals: list[dict], cycle_id: str) -> None:
        published = await publish_signal_batch(signals)
        logger.debug(f"Redis publish: {published}/{len(signals)} signals written to "
                     f"{os.getenv('REDIS_SIGNALS_CHANNEL', 'graphalpha:signals:v1')}")

    async def _write_status(self, regime_result: dict, signals: list,
                             approved: list, duration: float, cycle_id: str = ""):
        r = aioredis.from_url(self._redis_url())
        status = {
            "regime":            regime_result["regime"],
            "regime_confidence": regime_result["confidence"],
            "active_strategies": [s["name"] if isinstance(s, dict) else str(s)
                                  for s in regime_result.get("active_strategies", [])],
            "signals_generated": len(signals),
            "orders_approved":   len(approved),
            "last_cycle_at":     datetime.utcnow().isoformat(),
            "halted":            self.halted,
            "cycle_duration_s":  round(duration, 2),
        }
        await r.set("graphalpha:agent_status", json.dumps(status), ex=3600)
        await r.aclose()

    async def _cache_signals(self, signals: list):
        r = aioredis.from_url(self._redis_url())
        await r.set("graphalpha:latest_signals", json.dumps(signals, default=str), ex=600)
        await r.publish("graphalpha:events", json.dumps({
            "event":     "signals_updated",
            "count":     len(signals),
            "timestamp": datetime.utcnow().isoformat(),
            "signals":   signals,
        }, default=str))
        await r.aclose()

    async def _cache_news(self, news_result: dict):
        r = aioredis.from_url(self._redis_url())
        await r.publish("graphalpha:events", json.dumps({
            "event":     "news_updated",
            "articles":  news_result.get("articles", 0),
            "timestamp": datetime.utcnow().isoformat(),
        }))
        await r.aclose()

    async def _read_macro(self) -> dict:
        try:
            result = await self.macro_agent.run(lookahead_days=7)
        except Exception as e:
            logger.warning(f"MacroCalendarAgent failed: {type(e).__name__}: {e}")
            result = not_known("the calendar could not be read")
        try:
            await self._cache_macro(result)
        except Exception as e:
            logger.warning(f"calendar not shown: {type(e).__name__}")
        return result

    async def _cache_macro(self, macro_result: dict):
        r = aioredis.from_url(self._redis_url())
        await r.set("graphalpha:macro_calendar", json.dumps(macro_result), ex=3 * 3600)
        await r.aclose()

    async def _notify_halt(self, drawdown: float):
        r = aioredis.from_url(self._redis_url())
        await r.publish("graphalpha:events", f"HALT:drawdown={drawdown:.3f}")
        await r.aclose()

    # ── Postgres persistence ──────────────────────────────────────────────────

    async def _persist_cycle_audit(self, audit: dict, cycle_id: str):
        """Persist structured cycle audit to agent_cycle_audit table."""
        try:
            with connect() as conn:
                with conn.cursor() as cur:
                    cur.execute("""
                        INSERT INTO agent_cycle_audit
                            (cycle_id, duration_s, regime, regime_confidence, sub_agents, signals, rejections, outcome, error)
                        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
                    """, (
                        cycle_id,
                        audit.get("cycle_duration_s", 0.0),
                        audit.get("regime", "Unknown"),
                        audit.get("regime_confidence", 0.0),
                        json.dumps(audit.get("steps", [])),
                        json.dumps(audit.get("signals", [])),
                        json.dumps(audit.get("rejections", [])),
                        audit.get("outcome"),
                        events.clean(audit["error"]) if audit.get("error") else None,
                    ))
            logger.debug(f"Persisted agent_cycle_audit cycle_id={cycle_id}")
        except Exception as e:
            logger.warning(f"Failed to persist agent_cycle_audit: {e}")

    async def _persist_signal_archive(self, signals: list[dict], cycle_id: str):
        """Persist signals to signal_archive for durable storage and export."""
        if not signals:
            return
        try:
            with connect() as conn:
                with conn.cursor() as cur:
                    for sig in signals:
                        gpath = sig.get("graph_path") or []
                        cur.execute("""
                            INSERT INTO signal_archive
                                (signal_id, cycle_id, timestamp, strategy, ticker, venue,
                                 venue_symbol, asset_class, regime, direction, score,
                                 quant_score, sentiment_score, news_overlay, macro_overlay,
                                 kg_formula_contribution, contradiction_blocked, graph_path,
                                 kelly_fraction, var_contribution_pct)
                            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                            ON CONFLICT (signal_id) DO NOTHING
                        """, (
                            sig.get("signal_id", str(uuid.uuid4())),
                            cycle_id,
                            sig.get("timestamp", datetime.utcnow().isoformat()),
                            sig.get("strategy", ""),
                            sig.get("ticker", ""),
                            sig.get("venue", ""),
                            sig.get("venue_symbol", ""),
                            sig.get("asset_class", ""),
                            sig.get("regime", ""),
                            sig.get("direction", ""),
                            float(sig.get("score", 0.0)),
                            float(sig.get("quant_score", 0.0)),
                            float(sig.get("sentiment_score", 0.0)),
                            float(sig.get("news_overlay", 0.0)),
                            float(sig.get("macro_overlay", 0.0)),
                            float(sig.get("kg_formula_contribution", 0.0)),
                            bool(sig.get("contradiction_blocked", False)),
                            psycopg2.extras.Json(gpath) if gpath else None,
                            float(sig.get("kelly_fraction", 0.0)) if sig.get("kelly_fraction") else None,
                            float(sig.get("var_contribution_pct", 0.0)) if sig.get("var_contribution_pct") else None,
                        ))
            logger.debug(f"Persisted {len(signals)} signals to signal_archive")
        except Exception as e:
            logger.warning(f"Failed to persist signal_archive: {e}")

    async def _persist_kg_edge_snapshots(self, audit: dict):
        """Persist edge weight changes from ResearchAgent cycle to kg_edge_snapshots."""
        try:
            # Extract edge weights from research agent results if available
            steps = audit.get("steps", [])
            for step in steps:
                if step.get("agent") == "ResearchAgent":
                    result = step.get("result", {})
                    edges = result.get("edges_updated", [])
                    if not edges:
                        continue
                    with connect() as conn:
                        with conn.cursor() as cur:
                            for edge in edges:
                                cur.execute("""
                                    INSERT INTO kg_edge_snapshots
                                        (source, target, rel_type, weight, agent_run)
                                    VALUES (%s, %s, %s, %s, %s)
                                """, (
                                    edge.get("source", ""),
                                    edge.get("target", ""),
                                    edge.get("rel_type", "TRANSMITS_TO"),
                                    float(edge.get("weight", 0.0)) if edge.get("weight") else None,
                                    edge.get("agent_run", "research"),
                                ))
                    logger.debug(f"Persisted {len(edges)} edge snapshots")
        except Exception as e:
            logger.warning(f"Failed to persist kg_edge_snapshots: {e}")

    async def _wait_for_database(self, every: float = 10.0) -> None:
        """Without the database nothing can be checked or recorded, so no cycle runs (plan PAR5)."""
        since = None
        while True:
            try:
                with connect() as conn, conn.cursor() as cur:
                    cur.execute("SELECT 1")
                if since is not None:
                    events.event("database", "failed", "no database: no cycle ran", duration_ms=(time.time() - since) * 1000)
                    logger.warning(f"database back after {time.time() - since:.0f} s: cycles go on")
                return
            except Exception as exc:
                if since is None:
                    since = time.time()
                    logger.critical(f"no database: no cycle runs until it answers ({type(exc).__name__})")
                await asyncio.sleep(every)

    async def _until(self, then: float, every: float = 30.0) -> None:
        """Wait for the next cycle, which starts one interval after the last one started, however long it took.
        Meanwhile orders at a real broker are looked at, so that a fill is in the ledger within a minute."""
        while (left := then - time.monotonic()) > 0:
            await asyncio.sleep(min(left, every))
            if then - time.monotonic() > 5:
                try:
                    await self.execution_agent.sync_open_orders()
                except Exception as exc:
                    logger.warning(f"open orders not checked between the cycles: {type(exc).__name__}")
            await self._tidy()
            self._screen()
            self._surfaces()

    async def _tidy(self) -> None:
        """Once a day: events older than 90 days become daily totals."""
        if time.monotonic() - self._tidied < 86400:
            return
        self._tidied = time.monotonic()
        try:
            with connect(60) as conn, conn.cursor() as cur:
                cur.execute("SELECT tidy_system_events()")
        except Exception as exc:
            logger.warning(f"old events not tidied: {exc}")

    def _screen(self) -> None:
        """Every hour, beside the cycles: what is due of the asset list and its daily figures."""
        if time.monotonic() - self._screened < 3600 or (self._screening and not self._screening.done()):
            return
        self._screened = time.monotonic()

        async def work():
            try:
                await asyncio.to_thread(screener.refresh)
                await asyncio.to_thread(edges.refresh)       # the links between companies, once a week
            except Exception as exc:
                logger.warning(f"asset list not refreshed: {exc}")
        self._screening = asyncio.create_task(work())

    def _surfaces(self) -> None:
        """In the last half hour of a session, beside the cycles: the day's volatility surfaces."""
        if self._storing and not self._storing.done():
            return

        async def work():
            try:
                if got := await asyncio.to_thread(lambda: vol.refresh(register.agent_names())):
                    logger.info(f"volatility surfaces: {got}")
            except Exception as exc:
                logger.warning(f"volatility surfaces not stored: {exc}")
        self._storing = asyncio.create_task(work())

    async def main_loop(self):
        logger.info(f"Orchestrator starting | mode={TRADING_MODE} | "
                    f"interval={LOOP_INTERVAL}s | max_dd={MAX_DRAWDOWN:.0%}")
        start_http_server(8001)  # Prometheus metrics endpoint

        while True:
            await self._wait_for_database()
            started = time.monotonic()
            await self.run_cycle()

            if self._tick % RESEARCH_EVERY == 0:
                with events.trace(), events.span("research"):
                    await self.run_research_cycle()

            await self._until(started + LOOP_INTERVAL)


if __name__ == "__main__":
    asyncio.run(Orchestrator().main_loop())
