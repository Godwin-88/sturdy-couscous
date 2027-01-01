"""One option position, before it is ordered: what it costs, can win and can lose (plan HR2, SR4).

For the Options page, the chat agent and the order preview. Every number comes from the Rust engine, priced
with the same rate, dividends and volatility as the gate (`pricing_context`). Entry is counted as it would
fill now: bought at the ask, sold at the bid, fee included, so profit is after the cost of getting in.
"""

from __future__ import annotations

import math
from dataclasses import replace
from typing import Any, Dict, List, Mapping, Optional, Sequence

from . import costs, far, pricing_context as pc
from .quant import gateway, options

MULT = 100
POINTS = 81
GREEKS = ("delta", "gamma", "theta", "vega", "rho")


def _entry(row: Mapping[str, Any], sign: int) -> float:
    """Price per share as it would fill now, fee included."""
    return row["ask"] + costs.OPTION_FEE / MULT if sign > 0 else row["bid"] - costs.OPTION_FEE / MULT


def usable(row: Optional[Mapping[str, Any]]) -> Optional[str]:
    """Why an option cannot be weighed, or None."""
    if not row:
        return "it is not in the chain"
    if row.get("problem"):
        return str(row["problem"])
    if not (row.get("implied_volatility") and row.get("greeks") and row.get("pricing") and row.get("spot")):
        return "it has no usable quote on both sides"
    return None


def round_trip(row: Mapping[str, Any], sign: int) -> Dict[str, float]:
    """Cost of one contract, in and out again."""
    return costs.option(float(row["bid"]), float(row["ask"]), row["greeks"], float(row["implied_volatility"]), sold=sign < 0)


def position(legs: Sequence[Mapping[str, Any]], rows: Mapping[str, Mapping[str, Any]], now: float, credit_spread: Optional[float] = None) -> Dict[str, Any]:
    """`legs`: {symbol, quantity} with quantity below 0 for sold contracts. `credit_spread` of the company's bonds, a year: its puts are
    then tested against the chance that it fails (plan GR8); without it they are "not checked". ValueError with the reason when it cannot be priced."""
    if not legs:
        raise ValueError("choose at least one contract")
    got = []
    for l in legs:
        o, q, row = pc.parse(l["symbol"]), int(l["quantity"]), rows.get(str(l["symbol"]).upper())
        if o is None or q == 0:
            raise ValueError(f"{l['symbol']} is not an option order")
        if why := usable(row):
            raise ValueError(f"{l['symbol']}: {why}")
        got.append((o, q, row))
    if len({o.underlying for o, _, _ in got}) > 1:
        raise ValueError("all contracts must be on the same underlying")
    spot = float(got[0][2]["spot"])
    first = min(o.expiry for o, _, _ in got)
    tau = pc.years(first, now)
    entry = [(_entry(row, q)) for _, q, row in got]

    try:
        b = gateway.payoff_bounds([{"strike": o.strike, "is_call": o.right == "call", "quantity": float(q), "multiplier": MULT, "price": p,
                                    "expiry": o.expiry.isoformat()} for (o, q, _), p in zip(got, entry)], spot)
        at_expiry = {"max_profit": b["max_profit"], "max_loss": b["max_loss"], "stress_loss": b["stress_loss"], "break_evens": b["break_evens"], "note": None}
    except ValueError as exc:      # legs with different expiries have no single result
        at_expiry = {"max_profit": None, "max_loss": None, "stress_loss": None, "break_evens": [], "note": str(exc)}

    # three standard deviations each side, and every strike
    width = 3 * max(float(r["implied_volatility"]) for _, _, r in got) * math.sqrt(tau)
    lo = min(spot * math.exp(-width), *(o.strike * 0.97 for o, _, _ in got))
    hi = max(spot * math.exp(width), *(o.strike * 1.03 for o, _, _ in got))
    spots = sorted({lo + (hi - lo) * i / (POINTS - 1) for i in range(POINTS)} | {o.strike for o, _, _ in got} | {spot})
    left = max((first - pc.today(now)).days, 1)
    days = sorted({0, left // 2, left})
    grid = options.profit_grid([(pc.contract(o.symbol, spot, float(r["implied_volatility"]), r["pricing"], now), float(q * MULT), p)
                                for (o, q, r), p in zip(got, entry)], spots, [float(d) for d in days])

    # Today's Greeks if the underlying moved to each price.
    each = options.greeks([replace(pc.contract(o.symbol, spot, float(r["implied_volatility"]), r["pricing"], now), spot=x) for o, _, r in got for x in spots])
    by_price = {g: [None if None in row else sum(q * MULT * row[i][g] for i, (_, q, _) in enumerate(got))
                    for row in zip(*(each[i * len(spots):(i + 1) * len(spots)] for i in range(len(got))))] for g in GREEKS[:4]}

    trips = [round_trip(r, q) for _, q, r in got]
    mid = sum(q * MULT * (r["bid"] + r["ask"]) / 2 for _, q, r in got)
    cash = -sum(q * MULT * p for (_, q, _), p in zip(got, entry))
    greeks = {g: sum(q * MULT * float(r["greeks"][g]) for _, q, r in got) for g in GREEKS}
    warnings: List[str] = []
    for o, q, _ in got:
        if q < 0 and (d := pc.assignment(o.symbol, spot, now)):
            warnings.append(f"{o.symbol} may be exercised against you before its dividend on {d.ex_date.isoformat()}"
                            f"{'' if d.announced else ' (expected, not announced)'}")
    default = [{"symbol": o.symbol, **far.default_floor((r["bid"] + r["ask"]) / 2, o.strike, r["pricing"]["rate"], pc.years(o.expiry, now), credit_spread)} for o, _, r in got if o.right == "put"]
    return {
        "default": default,
        "underlying": got[0][0].underlying, "spot": spot, "first_expiry": first.isoformat(),
        "legs": [{"symbol": o.symbol, "expiry": o.expiry.isoformat(), "strike": o.strike, "right": o.right, "quantity": q, "bid": r["bid"], "ask": r["ask"],
                  "iv": r["implied_volatility"], "round_trip": abs(q) * t["round_trip_usd"], "points": t["total_points"],
                  "quoted_at": r.get("quoted_at")} for (o, q, r), t in zip(got, trips)],
        "cash_now": cash, "value": mid, "round_trip": sum(abs(q) * t["round_trip_usd"] for (_, q, _), t in zip(got, trips)),
        "greeks": greeks, **at_expiry, "warnings": warnings,
        "chart": {"spots": spots, "lines": [{"days": d, "profit": g} for d, g in zip(days, grid)], "greeks": by_price},
    }


__all__ = ["position", "round_trip", "usable"]
