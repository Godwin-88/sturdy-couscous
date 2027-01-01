"""One test over the past, with the code that trades (plan HMR1, BR6, CR1).

Every session of the past goes through the same steps as a live cycle: the regime, the graph's formulas and strategies,
the agency step, the sizing, the executor and its gate, the order code and the ledger. Three things are replaced and
nothing else: the clock (`common/clock.py`), the prices (`agent/trading/past.py`) and the broker (`PastBroker`). There is no
strategy, size or limit in this folder; `tests/trading_core/test_backtest_loop.py` searches for them.

    09:30 New York   the book gets its splits, dividends and interest; everything is decided on finished days
    the open         orders fill at the day's first price, with spread, impact and fee, up to a tenth of its volume
    16:05            the book is valued at the close, and the change of its worth is explained to the cent

`world()` changes things for the whole process, so a test runs in a process of its own (`python -m backtest.run`)."""

from __future__ import annotations

import json
import math
import uuid
from contextlib import contextmanager
from dataclasses import asdict, dataclass, field
from datetime import date, datetime, time, timedelta
from typing import Any, Callable, Dict, Iterator, List, Mapping, Optional, Sequence, Tuple

from common import clock, events
from common.db import connect
from common.graph import get_db

from agent.agency import config, sessions, step, store
from agent.trading import costs, corporate, marks, market, monitor, oms, pricing_context, prices, register, regimes, sandbox, vol
from agent.trading._compat import agent_module
from agent.trading.brokers import BrokerResult
from agent.trading.db import dict_cursor
from agent.trading.executor import Executor
from agent.trading.past import Past
from agent.trading.quant import gateway

OPEN, CLOSE = time(9, 30), time(16, 5)
SHARE_OF_DAY = 0.10             # of a day's volume, at most (TDR7)
CENT = 0.01
MOST_SILENT = 0.20              # of the days a strategy should have spoken on
SPACE = 7.0                     # seconds between two orders, as the live agent sends them
TRUSTED_N = 1e6                 # bets of record given to a source that is trusted from the start


class TestFailed(RuntimeError):
    """The test cannot be believed. The text says why and is shown."""
    __test__ = False


class Stopped(RuntimeError):
    """The person stopped it."""


@dataclass(frozen=True)
class Spec:
    start: date
    end: date
    names: Tuple[str, ...]
    capital: float = 10_000.0
    warmup: int = 504                       # sessions of forecasts without orders, in which a record grows
    trust: Mapping[str, float] = field(default_factory=dict)        # source → information coefficient taken as known
    only: Tuple[str, ...] = ()              # these sources alone; empty: all that the platform runs
    skill_every: int = 5                    # sessions between two looks at the whole record; the live agent looks each cycle
    limits: Mapping[str, Any] = field(default_factory=dict)
    settings: Mapping[str, Any] = field(default_factory=dict)
    params: Mapping[str, float] = field(default_factory=dict)       # of PARAMS

    def family(self) -> str:
        """What is being tested: attempts on the same signals are counted together."""
        return "all" if not self.only else " + ".join(sorted(self.only))

    def to_json(self) -> Dict[str, Any]:
        return json.loads(json.dumps(asdict(self), default=str))


# What a variant may change: (title, lowest, highest, where it is). Costs are not a choice, so their factor is not counted as one.
PARAMS: Dict[str, Tuple[str, float, float, Callable[[], Tuple[Any, str]]]] = {
    "kelly": ("Share of the full Kelly size", 0.05, 1.0, lambda: (config, "KELLY_MULTIPLIER")),
    "position_cap": ("Largest position, share of the book", 0.01, 0.5, lambda: (agent_module("risk_agent"), "MAX_POSITION_PCT")),
    "band": ("How far prices alone may carry a holding over a limit", 0.0, 1.0, lambda: (agent_module("risk_agent"), "REBALANCE_BAND")),
    "threshold": ("Weakest combined score that is a bet", 0.0, 0.9, lambda: (config, "ENTRY_THRESHOLD")),
    "cost": ("Trading costs, times the usual", 0.0, 10.0, lambda: (None, "")),
}


def at(day: date, t: time) -> float:
    return datetime.combine(day, t, tzinfo=sessions.NEW_YORK).timestamp()


def days_between(start: date, end: date) -> List[date]:
    out, d = [], start
    while d <= end:
        if sessions.is_session(d):
            out.append(d)
        d += timedelta(days=1)
    return out


def names_needed(names: Sequence[str], graph: Any = None) -> List[str]:
    """Every price series that a cycle with these names reads."""
    s, r = agent_module("signal_agent"), agent_module("risk_agent")
    other = {x for _, more in s.NEEDS.values() for x in more}
    targets = [r["t"] for r in (graph or get_db()).execute_and_fetch("MATCH (s:Strategy) WHERE s.status = 'active' AND s.target_ticker IS NOT NULL RETURN DISTINCT s.target_ticker AS t")]
    return sorted({prices.canonical(x) for x in (*names, *targets, *other, *s.TICKER_MAP, *r.CORR_UNIVERSE, *market.SECTOR_FUND.values(), market.MARKET, vol.VIX)})


# ── what is replaced ─────────────────────────────────────────────────────────
class FrozenGraph:
    """The knowledge graph as it was when the test began, each question asked once. What the live agent has learned since
    is hidden; what this test learns is kept here and never written to the graph."""

    def __init__(self, db):
        self.db, self.kept, self.skills = db, {}, {}

    def execute_and_fetch(self, query: str, params: Optional[Mapping[str, Any]] = None) -> List[dict]:
        p = dict(params or {})
        least = p.get("min_n")
        if least is not None:
            p["min_n"] = 1e18               # no strategy is left out for what happened after the day of the test
        key = (query, json.dumps(p, sort_keys=True, default=str))
        if key not in self.kept:
            self.kept[key] = [dict(r) for r in self.db.execute_and_fetch(query, p)]
        rows = [dict(r) for r in self.kept[key]]
        if least is None:
            return rows
        out = []
        for r in rows:
            r["skill_ic"], r["skill_n_eff"] = self.skills.get((r.get("name"), r.get("regime")), (None, None))
            if not ((r["skill_n_eff"] or 0) >= least and (r["skill_ic"] or 0) < 0):
                out.append(r)
        return out

    def write(self, regime: str, skills: Mapping[str, dict], _at: str) -> int:
        for source, sk in skills.items():
            for state, s in (sk.get("states") or {regime: sk}).items():
                self.skills[(source, state)] = (float(s["ic_post"]), float(s["n_eff"]))
        return len(skills)


class Record:
    """`store.evidence`, asked every few sessions; between them only the chance of each state is brought up to date."""

    def __init__(self, every: int, trust: Mapping[str, float]):
        self.every, self.trust, self.kept, self.key, self.age = max(1, every), trust, {}, None, 0

    def __call__(self, conn, sources, regime, now, states=None):
        states, key = dict(states or {}), None
        key = (regime, tuple(sorted(states)))
        self.age += 1
        fresh = key != self.key or self.age >= self.every
        want = set(sources) if fresh else set(sources) - set(self.kept)
        if fresh:
            self.kept, self.key, self.age = {}, key, 0
        if want:
            self.kept.update(store.evidence(conn, want, regime, now, states=states))
        for e in self.kept.values():
            for s in e.get("states") or []:
                s["p"] = states.get(s["name"], s["p"])
        out = {s: self.kept[s] for s in sources}
        for s in set(sources) & set(self.trust):
            out[s] = trusted(self.trust[s])
        return out


def trusted(ic: float) -> Dict[str, Any]:
    """The record of a source whose skill is taken as known. A forecast with information coefficient ρ has, in the direction
    of its sign, an expected return of ρ·E|z| = ρ·√(2/π) of the horizon's volatility (Grinold & Kahn ch. 6)."""
    known = {"estimate": ic, "n_eff": TRUSTED_N, "n_obs": int(TRUSTED_N), "n_sessions": int(TRUSTED_N), "rho": 0.0}
    return {"regime": known, "other": known, "all": known, "timing": {**known, "estimate": ic * math.sqrt(2 / math.pi)}, "states": [],
            "tail": {"applies": False, "mean": None}}


class PastBroker:
    """Fills at the first price of the day, with the costs every other part charges, up to a tenth of the day's volume."""

    name, real = "past", False

    def __init__(self, past: Past, factor: float, shortable: Callable[[str], bool]):
        self.past, self.factor, self.shortable, self.day, self.seen = past, factor, shortable, None, {}

    async def submit(self, order: Dict[str, Any], reference_price: Optional[float]) -> BrokerResult:
        clock.set_time(clock.now() + SPACE)
        symbol, side, qty = order["symbol"], order["side"], float(order["quantity"])
        bar = self.past.traded(symbol, self.day)
        self.seen[order["client_order_id"]] = (reference_price, bar["Open"] if bar else None, 0.0)
        if bar is None or not bar["Open"] > 0:
            return BrokerResult("submit_failed", reason="it did not trade that day")
        if side == "sell" and not self.shortable(symbol):
            with connect() as conn:
                held = next((float(p["signed"]) for p in corporate._open(conn, symbol)), 0.0)
            if qty > held + 1e-6:
                return BrokerResult("broker_rejected", reason="not on the list of shares that can be borrowed")
        done = min(qty, math.floor(SHARE_OF_DAY * bar["Volume"] * 1e6) / 1e6) if bar["Volume"] > 0 else 0.0
        if done <= 0:
            return BrokerResult("submit_failed", reason="nothing was traded in it that day")
        vol_, adv = market.trading(symbol)
        c = costs.trade(symbol, bar["Open"], done, side, asset_class=order["asset_class"], vol=vol_, adv=adv)
        sign = 1 if side == "buy" else -1
        price = bar["Open"] * (1 + sign * self.factor * (c.half_spread + c.impact))
        fee = price * done * c.fees * self.factor
        self.seen[order["client_order_id"]] = (reference_price, bar["Open"], abs(price - bar["Open"]) * done + fee)
        state = "filled" if done >= qty * (1 - 1e-9) else "partially_filled"
        return BrokerResult(state, broker_order_id=f"past-{order['client_order_id']}", filled_qty=done, avg_price=price, fee=fee,
                            reason=None if state == "filled" else "a tenth of the day's volume")


def _forget() -> None:
    """Nothing that was read in one time may answer in another."""
    for name in ("trading.market", "trading.vol", "trading.pricing_context", "trading.register"):
        for m in _copies(name):
            for cache in ("_bars", "_sectors", "_interest", "_kept", "_answers", "_funds"):
                if isinstance(held := getattr(m, cache, None), (dict, set)):
                    held.clear()
            if hasattr(m, "_curve"):
                m._curve.update(asked=0.0, day=None, points=[])
    for m in _copies("alpaca_data"):
        m.provider._cache.clear()


def _copies(name: str) -> List[Any]:
    """A module may be loaded under two names (`agent.trading.x` and `trading.x`); both hold answers."""
    import sys
    return [m for n in (f"agent.{name}", name) if (m := sys.modules.get(n)) is not None]


@contextmanager
def world(spec: Spec, past: Past, first: date) -> Iterator[str]:
    """The process lives in the past until the end of the block; everything is put back, whatever happened."""
    undo = [(events, "record", events.record)]
    for key, value in spec.params.items():
        if key == "cost":
            continue
        owner, attr = PARAMS[key][3]()
        undo.append((owner, attr, getattr(owner, attr)))
    _forget()
    try:
        events.record = lambda _ev: None        # the platform's record of what it does is not for a test
        for key, value in spec.params.items():
            if key != "cost":
                owner, attr = PARAMS[key][3]()
                setattr(owner, attr, float(value))
        clock.set_time(at(first, OPEN))
        clock.feed = past
        with sandbox.ledger(spec.capital, spec.names, spec.limits, spec.settings) as schema:
            yield schema
    finally:
        clock.set_time(None)
        clock.feed = None
        for owner, attr, value in undo:
            setattr(owner, attr, value)
        _forget()


# ── one test ─────────────────────────────────────────────────────────────────
class Loop:
    def __init__(self, spec: Spec, past: Past, graph: Any = None, tell: Callable[[float, str], None] = lambda *_: None):
        for k, v in spec.params.items():
            if k not in PARAMS or not PARAMS[k][1] <= v <= PARAMS[k][2]:
                raise ValueError(f"{k} = {v} is not allowed")
        if not spec.names or not spec.capital > 0 or spec.start >= spec.end:
            raise ValueError("a test needs names, capital and a first day before the last")
        self.spec, self.past, self.graph, self.tell = spec, past, FrozenGraph(graph or get_db()), tell
        self.rows: List[Dict[str, Any]] = []
        self.orders: List[Dict[str, Any]] = []
        self.silence: Dict[str, int] = {}
        self.spoke: Dict[str, int] = {}
        self.halted: Optional[Dict[str, Any]] = None
        self.worst_gap = 0.0
        self.weights: Dict[str, List[float]] = {}       # by name: share of the book held through each day, and
        self.moves: Dict[str, List[float]] = {}         # what the name returned on it, for the test against luck
        self.records: Dict[str, List[float]] = {}
        self.sources: List[Dict[str, Any]] = []
        self.gains: Dict[str, float] = {}               # profit by name, in dollars
    # ── set-up ──
    def _agents(self) -> None:
        self.regime_agent, self.signal_agent = agent_module("regime_agent").RegimeAgent(), agent_module("signal_agent").SignalAgent()
        self.kg, self.risk = agent_module("kg_signal_generator").KGSignalGenerator(), agent_module("risk_agent").RiskAgent()
        for a in (self.regime_agent, self.signal_agent, self.kg):
            a.db = self.graph
        self.record = Record(self.spec.skill_every, self.spec.trust)
        known = self._shortable()
        self.broker = PastBroker(self.past, float(self.spec.params.get("cost", 1.0)), lambda s: prices.canonical(s) in known)
        self.execution = agent_module("execution_agent").ExecutionAgent(mode="paper", executor=Executor(
            self.broker, self._quotes, connect, mode="paper", evidence=None, clock=clock.now))

    @staticmethod
    def _shortable() -> set:
        with connect() as conn, conn.cursor() as cur:
            cur.execute("SELECT symbol FROM assets WHERE shortable")
            return {r[0] for r in cur.fetchall()}

    async def _quotes(self, need: Mapping[str, str]) -> Dict[str, Any]:
        """What was known before the open: the last close, without a dividend or split of this morning."""
        out, now = {}, clock.now()
        for s in need:
            last = prices.last_final(s, now)
            bar = self.past.traded(s, last)
            if bar is None:
                continue
            p = bar["Close"] * self.past.opening(s, last, now)[0]
            half = costs.SCHEDULE[costs.kind(s)]["default_half_spread_bps"] / 1e4
            out[s] = gateway.Quote(p * (1 - half), p * (1 + half), ts=now, source="last close")
        return out

    # ── a day ──
    def _held(self) -> Dict[str, float]:
        with connect() as conn:
            return {p["ticker"]: float(p["signed"]) for p in corporate._open(conn)}

    def _mark(self, quotes: Mapping[str, Any]) -> Dict[str, Any]:
        for again in (False, True):
            with connect() as conn:
                v = marks.value(conn, quotes, clock.now())
            if again or not any(m["status"] == "doubt" for m in v["marks"]):
                break
            clock.set_time(clock.now() + 60)        # a jump counts when it is seen twice, as live
            quotes = {s: gateway.Quote(q.bid, q.ask, ts=clock.now(), source=q.source) for s, q in quotes.items()}
        return v

    async def _morning(self, day: date, before: date) -> Tuple[float, float]:
        """(interest, dividends) of the days since the last session, before anything is decided."""
        rate = pricing_context.bill_rate(clock.now())
        paid = 0.0
        with connect() as conn:
            earned = corporate.interest(conn, rate, (day - before).days, f"interest:{day}")
            for p in corporate._open(conn):
                acts = self.past.actions(p["ticker"], day, before)
                for d in sorted({a[0] for a in acts}):
                    cash = corporate.ex_day(conn, p["ticker"], d, [a for a in acts if a[0] == d])
                    self._gain(p["ticker"], cash)
                    paid += cash
        return earned, paid

    async def _decide(self, day: date, trade: bool) -> Dict[str, Any]:
        """One cycle of the live agents; without `trade` only the forecasts are made and written down."""
        cycle = str(uuid.uuid5(uuid.NAMESPACE_OID, f"graphalpha backtest {day}"))
        seen = await self.regime_agent.run()
        names = register.agent_names()
        heard = [*await self.signal_agent.run(seen["regime"], seen["active_strategies"]), *(await self.kg.run(seen["regime"], names))]
        failed, silent = self.signal_agent.failed if seen["active_strategies"] else {}, self.signal_agent.silent if seen["active_strategies"] else {}
        if failed:
            k, v = next(iter(failed.items()))
            raise TestFailed(f"{day}: the strategy {k} could not be worked out ({v})")
        if self.spec.only:
            heard = [s for s in heard if s["strategy"] in self.spec.only]
        for s in silent:
            self.silence[s] = self.silence.get(s, 0) + 1
        for s in seen["active_strategies"]:
            self.spoke[s["name"]] = self.spoke.get(s["name"], 0) + 1
        signals = step.contract(heard, cycle, clock.utc().isoformat())
        ensemble, did = step.run(signals, seen, cycle, mode="paper", provider=agent_module("alpaca_data").provider,
                                 write_skills=self.graph.write, evidence_of=self.record)
        if trade:
            bets = [e for e in ensemble if e.get("direction") in ("buy", "sell")]
            sized = await self.risk.run(signals=bets, cycle_id=cycle, hold=not ensemble)
            if sized:
                await self.execution.run(sized, cycle_id=cycle)
        return {"regime": seen["regime"], "signals": len(signals), "silent": len(silent), "proven": did["proven_sources"]}

    def _evening(self, day: date) -> None:
        """What was not filled is taken back; an order lives for one day."""
        with connect() as conn:
            for o in oms.list_orders(conn, ["partially_filled", "submitted"], 1000):
                oms.transition(conn, o["client_order_id"], "cancelled", {"reason": "the day ended"}, reason=o["reason"] or "a tenth of the day's volume")

    def _explain(self, day: date, before: Dict[str, float], last: Dict[str, float], close: Dict[str, float], worth: float, was: float,
                 earned: float, paid: float) -> Dict[str, float]:
        """ΔV = Σ φ (ΔS + D) + interest − costs, from the fills and the prices alone, against the ledger (BR6)."""
        gain = earned
        with connect() as conn, dict_cursor(conn) as cur:
            cur.execute("""SELECT o.symbol, o.side, f.quantity::float8 AS q, f.price::float8 AS p, f.fee::float8 AS fee FROM fills f JOIN orders o USING (client_order_id)
                           WHERE f.filled_at >= to_timestamp(%s)""", (at(day, OPEN),))
            fills = cur.fetchall()
        for s, q in before.items():
            shares = math.prod(v for _, k, v in self.past.actions(s, day, self._last) if k == "split")
            self._gain(s, q * (shares * close[s] - last[s]))
            gain += q * (shares * close[s] - last[s])
        gain += paid
        traded = 0.0
        for f in fills:
            sign = 1 if f["side"] == "buy" else -1
            part = sign * f["q"] * (close[f["symbol"]] - f["p"]) - f["fee"]
            self._gain(f["symbol"], part)
            gain += part
            traded += f["q"] * f["p"]
        gap = (worth - was) - gain
        self.worst_gap = max(self.worst_gap, abs(gap))
        if abs(gap) > CENT + 1e-9 * abs(worth):
            raise TestFailed(f"{day}: the book changed by {worth - was:,.2f} and {gain:,.2f} is explained; {gap:+.4f} is not")
        return {"traded": traded}

    def _gain(self, symbol: str, amount: float) -> None:
        self.gains[symbol] = self.gains.get(symbol, 0.0) + amount

    def _exposure(self, day: date, held: Mapping[str, float], close: Mapping[str, float], worth: float) -> None:
        n = len(self.rows)
        for s in {*held, *self.weights}:
            w, m = self.weights.setdefault(s, [0.0] * n), self.moves.setdefault(s, [0.0] * n)
            now, then = self.past.traded(s, day), self.past.traded(s, self._last)
            if now is None or then is None:
                w.append(0.0)
                m.append(0.0)
                continue
            shares = math.prod(v for _, k, v in self.past.actions(s, day, self._last) if k == "split")
            paid = sum(v for _, k, v in self.past.actions(s, day, self._last) if k == "dividend")
            m.append((now["Close"] + paid) * shares / then["Close"] - 1)
            w.append(held.get(s, 0.0) / shares * then["Close"] / worth)

    def _closes(self, names, day: date) -> Dict[str, float]:
        out = {}
        for s in names:
            d = day
            for _ in range(10):             # a name that did not trade keeps its last price, never a zero
                bar = self.past.traded(s, d)
                if bar:
                    break
                d -= timedelta(days=1)
            else:
                raise TestFailed(f"{s} is held and has had no price for ten days up to {day}")
            out[s] = bar["Close"]
        return out

    async def run(self) -> Dict[str, Any]:
        spec = self.spec
        start = next(d for d in days_between(spec.start, spec.end))
        warm = [sessions.add(start, -k) for k in range(spec.warmup, 0, -1)]
        days = days_between(start, spec.end)
        self.past_problems(warm[0] if warm else start)
        with world(spec, self.past, (warm or days)[0]):
            self._agents()
            total = len(warm) + len(days)
            for i, d in enumerate(warm):
                clock.set_time(at(d, OPEN))
                await self._decide(d, False)
                if i % 5 == 0:
                    self.tell(i / total, f"warming up: {d}")
            self.silence, self.spoke = {}, {}
            self._last, was = sessions.add(start, -1), float(spec.capital)
            last: Dict[str, float] = {}
            stopped = None
            for i, d in enumerate(days):
                clock.set_time(at(d, OPEN))
                self.broker.day = d
                held = self._held()
                earned, paid = await self._morning(d, self._last)
                valuation = self._mark(await self._quotes(held))
                with connect() as conn:
                    b = monitor.portfolio(conn, valuation)
                    if i % max(1, spec.skill_every) == 0:
                        for t in monitor.strategies(conn)["tripped"]:
                            stopped = stopped or []
                            stopped.append({"day": str(d), "strategy": t["strategy"], "reason": t["reason"]})
                if b["kill_switch"] and self.halted is None:
                    self.halted = {"day": str(d), "reason": b.get("reason")}
                did = await self._decide(d, True)
                self._evening(d)
                clock.set_time(at(d, CLOSE))
                now_held = self._held()
                close = self._closes({*held, *now_held, *self._traded(d)}, d)
                self._mark({s: gateway.Quote(close[s], close[s], ts=clock.now(), source="close") for s in now_held})
                with connect() as conn:
                    cash = marks.cash(conn)
                worth = cash + sum(q * close[s] for s, q in now_held.items())
                done = self._explain(d, held, last, close, worth, was, earned, paid)
                self._exposure(d, now_held, close, was)
                self.rows.append({"day": d, "worth": worth, "cash": cash, "invested": sum(abs(q) * close[s] for s, q in now_held.items()), "traded": done["traded"],
                                  "costs": sum(c for k, (_, _, c) in self.broker.seen.items() if k in self._today), "interest": earned, "dividends": paid,
                                  "regime": did["regime"], "signals": did["signals"], "silent": did["silent"]})
                last, was, self._last = {s: close[s] for s in now_held}, worth, d
                if i % 5 == 0:
                    self.tell((len(warm) + i) / total, f"{d}")
            self._read_orders()
            with connect() as conn, conn.cursor() as cur:       # each source's own bets, as its live record counts them
                cur.execute("SELECT DISTINCT source FROM signal_outcomes WHERE source <> 'ensemble' ORDER BY 1")
                self.records = {s: store.track_record(conn, s) for s, in cur.fetchall()}
                self.sources = [{"source": x["strategy"], "bets": x["observations"], "ic": x["skill"]["ic_post"], "chance": x["skill"]["prob_positive"], "weight": x["skill"]["weight"],
                                 "sharpe": (x["record"] or {}).get("sharpe")} for x in agent_module("agency.promotion").summary(conn) if x["strategy"] != "ensemble"]
        for s, n in self.silence.items():
            if n > MOST_SILENT * max(self.spoke.get(s, 0), 1):
                raise TestFailed(f"{s} had too few prices to speak on {n} of {self.spoke[s]} days: begin later or load older prices")
        self._beside(days)
        return {"days": self.rows, "orders": self.orders, "halted": self.halted, "stopped": stopped or [], "gap": self.worst_gap,
                "weights": self.weights, "moves": self.moves, "gains": self.gains, "records": self.records, "sources": self.sources, "silence": {s: [n, self.spoke.get(s, 0)] for s, n in self.silence.items()}}

    def past_problems(self, first: date) -> None:
        """Before the long part: the prices that every cycle needs reach back far enough."""
        need = sessions.add(first, -260)
        for s in (market.MARKET, vol.VIX):
            n = self.past.names.get(prices.canonical(s))
            if n is None or not n.days or n.days[0] > need:
                raise TestFailed(f"prices of {s} begin on {n.days[0] if n and n.days else 'no day'}; the test needs them from {need}")

    def _traded(self, day: date) -> set:
        with connect() as conn, conn.cursor() as cur:
            cur.execute("SELECT DISTINCT o.symbol FROM fills f JOIN orders o USING (client_order_id) WHERE f.filled_at >= to_timestamp(%s)", (at(day, OPEN),))
            names = {r[0] for r in cur.fetchall()}
            cur.execute("SELECT client_order_id FROM orders WHERE created_at >= to_timestamp(%s)", (at(day, OPEN),))
            self._today = {r[0] for r in cur.fetchall()}
        return names

    def _read_orders(self) -> None:
        with connect() as conn, dict_cursor(conn) as cur:
            cur.execute("""SELECT client_order_id, symbol, side, quantity::float8 AS quantity, filled_qty::float8 AS filled, avg_fill_price::float8 AS price, state, reason,
                                  payload, created_at FROM orders ORDER BY created_at, client_order_id""")
            for n, r in enumerate(cur.fetchall()):
                ref, opened, cost = self.broker.seen.get(r["client_order_id"], (None, None, None))
                p = r["payload"] or {}
                self.orders.append({"n": n, "day": r["created_at"].astimezone(sessions.NEW_YORK).date(), **{k: r[k] for k in ("symbol", "side", "quantity", "filled", "state", "reason")},
                                    "price": r["price"] or None, "reference": ref, "opened": opened, "cost": cost, "why": p.get("rationale"),
                                    "sources": [{k: c[k] for k in ("source", "score", "weight")} for c in p.get("components") or [] if c.get("weight")]})

    def _beside(self, days: List[date]) -> None:
        """The same money in the market with its dividends, and in three-month bills."""
        first, end = sessions.add(days[0], -1), at(days[-1], time(20, 31))
        f = self.past.load([market.MARKET], first, days[-1], end)[market.MARKET]["Close"]
        clock.set_time(None)
        bills, before = float(self.spec.capital), first
        for r in self.rows:
            curve = _bill(r["day"])
            bills *= math.exp(curve * (r["day"] - before).days / corporate.DAYS)
            before = r["day"]
            r["bills"] = bills
            r["benchmark"] = float(self.spec.capital * f[r["day"]] / f.iloc[0]) if r["day"] in f.index else None


_bills: Dict[date, float] = {}


def _bill(day: date) -> float:
    """The bill rate that the ledger used on the morning of `day`."""
    if day not in _bills:
        _bills[day] = pricing_context.bill_rate(at(day, OPEN))
    return _bills[day]


def prepare(spec: Spec, tell: Callable[[str], None] = lambda _: None) -> Past:
    """Load what the test needs, with the real clock: prices, splits and dividends, interest rates and the regime of each day."""
    now = clock.now()
    first = sessions.add(spec.start, -spec.warmup - 270)
    tell("prices")
    names = names_needed(spec.names)
    prices.refresh(names, min(first, sessions.add(first, -1)), now)
    past = Past.stored(names, vol.START, now)
    lost = [n for n in spec.names if prices.canonical(n) not in past.names]
    if lost:
        raise TestFailed(f"no prices for {', '.join(lost)}")
    tell("interest rates")
    pricing_context.past_rates(sessions.add(spec.start, -spec.warmup - 10))
    tell("regimes")
    regimes.refresh(now)
    register.ensure(names, now)
    with connect() as conn, conn.cursor() as cur:
        cur.execute("SELECT min(session) FROM regime_states")
        begins = cur.fetchone()[0]
    if begins is None or begins > sessions.add(spec.start, -spec.warmup - 1):
        raise TestFailed(f"the regime is known from {begins}; with {spec.warmup} sessions of warm-up the test can begin on {sessions.add(begins, spec.warmup + 1) if begins else 'no day'}")
    return past


__all__ = ["Loop", "PARAMS", "Spec", "Stopped", "TestFailed", "days_between", "prepare", "trusted", "world"]
