"""
Hedge Agent: the direction of the options held, when to take it out, and what it costs.

Watches the LIVE portfolio greeks (aggregated delta/gamma/theta/vega across
all Alpaca positions — equities contribute delta=shares, options contribute
contracts x 100 x greeks from live snapshots) and:

  1. HEDGE BY BAND (plan SR3; Rust `risk::hedge_band`; Whalley & Wilmott 1997)
     Nothing while the net delta of an underlying is inside a band that the cost of a
     trade, the gamma of the position and the owner's risk aversion set; outside it, back
     to the edge of the band. Only names with options are hedged: a plain share holding is
     a position, not a mistake. DRY-RUN FIRST: confirm=True is required before any paper
     order is placed (T10 human-agent interaction). Hedges are limit orders: at the
     midpoint when long gamma, within 10 bp of the far side when short. The delta allows
     for the smile only on names where that has made hedges better (`trading/skew.py`).
     A floor under the whole book is worked out in `trading/protection.py`.

  2. OPTION P&L (income vs hedge cost)
     option_pnl() reports collected premium on short options, debit paid on
     long options, mark-to-market P&L, and the equity hedge-sleeve notional.

All methods are async-safe (they await the Alpaca coroutines). When the account
cannot be read they raise `BrokerUnavailable`: the loop records the step as failed
and the pages show the reason. Zero Greeks would say "no hedge needed" (plan OER1).
"""
from __future__ import annotations

import asyncio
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

def _is_option_symbol(symbol: str) -> bool:
    """OCC option symbols are 16+ chars (or contain '-' for some venues)."""
    stripped = str(symbol or "").upper().lstrip("$")
    return ("-" in symbol) or len(stripped) > 6


def _root(symbol: str) -> str:
    """Underlying of an OCC symbol: everything before the 15-character date, type and strike."""
    s = str(symbol).upper().lstrip("$").replace(" ", "")
    return s[:-15] if len(s) > 15 else s


def _expiry(symbol: str):
    s = str(symbol).replace(" ", "")
    return datetime.strptime(s[-15:-9], "%y%m%d").date()


def _known(x) -> float | None:
    return float(x) if x is not None else None


def _trading(name: str):
    """A module of the trading core, under either of its two names."""
    import importlib

    try:
        return importlib.import_module(f"agent.trading.{name}")
    except ModuleNotFoundError as e:
        if e.name not in ("agent", "agent.trading"):
            raise
        return importlib.import_module(f"trading.{name}")


def _engine():
    return _trading("quant").gateway


class HedgeAgent:
    """Portfolio-greek aggregation + dynamic delta hedge + tail sleeve + P&L."""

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
                if g.get("delta") is None:     # the hedge is unknown: no hedge order in this name
                    raise LookupError((snap or {}).get("problem") or "no quote")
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
                               "iv": snap.get("implied_volatility"), "problem": snap.get("problem")})
            except Exception as e:
                logger.warning(f"hedge_agent: snapshot failed for {symbol}: {e}")
                detail.append({"symbol": symbol, "cls": "option", "qty": qty, "underlying": _root(symbol),
                               "unit_delta": None, "delta": None, "gamma": None, "theta": None, "vega": None, "problem": str(e)})
        for k in agg:
            agg[k] = round(agg[k], 4)
        return {"greeks": agg, "positions": detail}

    # ── Regime band ────────────────────────────────────────────────────────

    async def regime(self) -> dict:
        try:
            return await current_regime()
        except Exception as e:
            logger.warning(f"hedge_agent: regime lookup failed: {e}")
            return {"regime": "Unknown", "confidence": 0.0}

    # ── What the band needs ────────────────────────────────────────────────

    def terms(self, names: list[str], spots: dict[str, float | None]) -> dict[str, Any]:
        """{equity, risk_aversion, rate, names: {name: {cost, volatility, skew}}}. What is missing stays None: then no hedge is proposed."""
        controls, costs, market, marks, pc, skew = (_trading(n) for n in ("controls", "costs", "market", "marks", "pricing_context", "skew"))
        db, now = _trading("db"), _trading("marks").clock.now()
        with db.connect() as conn:
            out: dict[str, Any] = {"equity": marks.net_worth(conn), "risk_aversion": float(controls.setting(conn, "hedge_risk_aversion")), "names": {}}
            skews = {n: skew.of(conn, n) for n in names}
        out["rate"] = pc.bill_rate(now)
        for n in names:
            vol = market.daily_vol(n, now)
            cost = costs.trade(n, spots[n], 1, "buy", vol=vol) if spots.get(n) else None
            out["names"][n] = {"cost": cost.per_side if cost else None, "volatility": vol * 252 ** 0.5 if vol else None, "skew": skews[n]}
        return out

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
        """Portfolio Greeks and the hedge of every name with options (plan SR3).

        Nothing is done while the delta lies inside a band that costs and gamma set (Whalley and Wilmott 1997, in the engine), and
        outside it only the way back to the band's edge is proposed. `hedges` lists every name; `proposal` is the entry for
        `underlying`, so a position in one name never proposes an order in another.
        """
        underlying = underlying.upper()
        pg = await self.portfolio_greeks()
        regime_state = await self.regime()
        names = sorted({p["underlying"] for p in pg["positions"] if p["cls"] == "option"})
        spots = {n: await self.spot(n) for n in {*names, underlying}}
        hedges, why = [], None
        try:
            terms = await asyncio.to_thread(self.terms, names, spots) if names else None
        except Exception as e:
            logger.warning(f"hedge_agent: no band: {type(e).__name__}: {e}")
            terms, why = None, f"the band is not known: {type(e).__name__}"
        for n in names:
            hedges.append(await asyncio.to_thread(self._hedge, n, [p for p in pg["positions"] if p["underlying"] == n], spots.get(n), terms, why))
        mine = next((h for h in hedges if h["symbol"] == underlying), None)
        proposals = [{"symbol": h["symbol"], "side": "buy" if h["trade"] > 0 else "sell", "qty": int(abs(h["trade"]))} for h in hedges if h["trade"]]
        return {
            "underlying": underlying,
            "regime": regime_state.get("regime", "Unknown"),
            "confidence": float(regime_state.get("confidence") or 0.0),
            "greeks": pg["greeks"],
            "positions": pg["positions"],
            "spot": spots[underlying],
            "hedge_shares": round(-mine["net_delta"], 2) if mine and mine["net_delta"] is not None else 0.0,
            "band_shares": round(mine["band"], 2) if mine and mine["band"] is not None else None,
            "hedges": hedges,
            "proposals": proposals,
            "needs_rebalance": bool(proposals),
            "reason": mine["reason"] if mine else f"no options on {underlying}",
            "proposal": next((p for p in proposals if p["symbol"] == underlying), None),
        }

    def _hedge(self, name: str, held: list[dict], spot: float | None, terms: dict | None, why: str | None) -> dict[str, Any]:
        from quant_engine import hedging

        out = {"symbol": name, "net_delta": None, "gamma": None, "spot": spot, "trade": 0.0, "band": None, "bands": None, "cost": None, "risk_removed": None, "skew": None, "reason": why or "", "inputs": None, "correction": None}
        if any(p["delta"] is None for p in held):
            return {**out, "reason": "the delta of a position is not known"}
        mine = (terms or {}).get("names", {}).get(name) or {}
        skew = mine.get("skew") or {"on": False}
        delta = 0.0
        for p in held:
            if p["cls"] == "option" and skew["on"] and spot and p["vega"] is not None:
                n = self._mult(p) * p["qty"]
                delta += n * hedging.skew_delta(p["unit_delta"], p["vega"] / n, skew["slope"] / spot)
            else:
                delta += p["delta"]
        out.update(net_delta=round(delta, 2), gamma=sum(p["gamma"] for p in held), skew=skew)
        if not terms or not spot or mine.get("cost") is None or not mine.get("volatility"):
            return {**out, "reason": why or "the price, the cost or the volatility of the share is not known: no band, no hedge"}
        days = [(_expiry(p["symbol"]) - datetime.now().date()).days for p in held if p["cls"] == "option"]
        years = max(min(days), 1) / 365
        contracts = sum(abs(p["qty"]) * MULT for p in held if p["cls"] == "option")
        out["inputs"] = {"volatility": mine["volatility"], "cost": mine["cost"], "years": years, "rate": terms["rate"], "exposure": contracts * spot / terms["equity"], "sold": 1.0 if out["gamma"] < 0 else 0.0}
        fix = out["correction"] = self._correction(name, out["inputs"])
        try:
            got = hedging.advise(name, delta, out["gamma"], spot, mine["cost"], mine["volatility"], years, terms["equity"], rate=terms["rate"],
                                 risk_aversion=terms["risk_aversion"], correction={k: fix[k] for k in ("width", "centre")} if fix and fix["by"] == "learned" else None)
        except ValueError as e:
            return {**out, "reason": str(e)}
        return {**out, **{k: got[k] for k in ("trade", "band", "bands", "cost", "risk_removed", "reason")}}

    def _correction(self, name: str, inputs: dict) -> dict | None:
        """What a learned rule changes about the band, once it has passed its gates (`trading/learned.py`). None is theory."""
        try:
            learned, db, market = (_trading(n) for n in ("learned", "db", "market"))
            with db.connect() as conn:
                return learned.correction(conn, name, inputs, market.today(learned.clock.now()))
        except Exception as e:
            logger.warning(f"hedge_agent: theory for {name}: {type(e).__name__}: {e}")
            return None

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
        return _engine().hedge(lines, spots, 1.0, index={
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
            res = await alpaca.place_order(pp["symbol"], pp["side"], float(pp["qty"]), "limit", price, thesis="hedge")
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
