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
from datetime import timedelta
from typing import Any

import numpy as np
import pandas as pd
from common import clock
from common.graph import get_db
from loguru import logger

try:
    from alpaca_data import provider
except ModuleNotFoundError as exc:          # the API loads this file as a package
    if exc.name != "alpaca_data":
        raise
    from agent.alpaca_data import provider
try:
    from trading import market, prices
    from trading.quant import portfolio
except ModuleNotFoundError as exc:          # the API loads this file as a package
    if exc.name != "trading":
        raise
    from agent.trading import market, prices
    from agent.trading.quant import portfolio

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

BANKS = ("JPM", "BAC", "GS", "MS", "C")

# What each method needs before its number means anything: finished days of its own instrument, and other instruments
# with theirs (plan CR1). A method without an entry does not run; `tests/test_time_honesty.py` holds each to its entry.
NEEDS: dict[str, tuple[int, dict[str, int]]] = {
    "momentum": (253, {}),
    "vol_zscore": (132, {}),
    "value_mr": (251, {}),
    "crisis_hedge": (64, {"GLD": 64, "SPY": 64}),
    "contagion": (253, {b: 22 for b in BANKS}),
    "bn_macro": (1, {"^VIX": 1}),
    "climate": (253, {"XLE": 64, "SPY": 64}),
    "garch_vol": (0, {}),
}


def method(strategy: dict) -> str | None:
    """The strategy's method in the graph; old nodes without one are read by name, as they always were. None for a method
    that says nothing of a price's direction here: the option and coin strategies have their own pages."""
    m, name = str(strategy.get("signal_method") or "").lower(), str(strategy.get("name") or "")
    if m:
        return m if m in NEEDS else None
    if "GARCH" in name:
        return "garch_vol"
    if "Bayesian" in name or "BN" in name:
        return "bn_macro"
    if "DYNOTEARS" in name or "Contagion" in name:
        return "contagion"
    return "climate" if "Climate" in name or "Physical" in name else "momentum"


class NoSignal(ValueError):
    """There is not enough to say anything; the text says what is missing. Not the same as a score of 0 (plan CR1)."""


class SignalAgent:
    def __init__(self):
        self.db = get_db()

    async def run(self, regime: str, active_strategies: list[dict]) -> list[dict]:
        self.failed: dict[str, str] = {}         # strategies that could not be worked out: a missing voice, not a quiet one
        self.silent: dict[str, str] = {}         # strategies without enough history, with the reason
        if not active_strategies:
            return []
        prices = self._fetch_prices(sorted({*TICKER_MAP, *(s["ticker"] for s in active_strategies if s.get("ticker"))}))
        if prices.empty:
            raise RuntimeError("no prices")
        signals = []

        for strategy in active_strategies:
            try:
                own, kind = strategy.get("ticker"), method(strategy)
                if not own or kind is None:
                    continue
                n = int(prices[own].notna().sum()) if own in prices else 0       # its own days, not the coins' weekends
                if n < NEEDS[kind][0]:
                    self.silent[strategy["name"]] = f"{own}: {n} days of prices; {NEEDS[kind][0]} are needed"
                    continue
                formula = self._get_strategy_formula(strategy["name"])
                quant   = self._compute_quant_signal(strategy, prices, formula)
                if not np.isfinite(quant["score"]):
                    raise ValueError("the score is not a number")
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
                    "direction":        "sell" if score <= -ENTRY_THRESHOLD else
                                        "buy"  if score >= ENTRY_THRESHOLD else "hold",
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

            except NoSignal as e:
                self.silent[strategy["name"]] = str(e)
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
        ticker, threshold, m = strategy.get("ticker") or "SPY", strategy.get("sell_threshold") or 0.35, method(strategy)
        if m == "garch_vol":
            # A volatility says how far a price moves, not where to (plan HR7): it is used for sizes (trading/vol.py).
            return {"ticker": ticker, "score": 0.0, "reasoning": "a volatility is not a direction"}
        return {"momentum": self._momentum_signal, "vol_zscore": self._vol_zscore_signal, "value_mr": self._value_mr_signal,
                "crisis_hedge": self._crisis_hedge_signal, "contagion": self._contagion_signal, "bn_macro": self._bn_signal,
                "climate": self._climate_signal}[m](prices, ticker, threshold)

    @staticmethod
    def _own(prices: pd.DataFrame, ticker: str) -> pd.Series:
        """The instrument's own days. The table also has the weekends of coins: counted in, 252 rows are eight months of a
        fund and its volatility is too low (found by the first test over the past, 2027-01-01)."""
        asset = prices[ticker].dropna() if ticker in prices else None
        if asset is None or asset.empty:
            raise NoSignal(f"{ticker}: no prices")
        return asset

    def _bn_signal(self, prices: pd.DataFrame, ticker: str, threshold: float) -> dict:
        asset = self._own(prices, ticker)
        vix_now = self._vix()
        if vix_now is None:
            raise NoSignal("the VIX is not known")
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
        now = clock.now()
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
            fin_data = provider.get_close_series_many(BANKS, days=90)
            fin_data = fin_data.dropna()
            if len(fin_data) < NEEDS["contagion"][1]["JPM"] or len(fin_data.columns) < 2:
                raise NoSignal("prices of fewer than two banks")
            avg_corr = fin_data.pct_change().corr().to_numpy(copy=True)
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
            data = provider.get_close_series_many(["XLE", "SPY"], days=130)
            if data.empty or "XLE" not in data.columns or "SPY" not in data.columns:
                raise NoSignal("XLE and SPY: too few prices")
            both     = (data["XLE"] / data["SPY"]).dropna()
            if len(both) < 64:
                raise NoSignal("XLE and SPY: too few prices")
            rel_perf = float(both.iloc[-1] / both.iloc[-64] - 1)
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
        asset = self._own(prices, ticker)
        rets = asset.pct_change().dropna()
        if len(rets) < 130:
            raise NoSignal(f"{ticker}: too few prices")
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
        """Distance from the average of 200 days, turned round; only where the price turns back more than random walks with the
        same calm and wild days do (engine `reversion`, plan HMR4)."""
        asset = self._own(prices, ticker)
        closes = asset.dropna()
        if len(closes) < 220:
            raise NoSignal(f"{ticker}: too few prices")
        ma200 = closes.rolling(200).mean().iloc[-1]
        if np.isnan(ma200) or ma200 <= 0:
            raise NoSignal(f"{ticker}: no average of 200 days")
        dist = closes.iloc[-1] / ma200 - 1.0
        r = portfolio.reversion(np.diff(np.log(closes.to_numpy(dtype=float))).tolist())
        if r["verdict"] == "cannot tell":
            raise NoSignal(f"{ticker}: {len(closes)} days of prices; 251 are needed to tell turning back from luck")
        if r["verdict"] != "turns back":
            return {"ticker": ticker, "score": 0.0, "reasoning": f"{ticker} shows no turning back: {r['p_back']:.0%} of random walks look like it"}
        score = float(np.clip(-dist / 0.10, -1, 1))
        return {
            "ticker": ticker,
            "score": score,
            "reasoning": f"Value MR on {ticker}: {dist:.1%} from its average of 200 days; {r['p_back']:.0%} of random walks turn back as much",
        }

    def _crisis_hedge_signal(self, prices: pd.DataFrame, ticker: str, threshold: float) -> dict:
        """Crisis hedge (GLD): gold relative strength vs SPY, amplified when
        equity is falling (the whole point — long gold as portfolio insurance)."""
        if ticker != "GLD":
            return self._momentum_signal(prices, ticker, threshold)
        data = provider.get_close_series_many(["GLD", "SPY"], days=130)
        if data.empty or "GLD" not in data.columns or "SPY" not in data.columns:
            raise NoSignal("GLD and SPY: too few prices")
        gld = data["GLD"].dropna()
        spy = data["SPY"].dropna()
        if len(gld) < 64 or len(spy) < 64:
            raise NoSignal(f"{ticker}: too few prices")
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
        asset = self._own(prices, ticker)
        if len(asset) < 253:
            raise NoSignal(f"{ticker}: too few prices")
        mom_12_1 = float(asset.iloc[-1] / asset.iloc[-253] - asset.iloc[-1] / asset.iloc[-22])
        score    = float(np.clip(mom_12_1 * 5, -1, 1))
        return {
            "ticker": ticker,
            "score":  score,
            "reasoning": f"Momentum 12-1 on {ticker}: {mom_12_1:.1%}"
        }
