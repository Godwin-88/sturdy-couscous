"""
Macro Calendar Agent: the week's economic reports, and a smaller size before the large ones.

Dates come from `trading/agenda.py`, which reads the Federal Reserve and FRED. No date is made up. When the calendar is not known, the size is cut as before a large report: unknown is not "nothing planned".
"""
from __future__ import annotations

import asyncio
import time
from datetime import timedelta
from typing import Any

from common.graph import get_db
from loguru import logger

try:
    from trading import agenda, register
except ModuleNotFoundError as exc:          # the API loads this file as a package
    if exc.name != "trading":
        raise
    from agent.trading import agenda, register

CUT = {"HIGH": -0.15, "MEDIUM": -0.05}      # share of the size taken off in the two days before
DAYS_BEFORE = 2
UNKNOWN = "the calendar is not known"
CONCEPTS = {"Fed decision": ["Interest Rates", "Volatility"], "Consumer prices (CPI)": ["Interest Rates", "Inflation"],
            "Producer prices (PPI)": ["Inflation"], "Jobs report": ["Market Momentum"]}


def not_known(why: str) -> dict[str, Any]:
    return {"events": 0, "pre_event_signals": {UNKNOWN: CUT["HIGH"]}, "upcoming": [], "why": why}


class MacroCalendarAgent:
    def __init__(self):
        self.db = get_db(write=True)

    async def run(self, lookahead_days: int = 7) -> dict[str, Any]:
        return await asyncio.to_thread(self._run, lookahead_days, time.time())

    def _run(self, days: int, now: float) -> dict[str, Any]:
        agenda.refresh(register.agent_names(), now)
        today = agenda._today(now)
        events, unknown = agenda.reports(today + timedelta(days=days), now)
        self._write_to_kg(events)
        soon = {e["title"]: CUT[agenda.WEIGHT[e["title"]]] for e in events if e["day"] <= today + timedelta(days=DAYS_BEFORE)}
        if unknown:
            soon[UNKNOWN] = CUT["HIGH"]
        return {"events": len(events), "pre_event_signals": soon, "why": "; ".join(unknown) or None,
                "upcoming": [{"name": e["title"], "date": e["day"].isoformat(), "impact": agenda.WEIGHT[e["title"]]} for e in events]}

    def _write_to_kg(self, events: list[dict]) -> None:
        for e in events:
            key = f"{e['source']}_{e['title']}_{e['day']}"
            try:
                self.db.execute("MERGE (m:MacroEvent {id: $id}) SET m.name = $name, m.date = $date, m.impact = $impact, m.source = $source",
                                {"id": key, "name": e["title"], "date": str(e["day"]), "impact": agenda.WEIGHT[e["title"]], "source": e["source"]})
                for concept in CONCEPTS[e["title"]]:
                    self.db.execute("MATCH (c:Concept {name: $concept}) MATCH (m:MacroEvent {id: $id}) MERGE (m)-[:AFFECTS]->(c)", {"id": key, "concept": concept})
            except Exception as exc:
                logger.warning(f"{key} not written to the graph: {type(exc).__name__}")
