"""The asset register and universes (plan AR2). Reading is open; changing what the agent may trade needs the admin key."""

from __future__ import annotations

import math
import time
from datetime import date, datetime, timedelta, timezone
from typing import Any, Dict, List, Literal, Optional

import numpy as np
import psycopg2
from common.db import connect, reports
from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field

from agent.trading import assets, edges, market, prices, register, screener, where
from routes.trading import _jsonable, require_admin

router = APIRouter(tags=["assets"])


def _ranges(request: Request) -> Dict[str, float]:
    """min_volatility=0.1, max_beta=1 …: the figures a list can be narrowed by."""
    out = {}
    for k in register.RANGES:
        if (text := request.query_params.get(k)) not in (None, ""):
            try:
                out[k] = float(text)
            except ValueError as exc:
                raise HTTPException(422, f"{k} must be a number.") from exc
            if not math.isfinite(out[k]):
                raise HTTPException(422, f"{k} must be a number.")
    return out


@router.get("/assets")
def find(request: Request, q: str = Query("", max_length=60), kind: Optional[Literal["stock", "fund", "crypto"]] = Query(None, alias="class"),
         sector: Optional[str] = Query(None, max_length=60), universe: Optional[str] = Query(None, max_length=60), venue: Optional[str] = Query(None, max_length=20),
         sort: str = "dollar_volume", down: bool = True, offset: int = Query(0, ge=0, le=50_000), limit: int = Query(100, ge=1, le=500)) -> Dict[str, Any]:
    if sort not in register.SORTS:
        raise HTTPException(422, "There is no such column.")
    f = {"q": q, "class": kind, "sector": sector, "venue": venue, **_ranges(request)}
    with reports() as conn, conn.cursor() as cur:
        rows = register.search(conn, limit, universe, sort=sort, down=down, offset=offset, **f)
        found_all = register.count(conn, universe, **f)
        latest = signals(conn, [r["symbol"] for r in rows])
        for r in rows:
            r["signal"] = latest.get(r["symbol"])
        cur.execute("SELECT class, count(*) FROM assets GROUP BY 1")
        kinds = dict(cur.fetchall())
        cur.execute("SELECT session FROM asset_stats WHERE symbol = 'SPY'")
        day = cur.fetchone()
        cur.execute("SELECT DISTINCT sector FROM assets WHERE sector IS NOT NULL ORDER BY 1")
        found = [r[0] for r in cur.fetchall()]
        cur.execute("SELECT count(*), count(*) FILTER (WHERE tradable IS NOT NULL) FROM assets")
        total, listed = cur.fetchone()
    return {"assets": [_jsonable(r) for r in rows], "found": found_all, "kinds": kinds, "figures_day": day[0].isoformat() if day else None,
            "sectors": found, "total": total, "broker_list": listed > 0}


def signals(conn, symbols: List[str]) -> Dict[str, Dict[str, Any]]:
    """The newest combined forecast of each name in the last four days; without a proven source, the mean of the unproven ones."""
    spelled = {s.replace("/", "-"): s for s in symbols}
    with conn.cursor() as cur:
        cur.execute("""SELECT DISTINCT ON (ticker) ticker, score, win_prob, created_at FROM signal_outcomes
                       WHERE source = 'ensemble' AND ticker = ANY(%s) AND created_at > NOW() - INTERVAL '4 days' ORDER BY ticker, created_at DESC""", (list(spelled),))
        out = {spelled[t]: {"score": s, "win_prob": p, "at": at.isoformat(), "proven": True} for t, s, p, at in cur.fetchall()}
        cur.execute("""SELECT ticker, count(DISTINCT source), avg(score), max(created_at) FROM signal_outcomes
                       WHERE source <> 'ensemble' AND ticker = ANY(%s) AND created_at > NOW() - INTERVAL '4 days' GROUP BY ticker""", (list(spelled),))
        for t, n, s, at in cur.fetchall():
            out.setdefault(spelled[t], {"score": s, "win_prob": None, "at": at.isoformat(), "proven": False})["sources"] = n
    return out


@router.get("/assets/live")
def live_prices(symbols: str = Query(max_length=2000)) -> Dict[str, Any]:
    """Prices for the rows on the screen, at most 100. For looking at: an order asks for its own quote."""
    names = [s for s in symbols.split(",") if s][:100]
    try:
        return {"prices": screener.live(names), "problem": None if screener.connected() else "Alpaca is not connected, so stocks and funds have none"}
    except Exception as exc:
        return {"prices": {}, "problem": str(exc) if isinstance(exc, RuntimeError) else "the prices did not come"}


@router.get("/assets/venues")
def venues(symbol: str = Query(max_length=20), amount: float = Query(1000, gt=0, le=1e7)) -> Dict[str, Any]:
    """Every place that lists the pair, with the quote and the cost of buying `amount` dollars now."""
    s = prices.canonical(symbol)
    with reports() as conn, conn.cursor() as cur:
        cur.execute("SELECT venue, venue_symbol, quoted_in FROM asset_venues WHERE symbol = %s ORDER BY 1, 3", (s,))
        places = [dict(zip(("venue", "venue_symbol", "quoted_in"), r)) for r in cur.fetchall()]
        cur.execute("SELECT 1 FROM assets WHERE symbol = %s AND class = 'crypto' AND source = 'alpaca' AND tradable", (s,))
        if cur.fetchone():
            places.append({"venue": "alpaca", "venue_symbol": s, "quoted_in": "USD"})
    ready = where.connected()
    return {"symbol": s, "amount": amount, "places": [{**r, "connected": r["venue"] in ready} for r in where.compare(places, amount)] if places else []}


@router.get("/assets/compare")
def compare(symbols: str = Query(max_length=200), days: int = Query(365, ge=60, le=1825)) -> Dict[str, Any]:
    """Growth of 100 and the correlation of daily returns, on the days all names have, from our own checked history."""
    names = list(dict.fromkeys(prices.canonical(s) for s in symbols.split(",") if s))
    if not 2 <= len(names) <= 6:
        raise HTTPException(422, "Choose two to six names.")
    try:
        table = prices.closes(names, market.today(time.time()) - timedelta(days=days))
    except prices.NoPrices as exc:
        raise HTTPException(404, str(exc)) from exc
    table = table.dropna()
    if len(table) < 30:
        raise HTTPException(422, "These names have fewer than 30 days in common.")
    r = np.log(table).diff().dropna()
    flat = [n for n in names if r[n].std() == 0]
    if flat:
        raise HTTPException(422, f"The price of {flat[0]} did not move.")
    growth = 100 * table / table.iloc[0]
    return {"symbols": names, "days": len(table), "first": str(table.index[0])[:10], "last": str(table.index[-1])[:10],
            "dates": [str(d)[:10] for d in growth.index], "growth": {n: [round(float(x), 3) for x in growth[n]] for n in names},
            "correlation": [[round(float(x), 4) for x in row] for row in r[names].corr().to_numpy()]}


@router.get("/assets/links")
def links(symbol: str = Query(max_length=20), at: Optional[datetime] = None) -> Dict[str, Any]:
    """The names this one is linked to, now or as known at a past moment, and when each kind was last read."""
    t = at or datetime.now(timezone.utc)
    t = t if t.tzinfo else t.replace(tzinfo=timezone.utc)
    s = prices.canonical(symbol)
    with reports() as conn:
        rows = edges.at(conn, t, symbol=s)
        with conn.cursor() as cur:
            cur.execute("SELECT type, ran_at, says FROM graph_edge_runs")
            runs = {k: {"ran_at": a, "says": w} for k, a, w in cur.fetchall()}
            others = sorted({r["to_symbol"] if r["from_symbol"] == s else r["from_symbol"] for r in rows})
            cur.execute("SELECT symbol, name FROM assets WHERE symbol = ANY(%s)", (others,))
            names = dict(cur.fetchall())
    out: Dict[str, List[Dict[str, Any]]] = {}
    for r in rows:
        o = r["to_symbol"] if r["from_symbol"] == s else r["from_symbol"]
        kind = r["type"] if r["type"] != "SUPPLIES" else "CUSTOMER" if r["from_symbol"] == s else "SUPPLIER"
        out.setdefault(kind, []).append({"symbol": o, "name": names.get(o), "weight": r["weight"], "source": r["source"], "since": r["valid_from"], "known_at": r["known_at"]})
    return _jsonable({"links": out, "runs": runs})


@router.get("/assets/{symbol:path}")
def one(symbol: str) -> Dict[str, Any]:
    """One name. A name that is not in the register yet is looked up and added."""
    actual, why = assets.classify(symbol)
    if actual not in ("equity", "crypto"):
        raise HTTPException(404, why or f"{symbol} is not kept in the asset register.")
    with reports() as conn:
        rows = register.search(conn, 1, symbol=symbol)
    if not rows or not rows[0]["days"]:
        lost = register.ensure([symbol])
        if lost:
            raise HTTPException(404, f"{symbol}: {next(iter(lost.values()))}.")
        register.measure([symbol])
        with reports() as conn:
            rows = register.search(conn, 1, symbol=symbol)
    with reports() as conn:
        return _jsonable({**rows[0], "signal": signals(conn, [rows[0]["symbol"]]).get(rows[0]["symbol"])})


@router.get("/universes")
def universes() -> List[Dict[str, Any]]:
    with reports() as conn, conn.cursor() as cur:
        return [{"name": n, "filter": f, "agent": n == register.AGENT, "members": register.members(conn, n)} for _, n, f in register._universes(cur)]


@router.get("/universes/{name}/members")
def past_members(name: str, on: date) -> List[str]:
    with reports() as conn:
        return register.members(conn, name, on)


class NewUniverse(BaseModel):
    name: str = Field(min_length=1, max_length=60)
    filter: Optional[Dict[str, Any]] = None


@router.post("/universes")
def create(body: NewUniverse, who: str = Depends(require_admin)) -> Dict[str, Any]:
    try:
        with connect() as conn, conn.cursor() as cur:
            uid = register.create(conn, body.name, body.filter)
            if body.filter:
                register._follow(cur, uid, body.filter, market.today(time.time()))
    except psycopg2.errors.UniqueViolation as exc:
        raise HTTPException(409, "There is already a universe with this name.") from exc
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    return {"name": body.name}


class Member(BaseModel):
    symbol: str = Field(min_length=1, max_length=20)
    member: bool


@router.put("/universes/{name}/members")
def set_member(name: str, body: Member, who: str = Depends(require_admin)) -> Dict[str, Any]:
    """Add a name from today on, with two years of prices, or take it out. Open positions are not touched."""
    if body.member:
        actual, why = assets.classify(body.symbol)
        if actual not in ("equity", "crypto"):
            raise HTTPException(422, why or f"{body.symbol} cannot be a member.")
        if lost := register.problems([body.symbol], time.time()):
            raise HTTPException(422, f"{body.symbol}: {next(iter(lost.values()))}.")
        register.measure([body.symbol])
    try:
        with connect() as conn:
            changed = register.set_member(conn, name, body.symbol, body.member, who, market.today(time.time()))
    except LookupError as exc:
        raise HTTPException(404, str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    return {"changed": changed}
