"""One volatility for each question, and what options say of it (plan SR1, SR2, GR1, GR2, GR3, HR5, FR2).

`forecast`   the volatility of the next sessions, from our own daily bars; the market itself also uses the VIX
`surface`    one surface for all expiries of a name, from quotes that passed their tests, or an error
`premium`    the two side by side: is an option dear against what we expect, compared with its own past?

Every number is the engine's (`quant_engine.vol`). What cannot be known raises `NoVolatility` with the reason."""

from __future__ import annotations

import json
import math
from datetime import date, datetime, timedelta, timezone
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

from loguru import logger

from common import clock
from common.db import connect

from . import agenda, market, prices
from . import pricing_context as pc
from ._compat import agent_module
from .quant import vol as engine

START = date(2005, 1, 1)
VIX = "^VIX"                                # the published 30-day index of the market, for its history only
HORIZONS = (10, 21, 42, 63)                 # sessions
TARGETS = (10, 17, 30, 45, 60, 90, 120)     # days: the expiry nearest to each is read
YEAR = 252
ENOUGH = 250                                # stored days before implied volatility has a past to be compared with
DEAR, CHEAP = 0.75, 0.25

_kept: Dict[Tuple, Any] = {}


class NoVolatility(LookupError):
    """There is no number. The text says why and is safe to show."""


def _bars(symbol: str, now: float):
    got = prices.load([symbol], START, now=now).get(symbol)
    if got is None or len(got) < 251:
        raise NoVolatility(f"{symbol}: {0 if got is None else len(got)} days of prices; 251 are needed")
    return got


def _ask(symbol: str, horizon: int, now: float, history: bool = False) -> Tuple[Dict[str, Any], List[date], List[Optional[float]]]:
    """(the engine's answer, its days, implied volatility by day)."""
    day = prices.last_final(symbol, now)
    key = ("f", prices.canonical(symbol), horizon, day, history)
    if key in _kept:
        return _kept[key]
    f = _bars(symbol, now)
    days, implied = list(f.index), []
    if prices.canonical(symbol) == market.MARKET:
        try:
            v = prices.load([VIX], START, now=now).get(VIX)
            implied = [] if v is None else [v["Close"].get(d) for d in days]
            implied = [None if x is None or not math.isfinite(x) else float(x) / 100 for x in implied]
        except Exception as exc:
            logger.warning(f"no VIX history: {type(exc).__name__}")
    try:
        out = engine.forecast(f[["Open", "High", "Low", "Close"]].to_numpy().tolist(), horizon, implied=implied, history=history)
    except ValueError as exc:
        raise NoVolatility(f"{symbol}: {exc}") from exc
    out["day"] = days[-1]
    for k in [k for k in _kept if k[0] == "f" and k[1] == key[1] and k[3] != day]:
        del _kept[k]
    _kept[key] = (out, days, implied)
    return _kept[key]


def forecast(symbol: str, horizon: int, now: Optional[float] = None) -> Dict[str, Any]:
    """Volatility of the next `horizon` sessions. `daily` for a price or a size, `daily_risk` for a limit; `vol` the
    same as a yearly figure on 252 sessions (365 days for a coin)."""
    now = clock.now() if now is None else now
    out = dict(_ask(symbol, horizon, now)[0])
    per_year = 365 if prices.kind(symbol) == "crypto" else YEAR
    out["daily"], out["daily_risk"] = out["vol"] / math.sqrt(YEAR), out["vol_risk"] / math.sqrt(YEAR)
    k = math.sqrt(per_year / YEAR)
    for name in ("vol", "vol_risk", "vol_raw"):
        out[name] *= k
    for name in ("band50", "band90"):
        out[name] = [x * k for x in out[name]] if out[name] else None
    return out


# ── the surface ──────────────────────────────────────────────────────────────
def expiries(listed: Sequence[str], day: date) -> List[str]:
    """One expiry near each target, at least five days away, and one behind the longest horizon: nothing is guessed beyond the last."""
    left = {(date.fromisoformat(e) - day).days: e for e in listed}
    left = {d: e for d, e in left.items() if d >= 5}
    picked = {min(left, key=lambda d: abs(d - t)) for t in TARGETS} if left else set()
    if beyond := [d for d in left if d >= HORIZONS[-1] * 365 / YEAR]:
        picked.add(min(beyond))
    return [left[d] for d in sorted(picked)]


def chains(underlying: str, now: float) -> List[Dict[str, Any]]:
    """Tested quotes of the chosen expiries from Alpaca."""
    provider = agent_module("options_market").options_provider
    day, out = pc.today(now), []
    spot = provider._spot(underlying)
    if not spot:
        raise NoVolatility(f"there is no price of {underlying}")
    for e in expiries(provider.get_expirations(underlying), day):
        # Eight standard deviations at twice the market's usual volatility hold every strike that says something.
        wide = min(0.6, max(0.1, 8 * 0.3 * math.sqrt((date.fromisoformat(e) - day).days / 365)))
        out.append({"expiry": e, "rows": provider.get_chain(underlying, e, strike_gte=round(spot * (1 - wide), 2), strike_lte=round(spot * (1 + wide), 2))})
    return out


def fit(underlying: str, chains_: Sequence[Mapping[str, Any]], now: float) -> Dict[str, Any]:
    """{spot, surface, index30, levels, quotes} from chains of tested quotes."""
    from .quant import implied_forward

    points, strip, ends, spot, used, apart = [], [], [], None, 0, []
    for c in chains_:
        rows = [r for r in c["rows"] if r.get("bid") is not None and r.get("ask") is not None]
        good = [r for r in rows if not r.get("problem") and r.get("implied_volatility") and r.get("pricing")]
        if len(good) < 5:
            continue
        spot, rate, tau = float(good[0]["spot"]), good[0]["pricing"]["rate"], pc.years(date.fromisoformat(c["expiry"]), now)
        side = lambda kind, rs: {float(r["strike_price"]): r for r in rs if _kind(r) == kind}  # noqa: E731
        mid = lambda rs: {k: (r["bid"] + r["ask"]) / 2 for k, r in rs.items()}                 # noqa: E731
        calls, puts = side("call", good), side("put", good)
        fwd = implied_forward(mid(calls), mid(puts), spot, rate, tau)
        if fwd is None:
            continue
        out = [(k, r["implied_volatility"]) for k, r in calls.items() if k >= fwd] + [(k, r["implied_volatility"]) for k, r in puts.items() if k < fwd]
        used += len(out)
        ends.append({"expiry": c["expiry"], "tau": tau})
        near = sorted((r for r in good if (r.get("greeks") or {}).get("vega")), key=lambda r: abs(float(r["strike_price"]) - fwd))[:4]
        if near:      # half the spread of the options at the money, as volatility
            apart.append((abs(tau - 21 / YEAR), sorted((r["ask"] - r["bid"]) / 2 / (100 * r["greeks"]["vega"]) for r in near)[len(near) // 2]))
        points.append({"tau": tau, "forward": fwd, "points": sorted(out)})
        every = {k: side(k, rows) for k in ("call", "put")}
        two = lambda r: (float(r["bid"] or 0), float(r["ask"] or 0)) if r else (0.0, 0.0)      # noqa: E731
        strip.append({"tau": tau, "rate": rate, "forward": fwd, "quotes": [
            {"strike": k, "call": two(every["call"].get(k)), "put": two(every["put"].get(k))} for k in sorted({*every["call"], *every["put"]})]})
    if not points:
        raise NoVolatility(f"no expiry of {underlying} has enough quotes that passed their tests")
    try:
        surface = engine.surface(points)
    except ValueError as exc:
        raise NoVolatility(f"{underlying}: {exc}") from exc
    try:
        index30 = engine.index(strip, 30 / 365)
    except ValueError as exc:
        logger.info(f"{underlying}: no implied-variance index ({exc})")
        index30 = None
    at = engine.at(surface, [(0.0, h / YEAR) for h in HORIZONS])
    levels = {str(h): {"implied": v} for h, v in zip(HORIZONS, at)}
    levels["21"]["spread"] = min(apart)[1] if apart else None
    return {"spot": spot, "surface": surface, "index30": index30, "quotes": used, "expiries": ends, "levels": levels}


def _kind(r: Mapping[str, Any]) -> str:
    return str(getattr(r["contract_type"], "value", r["contract_type"]))


def surface(underlying: str, now: Optional[float] = None) -> Dict[str, Any]:
    """The surface of this moment, kept for five minutes, with our forecast beside each level."""
    now = clock.now() if now is None else now
    key = ("s", underlying)
    if key in _kept and 0 <= now - _kept[key][0] < 300:
        return _kept[key][1]
    out = fit(underlying, chains(underlying, now), now)
    for h in HORIZONS:
        try:
            out["levels"][str(h)]["forecast"] = forecast(underlying, h, now)["vol"]
        except NoVolatility:
            out["levels"][str(h)]["forecast"] = None
    out["at"] = now
    _kept[key] = (now, out)
    return out


def store(conn, underlying: str, s: Mapping[str, Any], now: float) -> bool:
    with conn.cursor() as cur:
        cur.execute("""INSERT INTO iv_surface (underlying, day, at, spot, surface, index30, levels, quotes)
                       VALUES (%s,%s,%s,%s,%s,%s,%s,%s) ON CONFLICT DO NOTHING""",
                    (underlying, pc.today(now), datetime.fromtimestamp(now, timezone.utc), s["spot"], json.dumps(s["surface"]), s["index30"],
                     json.dumps(s["levels"]), s["quotes"]))
        return cur.rowcount == 1


def refresh(names: Sequence[str], now: Optional[float] = None) -> Dict[str, str]:
    """In the last half hour of a session: the day's surface of each name that has none yet. {name: what happened}"""
    now = clock.now() if now is None else now
    s, day = agent_module("agency.sessions"), pc.today(now)
    t = datetime.fromtimestamp(now, timezone.utc)
    if not s.place(t)[1] or s.place(t + timedelta(minutes=30))[1]:
        return {}
    with connect() as conn, conn.cursor() as cur:
        cur.execute("SELECT underlying FROM iv_surface WHERE day = %s", (day,))
        have = {r[0] for r in cur.fetchall()}
    out = {}
    for name in names:
        if name in have or prices.kind(name) != "equity":
            continue
        try:
            fitted = surface(name, now)
            with connect() as conn:
                store(conn, name, fitted, now)
            out[name] = "stored"
        except NoVolatility as exc:
            out[name] = str(exc)
        except Exception as exc:
            logger.warning(f"surface of {name} failed: {type(exc).__name__}: {exc}")
            out[name] = "failed"
    return out


# ── implied against expected ─────────────────────────────────────────────────
def _rank(past: Sequence[float], x: float) -> float:
    return sum(p < x for p in past) / len(past)


def stored(conn, underlying: str, horizon: int, before: date) -> List[Tuple[date, float, Optional[float]]]:
    """(day, implied, forecast) of the last two years of stored surfaces, oldest first."""
    with conn.cursor() as cur:
        cur.execute("""SELECT day, (levels->%s->>'implied')::float8, (levels->%s->>'forecast')::float8 FROM iv_surface
                       WHERE underlying = %s AND day < %s AND day >= %s ORDER BY day""",
                    (str(horizon), str(horizon), underlying, before, before - timedelta(days=731)))
        return [r for r in cur.fetchall() if r[1]]


def iv_rank(underlying: str, now: Optional[float] = None) -> Optional[float]:
    """Share of the last 252 stored days with a lower 30-day volatility than the newest (HR5); None under 60 days."""
    now = clock.now() if now is None else now
    with connect() as conn:
        rows = stored(conn, underlying, 21, pc.today(now) + timedelta(days=1))[-253:]
    return _rank([r[1] for r in rows[:-1]], rows[-1][1]) if len(rows) > 60 else None


def _market_past(now: float) -> List[Tuple[float, float]]:
    """(VIX, our forecast as made then) of the last two years: the market's own record before we stored surfaces."""
    out, days, implied = _ask(market.MARKET, 21, now, history=True)
    if not implied:
        return []
    return [(implied[h["day"]], h["corrected"]) for h in out["history"] if implied[h["day"]] and (days[-1] - days[h["day"]]).days <= 731]


def premium(underlying: str, now: Optional[float] = None, live: bool = True) -> Dict[str, Any]:
    """Past, expected and implied volatility at each horizon, and the verdict at 21 sessions (SR2).

    The verdict is the place of ln(implied ÷ expected) in its own last two years: "dear" from 75%, "cheap" up to 25%.
    It is a comparison, not an order: selling what is dear still loses most in a crash."""
    import numpy as np

    now = clock.now() if now is None else now
    f = _bars(underlying, now)
    r = np.diff(np.log(f["Close"].to_numpy())).tolist()
    fitted, why = None, None
    if live:
        try:
            fitted = surface(underlying, now)
        except NoVolatility as exc:
            why = str(exc)
        except Exception as exc:
            logger.warning(f"option quotes of {underlying} not read: {type(exc).__name__}")
            why = "the option quotes could not be read"
    rows = []
    for h in HORIZONS:
        row: Dict[str, Any] = {"sessions": h, "past": float(np.std(r[-h:], ddof=1)) * math.sqrt(YEAR), "cone": engine.cone(r[-2 * YEAR:], h),
                               "implied": fitted["levels"][str(h)]["implied"] if fitted else None}
        try:
            e = forecast(underlying, h, now)
            row.update(forecast=e["vol"], band50=e["band50"], band90=e["band90"], method=e["method"], why=e["why"])
        except NoVolatility as exc:
            row.update(forecast=None, band50=None, band90=None, method=None, why=str(exc))
        rows.append(row)
    month = next(x for x in rows if x["sessions"] == 21)
    event, unknown = None, None
    try:
        event = agenda.move(underlying, fitted, agent_module("agency.sessions").add(pc.today(now), 21), now)
    except agenda.Unknown as exc:
        unknown = str(exc)
    if unknown:
        verdict = {"says": None, "why": unknown}
    elif event and not event["between"]:
        verdict = {"says": None, "why": "results fall inside the month, and the move they are expected to make could not be taken out"}
    else:       # with results ahead: the volatility of the days between the two expiries, without the event (SR5)
        verdict = _verdict(underlying, now, {**month, "implied": event["between"]} if event else month)
    # A name is only dear if it is dearer than the market. The market's own line comes from the published VIX or stored days.
    beside = None
    if underlying != market.MARKET:
        try:
            beside = _verdict(market.MARKET, now, {"implied": None, "forecast": forecast(market.MARKET, 21, now)["vol"]})
        except NoVolatility:
            pass
    return {"ticker": underlying, "day": f.index[-1].isoformat(), "rows": rows, "index30": fitted["index30"] if fitted else None,
            "no_implied": why, "verdict": verdict, "market": beside, "event": event}


def _verdict(underlying: str, now: float, row: Mapping[str, Any]) -> Dict[str, Any]:
    with connect() as conn:
        past = [(a, b) for _, a, b in stored(conn, underlying, 21, pc.today(now)) if b]
    source, implied = "our own surfaces", row["implied"]
    if len(past) < ENOUGH and underlying == market.MARKET:
        past, source = _market_past(now), "the published VIX"
        v = _ask(market.MARKET, 21, now)[2]
        implied = next((x for x in reversed(v) if x), None)
    if len(past) < ENOUGH:
        return {"says": None, "why": f"{len(past)} days of implied volatility stored; {ENOUGH} are needed to call it dear or cheap"}
    if not implied or not row["forecast"]:
        return {"says": None, "why": "there is no implied volatility or no forecast today"}
    place = _rank([math.log(a / b) for a, b in past], math.log(implied / row["forecast"]))
    return {"says": "dear" if place >= DEAR else "cheap" if place <= CHEAP else "nothing to do", "place": place, "days": len(past), "source": source,
            "implied": implied, "forecast": row["forecast"], "why": None}


def forget() -> None:
    _kept.clear()
