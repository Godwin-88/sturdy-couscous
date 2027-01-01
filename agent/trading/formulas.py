"""The knowledge graph's formulas, worked out by the engine (plan GDR1).

A formula node is computable when it names a rule or an engine function. `rule` is text of the engine's small language
(named inputs, `lag(name, n)`, + − × ÷, brackets; `quant_engine.formula`), never executed. `engine_function` is a name of
FUNCTIONS below. Either way the node carries its units, a source, and one worked example (`test_inputs` as JSON,
`test_value`, `test_within`): a formula that does not give its own example is not used. The written `expression` is for
reading. A formula speaks about a direction only when it says so (`speaks`), and then it is a source like any other:
weight 0 until its record shows skill.
"""

from __future__ import annotations

import json
import math
import re
from datetime import date
from typing import Any, Callable, Dict, Iterable, List, Mapping, Optional

import numpy as np
import pandas as pd

Inputs = Mapping[str, Any]
SILENT_SESSIONS = 5


class NotComputable(ValueError):
    """The text says what is missing."""


def _greek(which: str, scale: float = 1.0) -> Callable[[Inputs], float]:
    def work(x: Inputs) -> float:
        from .quant import options
        c = options.Contract(x["spot"], x["strike"], x["years"], x["rate"], str(x.get("right", "call")), x["volatility"], x.get("dividend_yield", 0.0), (), False)
        return float(options.greeks([c])[0][which]) * scale
    return work


def _worth(x: Inputs) -> float:
    from .quant import options
    return options.view_worth(str(x.get("right", "call")), x["spot"], x["strike"], x["years"], x["rate"], x.get("dividend_yield", 0.0), x["volatility"], x.get("price_of_risk", 0.0))


def _line(i: int) -> Callable[[Inputs], float]:
    def work(x: Inputs) -> float:
        from .quant import alpha
        return float(alpha.fit([[1.0, v] for v in x["factor"]], x["returns"])[i])
    return work


def _alike(x: Inputs) -> float:
    from .quant import alpha
    return alpha.mean_correlation(x["returns"])


def _absorbed(x: Inputs) -> float:
    from .quant import portfolio
    v = portfolio.components(x["returns"])["variances"]
    return sum(v[:int(x["first"])]) / sum(v)


def _shortfall(x: Inputs) -> float:
    from quant_engine.risk import var
    return float(var.var_historical(np.asarray(x["returns"], float), alpha=1 - x["confidence"]).es)


def _trade_cost(x: Inputs) -> float:
    from .quant import gateway
    c = gateway.transaction_cost(x["price"], x["quantity"], side="buy", daily_vol=x["volatility_day"], adv=x["volume_day"], fee_bps=x["fee_bps"], default_half_spread_bps=x["half_spread_bps"])
    return float(c.half_spread + c.impact + c.fees)


def _band(x: Inputs) -> float:
    from quant_engine import learning
    return float(learning.hedge_band(x["S"], x["gamma"], x["cost"], x["risk_aversion"], x["r"], x["T"]))


FUNCTIONS: Dict[str, Callable[[Inputs], float]] = {
    "option_price": _greek("price"), "option_delta": _greek("delta"), "option_gamma": _greek("gamma"), "option_theta_year": _greek("theta", 365.0), "option_vega_unit": _greek("vega", 100.0),
    "option_worth": _worth, "factor_beta": _line(1), "factor_alpha": _line(0), "mean_correlation": _alike, "absorption_ratio": _absorbed, "expected_shortfall": _shortfall, "trade_cost": _trade_cost, "hedge_band": _band,
}


def value(f: Mapping[str, Any], inputs: Inputs) -> float:
    """The formula's number for these inputs; NotComputable says why there is none."""
    try:
        if f.get("rule"):
            from .quant import alpha
            out = alpha.formula_value(f["rule"], {k: v if isinstance(v, (list, tuple)) else [v] for k, v in inputs.items()})
        elif f.get("engine_function") in FUNCTIONS:
            out = FUNCTIONS[f["engine_function"]](inputs)
        else:
            raise NotComputable(f"unknown engine function {f['engine_function']!r}" if f.get("engine_function") else "it is written for reading only")
    except NotComputable:
        raise
    except (ValueError, KeyError, TypeError) as exc:
        raise NotComputable(f"{exc} is missing" if isinstance(exc, KeyError) else str(exc)) from exc
    if not math.isfinite(out):
        raise NotComputable("the result is not a number")
    return float(out)


_checked: Dict[tuple, Optional[str]] = {}


def fault(f: Mapping[str, Any]) -> Optional[str]:
    """Why this formula may not be used, or None: it must name what works it out and give its own worked example."""
    key = tuple(str(f.get(k)) for k in ("rule", "engine_function", "test_inputs", "test_value", "test_within"))
    if key not in _checked:
        try:
            if f.get("test_inputs") is None or f.get("test_value") is None:
                raise NotComputable("it has no worked example" if f.get("rule") or f.get("engine_function") else "it is written for reading only")
            got, want = value(f, json.loads(f["test_inputs"])), float(f["test_value"])
            _checked[key] = None if abs(got - want) <= float(f.get("test_within") or 1e-9) else f"its worked example says {want:g}, the engine {got:g}"
        except (NotComputable, json.JSONDecodeError) as exc:
            _checked[key] = str(exc)
    return _checked[key]


# ── what a rule on a price may ask for ───────────────────────────────────────
_NAMED = re.compile(r"(mean|deviation|volatility)_(\d{1,3})")


def series(name: str, bars: pd.DataFrame) -> List[float]:
    """An input by its name, oldest first: price, high, low, volume, and over n sessions mean_n and deviation_n of the price and
    volatility_n (annual, of daily log moves)."""
    if name in ("price", "high", "low", "volume"):
        return bars[{"price": "Close", "high": "High", "low": "Low", "volume": "Volume"}[name]].astype(float).tolist()
    m = _NAMED.fullmatch(name)
    if not m or int(m[2]) < 2:
        raise NotComputable(f"there is no input named {name}")
    n, close = int(m[2]), bars["Close"].astype(float)
    got = close.rolling(n).mean() if m[1] == "mean" else close.rolling(n).std() if m[1] == "deviation" else np.log(close).diff().rolling(n).std() * math.sqrt(252)
    got = got.dropna()
    if got.empty:
        raise NotComputable(f"{len(close)} days of prices; {name} needs {n}")
    return got.tolist()


def score(f: Mapping[str, Any], bars: pd.DataFrame) -> float:
    """What a speaking formula says of one instrument, from −1 to 1: its value over the value that counts as full."""
    from .quant import alpha
    try:
        asked = alpha.formula_inputs(f["rule"])
    except ValueError as exc:
        raise NotComputable(str(exc)) from exc
    return float(np.clip(value(f, {k: series(k, bars) for k in asked}) / float(f.get("full_score") or 1.0), -1.0, 1.0))


# ── a formula that is active and silent ──────────────────────────────────────
def note(conn, session: date, said: Mapping[str, Optional[str]], now: float) -> None:
    """Which active formulas spoke in this session (None) and which did not, with the reason. Five silent sessions in a row open
    a case: silence of a source is a fault, not an opinion."""
    from . import cases
    with conn.cursor() as cur:
        for f, why in sorted(said.items()):
            cur.execute("""INSERT INTO formula_days (formula, session, spoke, why) VALUES (%s, %s, %s, %s)
                           ON CONFLICT (formula, session) DO UPDATE SET spoke = formula_days.spoke OR EXCLUDED.spoke, why = CASE WHEN formula_days.spoke OR EXCLUDED.spoke THEN NULL ELSE EXCLUDED.why END""",
                        (f, session, why is None, why))
            cur.execute("SELECT spoke, why, session FROM formula_days WHERE formula = %s ORDER BY session DESC LIMIT %s", (f, SILENT_SESSIONS))
            last = cur.fetchall()
            if len(last) == SILENT_SESSIONS and not any(r[0] for r in last):
                cases.note(conn, "silent formula", f"The graph's formula {f} is active and has said nothing for {SILENT_SESSIONS} sessions: {last[0][1]}", "/research/graph", now,
                           key=f, evidence={"since": last[-1][2].isoformat(), "why": last[0][1]})


def census(formulas: Iterable[Mapping[str, Any]]) -> Dict[str, Any]:
    """How many of the graph's formulas the engine works out, which speak, and why each of the others does not."""
    why = {f["id"]: fault(f) for f in formulas}
    return {"formulas": len(why), "computable": sorted(k for k, v in why.items() if v is None), "not": {k: v for k, v in sorted(why.items()) if v is not None}}
