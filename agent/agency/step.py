"""From the agents' signals to one bet per instrument: resolve what fell due, weigh the sources by proven skill,
combine, and write the new forecasts down.

The live cycle (`orchestrator.py`) and the test over the past (`backtest/loop.py`) both run this, so what was tested is
what trades (plan HMR1)."""

from __future__ import annotations

from typing import Any, Callable, Dict, Iterable, List, Mapping, Optional, Tuple

from common import clock
from common.db import connect
from common.schema_validator import validate_signal
from jsonschema import ValidationError
from loguru import logger

from . import combiner, config, store


def _trading(name: str):
    try:
        from agent.trading._compat import agent_module
    except ModuleNotFoundError as e:
        if e.name not in ("agent", "agent.trading"):
            raise
        from trading._compat import agent_module
    return agent_module(f"trading.{name}")


def contract(signals: Iterable[Mapping[str, Any]], cycle_id: str, timestamp: str) -> List[dict]:
    """Each signal in the one published form (schemas/signal_schema_v1.json); one that does not fit is left out and logged."""
    prices, out = _trading("prices"), []
    for s in signals:
        ticker = str(s.get("ticker") or "").upper()
        if not ticker:
            continue
        coin = prices.kind(ticker) == "crypto"
        payload = {
            "schema_version": 1, "cycle_id": cycle_id, "timestamp": timestamp, "regime": s.get("regime", ""),
            "strategy": s.get("strategy", ""), "ticker": ticker, "venue": "alpaca",
            "venue_symbol": prices.canonical(ticker) if coin else ticker,
            "asset_class": "crypto" if coin else "equity_xstock", "direction": s.get("direction", "hold"),
            "score": float(s.get("score", 0.0)), "quant_score": float(s.get("quant_score", 0.0)),
            "sentiment_score": float(s.get("sentiment_score", 0.0)),
            "news_overlay": float(s.get("news_sentiment", s.get("news_overlay", 0.0))),
            "macro_overlay": float(s.get("macro_reduction", s.get("macro_overlay", 0.0))),
            "kg_formula_contribution": float(s.get("kg_formula_contribution", 0.0)),
            "graph_path": s.get("graph_path", []), "contradiction_blocked": bool(s.get("contradiction_blocked", False)),
        }
        try:
            validate_signal(payload)
        except (ValueError, ValidationError) as exc:
            logger.error(f"signal of {payload['strategy']} on {ticker} is not valid and is left out: {exc}")
            continue
        out.append(payload)
    return out


class Reference:
    """Price and cost of trading a forecast at the reference size, asked once for each name."""

    def __init__(self, provider):
        self.provider, self._price, self._market, self._costs = provider, {}, {}, _trading("costs")

    def price(self, tk: str) -> Optional[float]:
        if tk not in self._price:
            try:
                s = self.provider.get_close_series(tk, days=10, today=True)
                s = s.dropna() if s is not None else []
                self._price[tk] = float(s.iloc[-1]) if len(s) else None
            except Exception as exc:
                logger.warning(f"Agency price for {tk} unavailable: {exc}")
                self._price[tk] = None
        return self._price[tk]

    def cost(self, tk: str, px: float, score: float) -> float:
        if tk not in self._market:
            try:
                f = self.provider.get_ohlcv(tk, days=90)
                self._market[tk] = self._costs.inputs(f["Close"], f["Volume"]) if f is not None and len(f) else (None, None)
            except Exception as exc:
                logger.debug(f"cost inputs for {tk} unavailable: {exc}")
                self._market[tk] = (None, None)
        vol, adv = self._market[tk]
        return self._costs.trade(tk, px, config.COST_REF_NOTIONAL / px, "buy" if score > 0 else "sell", adv=adv, vol=vol,
                                 holding_days=config.HORIZON_DAYS, opens_short=score < 0).round_trip


def run(signals: List[dict], regime_result: Mapping[str, Any], cycle_id: str, *, mode: str, provider,
        news: Optional[Mapping[str, float]] = None, also: Iterable[str] = (), attention: Optional[Mapping[str, Mapping[str, Any]]] = None,
        write_skills: Callable[[str, Dict[str, dict], str], int] = lambda *_: 0,
        evidence_of: Callable[..., Dict[str, dict]] = store.evidence) -> Tuple[List[dict], dict]:
    """(one signal per instrument, what was done). `write_skills(regime, skills, time)` keeps what was learned;
    `evidence_of` is `store.evidence`, or what a test over the past assumes in its place, said on its page."""
    now, regime, news = clock.utc(), regime_result["regime"], dict(news or {})
    states = {k: p for k, p in graph_states(regime_result).items() if p >= 0.01}
    tickers = sorted({s["ticker"] for s in signals if s.get("ticker")})
    ref = Reference(provider)
    sources = {s["strategy"] for s in signals if s.get("strategy")} | {"news_sentiment"} | set(also)   # silent ones too: does their silence matter?
    with connect() as conn:
        store.adopt_legacy(conn)
        resolved = store.resolve_due(conn, now, lambda tk: provider.get_close_series(tk, days=400))
        evidence = evidence_of(conn, sources, regime, now, states=states)
        for src, part in _trading("proof").explained(conn).items():
            if src in evidence:
                evidence[src]["explained"] = part
        statuses = store.statuses(conn)
        sizes = _trading("loss_plan").sizes(conn, sources)
        proven = {s for s in sources if combiner.skill_for(evidence.get(s))["weight"] > 0}
        pairs = store.correlations(conn, proven)
    given = dict(evidence=evidence, statuses=statuses, mode=mode, news_sentiment=news, regime_confidence=regime_result.get("confidence"),
                 state_weights={s["name"]: s["state_weight"] for s in regime_result.get("active_strategies") or [] if "state_weight" in s}, sizes=sizes, alike=pairs)
    ensemble = combiner.build_ensemble(signals, regime, **given)
    raw = [(c["source"], e["ticker"], c["score"]) for e in ensemble for c in e["components"]]
    with connect() as conn:
        recorded = store.record_predictions(conn, cycle_id, regime, now, raw, ensemble, ref.price, cost=ref.cost)
        # Does news go on or turn around? Both are recorded; neither has weight before its outcomes show skill (TUR3).
        # Unusual attention is a third one (DR8).
        if news or attention:
            asked = _trading("news")
            for source, days, tk, z in asked.forecasts({k: {"score": v} for k, v in news.items()}) + asked.noticed(attention or {}):
                recorded += store.record_predictions(conn, cycle_id, regime, now, [(source, tk, z)], [], ref.price, horizon_days=days, cost=ref.cost)
    skills = {src: combiner.skill_for(evidence.get(src)) for src in sources}
    written = write_skills(regime, skills, now.isoformat())
    for e in ensemble:
        logger.info(f"Ensemble {e['ticker']}: {e['rationale']}")
    return ensemble, {"tickers": len(tickers), "ensemble": len(ensemble), "resolved": resolved, "recorded": recorded,
                      "kg_skills_written": written, "proven_sources": sorted(s for s, sk in skills.items() if sk["weight"] > 0), "given": given}


def without(signals: List[dict], regime: str, given: Mapping[str, Any], sources: Iterable[str]) -> Dict[str, List[dict]]:
    """For each source, the bets as they would be had it said nothing (plan MAR2)."""
    out = {}
    for src in sources:
        less = {**given, "news_sentiment": {} if src == "news_sentiment" else given.get("news_sentiment")}
        left = combiner.build_ensemble([s for s in signals if s.get("strategy") != src], regime, **less)
        out[src] = [e for e in left if e["direction"] in ("buy", "sell")]
    return out


def overlay(signals: List[dict], pre_event: Optional[Mapping[str, float]]) -> List[dict]:
    """Smaller bets ahead of an imminent event: the strictest modifier m in (-1, 0) scales each risk weight by 1 + m."""
    m = min(pre_event.values()) if pre_event else 0.0
    if not -1.0 < m < 0:
        return signals
    return [{**s, "risk_weight": round((s["risk_weight"] if isinstance(s.get("risk_weight"), (int, float)) and 0 < s["risk_weight"] <= 1 else 1.0) * (1 + m), 6),
             "macro_reduction": round(m, 3)} for s in signals]


def graph_states(regime_result: Mapping[str, Any]) -> Dict[str, float]:
    names = _trading("regimes").GRAPH
    return {names[s]: p for s, p in (regime_result.get("probabilities") or {}).items() if s in names}
