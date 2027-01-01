"""Options in their last week (plan TDR5; Taleb, Dynamic Hedging, ch. 13: pin risk).

From 5 sessions before expiry every short option is reported daily with what one ordinary
day can cost against the premium still to be earned. With n sessions left an at-the-money
option loses ½Γ(Sσ)² = premium/(2n): .10 at 5 sessions, .25 at 2, .50 at 1.

From 15:00 New York on the session before expiry a short option whose strike is within one
daily standard deviation, and on expiry day any within 2%, gets a proposal to close it with
the other legs of the same expiry. Nothing is sent from here: a person decides.

An option past its expiry may already be shares. Until it is settled those shares are shown
as possible, the gate refuses new risk in the name, and reconciliation waits.
"""

from __future__ import annotations

from datetime import datetime, time, timezone
from typing import Any, Dict, List, Mapping, Optional

from common import clock

from loguru import logger

from . import gate, market, pricing_context
from .quant import options

WEEK = 5
PROPOSE_FROM = time(15, 0)
EXPIRY_DAY_BAND = 0.02
AWAIT_SESSIONS = 2
ASSIGN_DAYS = 7


def day_loss_ratio(spot: float, strike: float, right: str, price: float, daily_vol: float, sessions: int,
                   rate: float) -> Optional[float]:
    """Loss of a hedged short option on a one-standard-deviation day / premium left."""
    if not (price > 0 and spot > 0 and daily_vol > 0 and sessions > 0):
        return None
    g = options.greeks([options.Contract(spot, strike, sessions / 252, rate, right, daily_vol * 252**0.5)])[0]
    return 0.5 * g["gamma"] * (spot * daily_vol) ** 2 / price if g else None


def assignments(conn, now: float, quotes: Mapping[str, Any], held) -> List[dict]:
    """Short calls whose holder gains by exercising before a dividend in the next ASSIGN_DAYS days (plan HR6).
    The seller then owes the shares and pays the dividend."""
    out = []
    for h in held:
        i, o = h.instrument, h.instrument.option
        s = quotes.get(o.underlying)
        if h.quantity >= 0 or o.right != "call" or s is None or s.mid <= 0:
            continue
        try:
            d = pricing_context.assignment(i.symbol, s.mid, now)
        except Exception as exc:
            out.append({"symbol": i.symbol, "underlying": o.underlying, "contracts": h.quantity, "unknown": str(exc) or type(exc).__name__})
            continue
        if d and (d.ex_date - market.today(now)).days <= ASSIGN_DAYS:
            out.append({"symbol": i.symbol, "underlying": o.underlying, "contracts": h.quantity, "ex_date": d.ex_date.isoformat(),
                        "dividend": d.cash, "announced": d.announced, "owed": d.cash * 100 * abs(h.quantity), "spot": s.mid, "strike": o.strike})
    return out


def possible_shares(option, quantity: float) -> float:
    """Shares that appear if the option is exercised: a long call or short put brings them."""
    return quantity * 100.0 * (1 if option.right == "call" else -1)


def quotes_for(insts) -> Dict[str, Any]:
    """Quotes for instruments and the stocks under their options; the last close where there is none."""
    from . import quotes

    need = {i.option.underlying: "equity" for i in insts if i.option} | {i.symbol: i.asset_class for i in insts}
    out = quotes.alpaca_quotes(need)
    missing = [s for s in need if s not in out]
    return {**out, **(quotes.close_proxy_quotes(missing) if missing else {})}


def report(conn, now: Optional[float] = None, quotes: Optional[Mapping[str, Any]] = None) -> Dict[str, List[dict]]:
    now = now if now is not None else clock.now()
    held = [h for h in gate.snapshot(conn, now).holdings if h.instrument.option and h.quantity]
    due = [(h, market.sessions_until(h.instrument.option.expiry, now)) for h in held]
    today = market.today(now)
    out: Dict[str, List[dict]] = {"alerts": [], "proposals": [], "awaiting": [], "assignments": []}
    for h, _ in due:
        o = h.instrument.option
        if o.expiry < today:
            out["awaiting"].append({"symbol": h.instrument.symbol, "underlying": o.underlying,
                                    "possible_shares": possible_shares(o, h.quantity)})
    near = [(h, n) for h, n in due if h.quantity < 0 and h.instrument.option.expiry >= today and n <= WEEK]
    calls = [h for h, _ in due if h.quantity < 0 and h.instrument.option.right == "call" and h.instrument.option.expiry > today]
    if not near and not calls:
        return out
    if quotes is None:
        quotes = quotes_for([h.instrument for h in [*(h for h, _ in near), *calls]])
    out["assignments"] = assignments(conn, now, quotes, calls)
    limits = gate.controls.load_limits(conn)
    local = datetime.fromtimestamp(now, tz=timezone.utc).astimezone(market._sessions().NEW_YORK).time()
    for h, n in near:
        i, o = h.instrument, h.instrument.option
        s, q = quotes.get(o.underlying), quotes.get(i.symbol)
        spot = (s.bid + s.ask) / 2 if s else None
        vol = market.daily_vol(o.underlying, now)
        ratio = (day_loss_ratio(spot, o.strike, o.right, (q.bid + q.ask) / 2, vol, max(n, 1), limits.risk_free_rate)
                 if spot and q and vol else None)
        out["alerts"].append({"symbol": i.symbol, "underlying": o.underlying, "sessions": n, "contracts": h.quantity,
                              "spot": spot, "strike": o.strike, "day_loss_share": ratio})
        gap = abs(spot - o.strike) / spot if spot else None
        late = n == 1 and local >= PROPOSE_FROM
        if n <= 0 and (gap is None or gap <= EXPIRY_DAY_BAND):
            why = "expires today and is within 2% of its strike"
        elif late and (gap is None or vol is None or gap <= vol):
            why = "expires at the next close and is within one ordinary day of its strike"
        else:
            continue
        if gap is None or (late and vol is None):
            why = "expires within a session and its price or volatility is unknown"
        legs = [{"symbol": x.instrument.symbol, "side": "buy" if x.quantity < 0 else "sell",
                 "quantity": abs(x.quantity)} for x in held
                if x.instrument.option.underlying == o.underlying and x.instrument.option.expiry == o.expiry]
        if not any(p["legs"] == legs for p in out["proposals"]):
            out["proposals"].append({"underlying": o.underlying, "expiry": o.expiry.isoformat(), "reason": why,
                                     "legs": legs})
    for p in out["proposals"]:
        logger.warning(f"close before expiry: {p['underlying']} {p['expiry']}: {p['reason']}")
    return out


def split_awaiting(conn, ledger: Mapping[str, float], broker: Mapping[str, float], now: float):
    """Take expired options out of a reconciliation while the assignment notice is due.

    Returns (ledger, broker, notes). An option the broker no longer lists, up to
    AWAIT_SESSIONS after expiry, is not a break; nor is a share difference that is
    exactly what its exercise brings. Anything else is compared as usual.
    """
    from .reconcile import norm_symbol

    ledger, broker, notes = dict(ledger), dict(broker), []
    today = market.today(now)
    held = [h for h in gate.snapshot(conn, now).holdings if h.instrument.option and h.quantity]
    possible: Dict[str, List[float]] = {}
    for h in held:
        o, sym = h.instrument.option, norm_symbol(h.instrument.symbol)
        if o.expiry >= today or sym not in ledger or broker.get(sym) or \
                -market.sessions_until(o.expiry, now) > AWAIT_SESSIONS:
            continue
        shares = possible_shares(o, h.quantity)
        possible.setdefault(o.underlying, []).append(shares)
        notes.append({"symbol": h.instrument.symbol, "underlying": o.underlying, "possible_shares": shares,
                      "assigned": False})
        del ledger[sym]
        broker.pop(sym, None)
    for und, shares in possible.items():
        gap = broker.get(und, 0.0) - ledger.get(und, 0.0)
        sums = {0.0}
        for x in shares:
            sums |= {a + x for a in sums}
        if gap and any(abs(gap - x) < 1e-6 for x in sums):
            ledger[und] = broker.get(und, 0.0)
            for n in notes:
                n["assigned"] = n["assigned"] or n["underlying"] == und
    return ledger, broker, notes
