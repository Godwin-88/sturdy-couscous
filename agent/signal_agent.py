"""
Signal Agent
Generates trading signals from active strategies.
Queries graph for formulas and runs quant models. Each strategy's score is
its own forecast; combining it with other sources (KG formulas, headline
sentiment) happens in agent/agency/combiner.py, weighted by measured skill.

The former 30% "LLM sentiment" term asked the model for a number given only
the regime and strategy name: no prices, no news, no date. It carried no
information about the market, so it is gone; grounded sentiment (scored
headlines from NewsAgent) enters the ensemble as its own source and earns
weight only through its track record.
"""

import os
import time
from datetime import timedelta
from typing import Any

import numpy as np
import pandas as pd
from alpaca_data import provider
from common.graph import get_db
from loguru import logger

try:
    from trading import market, prices
except ModuleNotFoundError as exc:          # the API loads this file as a package
    if exc.name != "trading":
        raise
    from agent.trading import market, prices

ENTRY_THRESHOLD = float(os.getenv("FUSION_THRESHOLD", os.getenv("SELL_THRESHOLD", "0.2")))

# xStocks available on Kraken — extend as needed
TICKER_MAP = {
    "SPY":  "SPYXUSD",
    "QQQ":  "QQQXUSD",
    "XLF":  "XLFXUSD",
    "XLE":  "XLEXUSD",
    "BTC":  "XXBTZUSD",
    "ETH":  "XETHZUSD",
}


class SignalAgent:
    def __init__(self):
        self.db = get_db()

    async def run(self, regime: str, active_strategies: list[dict]) -> list[dict]:
        self.failed: dict[str, str] = {}         # strategies that could not be worked out: a missing voice, not a quiet one
        if not active_strategies:
            return []
        prices = self._fetch_prices(list(TICKER_MAP.keys()))
        if prices.empty:
            raise RuntimeError("no prices")
        signals = []

        for strategy in active_strategies:
            try:
                formula = self._get_strategy_formula(strategy["name"])
                quant   = self._compute_quant_signal(strategy, prices, formula)
                score   = float(np.clip(quant["score"], -1.0, 1.0))

                # Pull CONTRADICTED_BY edges — if contradicted, block signal
                contradictions = self._check_contradictions(strategy["name"])
                if contradictions:
                    logger.warning(f"Strategy {strategy['name']} contradicted by "
                                   f"{contradictions} — blocking")
                    continue

                signal = {
                    "strategy":         strategy["name"],
                    "ticker":           quant["ticker"],
                    "direction":        "sell" if score < -ENTRY_THRESHOLD else
                                        "buy"  if score > ENTRY_THRESHOLD else "hold",
                    "score":            score,
                    "quant_score":      quant["score"],
                    "sentiment_score":  0.0,
                    "graph_path":       formula.get("graph_path", []),
                    "regime":           regime,
                }
                # Weak scores are kept: they are forecasts too, and the ensemble
                # and the skill tracker need them (no bet is decided here).
                if score != 0.0:
                    signals.append(signal)

            except Exception as e:
                logger.error(f"Signal error for {strategy['name']}: {e}")
                self.failed[strategy["name"]] = type(e).__name__

        return signals

    # ── Market data ───────────────────────────────────────────────────────────
    def _fetch_prices(self, tickers: list[str]) -> pd.DataFrame:
        return provider.get_close_series_many(tickers, days=500)

    # ── Graph: get formula for strategy ──────────────────────────────────────
    def _get_strategy_formula(self, strategy_name: str) -> dict:
        query = """
        MATCH (s:Strategy {name: $name})-[:DERIVED_FROM]->(c:Concept)
        OPTIONAL MATCH (c)-[:HAS_FORMULA]->(f:Formula)
        RETURN c.name AS concept, f.id AS formula_id,
               f.expression AS expression, f.params AS params
        LIMIT 5
        """
        results = list(self.db.execute_and_fetch(query, {"name": strategy_name}))
        if results:
            return {
                "formula_id": results[0].get("formula_id"),
                "expression": results[0].get("expression", ""),
                "params":     results[0].get("params", []),
                "graph_path": [r["concept"] for r in results],
            }
        return {"formula_id": None, "expression": "", "params": [], "graph_path": []}

    # ── Contradiction check ───────────────────────────────────────────────────
    def _check_contradictions(self, strategy_name: str) -> list[str]:
        """Returns names of contradicting active strategies."""
        query = """
        MATCH (s:Strategy {name: $name})-[:DERIVED_FROM]->(c:Concept)
        MATCH (c)-[:CONTRADICTED_BY]->(c2:Concept)<-[:DERIVED_FROM]-(s2:Strategy)
        WHERE s2.status = 'active' AND s2.name <> $name
        RETURN DISTINCT s2.name AS contradicting_strategy
        """
        results = list(self.db.execute_and_fetch(query, {"name": strategy_name}))
        return [r["contradicting_strategy"] for r in results]

    # ── Quantitative signal ───────────────────────────────────────────────────
    def _compute_quant_signal(self, strategy: dict, prices: pd.DataFrame,
                               formula: dict) -> dict:
        name = strategy["name"]
        ticker = strategy.get("ticker", "SPY")
        sell_threshold = strategy.get("sell_threshold") or 0.35
        signal_method = str(strategy.get("signal_method", "")).lower()

        # New dispatch contract: route on the graph signal_method (single source
        # of truth in Neo4j). Legacy name-based fallback kept for robustness.
        if signal_method == "momentum":
            return self._momentum_signal(prices, ticker, sell_threshold)
        if signal_method == "vol_zscore":
            return self._vol_zscore_signal(prices, ticker, sell_threshold)
        if signal_method == "value_mr":
            return self._value_mr_signal(prices, ticker, sell_threshold)
        if signal_method == "crisis_hedge":
            return self._crisis_hedge_signal(prices, ticker, sell_threshold)
        if signal_method == "contagion":
            return self._contagion_signal(prices, ticker, sell_threshold)
        if signal_method == "bn_macro":
            return self._bn_signal(prices, ticker, sell_threshold)
        if signal_method == "climate":
            return self._climate_signal(prices, ticker, sell_threshold)
        if signal_method == "garch_vol" or "GARCH" in name:
            # A volatility says how far a price moves, not where to (plan HR7): it is used for sizes (trading/vol.py).
            return {"ticker": ticker, "score": 0.0, "reasoning": "a volatility is not a direction"}

        # Legacy name-based fallback (pre-migration nodes / unknown methods)
        if "Bayesian" in name or "BN" in name:
            return self._bn_signal(prices, ticker, sell_threshold)
        if "DYNOTEARS" in name or "Contagion" in name:
            return self._contagion_signal(prices, ticker, sell_threshold)
        if "Climate" in name or "Physical" in name:
            return self._climate_signal(prices, ticker, sell_threshold)
        return self._momentum_signal(prices, ticker, sell_threshold)

    def _bn_signal(self, prices: pd.DataFrame, ticker: str, threshold: float) -> dict:
        asset = prices.get(ticker)
        if asset is None or asset.empty:
            return {"ticker": ticker, "score": 0.0, "reasoning": f"No {ticker} data"}
        vix_now = self._vix()
        if vix_now is None:
            return {"ticker": ticker, "score": 0.0, "reasoning": "the VIX is not known"}
        p_ir_high = min(0.95, 0.30 + vix_now / 100)
        p_sp_low  = 0.626 * p_ir_high
        score     = -(p_sp_low - threshold) / (1 - threshold)
        return {
            "ticker": ticker,
            "score":  float(np.clip(score, -1, 1)),
            "reasoning": f"BN: P({ticker}=low|macro)={p_sp_low:.3f}, threshold={threshold}"
        }

    @staticmethod
    def _vix() -> float | None:
        """The published VIX of the last session, the same series that the backtest reads; None when it is missing or old."""
        now = time.time()
        try:
            f = prices.load(["^VIX"], market.last_session(now) - timedelta(days=10), now=now).get("^VIX")
        except Exception as e:
            logger.warning(f"VIX not read: {type(e).__name__}")
            return None
        if f is None or market._sessions().number(market.last_session(now)) - market._sessions().number(f.index[-1]) > 1:
            return None
        return float(f["Close"].iloc[-1])

    def _contagion_signal(self, prices: pd.DataFrame, ticker: str, threshold: float) -> dict:
        if ticker == "XLF":
            fin_tickers = ["JPM", "BAC", "GS", "MS", "C"]
            fin_data = provider.get_close_series_many(fin_tickers, days=90)
            if fin_data.empty or len(fin_data.columns) < 2:
                return {"ticker": ticker, "score": 0.0, "reasoning": "No data"}
            avg_corr = fin_data.pct_change().corr().values
            np.fill_diagonal(avg_corr, np.nan)
            mean_corr = np.nanmean(avg_corr)
            score = -(mean_corr - 0.5) / 0.5
            return {
                "ticker": ticker,
                "score":  float(np.clip(score, -1, 1)),
                "reasoning": f"DYNOTEARS proxy: mean financial corr={mean_corr:.2f}"
            }
        return self._momentum_signal(prices, ticker, threshold)

    def _climate_signal(self, prices: pd.DataFrame, ticker: str, threshold: float) -> dict:
        if ticker == "XLE":
            data = provider.get_close_series_many(["XLE", "SPY"], days=90)
            if data.empty or "XLE" not in data.columns or "SPY" not in data.columns:
                return {"ticker": ticker, "score": 0.0, "reasoning": "No data"}
            rel_perf = (data["XLE"] / data["SPY"]).pct_change(63).iloc[-1]
            score    = float(np.clip(rel_perf * 5, -1, 1))
            return {
                "ticker": ticker,
                "score":  score,
                "reasoning": f"Climate overlay: XLE vs SPY 3m rel perf={rel_perf:.1%}"
            }
        return self._momentum_signal(prices, ticker, threshold)

    def _vol_zscore_signal(self, prices: pd.DataFrame, ticker: str, threshold: float) -> dict:
        """Vol mean-reversion: z-score of short vol vs 130d long vol.
        Elevated vol z -> negative score (de-risk); compressed -> positive."""
        asset = prices.get(ticker)
        if asset is None or asset.empty:
            return {"ticker": ticker, "score": 0.0, "reasoning": f"No {ticker} data"}
        rets = asset.pct_change().dropna()
        if len(rets) < 130:
            return {"ticker": ticker, "score": 0.0, "reasoning": "insufficient data"}
        short_vol = rets.rolling(10).std() * np.sqrt(252)
        long_vol = rets.rolling(130).std() * np.sqrt(252)
        if long_vol.std() < 1e-12:
            return {"ticker": ticker, "score": 0.0, "reasoning": "flat vol history"}
        z = (short_vol.iloc[-1] - long_vol.iloc[-1]) / long_vol.std()
        score = float(np.clip(-z / 2.0, -1, 1))
        return {
            "ticker": ticker,
            "score": score,
            "reasoning": f"Vol z-score {z:.2f} on {ticker} (10d vs 130d)",
        }

    def _value_mr_signal(self, prices: pd.DataFrame, ticker: str, threshold: float) -> dict:
        """Value/mean-reversion: distance from 200d MA, gated by VR(21)<1 so we
        only fade when the tape actually mean-reverts (REF variance-ratio rule)."""
        asset = prices.get(ticker)
        if asset is None or asset.empty:
            return {"ticker": ticker, "score": 0.0, "reasoning": f"No {ticker} data"}
        closes = asset.dropna()
        if len(closes) < 220:
            return {"ticker": ticker, "score": 0.0, "reasoning": "insufficient data"}
        ma200 = closes.rolling(200).mean().iloc[-1]
        if np.isnan(ma200) or ma200 <= 0:
            return {"ticker": ticker, "score": 0.0, "reasoning": "no 200d MA"}
        dist = closes.iloc[-1] / ma200 - 1.0
        logc = np.log(closes.replace(0.0, np.nan).dropna())
        r1 = logc.diff().iloc[-105:]
        rk = logc.diff(21).iloc[-105:]
        var1 = float(r1.var())
        vr = float(rk.var() / (21 * var1)) if var1 > 1e-12 else 1.0
        if vr >= 0.9:
            return {"ticker": ticker, "score": 0.0,
                    "reasoning": f"VR={vr:.2f}>=0.9 (not mean-reverting) — skip MR"}
        score = float(np.clip(-dist / 0.10, -1, 1))
        return {
            "ticker": ticker,
            "score": score,
            "reasoning": f"Value MR on {ticker}: dist-from-200MA={dist:.1%}, VR={vr:.2f}",
        }

    def _crisis_hedge_signal(self, prices: pd.DataFrame, ticker: str, threshold: float) -> dict:
        """Crisis hedge (GLD): gold relative strength vs SPY, amplified when
        equity is falling (the whole point — long gold as portfolio insurance)."""
        if ticker != "GLD":
            return self._momentum_signal(prices, ticker, threshold)
        data = provider.get_close_series_many(["GLD", "SPY"], days=130)
        if data.empty or "GLD" not in data.columns or "SPY" not in data.columns:
            return {"ticker": ticker, "score": 0.0, "reasoning": "No data"}
        gld = data["GLD"].dropna()
        spy = data["SPY"].dropna()
        if len(gld) < 64 or len(spy) < 64:
            return {"ticker": ticker, "score": 0.0, "reasoning": "insufficient data"}
        gld_ret_63 = gld.iloc[-1] / gld.iloc[-64] - 1.0
        spy_ret_63 = spy.iloc[-1] / spy.iloc[-64] - 1.0
        rel = gld_ret_63 - spy_ret_63
        spy_dn = -min(spy_ret_63, 0.0)
        score = float(np.clip(rel * 3 + spy_dn * 3, -1, 1))
        return {
            "ticker": ticker,
            "score": score,
            "reasoning": f"Crisis hedge GLD: 3m GLD={gld_ret_63:.1%} vs SPY={spy_ret_63:.1%}",
        }

    def _momentum_signal(self, prices: pd.DataFrame, ticker: str, threshold: float) -> dict:
        asset = prices.get(ticker)
        if asset is None or asset.empty:
            return {"ticker": ticker, "score": 0.0, "reasoning": f"No {ticker} data"}
        mom_12_1 = asset.pct_change(252).iloc[-1] - asset.pct_change(21).iloc[-1]
        score    = float(np.clip(mom_12_1 * 5, -1, 1))
        return {
            "ticker": ticker,
            "score":  score,
            "reasoning": f"Momentum 12-1 on {ticker}: {mom_12_1:.1%}"
        }
