"""
Risk Agent
Every bet and every holding goes into one decision on the whole book (`trading/whole_book.py`): half-Kelly on the proven net
edge, with what the names do together, under the gate's limits. The orders are the difference from what is held.
"""

from common import clock
from common.db import connect
from common.schema_validator import get_order_schema, validate_order

import math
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
# How far prices alone may carry a holding over its limit before it is cut back, as a share of the limit. Whether a change is
# worth its cost is decided by the solver.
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


def _norm_ppf(p: float) -> float:
    from statistics import NormalDist
    return NormalDist().inv_cdf(p)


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


def _trading(name: str):
    import importlib
    try:
        return importlib.import_module(f"agent.trading.{name}")
    except ModuleNotFoundError as e:
        if e.name not in ("agent", "agent.trading"):
            raise
        return importlib.import_module(f"trading.{name}")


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
        self.plan: dict | None = None           # the last decision on the whole book, for `whole_book.store`
        self.given: dict | None = None          # what the last run sized on: book, names and prices of the moment

    async def run(self, signals: list[dict], cycle_id: str = "", hold: bool = False, without: dict[str, list[dict]] | None = None) -> list[dict]:
        """Orders that bring the agent's own holdings to what the whole book should be now.

        A holding without a bet is sold. With `hold` nothing is done: the bets of this cycle are not known (a missing
        voice), which says nothing about the holdings. What a person bought or adopted is never touched.
        `without`: for each source, the bets as they would be without it; what it brings is then written in the plan."""
        wb, name = _trading("whole_book"), _register().prices.canonical         # BTC-USD in a signal, BTC/USD in the book
        portfolio = await self.get_portfolio_state()
        nav, positions, self.plan = portfolio["nav"], portfolio["positions"], None
        self.kelly = min(_agency_config().KELLY_MULTIPLIER, portfolio.get("kelly_cap") or math.inf)         # the owner's largest loss, when it is to cut sizes
        allowed, sectors = self._names(signals, positions)
        held_names = {p["ticker"] for p in positions.values() if self._own_price(p["ticker"])}
        prices = self._fetch_recent_prices(sorted({*allowed, *sectors, *held_names, *CORR_UNIVERSE}))
        self.last_returns_history = {t: [float(x) for x in ser.pct_change().dropna().tail(250)] for t, ser in prices.items()}
        self.given = {"book": portfolio, "allowed": sorted(allowed), "sectors": sectors,
                      "last": {t: [str(x.index[-1])[:10], float(x.iloc[-1])] for t, x in prices.items() if len(x)}}
        if hold or not nav > 0:
            return []
        prices = {name(t): x for t, x in prices.items()}
        sectors, allowed = {name(t): s for t, s in sectors.items()}, {name(t) for t in allowed}
        corr = self._corr_breakdown(prices)
        stress = corr >= CORR_BREAKDOWN_THRESHOLD
        if stress:
            logger.warning(f"correlations broke down ({corr:.2f}): smaller caps for a position and a sector")
        given = portfolio.get("limits") or {}
        limits = {"gross": given.get("max_gross_exposure_pct", 2.0), "var": min(MAX_VAR_PCT, given.get("var_limit_pct", MAX_VAR_PCT)), "short": given.get("allow_short", True),
                  "z": -_norm_ppf(1 - max(VAR_CONFIDENCE, given.get("var_confidence", VAR_CONFIDENCE))),
                  "name": min(STRESS_POSITION_CAP_PCT if stress else MAX_POSITION_PCT, given.get("max_concentration_pct", 1.0), given.get("max_position_notional", float("inf")) / nav),
                  "sector": min(STRESS_SECTOR_CAP_PCT if stress else MAX_SECTOR_PCT, given.get("max_sector_pct") or 1.0)}

        # What is held: the agent's part and everybody else's, as shares of net worth.
        own_q, waiting = {name(t): q for t, q in portfolio.get("own", {}).items()}, {name(t) for t in portfolio.get("waiting", ())}
        own, others = {}, {}
        for p in positions.values():
            t, px = name(p["ticker"]), self._get_price(name(p["ticker"]), prices)
            total = (1.0 if p.get("direction", "buy") == "buy" else -1.0) * float(p.get("notional") or 0.0) / nav
            mine = own_q.get(t, 0.0) * px / nav if px > 0 else 0.0
            if t in own_q and px <= 0:
                logger.warning(f"{t} is held and has no price: it stays as it is")
            own[t] = mine
            # The book's value of a holding is a few minutes old: what differs by less than 1% is no second owner.
            others[t] = 0.0 if t in own_q and px > 0 and abs(total - mine) <= 0.01 * max(abs(total), abs(mine)) else total - mine
        own = {t: w for t, w in {**{t: q * self._get_price(t, prices) / nav for t, q in own_q.items()}, **own}.items() if w}
        others = {t: w for t, w in others.items() if w}

        last = _trading("market").last_session(clock.now())
        candidates = {name(s["ticker"]) for s in [*signals, *(s for more in (without or {}).values() for s in more)]} & allowed
        shared = wb.joined(prices, sorted({*candidates, *own, *(t for t in others if t in prices)}), last)
        cfg, costs = _agency_config(), {}

        def bets_of(sigs: list[dict]) -> dict[str, dict]:
            """By name: the gain after the round trip, in the form of `whole_book` (mean before the way in), and where it came from."""
            out = {}
            for sig in sigs:
                t = name(sig["ticker"])
                price = self._get_price(t, prices)
                if t in waiting or t not in allowed or price <= 0 or t not in shared:
                    if sigs is signals:
                        logger.info(f"{t}: " + ("an order is on its way" if t in waiting else "not in the agent's universe" if t not in allowed else "no valid price" if price <= 0
                                                else f"no {wb.DAYS} days that it shares with the rest of the book"))
                    continue
                key = (t, sig.get("direction"))
                edge, costs[key] = self._edge(sig, nav, price, limits["name"], costs.get(key))
                if edge["fraction"] <= 0:
                    if sigs is signals:
                        logger.info(f"No bet on {t}: {edge['reason']} (confidence {edge['confidence']:.0%})")
                    continue
                rw = sig.get("risk_weight")
                one_way = costs[key].round_trip / 2
                vol = self._daily_vol(sig["ticker"], cfg.HORIZON_DAYS)
                mean = (rw if isinstance(rw, (int, float)) else 1.0) * edge["edge"] + one_way
                out[t] = {"mean": -mean if sig.get("direction") == "sell" else mean, "cost": one_way, "vol": vol * (1 + edge["variance"]) ** 0.5, "edge": edge, "sig": sig, "paid": costs[key],
                          "alone": max(0.0, min(edge["fraction"], limits["name"])) * (-1 if sig.get("direction") == "sell" else 1)}
            return out

        bets = bets_of(signals)
        if not bets and not own:
            logger.info(f"Risk: 0/{len(signals)} signals approved")
            return []
        b = portfolio.get("multiplier") or wb.START_B

        def problem(chosen: dict[str, dict]) -> dict:
            vols = {t: chosen[t]["vol"] if t in chosen else self._daily_vol(t, cfg.HORIZON_DAYS) if t in shared else None for t in {*chosen, *own, *others}}
            return wb.request(chosen, own, others, waiting, shared, vols, sectors, limits, kelly=self.kelly, horizon=cfg.HORIZON_DAYS, b=b, drift=REBALANCE_BAND)

        request, answer, why = problem(bets), None, None
        try:
            answer = wb.solve(request)
            target = wb.weights(request, answer)
        except ValueError as exc:       # no proof: only what has no bet any more is sold
            why = str(exc)
            logger.error(f"the book could not be solved, nothing is opened: {why}")
            target = {t: (others.get(t, 0.0) if t not in bets and t not in waiting else others.get(t, 0.0) + own.get(t, 0.0)) for t in {*bets, *own, *others}}
        self.plan = {"nav": nav, "status": answer["status"] if answer else "no proof", "why": why, "request": request, "answer": answer, "alone": {t: round(x["alone"], 6) for t, x in bets.items()},
                     "volatility": answer["volatility"] / (b * cfg.HORIZON_DAYS ** 0.5) if answer else None, "without": self._without(wb, request, answer, without, bets_of, problem)}
        approved = []
        for t in sorted({*bets, *own}):
            price, have = self._get_price(t, prices), own.get(t, 0.0)
            if price <= 0 or t in waiting:
                continue
            want = target.get(t, 0.0) - others.get(t, 0.0)
            qty = -own_q.get(t, 0.0) if t not in bets else (want - have) * nav / price
            if abs(qty) * price < 1.0:            # a dollar
                continue
            order = self._order(t, qty, price, want, have, nav, bets.get(t), cycle_id, positions, prices, request)
            if order is not None:
                approved.append(order)
        approved.sort(key=lambda o: o["direction"] != "sell")           # what is sold makes room first
        logger.info(f"Risk: {len(approved)} orders from {len(signals)} signals ({self.plan['status']})")
        return approved

    @staticmethod
    def _own_price(ticker: str) -> bool:
        """Shares and coins have a price record; an option or an event contract does not."""
        return not str(ticker).startswith("EC:") and len(str(ticker)) <= 12

    def _without(self, wb, request: dict, answer: dict | None, without: dict | None, bets_of, problem) -> dict:
        """The book that each source is compared with: everything the same, its forecasts removed (MAR2)."""
        out = {}
        for source, sigs in (without or {}).items() if answer else ():
            try:
                less = problem(bets_of(sigs))
                w = wb.weights(less, wb.solve(less))
                out[source] = {"weights": w, **wb.worth(request, w)}
            except ValueError as exc:
                logger.warning(f"the book without {source} could not be solved: {exc}")
        return out

    def _order(self, t: str, qty: float, price: float, want: float, have: float, nav: float, bet: dict | None, cycle_id: str, positions: dict, prices: dict, request: dict) -> dict | None:
        side, cost = ("buy" if qty > 0 else "sell"), bet["paid"] if bet else None
        sig = bet["sig"] if bet else {"ticker": t, "strategy": "ensemble", "score": 0.0, "rationale": "no bet on it any more", "venue": "alpaca", "venue_symbol": t, "schema_version": 1,
                                      "asset_class": "crypto" if "/" in t else "equity_xstock"}
        edge = bet["edge"] if bet else {"win_prob": None, "confidence": 0.0, "edge": 0.0}
        var = self._marginal_var(t, abs(qty) * price, nav, prices, positions, side)
        less = abs(want) < abs(have) and want * have >= 0
        order = {
            **sig, "direction": side, "opens_short": want < 0 and qty < 0, "order_id": str(__import__("uuid").uuid4()), "cycle_id": sig.get("cycle_id", cycle_id), "thesis": "exit" if less else "bet",
            "quantity": round(abs(qty), 6), "notional_usd": round(abs(qty) * price, 2), "kelly_fraction": round(abs(want), 4), "win_prob": edge["win_prob"], "confidence": round(edge["confidence"], 4),
            "expected_edge": round(edge["edge"], 6), "round_trip_cost": round(cost.round_trip, 6) if cost is not None else None,
            "cost_detail": {"half_spread": cost.half_spread, "impact": cost.impact, "fees": cost.fees, "borrow": cost.borrow, "participation": cost.participation} if cost is not None else None,
            "var_contribution": round(var, 2), "var_contribution_pct": round(var / nav, 4), "price_estimate": round(price, 4),
            # A proven answer holds every limit of the problem; without one only what has no bet is sold.
            "risk_checks": {"position_pct_ok": True, "sector_pct_ok": True, "var_ok": True}, "mode": os.getenv("KRAKEN_TRADING_MODE", "paper"),
        }
        try:
            # The order also carries the signal's fields for the executor and the audit; only its own are in the contract.
            validate_order(order_contract(order))
        except ValueError as exc:
            logger.error(f"order for {t} does not fit its contract: {exc}")
            return None
        return order

    # ── Portfolio state ───────────────────────────────────────────────────────
    async def get_portfolio_state(self) -> dict:
        """Open positions and net worth at the last marks (shorts count negative, options times 100)."""
        # Raises when it cannot be read: an assumed net worth would size real orders.
        with connect() as conn:
            return {**_marks().portfolio(conn), **_marks().opened_by(conn, AGENT_NAME), "limits": _trading("controls").load_limits(conn).to_dict(),
                    "multiplier": _trading("whole_book").multiplier(conn), "kelly_cap": _trading("controls").goals(conn, _agency_config().KELLY_MULTIPLIER)["cap"]}

    # ── Confidence and size ───────────────────────────────────────────────────
    def _edge(self, signal: dict, nav: float, price: float, position_cap: float, cost=None):
        """Confidence, net edge and Kelly fraction of NAV (Rust `alpha.edge`), and the cost.

        σ is √H times the daily volatility forecast for the next H sessions (`trading/vol.py`), H the
        forecast horizon. A name too young for a forecast uses its last 60 daily returns. The cost is charged at the largest size the cap allows, so it is
        never understated. No evidence, volatility or price: no bet.
        """
        q, cfg = _quant(), _agency_config()
        ev = signal.get("evidence") or {}
        horizon = cfg.HORIZON_DAYS
        vol = self._daily_vol(signal.get("ticker"), horizon)
        if cost is None and vol and nav > 0 and price > 0:
            short = signal.get("direction") == "sell"
            cost = _costs().trade(
                signal.get("ticker"), price, nav * position_cap / price, "sell" if short else "buy",
                adv=self._adv(signal.get("ticker")), vol=vol, holding_days=horizon,
                opens_short=signal.get("opens_short", short))
        rw = signal.get("risk_weight")
        edge = q.alpha.edge(ev.get("n", 0.0), ev.get("z_bar", 0.0), vol * horizon ** 0.5 if vol else None,
                            cost.round_trip if cost is not None else None, cfg.EDGE_SPREAD,
                            getattr(self, "kelly", cfg.KELLY_MULTIPLIER), rw if isinstance(rw, (int, float)) else None)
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
        held = {p["ticker"] for p in positions.values() if self._own_price(p["ticker"])}
        return allowed, reg.sectors({*allowed, *held, *(s["ticker"] for s in signals)})

    def _fetch_recent_prices(self, tickers: list) -> dict:
        close = provider.get_close_series_many(tickers, days=420, today=True)
        if close.empty:
            logger.warning("RiskAgent: no price data available")
            return {}
        return {t: close[t].dropna() for t in tickers if t in close.columns}

    def _get_price(self, ticker: str, prices: dict) -> float:
        series = prices.get(ticker)
        if series is not None and not series.empty:
            return float(series.iloc[-1])
        return 0.0
