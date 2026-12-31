"""
Hedge Agent — dynamic delta hedging + Taleb-style tail-hedge sleeve.

Watches the LIVE portfolio greeks (aggregated delta/gamma/theta/vega across
all Alpaca positions — equities contribute delta=shares, options contribute
contracts x 100 x greeks from live snapshots) and:

  1. DYNAMIC DELTA HEDGE (Rust `risk::hedge`; Hull 8e, 18.4)
        hedge_shares = -net_delta, in shares of the option's own underlying
     Proposed per underlying when its net delta leaves a regime-scaled band. Only
     names with options are hedged: a plain share holding is a position, not a
     mistake. Hedging the whole book with one index is a separate call
     (`index_hedge`). DRY-RUN FIRST: confirm=True is required before any paper
     order is placed (T10 human-agent interaction). Hedges are limit orders:
     at the midpoint when long gamma, within 10 bp of the far side when short.

  2. TAIL SLEEVE (Taleb / REF Model Failure and Crises)
     When short-gamma is material and regime is HighVolatility / Crisis /
     SystemicStress, recommend a ladder of cheap OTM puts (-5% / -8%) funded
     from collected premium.

  3. OPTION P&L (income vs hedge cost)
     option_pnl() reports collected premium on short options, debit paid on
     long options, mark-to-market P&L, and the equity hedge-sleeve notional.

All methods are async-safe (they await the Alpaca coroutines). When the account
cannot be read they raise `BrokerUnavailable`: the loop records the step as failed
and the pages show the reason. Zero Greeks would say "no hedge needed" (plan OER1).
"""
from __future__ import annotations

import os
from datetime import datetime
from typing import Any

from loguru import logger

try:
    from agent.alpaca_client import alpaca
    from agent.options_market import options_provider
except ImportError:  # pragma: no cover
    from alpaca_client import alpaca  # type: ignore
    from options_market import options_provider  # type: ignore

try:
    from agent.option_signal import current_regime
except ImportError:  # pragma: no cover
    from option_signal import current_regime  # type: ignore

MULT = 100  # option multiplier (1 contract = 100 shares of underlying)

HEDGE_MIN_SHARES = float(os.getenv("OPTION_HEDGE_MIN_SHARES", "1"))
# Rebalance when |portfolio_delta| in SHARES exceeds this regime-scaled band.
HEDGE_BAND_SHARES = float(os.getenv("OPTION_HEDGE_BAND_SHARES", "20"))
# Regime multipliers tighten the band (more hedging) in stress regimes.
_BAND_MULT = {
    "Neutral": 1.5,
    "LowVolatility": 2.0,
    "MeanReverting": 1.0,
    "Trending": 1.0,
    "Recovery": 1.0,
    "HighVolatility": 0.5,
    "Crisis": 0.25,
    "SystemicStress": 0.2,
}
# Tail sleeve budget as a fraction of the current long-premium/income pool.
TAIL_BUDGET_PCT = float(os.getenv("OPTION_TAIL_BUDGET_PCT", "0.02"))


def _is_option_symbol(symbol: str) -> bool:
    """OCC option symbols are 16+ chars (or contain '-' for some venues)."""
    stripped = str(symbol or "").upper().lstrip("$")
    return ("-" in symbol) or len(stripped) > 6


def _root(symbol: str) -> str:
    """Underlying of an OCC symbol: everything before the 15-character date, type and strike."""
    s = str(symbol).upper().lstrip("$").replace(" ", "")
    return s[:-15] if len(s) > 15 else s


def _known(x) -> float | None:
    return float(x) if x is not None else None


def _engine():
    try:
        from agent.trading.quant import gateway
    except ModuleNotFoundError as e:
        if e.name not in ("agent", "agent.trading"):
            raise
        from trading.quant import gateway
    return gateway


class HedgeAgent:
    """Portfolio-greek aggregation + dynamic delta hedge + tail sleeve + P&L."""

    def __init__(self) -> None:
        self.min_shares = HEDGE_MIN_SHARES
        self.band_shares = HEDGE_BAND_SHARES

    # ── Position ingestion ─────────────────────────────────────────────────

    async def _fetch_positions(self) -> list[dict]:
        """Await live Alpaca positions; normalise to a flat dict list."""
        if not (alpaca and alpaca.is_configured()):
            return []
        positions = await alpaca.get_positions()
        return [
            {
                "symbol": str(p.get("symbol") or ""),
                "qty": float(p.get("qty") or 0),
                "avg_entry_price": float(p.get("avg_entry_price") or 0),
                "current_price": _known(p.get("current_price")),
                "market_value": _known(p.get("market_value")),
            }
            for p in positions
            if p.get("symbol")
        ]

    # ── Portfolio greeks ───────────────────────────────────────────────────

    async def portfolio_greeks(self) -> dict[str, Any]:
        """Aggregate delta/gamma/theta/vega across live Alpaca positions.

        Equity positions contribute delta=qty (1 share = 1 delta), gamma=0.
        Option positions contribute contracts x 100 x greeks from snapshots.
        """
        agg = {"delta": 0.0, "gamma": 0.0, "theta": 0.0, "vega": 0.0}
        detail: list[dict] = []
        for pos in await self._fetch_positions():
            symbol, qty = pos["symbol"], pos["qty"]
            if qty == 0 or not symbol:
                continue
            if not _is_option_symbol(symbol):
                agg["delta"] += qty
                detail.append({"symbol": symbol, "cls": "equity", "underlying": symbol, "unit_delta": 1.0,
                               "qty": qty, "delta": qty, "gamma": 0.0,
                               "theta": 0.0, "vega": 0.0})
                continue
            try:
                snap = options_provider.get_snapshot(symbol)
                g = (snap or {}).get("greeks") or {}
                greeks_source = "snapshot"
                # Near-expiry / stale-quote contracts sometimes return None
                # greeks from the broker — fill with local Black-Scholes so the
                # portfolio hedge state is real (not zeroed) for the book.
                def _zeroed(gg: dict) -> bool:
                    return all(
                        gg.get(k) is None or float(gg.get(k) or 0) == 0.0
                        for k in ("delta", "gamma", "theta", "vega")
                    )
                if not g or _zeroed(g):
                    try:
                        try:
                            from agent.option_utils import parse_contract_symbol
                        except ImportError:  # the agent container has no package named `agent`
                            from option_utils import parse_contract_symbol  # type: ignore
                        root, expiry, right, strike = parse_contract_symbol(symbol)
                        spot = await self.spot(root)
                        if spot and spot > 0 and strike and strike > 0:
                            dte = max(0, (expiry - datetime.utcnow().date()).days) if hasattr(expiry, "strftime") else 0
                            T = dte / 365.0 if dte else 1.0 / 365.0
                            try:
                                from agent.risk_book import black_scholes_greeks
                            except ImportError:  # the agent container has no package named `agent`
                                from risk_book import black_scholes_greeks  # type: ignore
                            iv = (snap or {}).get("implied_volatility") or 0.40
                            bs = black_scholes_greeks(spot, float(strike), T, float(iv), right=str(right or "C"))
                            if not g:
                                g = bs
                            else:
                                g = {**bs, **{k: g.get(k) for k in bs if g.get(k) is not None}}
                            greeks_source = "bs_local"
                    except Exception as e:
                        logger.debug(f"hedge_agent: BS fill failed for {symbol}: {e}")
                contracts = abs(qty)
                unit = g.get("delta")
                d = float(g.get("delta") or 0.0) * MULT * contracts
                gm = float(g.get("gamma") or 0.0) * MULT * contracts
                th = float(g.get("theta") or 0.0) * MULT * contracts
                v = float(g.get("vega") or 0.0) * MULT * contracts
                if qty < 0:
                    d, gm, th, v = -d, -gm, -th, -v
                for k, val in (("delta", d), ("gamma", gm), ("theta", th), ("vega", v)):
                    agg[k] += val
                detail.append({"symbol": symbol, "cls": "option", "qty": qty,
                               "underlying": _root(symbol),
                               "unit_delta": float(unit) if unit is not None else None,
                               "delta": round(d, 2), "gamma": round(gm, 4),
                               "theta": round(th, 2), "vega": round(v, 2),
                               "iv": g.get("implied_volatility"),
                               "greeks_source": greeks_source})
            except Exception as e:
                logger.warning(f"hedge_agent: snapshot failed for {symbol}: {e}")
                detail.append({"symbol": symbol, "cls": "option", "qty": qty, "underlying": _root(symbol),
                               "unit_delta": None, "delta": None, "gamma": None, "theta": None, "vega": None})
        for k in agg:
            agg[k] = round(agg[k], 4)
        return {"greeks": agg, "positions": detail}

    # ── Regime band ────────────────────────────────────────────────────────

    async def regime(self) -> dict:
        try:
            return await current_regime()
        except Exception as e:
            logger.warning(f"hedge_agent: regime lookup failed: {e}")
            return {"regime": "Neutral", "confidence": 0.0}

    def band_multiplier(self, regime: str) -> float:
        return _BAND_MULT.get(regime, 1.0)

    # ── Spot ───────────────────────────────────────────────────────────────

    async def spot(self, underlying: str) -> float | None:
        try:
            # Primary: the AlpacaDataProvider (proven to return real bars — the
            # bare StockHistoricalDataClient instance returns empty data.keys()).
            try:
                from agent.alpaca_data import provider
            except ImportError:  # the agent container has no package named `agent`
                from alpaca_data import provider  # type: ignore
            df = provider.get_ohlcv(underlying.upper(), days=4, today=True)
            if df is not None and not getattr(df, "empty", True) and "Close" in df.columns:
                return float(df["Close"].iloc[-1])
        except Exception as e:
            logger.debug(f"hedge_agent: provider spot failed for {underlying}: {e}")
        try:
            bars = await alpaca.get_bars(underlying.upper(), limit=2) if alpaca else []
            if bars:
                return float(bars[-1]["c"])
            # get_bars may have failed on key mismatch — try the Alpaca client directly
            if alpaca and alpaca.is_configured():
                from alpaca.data.requests import StockBarsRequest
                from alpaca.data.timeframe import TimeFrame
                req = StockBarsRequest(
                    symbol_or_symbols=underlying.upper(), timeframe=TimeFrame.Day, limit=2
                )
                resp = alpaca.data_client.get_stock_bars(req)
                # Alpaca keys by the requested symbol, but be tolerant of case/format
                for key in (underlying.upper(), underlying, underlying.upper().replace("/", "-")):
                    if key in resp:
                        rows = resp[key] or []
                        if rows:
                            return float(rows[-1].close)
                # fall back to the only series present
                if hasattr(resp, "data"):
                    for rows in resp.data.values():
                        if rows:
                            return float(rows[-1].close)
        except Exception as e:
            logger.warning(f"hedge_agent: spot failed for {underlying}: {e}")
        return None

    # ── Hedge state / proposal ─────────────────────────────────────────────

    async def hedge_state(self, underlying: str = "SPY") -> dict[str, Any]:
        """Portfolio greeks and the delta hedge of every name with options.

        `hedges` lists them all; `hedge_shares` and `proposal` are the entry for
        `underlying`, so a position in one name never proposes an order in another.
        """
        underlying = underlying.upper()
        pg = await self.portfolio_greeks()
        regime_state = await self.regime()
        regime = regime_state.get("regime", "Neutral")
        mult = self.band_multiplier(regime)
        band = self.band_shares * mult
        names = sorted({p["underlying"] for p in pg["positions"] if p["cls"] == "option"})
        spots = {n: await self.spot(n) for n in {*names, underlying}}
        lines = [{"underlying": p["underlying"], "quantity": p["qty"], "multiplier": self._mult(p),
                  "delta": p["unit_delta"]} for p in pg["positions"] if p["underlying"] in names]
        hedges = []
        for h in _engine().hedge(lines, {k: v for k, v in spots.items() if v}, max(band, self.min_shares)):
            gamma = [p["gamma"] for p in pg["positions"] if p["underlying"] == h["symbol"]]
            hedges.append({**h, "gamma": None if None in gamma else sum(gamma), "spot": spots.get(h["symbol"])})
        mine = next((h for h in hedges if h["symbol"] == underlying), None)
        proposals = [{"symbol": h["symbol"], "side": "buy" if h["trade"] > 0 else "sell", "qty": int(abs(h["trade"]))}
                     for h in hedges if h["trade"]]
        return {
            "underlying": underlying,
            "regime": regime,
            "confidence": float(regime_state.get("confidence", 0.0)),
            "greeks": pg["greeks"],
            "positions": pg["positions"],
            "spot": spots[underlying],
            "hedge_shares": round(-mine["net_delta"], 2) if mine and mine["net_delta"] is not None else 0.0,
            "band_shares": round(band, 2),
            "hedges": hedges,
            "proposals": proposals,
            "needs_rebalance": bool(proposals),
            "reason": mine["reason"] if mine else f"no options on {underlying}",
            "proposal": next((p for p in proposals if p["symbol"] == underlying), None),
            "tail_sleeve": self.tail_sleeve(pg["greeks"], regime, spots[underlying]),
        }

    @staticmethod
    def _mult(p: dict) -> float:
        return MULT if p["cls"] == "option" else 1.0

    async def index_hedge(self, betas: dict[str, float], index: str = "SPY", multiplier: float = 1.0) -> dict:
        """One index trade against the whole book: -sum(beta * delta * price) / index value
        (Hull 8e, 3.5). Every name needs a beta; what is specific to each name stays."""
        pg = await self.portfolio_greeks()
        names = {p["underlying"] for p in pg["positions"]}
        spots = {n: s for n in names if (s := await self.spot(n))}
        lines = [{"underlying": p["underlying"], "quantity": p["qty"], "multiplier": self._mult(p),
                  "delta": p["unit_delta"]} for p in pg["positions"]]
        return _engine().hedge(lines, spots, self.band_shares, index={
            "symbol": index, "price": await self.spot(index) or 0.0, "multiplier": multiplier, "betas": betas})[0]

    def _limit_price(self, symbol: str, side: str, gamma: float | None) -> float | None:
        """Long gamma can wait at the midpoint; short gamma loses while it waits, so it
        crosses the spread, at most 10 bp through. Unknown gamma counts as short."""
        try:
            from agent.trading import quotes
        except ModuleNotFoundError as e:
            if e.name not in ("agent", "agent.trading"):
                raise
            from trading import quotes
        q = quotes.alpaca_quotes({symbol: "equity"}).get(symbol)
        if q is None or not 0 < q.bid <= q.ask:
            return None
        if gamma is not None and gamma > 0:
            return round((q.bid + q.ask) / 2, 2)
        return round(q.ask * 1.001 if side == "buy" else q.bid * 0.999, 2)

    def tail_sleeve(self, greeks: dict, regime: str, spot: float | None) -> dict:
        """Taleb short-gamma tail sleeve: recommend cheap OTM puts on stress."""
        short_gamma = float(greeks.get("gamma", 0.0)) < -50
        if not short_gamma and regime not in ("HighVolatility", "Crisis", "SystemicStress"):
            return {"recommended": False,
                    "reason": "no material short gamma / no stress regime"}
        budget = 25.0
        theta = abs(float(greeks.get("theta", 0.0)))
        if theta > 0:
            budget = max(theta * TAIL_BUDGET_PCT, 25.0)
        spot_str = f"around {spot:.2f}" if spot else "ATM-reference"
        return {
            "recommended": True,
            "budget_usd": round(budget, 2),
            "suggest": f"buy ~${budget:.0f} of OTM puts near {spot_str} (-5%/-8% ladders)",
            "note": "fund hedge from collected premium; never keep un-hedged short gamma "
                    "overnight in crisis (REF: Model Failure and Crises)",
        }

    async def rebalance_proposal(self, underlying: str = "SPY") -> dict:
        return {"dry_run": True, "hedge_state": await self.hedge_state(underlying)}

    async def execute(self, underlying: str = "SPY", confirm: bool = False) -> dict[str, Any]:
        """Dry-run by default; with confirm=True places the paper underlying order."""
        st = await self.hedge_state(underlying)
        if not confirm:
            return {"status": "dry_run",
                    "message": "pass confirm=true to execute (human-in-the-loop)",
                    "hedge_state": st}
        pp = st.get("proposal")
        if not pp or pp.get("qty", 0) <= 0:
            return {"status": "no_rebalance_needed", "hedge_state": st}
        try:
            gamma = next((h["gamma"] for h in st["hedges"] if h["symbol"] == pp["symbol"]), None)
            price = self._limit_price(pp["symbol"], pp["side"], gamma)
            if price is None:
                return {"status": "error", "error": f"no usable quote for {pp['symbol']}: no hedge sent",
                        "hedge_state": st}
            res = await alpaca.place_order(pp["symbol"], pp["side"], float(pp["qty"]), "limit", price)
            return {"status": "executed", "order": {
                "symbol": res.symbol, "side": pp["side"], "qty": pp["qty"],
                "order_id": res.order_id, "status": res.status,
                "filled_avg_price": res.filled_avg_price,
            }, "hedge_state": st}
        except Exception as e:
            logger.error(f"hedge execute failed: {e}")
            return {"status": "error", "error": str(e), "hedge_state": st}

    # ── Option P&L (income vs hedge cost) ──────────────────────────────────

    async def option_pnl(self, underlying: str = "SPY") -> dict[str, Any]:
        """Live option P&L: premium income vs debit cost, mark, hedge sleeve."""
        positions = await self._fetch_positions()
        options = [p for p in positions if _is_option_symbol(p["symbol"])]
        equities = [p for p in positions if not _is_option_symbol(p["symbol"])]

        premium_income = 0.0   # credit collected on short options
        premium_cost = 0.0     # debit paid on long options
        unrealized_pnl = 0.0   # mark-to-market on option positions
        unpriced: list[str] = []  # no price: the result is not known, not a total loss
        contracts = 0
        underlyings: set[str] = set()

        for p in options:
            qty, entry = p["qty"], p["avg_entry_price"]
            cur = p["current_price"]
            notional = qty * entry * MULT
            if qty < 0:
                premium_income += abs(qty) * entry * MULT       # sold premium
            else:
                premium_cost += qty * entry * MULT
            if cur is None:
                unpriced.append(p["symbol"])
            else:
                unrealized_pnl += (cur - entry) * qty * MULT
            contracts += abs(qty)
            try:
                try:
                    from agent.option_utils import parse_contract_symbol
                except ImportError:
                    from option_utils import parse_contract_symbol  # type: ignore
                root, _, _, _ = parse_contract_symbol(p["symbol"])
                underlyings.add(str(root))
            except Exception:
                pass

        # Equity hedge sleeve notional (the delta-hedge shares held).
        hedge_sleeve_mv = sum(p["market_value"] for p in equities if (p["market_value"] or 0) > 0)

        return {
            "underlying": underlying.upper(),
            "option_positions": len(options),
            "equity_positions": len(equities),
            "contracts": contracts,
            "underlyings": sorted(underlyings),
            "premium_income_usd": round(premium_income, 2),
            "premium_cost_usd": round(premium_cost, 2),
            "net_premium_usd": round(premium_income - premium_cost, 2),
            "unpriced": unpriced,
            "unrealized_pnl_usd": None if unpriced else round(unrealized_pnl, 2),
            "hedge_sleeve_mv_usd": round(hedge_sleeve_mv, 2),
            "net_option_pnl_usd": None if unpriced else round(premium_income - premium_cost + unrealized_pnl, 2),
        }


hedge_agent = HedgeAgent()

__all__ = ["HedgeAgent", "hedge_agent"]
