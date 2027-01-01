"""
Risk Agent
Validates signals, sizes positions (half-Kelly on the proven net edge), checks VaR, enforces
concentration limits, and returns only risk-approved orders.
"""

from common.db import connect
from common.schema_validator import get_order_schema, validate_order

import os
from typing import Any

import numpy as np
import pandas as pd
from loguru import logger

try:
    from alpaca_data import provider
except ModuleNotFoundError as exc:          # the API loads this file as a package
    if exc.name != "alpaca_data":
        raise
    from agent.alpaca_data import provider


MAX_POSITION_PCT   = float(os.getenv("AGENT_MAX_POSITION_PCT",  "0.20"))
MAX_SECTOR_PCT     = float(os.getenv("RISK_MAX_SECTOR_PCT",     "0.40"))
VAR_CONFIDENCE     = float(os.getenv("RISK_VAR_CONFIDENCE",     "0.99"))
MAX_VAR_PCT        = float(os.getenv("RISK_MAX_VAR_PCT",        "0.05"))
# A holding is changed only when the new target is this far from it, as a share of the larger of the two: small
# corrections cost more than they bring (Sinclair, Volatility Trading, ch. 7, on no-trade bands).
REBALANCE_BAND     = float(os.getenv("AGENT_REBALANCE_BAND",    "0.25"))

AGENT_NAME         = os.getenv("EXECUTION_AGENT_NAME", "orchestrator")

# Correlation-breakdown universe (REF: cross-asset correlations -> 1 in stress).
CORR_UNIVERSE = ["SPY", "QQQ", "XLF", "XLE", "GLD"]

# When the mean pairwise correlation breaches this level the market is in a
# breakdown regime (REF 'Model Failure & Crises' + 'Liquidity & Regulation'
# feedback loops): tighten both the sector and per-position caps.
CORR_BREAKDOWN_THRESHOLD = 0.70
STRESS_SECTOR_CAP_PCT     = 0.25
STRESS_POSITION_CAP_PCT   = 0.10


def _quant():
    try:
        from agent.trading import quant
    except ModuleNotFoundError as e:
        if e.name not in ("agent", "agent.trading"):
            raise
        from trading import quant
    return quant


def _costs():
    try:
        from agent.trading import costs
    except ModuleNotFoundError as e:
        if e.name not in ("agent", "agent.trading"):
            raise
        from trading import costs
    return costs


def _agency_config():
    try:
        from agent.agency import config
    except ModuleNotFoundError as e:
        if e.name not in ("agent", "agent.agency"):
            raise
        from agency import config
    return config


def order_contract(order: dict) -> dict:
    """The approved-order schema's own fields of an order dict."""
    props = get_order_schema().get("properties", {})
    return {k: order[k] for k in props if k in order}


def _register():
    try:
        from agent.trading import register
    except ImportError:  # the agent container has no package named `agent`
        from trading import register
    return register


def _vol():
    try:
        from agent.trading import vol
    except ModuleNotFoundError as e:
        if e.name not in ("agent", "agent.trading"):
            raise
        from trading import vol
    return vol


def _marks():
    try:
        from agent.trading import marks
    except ModuleNotFoundError as e:
        if e.name not in ("agent", "agent.trading"):
            raise
        from trading import marks
    return marks


class RiskAgent:
    def __init__(self):
        self.last_returns_history: dict = {}
        self.given: dict | None = None          # what the last run sized on: book, names and prices of the moment

    async def run(self, signals: list[dict], cycle_id: str = "", hold: bool = False) -> list[dict]:
        """Orders that bring the agent's own holdings to the size each bet is worth now.

        A holding without a bet is sold, unless `hold`: the bets of this cycle are not known (a missing voice), which
        says nothing about the holdings. What a person bought or adopted is never touched."""
        portfolio = await self.get_portfolio_state()
        nav       = portfolio["nav"]
        positions = portfolio["positions"]

        allowed, sectors = self._names(signals, positions)
        prices_cache = self._fetch_recent_prices(sorted({*allowed, *sectors, *CORR_UNIVERSE}))
        self.last_returns_history = {
            t: [float(x) for x in ser.pct_change().dropna().tail(250)]
            for t, ser in prices_cache.items()
        }
        self.given = {"book": portfolio, "allowed": sorted(allowed), "sectors": sectors,
                      "last": {t: [str(x.index[-1])[:10], float(x.iloc[-1])] for t, x in prices_cache.items() if len(x)}}
        corr_breakdown = self._corr_breakdown(prices_cache)
        stress_mode = corr_breakdown >= CORR_BREAKDOWN_THRESHOLD
        sector_cap_pct = STRESS_SECTOR_CAP_PCT if stress_mode else MAX_SECTOR_PCT
        position_cap_pct = STRESS_POSITION_CAP_PCT if stress_mode else MAX_POSITION_PCT
        if stress_mode:
            logger.warning(
                f"Correlation breakdown {corr_breakdown:.2f}>=0.70 — tightened "
                f"sector cap to {sector_cap_pct:.0%}, position cap to {position_cap_pct:.0%}"
            )
        approved = []
        name = _register().prices.canonical         # BTC-USD in a signal, BTC/USD in the book
        own, waiting = {name(t): q for t, q in portfolio.get("own", {}).items()}, {name(t) for t in portfolio.get("waiting", ())}
        bets = {name(s["ticker"]) for s in signals}
        closing = [] if hold else [{"ticker": t, "strategy": "ensemble", "score": 0.0, "rationale": "no bet on it any more", "venue": "alpaca", "venue_symbol": t, "schema_version": 1,
                                    "asset_class": "crypto" if "/" in t else "equity_xstock"} for t in sorted(own) if t not in bets]

        for sig in [*signals, *closing]:
            ticker = sig["ticker"]
            held = own.get(name(ticker), 0.0)
            if name(ticker) in waiting:       # the last order is still on its way or waits for approval
                logger.info(f"{ticker}: an order is on its way")
                continue
            if ticker not in allowed and not held:
                logger.info(f"Rejected {ticker}: not in the agent's universe")
                continue
            price = self._get_price(ticker, prices_cache)
            if price <= 0:
                logger.warning(f"Rejected {ticker}: no valid price")
                continue

            # Half-Kelly on the edge the record supports, net of what the trade costs
            # (spread, impact, fees, borrow) over its holding horizon.
            edge, cost, kelly_fraction = {"win_prob": None, "confidence": 0.0, "edge": 0.0, "reason": "no bet"}, None, 0.0
            if name(ticker) in bets and ticker in allowed:
                edge, cost = self._edge(sig, nav, price, position_cap_pct)
                kelly_fraction = max(0.0, min(edge["fraction"], position_cap_pct))
                if kelly_fraction <= 0:
                    logger.info(f"No bet on {ticker}: {edge['reason']} (confidence {edge['confidence']:.0%})")
            target = nav * kelly_fraction / price * (-1 if sig.get("direction") == "sell" else 1)
            change = target - held
            if abs(change) < REBALANCE_BAND * max(abs(target), abs(held)) or abs(change) < 0.0001:
                continue
            sig = {**sig, "direction": "buy" if change > 0 else "sell", "opens_short": target < 0 and change < 0}
            target_notional, more = abs(target) * price, abs(target) > abs(held) or target * held < 0

            sector = sectors.get(ticker) or "unknown"
            sector_exposure = sum(
                p["notional"] for p in positions.values()
                if (sectors.get(p["ticker"]) or "unknown") == sector and name(p["ticker"]) != name(ticker)
            )
            if more and sector_exposure + target_notional > nav * sector_cap_pct:
                logger.warning(f"Rejected {ticker}: sector {sector} concentration limit")
                continue

            qty = abs(change)
            var_contrib = self._marginal_var(ticker, qty * price, nav, prices_cache, positions, sig["direction"])
            if more and var_contrib > nav * MAX_VAR_PCT:
                logger.warning(f"Rejected {ticker}: VaR contribution {var_contrib:.2f} "
                               f"> limit {nav * MAX_VAR_PCT:.2f}")
                continue

            decision = {
                "action": "approve",
                "quantity": round(qty, 6),
                "notional_usd": round(qty * price, 2),
                "kelly_fraction": round(kelly_fraction, 4),
                "var_contribution_pct": round(var_contrib / max(nav, 1e-9), 4),
                "price_estimate": round(price, 4),
            }

            order = {
                **sig,
                "order_id":        str(__import__("uuid").uuid4()),
                "cycle_id":        sig.get("cycle_id", cycle_id),
                "quantity":        decision["quantity"],
                "notional_usd":    decision["notional_usd"],
                "kelly_fraction":  decision["kelly_fraction"],
                "win_prob":        edge["win_prob"],
                "confidence":      round(edge["confidence"], 4),
                "expected_edge":   round(edge["edge"], 6),
                "round_trip_cost": round(cost.round_trip, 6) if cost is not None else None,
                "cost_detail":     ({"half_spread": cost.half_spread, "impact": cost.impact, "fees": cost.fees,
                                     "borrow": cost.borrow, "participation": cost.participation}
                                    if cost is not None else None),
                "var_contribution": round(var_contrib, 2),
                "var_contribution_pct": decision["var_contribution_pct"],
                "price_estimate":  decision["price_estimate"],
                "risk_checks": {
                    "position_pct_ok": sector_exposure + target_notional <= nav * sector_cap_pct,
                    "sector_pct_ok": sector_exposure + target_notional <= nav * sector_cap_pct,
                    "var_ok": var_contrib <= nav * MAX_VAR_PCT,
                },
                "mode": os.getenv("KRAKEN_TRADING_MODE", "paper"),
            }
            try:
                # Validate the approved-order contract itself. The order dict also
                # carries the signal's fields (strategy, score, rationale, ...) for
                # the executor and audit; validating the whole dict against a
                # schema with additionalProperties=false rejected every order.
                validate_order(order_contract(order))
            except ValueError as exc:
                logger.error(f"order for {ticker} does not fit its contract: {exc}")
                continue

            approved.append(order)

        logger.info(f"Risk: {len(approved)}/{len(signals)} signals approved")
        return approved

    # ── Portfolio state ───────────────────────────────────────────────────────
    async def get_portfolio_state(self) -> dict:
        """Open positions and net worth at the last marks (shorts count negative, options times 100)."""
        # Raises when it cannot be read: an assumed net worth would size real orders.
        with connect() as conn:
            return {**_marks().portfolio(conn), **_marks().opened_by(conn, AGENT_NAME)}

    # ── Confidence and size ───────────────────────────────────────────────────
    def _edge(self, signal: dict, nav: float, price: float, position_cap: float):
        """Confidence, net edge and Kelly fraction of NAV (Rust `alpha.edge`), and the cost.

        σ is √H times the daily volatility forecast for the next H sessions (`trading/vol.py`), H the
        forecast horizon. A name too young for a forecast uses its last 60 daily returns. The cost is charged at the largest size the cap allows, so it is
        never understated. No evidence, volatility or price: no bet.
        """
        q, cfg = _quant(), _agency_config()
        ev = signal.get("evidence") or {}
        horizon = cfg.HORIZON_DAYS
        vol = self._daily_vol(signal.get("ticker"), horizon)
        cost = None
        if vol and nav > 0 and price > 0:
            short = signal.get("direction") == "sell"
            cost = _costs().trade(
                signal.get("ticker"), price, nav * position_cap / price, "sell" if short else "buy",
                adv=self._adv(signal.get("ticker")), vol=vol, holding_days=horizon,
                opens_short=signal.get("opens_short", short))
        rw = signal.get("risk_weight")
        edge = q.alpha.edge(ev.get("n", 0.0), ev.get("z_bar", 0.0), vol * horizon ** 0.5 if vol else None,
                            cost.round_trip if cost is not None else None, cfg.EDGE_SPREAD,
                            cfg.KELLY_MULTIPLIER, rw if isinstance(rw, (int, float)) else None)
        return edge, cost

    def _daily_vol(self, ticker, horizon: int) -> float | None:
        v = _vol()
        try:
            return v.forecast(ticker, horizon)["daily"]
        except v.NoVolatility as exc:
            logger.info(f"no volatility forecast: {exc}")
        except Exception as exc:
            logger.warning(f"volatility forecast of {ticker} failed: {type(exc).__name__}: {exc}")
        rets = self.last_returns_history.get(ticker, [])[-60:]
        return float(np.std(rets, ddof=1)) if len(rets) >= 20 else None

    def _adv(self, ticker) -> float | None:
        """20-day mean daily volume in shares, or None if unavailable."""
        try:
            df = provider.get_ohlcv(ticker, days=40)
            vol = df["Volume"].dropna().tail(20) if df is not None and "Volume" in df else None
            v = float(vol.mean()) if vol is not None and len(vol) >= 5 else None
            return v if v and v > 0 else None
        except Exception as exc:
            logger.debug(f"ADV unavailable for {ticker}: {exc}")
            return None

    # ── Correlation breakdown ────────────────────────────────────────────────
    def _corr_breakdown(self, prices: dict) -> float:
        """Mean pairwise 60d rolling correlation over the equity+gold universe."""
        frame = pd.DataFrame(
            {t: prices[t] for t in CORR_UNIVERSE if t in prices}
        )
        if frame.shape[1] < 3 or frame.empty:
            return 0.5
        rets = frame.pct_change().dropna().tail(60)
        if len(rets) < 21:
            return 0.5
        cmat = rets.corr().values
        tri = cmat[np.triu_indices(n=len(rets.columns), k=1)]
        if not tri.size:
            return 0.5
        val = float(np.nanmean(tri))
        return 0.5 if np.isnan(val) else val

    # ── Marginal VaR ──────────────────────────────────────────────────────────
    def _marginal_var(self, ticker: str, notional: float, nav: float, prices: dict,
                      positions: dict | None = None, direction: str = "buy") -> float:
        """Incremental 1-day VaR of adding this trade to the current book.

        VaR(book + trade) − VaR(book), delta-normal with the covariance of the
        last 60 daily returns (Rust engine), so a trade that diversifies the
        book adds less than its stand-alone VaR, and a hedge can lower it.
        Names with under 20 returns use a 3% daily vol. Floored at zero.
        """
        known = {t: s for t, s in prices.items() if len(s) > 20}
        joined = pd.DataFrame(known).dropna().pct_change().dropna().tail(60) if known else pd.DataFrame()     # the same days for all: a coin also has weekends
        returns = {t: [float(x) for x in joined[t]] for t in joined} if len(joined) >= 20 else {}
        book = {}
        for p in (positions or {}).values():
            sign = 1.0 if p.get("direction", "buy") == "buy" else -1.0
            book[p["ticker"]] = book.get(p["ticker"], 0.0) + sign * float(p.get("notional") or 0.0)
        trade = {ticker: (1.0 if direction == "buy" else -1.0) * notional}
        inc = _quant().incremental_var(book, trade, returns, fallback_daily_vol=0.03,
                                       confidence=VAR_CONFIDENCE)
        return max(inc, 0.0)

    # ── Price helpers ─────────────────────────────────────────────────────────
    def _names(self, signals: list[dict], positions: dict) -> tuple[set, dict]:
        """(names the agent may open, sector of every name concerned), from the asset register."""
        reg = _register()
        allowed = set(reg.agent_names())
        held = {p["ticker"] for p in positions.values() if not str(p["ticker"]).startswith("EC:") and len(str(p["ticker"])) <= 12}
        return allowed, reg.sectors({*allowed, *held, *(s["ticker"] for s in signals)})

    def _fetch_recent_prices(self, tickers: list) -> dict:
        close = provider.get_close_series_many(tickers, days=90, today=True)
        if close.empty:
            logger.warning("RiskAgent: no price data available")
            return {}
        return {t: close[t].dropna() for t in tickers if t in close.columns}

    def _get_price(self, ticker: str, prices: dict) -> float:
        series = prices.get(ticker)
        if series is not None and not series.empty:
            return float(series.iloc[-1])
        return 0.0
