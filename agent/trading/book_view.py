"""The book and its risk, as the gate sees them (plan HR2, TDR4, EP-32: show risk where decisions are made).

For the Holdings and Risk pages. Only our own books are read, never a mix of them with a broker's account, so
a share of the account and a loss limit rest on the same net worth. Every number comes from the Rust engine
with the gate's inputs: quotes, rate and dividends (`pricing_context`), price history (`market`).

    moves_like   delta in dollars: what the holding gains when its underlying rises 100%, in proportion
    var          one day, at the limit's confidence: what the gate charges, the largest of several ways to measure it
                 (Rust `risk::book`). None when any holding cannot be measured.
    risk         the same calculation in full: each way, the scenario grid, each name alone, and the options.

What cannot be known is None and named in `unknown`; it is never left out silently.
"""

from __future__ import annotations

from typing import Any, Dict, List, Mapping, Optional

from common import clock
from common.db import connect

from . import controls, expiry, far, gate, market, pricing_context as pc, scores
from .db import dict_cursor
from .quant import gateway, options

MULT = 100
GREEKS = ("delta", "gamma", "theta", "vega")


def _greeks(symbol: str, q: Optional["gateway.Quote"], now: float) -> tuple:
    """(Greeks of one option share, reason they are missing)."""
    if q is None:
        return None, "it has no quote"
    if not (q.implied_vol and q.pricing and q.underlying_price):
        return None, q.problem or "its volatility cannot be worked out"
    g = options.greeks([pc.contract(symbol, q.underlying_price, q.implied_vol, q.pricing, now)])[0]
    return (g, None) if g else (None, "it cannot be priced")


def _rows(conn) -> Dict[str, Dict[str, Any]]:
    with dict_cursor(conn) as cur:
        cur.execute("""SELECT p.ticker, p.avg_entry_price::float8 AS entry, p.current_price::float8 AS price, p.marked_at, p.opened_at, a.name, a.sector
                       FROM positions p LEFT JOIN assets a ON a.symbol = p.ticker WHERE p.status = 'open'""")
        return {r["ticker"]: dict(r) for r in cur.fetchall()}


def view(now: Optional[float] = None, quotes: Optional[Mapping[str, "gateway.Quote"]] = None) -> Dict[str, Any]:
    now = now or clock.now()
    with connect() as conn:
        snap, limits, rows = gate.snapshot(conn, now), controls.load_limits(conn), _rows(conn)
        charge = scores.charge(conn)
        with conn.cursor() as cur:
            cur.execute("SELECT cash_balance::float8, reason, updated_at FROM portfolio_state ORDER BY id DESC LIMIT 1")
            state = cur.fetchone()
    if state is None:
        raise LookupError("the books have no balance yet")
    held = [h for h in snap.holdings if h.quantity]
    priced = [h for h in held if h.instrument.asset_class != "event"]
    ask = quotes is None
    if quotes is None:                      # no connection is open while the network is asked
        quotes = expiry.quotes_for([h.instrument for h in priced])
    quotes = pc.price(quotes, now)
    known_worth = state[1] != "unknown" and snap.equity > 0
    worth = snap.equity if known_worth else None

    out: List[Dict[str, Any]] = []
    unknown: List[str] = []
    delta: Dict[str, float] = {}
    for h in held:
        i, o, r = h.instrument, h.instrument.option, rows.get(h.instrument.symbol, {})
        mult = MULT if o else 1
        value = h.quantity * r["price"] * mult
        line = {"symbol": i.symbol, "underlying": i.underlying, "kind": i.asset_class, "name": r.get("name"), "sector": r.get("sector"),
                "quantity": h.quantity, "entry": r["entry"], "price": r["price"], "marked_at": r["marked_at"].isoformat() if r["marked_at"] else None,
                "opened_at": r["opened_at"].isoformat() if r["opened_at"] else None, "value": value, "share": value / worth if worth else None,
                "gain": h.quantity * (r["price"] - r["entry"]) * mult, "moves_like": None, "greeks": None, "why": None, "sessions": None, "cautious": None}
        if o:
            line["sessions"] = market.sessions_until(o.expiry, now)
            q = quotes.get(i.symbol)
            g, line["why"] = _greeks(i.symbol, q, now) if line["sessions"] >= 0 else (None, "it has expired")
            if g:
                line["greeks"] = {k: g[k] * h.quantity * mult for k in GREEKS}
                line["moves_like"] = line["greeks"]["delta"] * q.underlying_price
            elif ask and o.right == "put" and line["sessions"] > 0:      # plan TFR7: a careful value to look at; the risk stays unknown
                try:
                    line["cautious"] = far.held(i.symbol, h.quantity < 0, now)
                except ValueError:
                    pass
        elif i.asset_class != "event":
            line["moves_like"] = value
        if i.asset_class == "event":
            # Charged at what it can lose, at its last price, as in the gate.
            quotes = {**quotes, i.symbol: gateway.Quote(r["price"], r["price"], now)}
        elif line["moves_like"] is None:
            unknown.append(f"{i.symbol}: {line['why']}")
        else:
            delta[i.underlying] = delta.get(i.underlying, 0.0) + line["moves_like"]
        out.append(line)

    var = method = risk = None
    if not held:
        var, method = 0.0, "nothing is held"
    elif not unknown:
        snap.returns_history, ctx = market.context([], priced, now, limits)
        unknown += [f"{u}: {why}" for u, why in sorted(ctx["no_history"].items()) if u in delta]
        if not unknown:
            risk = gateway.report(snap, quotes, {**ctx, "charge": charge}, limits, now)
            unknown += [f"{u}: it cannot be measured" for u in risk["unknown"]]
        if unknown:
            risk = None
        else:
            var, method = risk["charged"], risk["because"]
    gross, net = sum(abs(l["value"]) for l in out), sum(l["value"] for l in out)
    fell = lambda top: max(0.0, 1 - worth / top) if worth and top else None  # noqa: E731
    share = lambda x: x / worth if worth and x is not None else None  # noqa: E731
    return {
        "worth": worth, "cash": state[0], "at": state[2].isoformat(), "positions": sorted(out, key=lambda l: -abs(l["value"])),
        "limits": [
            {"id": "drawdown", "used": fell(snap.peak_equity), "limit": limits.max_drawdown_pct},
            {"id": "day", "used": fell(snap.day_start_equity), "limit": limits.max_daily_loss_pct},
            {"id": "var", "used": share(var), "limit": limits.var_limit_pct},
            {"id": "gross", "used": share(gross), "limit": limits.max_gross_exposure_pct},
            {"id": "scenario", "used": share(risk["worst"]["loss"] + risk["events"]) if risk else (0.0 if not held else None), "limit": limits.scenario_limit_pct},
            {"id": "correlation", "used": share(max(risk["failing"])) if risk else (0.0 if not held else None), "limit": limits.scenario_limit_pct},
            {"id": "vega", "used": share(risk["weighted_vega"]) if risk else (0.0 if not held else None), "limit": limits.max_vega_pct},
            {"id": "options", "used": share(risk["option_loss"]) if risk else (0.0 if not held else None), "limit": limits.max_option_loss_pct},
        ],
        "largest_name": limits.max_concentration_pct, "gross": gross, "net": net, "var": var, "var_method": method, "charge": charge, "risk": risk, "confidence": limits.var_confidence,
        # The gate's measure of one name: what everything on it moves like, against `largest_name`.
        "names": {u: abs(d) / worth for u, d in delta.items()} if worth else {},
        "moves": delta,                    # dollars that each name's position moves like
        "extremes": gateway.extremes(priced, quotes) if priced else {}, "unknown": unknown,
        "stopped": snap.kill_switch_reason or "switched off" if snap.kill_switch else None,
    }


__all__ = ["view"]
