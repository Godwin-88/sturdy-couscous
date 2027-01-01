"""
Regime Agent

How wild the market is: probabilities of calm, nervous and crisis from the hidden Markov model of
`trading/regimes.py` (plan MAR1). Where it goes is a separate question with its own plain label (trend, recovery,
mean reversion).

A strategy takes part with the probability of the states in which the knowledge graph has it active, not on or off.
When the state is not known the regime is "Unknown" and no strategy is active: unknown is not neutral.
"""
from __future__ import annotations

import asyncio
import os
from datetime import timedelta
from typing import Any

import numpy as np
from common import clock
from common.graph import get_db
from loguru import logger

try:
    from trading import market, prices, regimes
    from trading.quant import portfolio
except ModuleNotFoundError as exc:          # the API loads this file as a package
    if exc.name != "trading":
        raise
    from agent.trading import market, prices, regimes
    from agent.trading.quant import portfolio

UNKNOWN = "Unknown"
LEAST = 0.05                # a strategy with less weight than this is left out


def direction(closes) -> tuple[str, dict]:
    """Trending, Recovery, MeanReverting or Neutral from the market's own closes, with the figures behind it. Turning back is
    judged against random walks with the same calm and wild days (engine `reversion`, plan HMR4): a fixed limit of .9 for the
    variance ratio called many pure random walks mean-reverting. Under 250 moves it cannot be told."""
    s = closes.dropna()
    if len(s) < 200:
        return "Neutral", {}
    month, away = float(s.iloc[-1] / s.iloc[-22] - 1), float(s.iloc[-1] / s.iloc[-200:].mean() - 1)
    r = portfolio.reversion(np.diff(np.log(s.to_numpy(dtype=float))).tolist())
    f = {"month": month, "above_200_days": away, "variance_ratio": r["ratio"], "turns_back": r["verdict"], "likelihood_ratio": r["likelihood_ratio"]}
    if r["verdict"] == "turns back" and abs(away) < 0.08:
        return "MeanReverting", f
    if month > 0.03:
        return "Trending", f
    return ("Recovery" if month > 0 > away else "Neutral"), f


def unknown_regime(why: str) -> dict:
    return {"regime": UNKNOWN, "confidence": None, "probabilities": {}, "direction": None, "features": {}, "why": why, "active_strategies": []}


class RegimeAgent:
    def __init__(self):
        self.db = get_db()

    async def run(self) -> dict:
        try:
            return await asyncio.to_thread(self._judge, clock.now())
        except regimes.NoRegime as exc:
            why = str(exc)
        except Exception as exc:
            logger.warning(f"RegimeAgent failed: {type(exc).__name__}: {exc}")
            why = f"the regime could not be computed ({type(exc).__name__})"
        return unknown_regime(why)

    def _judge(self, now: float) -> dict:
        regimes.refresh(now)
        s = regimes.current(now)
        got = prices.load([market.MARKET], market.last_session(now) - timedelta(days=420), now=now)
        label, figures = direction(got[market.MARKET]["Close"]) if market.MARKET in got else ("Neutral", {})
        weights = {regimes.GRAPH[k]: p for k, p in s["p"].items() if k in regimes.GRAPH}
        return {"regime": s["graph"], "confidence": max(s["p"].values()), "state": s["state"], "session": s["session"].isoformat(),
                "probabilities": s["p"], "direction": label, "features": figures, "why": None,
                "active_strategies": self._strategies(weights, label)}

    def _strategies(self, weights: dict[str, float], label: str) -> list[dict[str, Any]]:
        """Active strategies with `state_weight`: the summed probability of the states they are made for. One that is made
        for the direction alone takes part whole while that direction holds."""
        # A strategy is dropped from a regime once the learned skill on its ACTIVATED_BY edge
        # (agent/agency/feedback.py) shows, with enough evidence, that it loses money there.
        query = """
        MATCH (r:Regime)<-[e:ACTIVATED_BY]-(s:Strategy)
        WHERE r.name IN $names AND s.status = 'active' AND coalesce(s.idea_only, false) = false
          AND NOT (coalesce(e.skill_n_eff, 0) >= $min_n AND coalesce(e.skill_ic, 0) < 0)
        RETURN s.name AS name, r.name AS regime,
               e.skill_ic AS skill_ic,
               e.skill_n_eff AS skill_n_eff,
               s.strategy_type AS type,
               s.signal_method AS signal_method,
               s.param_sell_threshold AS sell_threshold,
               s.param_exposure_cut AS exposure_cut,
               s.derived_from AS derived_from,
               s.target_ticker AS ticker,
               s.risk_weight AS risk_weight
        """
        try:
            rows = list(self.db.execute_and_fetch(query, {"names": [*weights, label], "min_n": float(os.getenv("AGENCY_KG_MIN_N_EFF", "30"))}))
        except Exception as exc:
            logger.error(f"Graph query failed: {exc}")
            return []
        out: dict[str, dict] = {}
        for r in rows:
            s = out.setdefault(r["name"], {**r, "regimes": [], "state_weight": 0.0})
            s["regimes"].append(r["regime"])
            s["state_weight"] += weights.get(r["regime"], 0.0)
        for s in out.values():
            if label in s["regimes"] and not any(g in weights for g in s["regimes"]):
                s["state_weight"] = 1.0
            del s["regime"]
        return [s for s in out.values() if s["state_weight"] >= LEAST]
