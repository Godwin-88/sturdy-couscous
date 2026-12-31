"""Portfolio weights from past prices, honestly labelled (plan GOR2, AR1).

Markowitz (1952) mean-variance and equal risk contribution (Maillard, Roncalli &
Teiletche 2010; solved in Spinu's 2013 convex form). Returns are joined by calendar
date, so Bitcoin's weekends do not shift it against stocks; every asset must be priced
on each day used. Figures are yearly, at the observed number of shared days a year.

Past average returns are not a forecast, so every answer carries the same method's
result on the quarters that followed, beside equal weights. A solver that does not
converge is an error, never a set of weights.
"""

from __future__ import annotations

from typing import Dict, Mapping, Optional

import numpy as np
import pandas as pd
from scipy.optimize import minimize

MIN_DAYS = 250
QUARTER = 63
LABEL = "On past data, not a forecast."


class CannotSolve(ValueError):
    """No honest answer; the message says why."""


def join(closes: Mapping[str, pd.Series]) -> pd.DataFrame:
    """Daily returns on the dates when every asset has a price."""
    empty = sorted(t for t, s in closes.items() if s is None or not len(s))
    if empty:
        raise CannotSolve(f"no prices for {', '.join(empty)}")
    cols = {}
    for t, s in closes.items():
        s = pd.Series(np.asarray(s, dtype=float), index=[pd.Timestamp(x).date() for x in s.index])
        s = s[~s.index.duplicated(keep="last")].dropna()
        if (s <= 0).any() or not np.isfinite(s).all():
            raise CannotSolve(f"unusable price in {t}")
        cols[t] = s
    px = pd.concat(cols, axis=1, join="inner").sort_index()
    if len(px) <= MIN_DAYS:
        short = min(cols, key=lambda t: len(cols[t]))
        raise CannotSolve(f"only {max(len(px) - 1, 0)} shared daily returns, {MIN_DAYS} needed "
                          f"(shortest history: {short}, {len(cols[short])} prices)")
    return px.pct_change().iloc[1:]


def days_per_year(rets: pd.DataFrame) -> float:
    span = (rets.index[-1] - rets.index[0]).days / 365.25
    return (len(rets) - 1) / span


def check_cap(n: int, cap: float) -> None:
    if n * cap < 1 - 1e-12:
        raise CannotSolve(f"{n} assets at most {cap:.0%} each cannot reach 100%: the limit needs at least {1 / n:.0%}")


def _solve(fun, jac, n: int, cap: float, long_only: bool, extra=()) -> np.ndarray:
    res = minimize(fun, np.full(n, 1.0 / n), jac=jac, method="SLSQP",
                   bounds=[(0.0 if long_only else -cap, cap)] * n,
                   constraints=[{"type": "eq", "fun": lambda w: w.sum() - 1.0, "jac": lambda w: np.ones(n)}, *extra],
                   options={"maxiter": 1000, "ftol": 1e-12})
    if not res.success or not np.isfinite(res.x).all() or abs(res.x.sum() - 1) > 1e-6:
        raise CannotSolve(f"the solver did not finish: {res.message}")
    return res.x


def min_variance(cov: np.ndarray, cap: float, long_only: bool = True, target: Optional[tuple] = None) -> np.ndarray:
    """Least variance, optionally at a target return given as (means, return)."""
    k = 1.0 / np.trace(cov)  # scaled so that the solver's tolerance means the same for any units
    extra = [{"type": "eq", "fun": lambda w: w @ target[0] - target[1], "jac": lambda w: target[0]}] if target else []
    return _solve(lambda w: k * w @ cov @ w, lambda w: 2 * k * cov @ w, len(cov), cap, long_only, extra)


def max_sharpe(mean: np.ndarray, cov: np.ndarray, rf: float, cap: float, long_only: bool = True) -> np.ndarray:
    ex = mean - rf

    def f(w):
        return -(w @ ex) / np.sqrt(w @ cov @ w)

    def g(w):
        v = np.sqrt(w @ cov @ w)
        return -ex / v + (w @ ex) * (cov @ w) / v**3

    return _solve(f, g, len(cov), cap, long_only)


def equal_risk(cov: np.ndarray, cap: float) -> np.ndarray:
    """Every asset adds the same risk: minimise ½xᵀCx − mean(ln x), then scale to 1."""
    sd = np.sqrt(np.diag(cov))
    corr = cov / np.outer(sd, sd)
    n = len(cov)
    res = minimize(lambda x: 0.5 * x @ corr @ x - np.log(x).mean(), np.ones(n), jac=lambda x: corr @ x - 1 / (n * x),
                   method="L-BFGS-B", bounds=[(1e-9, None)] * n, options={"maxiter": 1000, "ftol": 1e-15, "gtol": 1e-10})
    w = res.x / sd
    w = w / w.sum()
    share = w * (cov @ w) / (w @ cov @ w)
    if not np.isfinite(w).all() or np.abs(share - 1 / n).max() > 1e-4:
        raise CannotSolve(f"the solver did not finish: {res.message}")
    if w.max() > cap + 1e-9:
        raise CannotSolve(f"equal risk needs {w.max():.0%} in one asset: raise the limit above {cap:.0%}")
    return w


def weights(rets: np.ndarray, per_year: float, method: str, cap: float, long_only: bool, rf: float,
            target: Optional[float] = None) -> np.ndarray:
    mean, cov = rets.mean(0) * per_year, np.cov(rets.T) * per_year
    if method == "risk_parity":
        return equal_risk(cov, cap)
    if target is not None:
        order = np.sort(mean)[::-1]
        best = _reach(order, cap, long_only)
        if target > best + 1e-9:
            raise CannotSolve(f"no portfolio within the limits returned {target:.1%} a year; the most is {best:.1%}")
        return min_variance(cov, cap, long_only, (mean, target))
    return max_sharpe(mean, cov, rf, cap, long_only)


def _reach(order: np.ndarray, cap: float, long_only: bool) -> float:
    """Largest return with weights summing to 1: fill the best assets to their limit."""
    low = 0.0 if long_only else -cap
    left, total = 1.0 - low * len(order), low * order.sum()
    for m in order:
        x = min(left, cap - low)
        total, left = total + x * m, left - x
    return float(total)


def _figures(daily: np.ndarray, per_year: float, rf: float) -> Dict[str, float]:
    mean, vol = float(daily.mean() * per_year), float(daily.std(ddof=1) * per_year**0.5)
    return {"return": mean, "volatility": vol, "sharpe_ratio": (mean - rf) / vol if vol > 0 else 0.0}


def on_later_data(rets: np.ndarray, per_year: float, method: str, cap: float, long_only: bool, rf: float,
                  target: Optional[float]) -> Optional[dict]:
    """Weights fitted on everything before each quarter, held through it, beside equal weights."""
    mine, equal, failed = [], [], 0
    for a in range(MIN_DAYS, len(rets) - QUARTER + 1, QUARTER):
        block = rets[a:a + QUARTER]
        try:
            w = weights(rets[:a], per_year, method, cap, long_only, rf, target)
        except CannotSolve:
            failed += 1
            continue
        mine.append(block @ w)
        equal.append(block.mean(1))
    if not mine:
        return None
    return {"quarters": len(mine), "quarters_without_answer": failed,
            "method": _figures(np.concatenate(mine), per_year, rf),
            "equal_weight": _figures(np.concatenate(equal), per_year, rf)}


def optimise(closes: Mapping[str, pd.Series], method: str = "mvo", cap: float = 0.25, long_only: bool = True,
             rf: float = 0.05, target: Optional[float] = None) -> dict:
    if method not in ("mvo", "risk_parity"):
        raise CannotSolve(f"unknown method {method!r}: use mvo or risk_parity")
    names = list(closes)
    n = len(names)
    if n < 2:
        raise CannotSolve("at least 2 different assets are needed")
    check_cap(n, cap)
    frame = join(closes)
    rets, per_year = frame.values, days_per_year(frame)
    mean, cov = rets.mean(0) * per_year, np.cov(rets.T) * per_year

    def stats(w: np.ndarray) -> dict:
        r, v = float(w @ mean), float(np.sqrt(w @ cov @ w))
        return {"expected_return": r, "expected_volatility": v, "sharpe_ratio": (r - rf) / v}

    w = weights(rets, per_year, method, cap, long_only, rf, target)
    sd = np.sqrt(np.diag(cov))
    table = lambda m: {a: {b: float(m[i, j]) for j, b in enumerate(names)} for i, a in enumerate(names)}
    out = {
        "method": method, "tickers": names, "label": LABEL,
        "shared_days": len(frame), "days_per_year": round(per_year, 1),
        "from": frame.index[0].isoformat(), "to": frame.index[-1].isoformat(),
        "optimal_weights": dict(zip(names, map(float, w))),
        "optimal_portfolio": stats(w), "equal_weight_portfolio": stats(np.full(n, 1 / n)),
        "risk_contributions": dict(zip(names, map(float, w * (cov @ w) / (w @ cov @ w)))),
        "later_data": on_later_data(rets, per_year, method, cap, long_only, rf, target),
        "covariance_matrix": table(cov), "correlation_matrix": table(cov / np.outer(sd, sd)),
    }
    if method == "mvo":
        mv = min_variance(cov, cap, long_only)
        out["min_variance_portfolio"] = {"weights": dict(zip(names, map(float, mv))), **stats(mv)}
        lo, hi = float(mv @ mean), _reach(np.sort(mean)[::-1], cap, long_only)
        # Just inside the ends: at the very top the limits leave a single point.
        out["efficient_frontier"] = [
            {"return": round(t, 4), "volatility": round(stats(min_variance(cov, cap, long_only, (mean, t)))
                                                        ["expected_volatility"], 4)}
            for t in np.linspace(lo, lo + (hi - lo) * 0.999, 20)]
    return out
