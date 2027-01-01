"""What an option structure is worth to us, after costs and doubt (plan BR8, GR6, GOR3).

    edge = e^(−rT)·E[payoff under our view] − price − costs,  and it must exceed what two models disagree about.

Our view is the volatility we forecast up to the expiry and, where the combined forecast of the agents is proven, its chance of a
rise. That chance gives one market price of risk λ = (μ − r)/σ for the name (Baxter & Rennie § 4.4), and λ prices every option on
it. The chance speaks of the next few sessions only, so the extra drift stops there.

The value is the market's own price plus the difference between Black and Scholes at our volatility and drift and at the option's
implied volatility. With λ = 0 and our volatility equal to the implied one, every structure is worth exactly its price.

The difference between models is that between the surface and a model with jumps fitted to the same surface: a smooth curve and a
crash explain the same quotes and still price this structure differently. All numbers are the engine's."""

from __future__ import annotations

import math
from datetime import date
from statistics import NormalDist
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

from . import pricing_context as pc
from . import vol
from ._compat import agent_module
from .quant import options

MULT = 100
SCENARIOS, WORST = 1000, 1 / 500          # quantiles of the price at expiry, and the chance given to the worst loss of all
KELLY = 0.5
ODD = 1.0                                 # a market price of risk above this is more likely a mistake than a find
_fits: Dict[str, Tuple[float, Any]] = {}


def view(conn, underlying: str) -> Optional[Dict[str, float]]:
    """{up, days}: the chance of a rise from the newest combined forecast, or None while no source is proven."""
    cfg = agent_module("agency.config")
    with conn.cursor() as cur:
        cur.execute("""SELECT score, win_prob FROM signal_outcomes WHERE source = 'ensemble' AND ticker = %s AND win_prob IS NOT NULL
                       AND created_at > to_timestamp(%s) - INTERVAL '1 day' ORDER BY created_at DESC LIMIT 1""", (underlying, pc.clock.now()))
        row = cur.fetchone()
    return {"up": float(row[1]) if row[0] > 0 else 1 - float(row[1]), "days": cfg.HORIZON_DAYS} if row and row[0] else None


def sessions_to(expiry: date, now: float) -> int:
    s = agent_module("agency.sessions")
    return max(s.number(expiry) - s.number(pc.today(now)), 1)


def drift(up: float, days: int, sigma: float, rate: float) -> Tuple[float, float]:
    """(extra log return over the life of the view, λ a year) of a chance of a rise."""
    mu, price_of_risk = options.view_price_of_risk(up, days / vol.YEAR, sigma, rate, 0.0)
    return (mu - rate) * days / vol.YEAR, price_of_risk


def models(s: Mapping[str, Any], forwards: Sequence[Tuple[float, float]]) -> List[float]:
    """Jump model less surface, as a part of the forward, undiscounted, at each (ln(K/F), years) of a stored surface."""
    key = repr(sorted((e["expiry"], e["tau"]) for e in s["expiries"])) + repr(s["spot"])
    if key not in _fits:
        smiles = []
        for e in s["expiries"]:
            width = (vol.engine.at(s["surface"], [(0.0, e["tau"])])[0] or 0.2) * math.sqrt(e["tau"])
            asked = [(i * width / 4, e["tau"]) for i in range(-8, 7)]
            smiles.append({"tau": e["tau"], "points": [(k, v) for (k, _), v in zip(asked, vol.engine.at(s["surface"], asked)) if v]})
        got = options.svj_fit(smiles)
        for old in list(_fits)[:-20]:
            del _fits[old]
        _fits[key] = (got["error"], got["model"])
    error, model = _fits[key]
    if error > 0.02:
        raise vol.NoVolatility(f"the jump model misses the quotes by {100 * error:.1f} volatility points")
    out = []
    for (k, t), v in zip(forwards, vol.engine.at(s["surface"], list(forwards))):
        if not v:
            raise vol.NoVolatility("the surface does not reach this strike or day")
        out.append(options.svj_call(1.0, math.exp(k), t, 0.0, 0.0, **model) - options.view_worth("call", 1.0, math.exp(k), t, 0.0, 0.0, v, 0.0))
    return out


def value(legs: Sequence[Tuple[str, int, Mapping[str, Any]]], now: float, sigma: float, cost: float, *, opinion: Optional[Mapping[str, float]] = None,
          s: Optional[Mapping[str, Any]] = None, shares: float = 0.0, risk: Optional[float] = None, nav: Optional[float] = None) -> Dict[str, Any]:
    """Edge in $ of one set. `legs`: (symbol, signed contracts, its tested quote), all of one expiry; `sigma` our volatility a year to
    that expiry; `cost` in and out; `risk` the most one set can lose. `contracts`: sets to hold by GOR3."""
    parsed = [(pc.parse(x), q, r) for x, q, r in legs]
    expiry, spot = parsed[0][0].expiry, float(parsed[0][2]["spot"])
    if {o.expiry for o, _, _ in parsed} != {expiry}:
        raise ValueError("legs with different expiries have no single payoff")
    t, rate = pc.years(expiry, now), parsed[0][2]["pricing"]["rate"]
    # Cash dividends leave the price before expiry (Hull § 15.12): the part that remains is what moves.
    clean = spot - sum(d * math.exp(-rate * at) for at, d in parsed[0][2]["pricing"]["dividends"])
    extra, lam = drift(opinion["up"], int(opinion["days"]), sigma, rate) if opinion else (0.0, 0.0)
    extra = extra * min(1.0, sessions_to(expiry, now) / opinion["days"]) if opinion else 0.0
    worth = lambda o, v, x: options.view_worth(o.right, clean, o.strike, t, rate, 0.0, v, x / (v * t))      # noqa: E731
    direction = volatility = 0.0
    for o, q, r in parsed:
        plain, ours, both = worth(o, float(r["implied_volatility"]), 0.0), worth(o, sigma, 0.0), worth(o, sigma, extra)
        volatility += q * MULT * (ours - plain)
        direction += q * MULT * (both - ours)
    direction += shares * clean * math.expm1(extra)
    forward = clean * math.exp(rate * t)
    doubt, why = None, None
    try:
        if s is None:
            raise vol.NoVolatility("no volatility surface to compare models on")
        apart = models(s, [(math.log(o.strike / forward), t) for o, _, _ in parsed])
        doubt = abs(sum(q * MULT * a for (_, q, _), a in zip(parsed, apart))) * forward * math.exp(-rate * t)
    except (ValueError, LookupError) as exc:
        why = f"how far two models disagree is not known: {exc}"
    before = direction + volatility
    out = {"before_costs": before, "from_direction": direction, "from_volatility": volatility, "cost": cost, "models": doubt, "edge": before - cost,
           "price_of_risk": lam, "odd": abs(lam) > ODD, "sigma": sigma, "contracts": None, "fraction": None}
    if why is None and before - cost <= doubt:
        why = (f"it is worth ${before:,.0f} more than its price, and costs ${cost:,.0f}" if before > 0 else f"at our forecast it is worth ${-before:,.0f} less than its price") + \
              (f" and two models differ by ${doubt:,.0f}" if before > cost else "")
    if why is None and out["odd"]:
        why = f"the forecast implies a yearly ratio of {lam:.1f}, which is more likely a mistake than a find"
    out["why_not"] = why
    if why is None and risk and risk > 0 and nav and nav > 0:
        out["fraction"] = stake(parsed, forward * math.exp(extra), sigma * math.sqrt(t), shares, spot, cost, risk)
        out["contracts"] = int(out["fraction"] * nav / risk + 1e-9)
    return out


def stake(parsed, forward: float, sd: float, shares: float, spot: float, cost: float, risk: float) -> float:
    """Part of the account to put at risk: half of what maximises the expected growth over the price at expiry, with the worst loss
    added at a chance of 1/500 (Kelly 1956; Thorp 2006 § 7)."""
    from quant_engine import portfolio

    z, rows = NormalDist(), []
    paid = sum(q * MULT * (r["bid"] + r["ask"]) / 2 for _, q, r in parsed) + cost
    for j in range(SCENARIOS):
        x = forward * math.exp(-sd * sd / 2 + sd * z.inv_cdf((j + 0.5) / SCENARIOS))
        end = sum(q * MULT * max(x - o.strike if o.right == "call" else o.strike - x, 0.0) for o, q, _ in parsed)
        rows.append([max((end + shares * (x - spot) - paid) / risk, -1.0)])
    got = portfolio.growth([*rows, [-1.0]], [*[(1 - WORST) / SCENARIOS] * SCENARIOS, WORST], [1.0], kelly=KELLY)
    return float(got["weights"][0])


__all__ = ["drift", "models", "stake", "value", "view"]
