"""Cautious values where nobody quotes (plan TFR7, GR8). For held positions only, on the Risk page; never a signal, never a mark.

A far put without a usable quote is valued from the last three quoted strikes of its expiry by the power law of the tail (Taleb,
Statistical Consequences of Fat Tails ch. 27). For a put that was sold the higher of this and the model at the last quoted
volatility counts. With the credit spread of the company, a put is worth at least what its failure would pay (Gatheral ch. 6)."""

from __future__ import annotations

from typing import Any, Dict, List, Mapping, Optional

from . import pricing_context as pc
from .quant import options


def value(symbol: str, sold: bool, chain: List[Mapping[str, Any]], now: float) -> Dict[str, Any]:
    """{price, alpha, from, edge} of one unquoted put, $ a share. `chain`: tested rows of its expiry."""
    from quant_engine import hedging

    o = pc.parse(symbol)
    if o is None or o.right != "put":
        raise ValueError("only puts below the last quoted strike are valued this way")
    good = sorted((float(r["strike_price"]), r) for r in chain
                  if str(getattr(r["contract_type"], "value", r["contract_type"])) == "put" and not r.get("problem") and r.get("bid") and r.get("ask") and r.get("implied_volatility") and r.get("pricing"))
    spot = float(good[0][1]["spot"]) if good else 0.0
    good = [(k, r) for k, r in good if k < spot]
    if len(good) < 3:
        raise ValueError("three quoted strikes below the price are needed")
    last = good[:3]
    if not o.strike < last[0][0]:
        raise ValueError("it is not below the last quoted strike")
    mid = lambda r: (float(r["bid"]) + float(r["ask"])) / 2      # noqa: E731
    f = hedging.tail_fit(spot, [(k, mid(r)) for k, r in last])
    tail = mid(last[0][1]) * hedging.tail_ratio(spot, last[0][0], o.strike, f["alpha"])
    g = options.greeks([pc.contract(symbol, spot, float(last[0][1]["implied_volatility"]), last[0][1]["pricing"], now)])[0]
    model = g["price"] if g else None
    price = max(tail, model or 0.0) if sold else tail
    return {"price": price, "tail": tail, "model": model, "alpha": f["alpha"], "from": last[0][0], "edge": f["at_the_edge"]}


def held(symbol: str, sold: bool, now: float) -> Dict[str, Any]:
    """The same with the chain of its expiry from the broker. ValueError with the reason when it cannot be done."""
    from ._compat import agent_module

    o = pc.parse(symbol)
    if o is None or o.right != "put":
        raise ValueError("only puts below the last quoted strike are valued this way")
    try:
        rows = agent_module("options_market").options_provider.get_chain(o.underlying, o.expiry.isoformat(), "put", strike_gte=o.strike)
    except Exception as exc:
        raise ValueError(f"the chain could not be read ({type(exc).__name__})") from exc
    return value(symbol, sold, rows, now)


def default_floor(price: float, strike: float, rate: float, years: float, spread: Optional[float]) -> Dict[str, Any]:
    """Is a put of one company dear enough for the chance that the company fails? Only with its credit spread."""
    from quant_engine import hedging

    if spread is None:
        return {"checked": False, "says": "not checked: the credit spread of the company is not known"}
    least = hedging.ruin_floor(strike, rate, years, spread)
    return {"checked": True, "floor": least, "holds": price >= least,
            "says": f"worth at least ${least:.2f} if the company can fail" + ("" if price >= least else f", and it costs ${price:.2f}: the spread or the quote is wrong")}


__all__ = ["default_floor", "held", "value"]
