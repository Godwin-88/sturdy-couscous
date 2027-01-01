"""The formulas that the knowledge graph links to the present market state, worked out on today's prices.

Regime <-ACTIVATED_BY- Strategy -HAS_FORMULA-> Formula. The engine reads and calculates (trading/formulas.py, plan GDR1); no
text of the graph is ever executed. Only a formula that says so (`speaks`) has a direction. Each is its own source, scored
like the others, without weight until its record shows skill.
"""

import asyncio
import os
from typing import Any

import pandas as pd
from alpaca_data import provider
from common.graph import get_db
from loguru import logger
from trading import formulas

ENTRY_THRESHOLD = float(os.getenv("FUSION_THRESHOLD", os.getenv("SELL_THRESHOLD", "0.2")))
LOOKBACK_DAYS = 504   # calendar days of bars: 300 sessions and more, 252 for a year's move and the average before it


class KGSignalGenerator:
    def __init__(self):
        self.db = get_db()
        self.said: dict[str, str | None] = {}       # each active formula: None when it spoke, else why not
        self._counted = False

    async def run(self, regime: str, tickers: list[str]) -> list[dict[str, Any]]:
        """Signals of the formulas of this market state, in the form of the SignalAgent's."""
        self.said = {}
        self._census()
        active = self._fetch_active_formulas(regime)
        if not active or not tickers:
            return []
        bars = await asyncio.to_thread(self._fetch_prices, tickers)
        if not bars:
            raise RuntimeError("no prices")
        signals: list[dict] = []
        for f in active:
            fid, why = f["formula_id"], formulas.fault(f)
            spoke = 0
            for ticker in tickers if why is None else ():
                if ticker not in bars:
                    continue
                try:
                    score = formulas.score(f, bars[ticker])
                except formulas.NotComputable as exc:
                    why = f"{ticker}: {exc}"
                    continue
                spoke += 1
                if score == 0.0:
                    continue
                signals.append({"strategy": f"kg_{fid}", "ticker": ticker, "direction": "buy" if score >= ENTRY_THRESHOLD else "sell" if score <= -ENTRY_THRESHOLD else "hold",
                                "score": score, "regime": regime, "source": "KGFormula", "formula_name": f.get("name") or fid})
            self.said[fid] = None if spoke else why or "none of its instruments has prices"
        silent = {k: v for k, v in self.said.items() if v}
        logger.info(f"KGSignalGenerator: {len(active)} formulas on {len(bars)} instruments gave {len(signals)} signals" + (f"; silent: {silent}" if silent else ""))
        return signals

    def _census(self) -> None:
        """Once at the start: how many formulas of the graph can be worked out. The graph may be away; the next cycle asks again."""
        if self._counted:
            return
        got = formulas.census(dict(r) for r in self.db.execute_and_fetch("""
            MATCH (f:Formula) RETURN f.id AS id, f.rule AS rule, f.engine_function AS engine_function, f.test_inputs AS test_inputs,
                   f.test_value AS test_value, f.test_within AS test_within"""))
        wrong = {k: v for k, v in got["not"].items() if "reading only" not in v}
        logger.info(f"KGSignalGenerator: the engine works out {len(got['computable'])} of the graph's {got['formulas']} formulas" + (f"; faulty: {wrong}" if wrong else ""))
        self._counted = True

    def _fetch_active_formulas(self, regime: str) -> list[dict]:
        """Speaking formulas of this market state. A graph that cannot be read raises: the formulas of other states are no stand-in."""
        rows = self.db.execute_and_fetch("""
            MATCH (r:Regime {name: $regime})<-[:ACTIVATED_BY]-(s:Strategy)-[:HAS_FORMULA]->(f:Formula)
            WHERE s.status = 'active' AND coalesce(s.idea_only, false) = false AND f.speaks = true
            RETURN DISTINCT f.id AS formula_id, f.name AS name, f.rule AS rule, f.engine_function AS engine_function, f.test_inputs AS test_inputs,
                   f.test_value AS test_value, f.test_within AS test_within, f.full_score AS full_score ORDER BY formula_id""", {"regime": regime})
        return [dict(r) for r in rows]

    def _fetch_prices(self, tickers: list[str]) -> dict[str, pd.DataFrame]:
        out: dict[str, pd.DataFrame] = {}
        for ticker in tickers:
            try:
                df = provider.get_ohlcv(ticker, days=LOOKBACK_DAYS)
                if isinstance(df.columns, pd.MultiIndex):
                    df.columns = df.columns.get_level_values(0)
                df = df.dropna(subset=["Close"])
                if not df.empty:
                    out[ticker] = df
            except Exception as e:
                logger.warning(f"Price fetch failed for {ticker}: {e}")
        return out
