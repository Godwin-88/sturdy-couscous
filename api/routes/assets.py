"""The asset register and universes (plan AR2). Reading is open; changing what the agent may trade needs the admin key."""

from __future__ import annotations

import time
from datetime import date
from typing import Any, Dict, List, Literal, Optional

import psycopg2
from common.db import connect, reports
from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from agent.trading import assets, market, register
from routes.trading import _jsonable, require_admin

router = APIRouter(tags=["assets"])


@router.get("/assets")
def find(q: str = Query("", max_length=60), kind: Optional[Literal["stock", "fund", "crypto"]] = Query(None, alias="class"),
         sector: Optional[str] = Query(None, max_length=60), universe: Optional[str] = Query(None, max_length=60),
         min_dollar_volume: Optional[float] = Query(None, ge=0), limit: int = Query(100, ge=1, le=500)) -> Dict[str, Any]:
    with reports() as conn, conn.cursor() as cur:
        rows = register.search(conn, limit, universe, q=q, sector=sector, min_dollar_volume=min_dollar_volume, **{"class": kind})
        cur.execute("SELECT DISTINCT sector FROM assets WHERE sector IS NOT NULL ORDER BY 1")
        found = [r[0] for r in cur.fetchall()]
        cur.execute("SELECT count(*), count(*) FILTER (WHERE tradable IS NOT NULL) FROM assets")
        total, listed = cur.fetchone()
    return {"assets": [_jsonable(r) for r in rows], "sectors": found, "total": total, "broker_list": listed > 0}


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
    return _jsonable(rows[0])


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
