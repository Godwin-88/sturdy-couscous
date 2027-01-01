"""What a floor under the book costs (plan HR10; Hull 16.1): index puts for the part of the book that moves with the market.

    contracts = β·V / (100·S₀),  strike = the index level at which the CAPM brings the book to its floor.

β·V is the dollar amount of the market that the holdings move like (`causes`). What is special to each name is not insured. The
floor holds at expiry; before it the puts can be worth less. Nothing is ordered from here: the legs can be opened in the builder."""

from __future__ import annotations

import math
from datetime import date, timedelta
from typing import Any, Dict, Optional

from common import clock

from . import causes, costs, market, prices, pricing_context as pc
from ._compat import agent_module

MULT = 100


def plan(worth: float, beta_dollars: float, index: float, floor: float, years: float, rate: float, index_yield: float) -> Dict[str, Any]:
    """Strike and number of puts for a floor as a part of `worth`. The book is assumed to pay the yield of the index."""
    from quant_engine import hedging

    return hedging.insurance(worth, beta_dollars / worth, index, floor * worth, years, math.expm1(rate * years) / years, index_yield, index_yield, MULT)


def view(floor: float, months: float, now: Optional[float] = None) -> Dict[str, Any]:
    now = clock.now() if now is None else now
    if not (0.5 <= floor < 1 and 0.5 <= months <= 24):
        raise ValueError("a floor from 50% to below 100% and 0.5 to 24 months are needed")
    book = causes.view(now)
    worth, risk = book["worth"], book["risk"]
    if book["why"] or not worth or risk is None:
        return {"why": book["why"] or ("the net worth is not known" if not worth else "nothing is held: there is nothing to protect")}
    dollars = risk["beta"] * risk["gross"]
    out: Dict[str, Any] = {"worth": worth, "floor": floor, "moves_like": dollars, "index": market.MARKET, "why": None, "strike": None, "contracts": None, "cost": None, "quote": None}
    if dollars <= 0:
        return {**out, "why": "the book does not fall with the market: puts on the index would not protect it"}
    provider, day = agent_module("options_market").options_provider, pc.today(now)
    listed = sorted(date.fromisoformat(e) for e in provider.get_expirations(market.MARKET))
    later = [e for e in listed if e > day + timedelta(days=7)]
    if not later:
        return {**out, "why": f"no options on {market.MARKET} could be read"}
    expiry = min(later, key=lambda e: abs((e - day).days - months * 365 / 12))
    years, spot = pc.years(expiry, now), provider._spot(market.MARKET)
    if not spot:
        return {**out, "why": f"no price of {market.MARKET}"}
    paid = sum(v for _, k, v in prices.actions([market.MARKET], day - timedelta(days=365), day).get(market.MARKET, []) if k == "dividend")
    got = plan(worth, dollars, spot, floor, years, pc.rate(expiry, now), paid / spot)
    n = math.ceil(got["contracts"] - 1e-9)
    out.update(expiry=expiry.isoformat(), years=years, spot=spot, strike=got["strike"], contracts=n, exact=got["contracts"])
    rows = provider.get_chain(market.MARKET, expiry.isoformat(), strike_gte=round(got["strike"] * 0.97, 2), strike_lte=round(got["strike"] * 1.03, 2))
    puts = [r for r in rows if str(getattr(r["contract_type"], "value", r["contract_type"])) == "put" and r.get("ask") and not r.get("problem")]
    # The next listed strike at or above the one needed: below it the floor would not hold.
    above = sorted((float(r["strike_price"]), r["symbol"], float(r["ask"])) for r in puts if float(r["strike_price"]) >= got["strike"])
    if not above:
        return {**out, "why": "no usable quote at this strike: its cost is not known now"}
    strike, symbol, ask = above[0]
    cost = n * (MULT * ask + costs.OPTION_FEE)
    return {**out, "quote": {"symbol": symbol, "strike": strike, "ask": ask}, "cost": cost, "cost_year": cost / worth / years}


__all__ = ["plan", "view"]
