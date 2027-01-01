"""Portfolios that a person builds (plan AR3). Solving and saving are open; sending the orders needs the admin key."""

from __future__ import annotations

import asyncio
from typing import Any, Dict, List, Literal, Optional

from common.db import connect, reports
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from agent.trading import builder, overrides
from routes.trading import _jsonable, require_admin

router = APIRouter(prefix="/portfolios", tags=["portfolios"])


class Asked(BaseModel):
    names: List[str] = Field(default=[], max_length=300)
    universe: Optional[str] = Field(None, max_length=80)
    exclude: List[str] = Field(default=[], max_length=300)
    method: Literal["least", "equal", "growth"] = "least"
    amount: float = Field(gt=0, le=1e9)
    cap: float = Field(1.0, gt=0, le=1)
    sector_cap: Optional[float] = Field(None, gt=0, le=1)
    most_beta: Optional[float] = Field(None, ge=-1, le=5)
    locked: Dict[str, float] = {}


class Saved(BaseModel):
    name: str = Field(min_length=1, max_length=80, pattern=r"\S")
    request: Asked


class Send(BaseModel):
    version: int = Field(ge=1)
    reason: str = Field(default="", max_length=500)


def _deep(x: Any) -> Any:
    return {k: _deep(v) for k, v in _jsonable(x).items()} if isinstance(x, dict) else [_deep(v) for v in x] if isinstance(x, list) else x


def _solved(asked: Asked) -> Dict[str, Any]:
    try:
        return builder.solve(asked.model_dump())
    except (ValueError, LookupError) as exc:
        raise HTTPException(422, str(exc)) from exc


def _write(name: str, asked: Asked, portfolio_id: Optional[int] = None) -> Dict[str, int]:
    answer = _solved(asked)            # solved here again: what is saved is ours, never what a browser sends
    try:
        with connect() as conn:
            return builder.save(conn, name, asked.model_dump(), answer, portfolio_id)
    except builder.CannotSolve as exc:
        raise HTTPException(409, str(exc)) from exc
    except KeyError as exc:
        raise HTTPException(404, "There is no such portfolio.") from exc


@router.get("")
def listed() -> List[Dict[str, Any]]:
    with reports() as conn:
        return _deep(builder.listed(conn))


@router.post("/solve")
def solve(asked: Asked) -> Dict[str, Any]:
    return _solved(asked)


@router.post("")
def create(req: Saved) -> Dict[str, int]:
    return _write(req.name, req.request)


@router.get("/{portfolio_id}")
def one(portfolio_id: int, version: Optional[int] = None) -> Dict[str, Any]:
    try:
        with reports() as conn:
            return _deep(builder.one(conn, portfolio_id, version))
    except KeyError as exc:
        raise HTTPException(404, "There is no such portfolio.") from exc


@router.put("/{portfolio_id}")
def change(portfolio_id: int, req: Saved) -> Dict[str, int]:
    return _write(req.name, req.request, portfolio_id)


@router.delete("/{portfolio_id}")
def close(portfolio_id: int) -> Dict[str, bool]:
    try:
        with connect() as conn:
            builder.close(conn, portfolio_id)
    except KeyError as exc:
        raise HTTPException(404, "There is no such portfolio.") from exc
    return {"closed": True}


@router.get("/{portfolio_id}/orders")
def orders(portfolio_id: int, version: Optional[int] = None) -> Dict[str, Any]:
    """What would be traded now. Sends nothing."""
    try:
        with reports() as conn:
            v, have = builder._version(conn, portfolio_id, version), builder.held(conn)
        todo = builder.orders(v["answer"], have)
    except KeyError as exc:
        raise HTTPException(404, "There is no such portfolio.") from exc
    except (ValueError, LookupError) as exc:
        raise HTTPException(422, str(exc)) from exc
    return {"version": v["version"], "orders": todo, "cost": sum(o["cost"] for o in todo), "buys": sum(o["dollars"] for o in todo if o["side"] == "buy"), "sales": sum(o["dollars"] for o in todo if o["side"] == "sell")}


@router.post("/{portfolio_id}/propose")
async def propose(portfolio_id: int, req: Send, who: str = Depends(require_admin)) -> Dict[str, Any]:
    """Sends the list through the executor, sales first; the gate decides on each order."""
    try:
        overrides.given(req.reason)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    try:
        return await asyncio.shield(builder.propose(portfolio_id, req.version, who))       # a closed browser does not stop it half way
    except KeyError as exc:
        raise HTTPException(404, "There is no such portfolio.") from exc
    except (builder.CannotSolve, LookupError) as exc:
        raise HTTPException(409, str(exc)) from exc
