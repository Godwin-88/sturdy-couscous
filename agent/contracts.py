"""How agents hand over to each other (plan MAR3; Wiesinger et al., *Agents*; Wooldridge ch. 6-7 on agent messages).

Every agent answers in one form: who, which version, which cycle, the time of its data, how it went, what it found with
its units, and until when that holds. A failed agent is never taken for a quiet one:

    ok              it has something to say
    nothing to say  it worked and found nothing
    failed          it could not work, and why
    late            no answer within its time; the answer is thrown away when it comes

`CARDS` says for each agent what it is for and what happens without it. `missing` turns that into the one rule for
orders: when a voice that can change a bet is missing, no new bet is made in that cycle, because the missing voice
might have spoken against it.
"""

from __future__ import annotations

import asyncio
import contextvars
import hashlib
import sys
import time
from dataclasses import asdict, dataclass, field
from typing import Any, Callable, Dict, Iterable, List, Mapping, Optional, Tuple

from loguru import logger

OK, NOTHING, FAILED, LATE = "ok", "nothing to say", "failed", "late"
STATUSES = (OK, NOTHING, FAILED, LATE)
MISSING = (FAILED, LATE)


class Refused(ValueError):
    """A message that does not keep to the form."""


@dataclass(frozen=True)
class Card:
    name: str
    title: str
    purpose: str
    inputs: str
    outputs: Mapping[str, str]          # what it reports: its unit
    tools: str
    rights: str
    limit_s: float                      # its time in a cycle
    valid_s: float                      # how long an answer holds
    without: str                        # what happens when it is missing
    bets: str = "none"                  # its part in new bets: "always" (none without it), "proven" (only while its sources count), "none"
    sources: Tuple[str, ...] = ()       # the forecasts it makes, for "proven"
    level: Optional[str] = None         # its name in the autonomy levels, when it may propose orders


_CARDS = [
    Card("Valuation", "Value the book", "Books fills that wait and prices the holdings, before anything is decided.", "Ledger, quotes",
         {"worth": "USD"}, "Gate's quotes", "Writes marks and the net worth", 60, 600, "The cycle counts as failed. New risk is refused while the worth is not known."),
    Card("RegimeAgent", "Market state", "Says how wild the market is: calm, nervous or crisis.", "Our daily prices, credit funds",
         {"confidence": "probability"}, "Hidden Markov model in the engine", "Reads prices, writes the day's state once", 120, 86_400, "The state is unknown, so no new bet is made.", "always"),
    Card("NewsAgent", "News", "Reads the headlines and scores them by name.", "News feeds", {"articles": "count", "new": "count", "feeds_down": "count", "not_read": "count"},
         "A reading model without tools", "Writes the news store and its links in the graph", 120, 3_600, "No news forecast in that cycle. While news has earned weight, no new bet is made.", "proven",
         ("news_sentiment", "news_move_3d", "news_reversal_5d", "news_attention_5d")),
    Card("MacroCalendarAgent", "Calendar", "Says which reports and decisions come in the next days.", "FRED, the Fed, company calendars", {"events": "count"},
         "None", "Writes the calendar", 120, 7_200, "Sizes are cut by 15%, as if a report were due."),
    Card("KGSignalGenerator", "Graph signals", "Works out the formulas that the knowledge graph links to the market state.", "Knowledge graph, daily prices", {"signals": "count"},
         "None", "Reads only", 90, 600, "No new bet is made.", "always"),
    Card("SignalAgent", "Price signals", "Works out the signal of each active strategy.", "Daily prices, knowledge graph", {"signals": "count", "strategies_failed": "count"},
         "None", "Reads only", 120, 600, "No new bet is made.", "always"),
    Card("Agency", "Weigh the signals", "Scores old forecasts and turns today's into one bet per name, weighted by proven skill.", "All signals, past outcomes",
         {"tickers": "count", "ensemble": "count", "resolved": "count", "recorded": "count"}, "Skill and edge in the engine", "Writes forecasts and their outcomes", 120, 600, "The cycle counts as failed and nothing is sized.", "always"),
    Card("RiskAgent", "Size the orders", "Turns a bet into a size: a part of Kelly on the gain after costs.", "Bets, net worth, volatility forecast", {"approved": "count", "rejected": "count"},
         "Sizing in the engine", "Proposes orders", 120, 600, "Nothing is ordered.", "always", level="orchestrator"),
    Card("ExecutionAgent", "Send the orders", "Passes each order through the risk check and your approval to the broker.", "Sized orders", {"orders": "count"},
         "Risk gateway, broker", "The only way to a broker", 300, 600, "The cycle counts as failed. Orders on their way are asked for again in the next one.", level="orchestrator"),
    Card("HedgeAgent", "Hedge advice", "Proposes trades that take the market's direction out of the options held.", "Holdings at the broker, option prices", {"proposals": "count"},
         "Greeks and hedge in the engine", "Proposes; you confirm", 60, 600, "No hedge is proposed. Nothing else changes."),
    Card("DreamDEXAgent", "Event contracts", "Looks for event contracts priced below their chance.", "DreamDEX relay, price signals", {"candidates": "count"}, "None", "Proposes only", 30, 600, "No event contract is proposed."),
    Card("CreditGraphAgent", "Credit", "Scores credit intents on the test chain.", "Attestation service", {"candidates": "count"}, "None", "Proposes only", 30, 600, "No credit intent is proposed."),
    Card("DeFiAgent", "DeFi", "Looks for pools and loans that pay more than their risk.", "Chain relays", {"candidates": "count"}, "None", "Proposes only", 30, 600, "No DeFi position is proposed."),
]
CARDS: Dict[str, Card] = {c.name: c for c in _CARDS}


@dataclass(frozen=True)
class Message:
    agent: str
    version: str
    cycle: str
    data_at: float                      # the time of the data, seconds since 1970
    status: str
    valid_until: float
    content: Mapping[str, Any] = field(default_factory=dict)
    units: Mapping[str, str] = field(default_factory=dict)
    why: Optional[str] = None
    took_s: Optional[float] = None

    def __post_init__(self) -> None:
        def no(why: str):
            raise Refused(f"{self.agent}: {why}")

        if self.agent not in CARDS:
            no("has no card")
        if self.status not in STATUSES:
            no(f"unknown status {self.status!r}")
        if not isinstance(self.data_at, (int, float)) or not self.data_at > 0:
            no("no time of the data")
        if not isinstance(self.valid_until, (int, float)) or not self.valid_until > self.data_at:
            no("no time until which it holds")
        if bare := sorted(k for k in self.content if not self.units.get(k)):
            no(f"no unit for {', '.join(bare)}")
        if self.status in MISSING and not self.why:
            no("failed without a reason")

    def step(self) -> Dict[str, Any]:
        """As kept in the cycle's record."""
        d = asdict(self)
        d.pop("cycle")
        return {**d, "error": self.why} if self.status in MISSING else d


def version(agent: Any) -> str:
    """Changes when the agent's code does: the start of its file's SHA-256."""
    try:
        with open(sys.modules[type(agent).__module__].__file__, "rb") as f:
            return hashlib.sha256(f.read()).hexdigest()[:10]
    except (KeyError, AttributeError, OSError, TypeError):
        return "unknown"


def say(name: str, cycle: str, status: str, *, content: Optional[Mapping[str, Any]] = None, why: Optional[str] = None, agent: Any = None,
        data_at: Optional[float] = None, took_s: Optional[float] = None) -> Message:
    """A message in the form, with the units of the agent's card."""
    at, card = data_at or time.time(), CARDS[name]
    content = {k: v for k, v in (content or {}).items() if v is not None}
    return Message(name, version(agent) if agent is not None else "unknown", cycle, at, status, max(at, time.time()) + card.valid_s, content,
                   {k: card.outputs[k] for k in content if k in card.outputs}, why, took_s)


class Team:
    """Asks the agents, each within its time. An agent runs in a thread of its own, so one that hangs in a download
    cannot hold up the cycle; until it has ended it is not asked again."""

    def __init__(self, clock: Callable[[], float] = time.time):
        self.clock, self._busy = clock, {}

    async def ask(self, agent: Any, name: str, call: Callable[[], Any], describe: Callable[[Any], Dict[str, Any]], cycle: str,
                  deadline: Optional[float] = None, limit_s: Optional[float] = None) -> Tuple[Message, Any]:
        """(message, result or None). `describe` gives content, and may give why, status and data_at. Never raises."""
        t0, began = time.monotonic(), self.clock()
        took = lambda: round(time.monotonic() - t0, 2)                                                              # noqa: E731
        if (old := self._busy.get(name)) is not None and not old.done():
            return say(name, cycle, LATE, agent=agent, why="still busy with an earlier cycle", data_at=began, took_s=0.0), None
        allowed = limit_s or CARDS[name].limit_s
        if deadline is not None:
            allowed = max(1.0, min(allowed, deadline - began))
        inside = contextvars.copy_context()
        job = asyncio.get_running_loop().run_in_executor(None, inside.run, lambda: asyncio.run(_awaited(call)))
        await asyncio.wait({job}, timeout=allowed)
        if not job.done():
            self._busy[name] = job
            job.add_done_callback(lambda f: f.cancelled() or f.exception())      # its answer comes too late for anyone
            logger.warning(f"{name}: no answer within {allowed:.0f} s")
            return say(name, cycle, LATE, agent=agent, why=f"no answer within {allowed:.0f} s", data_at=began, took_s=took()), None
        try:
            result = job.result()
            told = describe(result)
            status = told.get("status") or (OK if any(told["content"].values()) else NOTHING)
            return say(name, cycle, status, agent=agent, content=told["content"], why=told.get("why"), data_at=told.get("data_at") or began, took_s=took()), result
        except Exception as exc:
            logger.warning(f"{name} failed: {type(exc).__name__}: {exc}")
            return say(name, cycle, FAILED, agent=agent, why=f"{type(exc).__name__}: {exc}"[:300], data_at=began, took_s=took()), None


async def _awaited(call: Callable[[], Any]) -> Any:
    return await call()


def missing(messages: Iterable[Message], proven: Iterable[str] = ()) -> List[str]:
    """Why no new bet may be made in this cycle, one line for each missing voice; empty when all were heard."""
    counts = set(proven)
    return [f"{CARDS[m.agent].title}: {m.why}" for m in messages
            if m.status in MISSING and (CARDS[m.agent].bets == "always" or (CARDS[m.agent].bets == "proven" and counts & set(CARDS[m.agent].sources)))]
