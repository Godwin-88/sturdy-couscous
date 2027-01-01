"""Event contracts priced as digitals, kept small, and traded by the rule only once resolved markets prove it (plan BR4, GR4, TDR9).

Value = N(d₂) on the clock of a market that never closes, from the live price and the volatility of the last six hours. There is no
option chain for such short windows, so no skew; instead the edge must be larger than the error that our prices showed on resolved
markets. Each market is forecast once, when it is first seen with at least a fifth of its life left, and scored with the price of
the minute in which it ended. All numbers come from the engine (`quant_engine.digital`).

The prices of the last minutes are Kraken's. The relay settles with its own oracle: a strike that lies between the two is scored
by ours, and the error of our prices contains the difference."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Dict, Iterable, List, Mapping, Optional, Tuple

import httpx
from common import clock
from common.db import connect
from loguru import logger
from quant_engine import digital

from . import controls, costs
from .db import dict_cursor

SOURCE = "event_contracts"
PRICES = "Kraken, minutes"
STEPS = 360                  # minutes of prices behind a volatility
EVERY = 5                    # minutes a return spans: wide enough for the gap between bid and ask not to count
STALE = 120.0                # seconds after which a price is not live
LEFT = 0.2                   # of its life; later a market gets no first forecast
MONTH, WINDOWS, LUCK = 30, 20, 0.05
KEEP = 20.0                  # seconds the downloaded minutes are used again

_minutes: Dict[str, Tuple[float, List[Tuple[float, float]]]] = {}
_known: Dict[str, Dict[str, Any]] = {}      # event symbol → its window, for contracts that the relay no longer lists


class NoPrice(LookupError):
    """No live price, so no value and no candidate."""


def _download(asset: str) -> List[Tuple[float, float]]:
    """(start of the minute, last price) of the last twelve hours, oldest first."""
    pair = {"BTC": "XBT"}.get(asset, asset) + "USD"
    r = httpx.get("https://api.kraken.com/0/public/OHLC", params={"pair": pair, "interval": 1}, timeout=8)
    r.raise_for_status()
    d = r.json()
    if d.get("error"):
        raise NoPrice(f"{asset}: {d['error'][0]}")
    return [(float(row[0]), float(row[4])) for k, rows in d["result"].items() if k != "last" for row in rows]


def minutes(asset: str, now: float) -> List[Tuple[float, float]]:
    at, rows = _minutes.get(asset, (-1e18, []))
    if not 0 <= now - at < KEEP:
        try:
            rows = _download(asset)
        except NoPrice:
            raise
        except Exception as exc:
            raise NoPrice(f"{asset}: no live prices ({type(exc).__name__})") from exc
        _minutes[asset] = (now, rows)
    return rows


def state(asset: str, now: float, fetch: bool = True) -> Dict[str, float]:
    """spot, sigma and its error. NoPrice without live and complete minutes. `fetch` False: only what is loaded already."""
    rows = [r for r in (minutes(asset, now) if fetch else _minutes.get(asset, (0.0, []))[1]) if r[0] <= now]
    if not rows or now - rows[-1][0] > STALE:
        raise NoPrice(f"{asset}: the last price is older than {STALE:.0f} seconds")
    part = [rows[-1]]
    for r in reversed(rows[:-1]):           # back to the first gap: a missing minute is never filled
        if part[-1][0] - r[0] != 60 or len(part) > STEPS:
            break
        part.append(r)
    try:
        v = digital.volatility([p for _, p in reversed(part)], 60, EVERY)
    except ValueError as exc:
        raise NoPrice(f"{asset}: {exc}") from exc
    return {"spot": rows[-1][1], "sigma": v["sigma"], "sigma_error": v["error"]}


def read(m: Mapping[str, Any]) -> Dict[str, Any]:
    """One market of the relay with its times as numbers. ValueError with the reason when something is missing."""
    get = lambda *names: next((m[n] for n in names if m.get(n) not in (None, "")), None)
    mid, asset, strike, ends, life = get("marketId", "market_id"), get("asset"), get("strike"), get("closesAt", "closes_at"), get("intervalSec", "interval_sec")
    if not mid or not asset or ends is None:
        raise ValueError("the market has no id, no asset or no end")
    if m.get("synthetic"):
        raise ValueError("a made-up market: the relay runs without its network")
    if not float(strike or 0) > 0:
        raise ValueError("the strike is not known")
    if not float(life or 0) > 0:
        raise ValueError("the length of the contract is not known")
    closes = datetime.fromisoformat(str(ends).replace("Z", "+00:00"))
    if closes.tzinfo is None:
        raise ValueError("the end has no time zone")
    ask = lambda side: (lambda x: x if 0 < x < 1 else None)(float((m.get(side) or {}).get("ask") or 0))
    return {"market_id": str(mid), "name": str(m.get("symbol") or mid), "asset": str(asset).upper(), "strike": float(strike), "closes": closes.timestamp(), "life": float(life),
            "status": int(m.get("status", -1)), "up_ask": ask("up"), "down_ask": ask("down"), "depth": float(get("askDepth", "ask_depth") or 0),
            "window": f"{str(asset).upper()} {closes.astimezone(timezone.utc):%Y-%m-%dT%H:%MZ}"}


def rate(m: Mapping[str, Any], now: float) -> Dict[str, Any]:
    """`read` with our value of both sides and what each would bring after costs. ValueError or NoPrice with the reason."""
    r = read(m)
    seconds = r["closes"] - now
    if seconds <= 0:
        raise ValueError("it has ended")
    s = state(r["asset"], now)
    up = digital.value(s["spot"], r["strike"], seconds, s["sigma"])
    paid = {side: (r[f"{side}_ask"] + costs.EVENT_FEE if r[f"{side}_ask"] else None) for side in ("up", "down")}
    worth = {"up": up, "down": 1 - up}
    edges = {k: worth[k] - p for k, p in paid.items() if p is not None and p < 1}
    best = max(edges, key=edges.get) if edges else None
    return {**r, **s, "fair": up, "left": min(seconds / r["life"], 1.0), "seconds": seconds, "deviations": digital.deviations(s["spot"], r["strike"], seconds, s["sigma"]),
            "side": best, "paid": paid[best] if best else None, "edge": edges[best] if best else None,
            "pair": digital.pair_profit(paid["up"], paid["down"]) if paid["up"] and paid["down"] else None}


def note(conn, rows: Iterable[Mapping[str, Any]], now: float) -> int:
    """First forecast of each market; a second look changes nothing."""
    done = 0
    with conn.cursor() as cur:
        for r in rows:
            if r["left"] < LEFT or r["status"] != 1:
                continue
            bet = r["edge"] is not None and r["edge"] > 0
            cur.execute("""INSERT INTO event_forecasts (market_id, asset, window_key, strike, closes_at, made_at, time_left, spot, sigma, sigma_error, fair, up_ask, down_ask, bought, paid, edge)
                           VALUES (%s,%s,%s,%s,to_timestamp(%s),to_timestamp(%s),%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) ON CONFLICT DO NOTHING""",
                        (r["market_id"], r["asset"], r["window"], r["strike"], r["closes"], now, r["left"], r["spot"], r["sigma"], r["sigma_error"], r["fair"], r["up_ask"], r["down_ask"],
                         *((r["side"], r["paid"], r["edge"]) if bet else (None, None, None))))
            done += cur.rowcount
    return done


def resolve(now: float) -> int:
    """Score the markets that have ended, while the minute of their end can still be downloaded."""
    with connect() as conn, dict_cursor(conn) as cur:
        cur.execute("""SELECT f.market_id, f.asset, f.strike, extract(epoch FROM f.closes_at)::float8 AS closes FROM event_forecasts f LEFT JOIN event_results r USING (market_id)
                       WHERE r.market_id IS NULL AND f.closes_at < to_timestamp(%s) AND f.closes_at > to_timestamp(%s)""", (now - 60, now - 43_000))
        due = cur.fetchall()
    found = []
    for asset in sorted({d["asset"] for d in due}):
        try:
            at = dict(minutes(asset, now))
        except NoPrice as exc:
            logger.info(f"event contracts not scored: {exc}")
            continue
        for d in (x for x in due if x["asset"] == asset):
            start = -(-d["closes"] // 60) * 60 - 60      # the minute whose last price stands at the end
            if start in at and start + 60 <= now:
                found.append((d["market_id"], at[start], at[start] > d["strike"], PRICES, now))
    if found:
        with connect() as conn, conn.cursor() as cur:
            cur.executemany("INSERT INTO event_results (market_id, price, up, source, resolved_at) VALUES (%s,%s,%s,%s,to_timestamp(%s)) ON CONFLICT DO NOTHING", found)
    return len(found)


def evidence(conn, now: float) -> Dict[str, Any]:
    """What resolved markets prove. `on` only when the wins are more than luck explains and there are enough windows; else `why`."""
    with dict_cursor(conn) as cur:
        cur.execute("""SELECT f.window_key AS window, f.fair, r.up, f.paid, COALESCE(f.bought = 'up', FALSE) AS bought_up, COALESCE(f.edge, 0) AS edge, extract(epoch FROM f.closes_at)::float8 AS closes
                       FROM event_forecasts f JOIN event_results r USING (market_id) WHERE f.closes_at < to_timestamp(%s) ORDER BY f.closes_at, f.market_id""", (now,))
        rows = [dict(r) for r in cur.fetchall()]
    recent = len({r["window"] for r in rows if r.pop("closes") > now - MONTH * 86_400})
    got = digital.record(rows)
    why = (f"{recent} separate windows in the last {MONTH} days; {WINDOWS} are needed" if recent < WINDOWS
           else "no bet was found that should have paid" if not got["bets"]
           else f"its wins are not more than luck explains ({got['luck']:.0%} chance; {LUCK:.0%} is the most)" if got["luck"] > LUCK
           else "the bets lost after costs" if got["mean"] <= 0 else None)
    return {**got, "source": SOURCE, "recent": recent, "needed": WINDOWS, "on": why is None, "why": why}


def band(record: Mapping[str, Any], fair: float) -> Optional[float]:
    """Error of our prices near this value; of all prices while this range has too few windows."""
    near = next((b["band"] for b in record["buckets"] if b["from"] <= fair and (fair < b["to"] or b["to"] >= 1)), None)
    return near if near is not None else record["band"]


def _held(conn) -> Dict[str, float]:
    """$ at risk by event symbol, held or on its way."""
    with conn.cursor() as cur:
        cur.execute("SELECT ticker, sum(quantity * avg_entry_price)::float8 FROM positions WHERE status = 'open' AND asset_class = 'event' AND quantity > 0 GROUP BY 1")
        return {s: v for s, v in cur.fetchall()}


def offers(conn, rated: Iterable[Mapping[str, Any]], equity: Optional[float], now: float) -> List[Dict[str, Any]]:
    """Each rated market with how many contracts the rule would take (`contracts`) and the reason."""
    from .events import symbol_for

    proof, limits, held, out = evidence(conn, now), controls.load_limits(conn), _held(conn), []
    for r in rated:
        row = {**r, "contracts": 0, "stake": 0.0, "band": band(proof, r["fair"])}
        if r["side"] is None:
            row["reason"] = "nobody offers it"
        elif not proof["on"]:
            row["reason"] = f"no bet yet: {proof['why']}"
        elif row["band"] is None:
            row["reason"] = "the error of our prices is not known yet"
        elif not equity or equity <= 0:
            row["reason"] = "the value of the account is not known"
        else:
            on_window = sum(v for s, v in held.items() if _known.get(s, {}).get("window", r["window"]) == r["window"])
            s = digital.stake(ask=r["paid"] - costs.EVENT_FEE, cost=costs.EVENT_FEE, fair=r["fair"] if r["side"] == "up" else 1 - r["fair"], band=row["band"], equity=equity, left=r["left"],
                              deviations=r["deviations"], held=held.get(symbol_for(r["market_id"], r["side"]), 0.0), window_held=on_window,
                              contract_limit=limits.max_event_contract_pct, window_limit=limits.max_event_window_pct)
            row.update(contracts=min(s["contracts"], int(r["depth"])), stake=s["stake"], reason=s["reason"])
            row["stake"] = row["contracts"] * r["paid"]
        out.append(row)
    return out


def remember(markets: Iterable[Mapping[str, Any]]) -> None:
    from .events import symbol_for

    for m in markets:
        try:
            r = read(m)
        except ValueError:
            continue
        for side in ("up", "down"):
            _known[symbol_for(r["market_id"], side)] = r


def windows(symbols: Iterable[str], now: float, fetch: bool = True) -> Dict[str, Dict[str, Any]]:
    """For the gate: {symbol: {window, left, deviations}}. A contract that is not in it takes no new risk."""
    out: Dict[str, Dict[str, Any]] = {}
    for s in symbols:
        r = _known.get(s)
        if r is None:
            continue
        seconds, far = r["closes"] - now, None
        if seconds > 0:
            try:
                v = state(r["asset"], now, fetch)
                far = digital.deviations(v["spot"], r["strike"], seconds, v["sigma"])
            except NoPrice as exc:
                logger.info(f"gate: {s}: {exc}")
        out[s] = {"window": r["window"], "left": max(min(seconds / r["life"], 1.0), 0.0), "deviations": far}
    return out


def view(conn, now: float, limit: int = 200) -> Dict[str, Any]:
    """The record for the page."""
    with dict_cursor(conn) as cur:
        cur.execute("""SELECT f.market_id, f.asset, f.window_key AS window, f.strike, f.closes_at, f.made_at, f.spot, f.sigma, f.fair, f.bought, f.paid, f.edge, r.price, r.up
                       FROM event_forecasts f LEFT JOIN event_results r USING (market_id) ORDER BY f.closes_at DESC, f.market_id LIMIT %s""", (limit,))
        rows = [dict(r) for r in cur.fetchall()]
    for r in rows:
        r["result"] = None if r["up"] is None or r["bought"] is None else (1.0 if (r["bought"] == "up") == r["up"] else 0.0) - r["paid"]
        r["closes_at"], r["made_at"] = r["closes_at"].isoformat(), r["made_at"].isoformat()
    return {"record": evidence(conn, now), "forecasts": rows}


def run(now: Optional[float] = None) -> int:
    return resolve(clock.now() if now is None else now)


__all__ = ["NoPrice", "band", "evidence", "minutes", "note", "offers", "rate", "read", "remember", "resolve", "run", "state", "view", "windows"]
