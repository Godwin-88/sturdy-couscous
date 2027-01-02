"""Research, Ideas: one record from the sentence to the lesson, and the next step on Today. Nothing here sends an order."""

from __future__ import annotations

from contextlib import contextmanager
from typing import Any, Dict, Literal, Optional

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from agent.trading import ideas

router = APIRouter(prefix="/ideas", tags=["ideas"])


class Idea(BaseModel):
    symbol: str = Field(max_length=15)
    view: Literal["up", "down", "other"]
    claim: str = Field(max_length=2000)
    why: str = Field(max_length=2000)
    refute: str = Field(max_length=2000)
    sessions: int
    stop: Optional[float] = None
    target: Optional[float] = None


class Step(BaseModel):
    kind: Literal["test", "order", "note"]
    ref: Optional[str] = Field(None, max_length=200)
    text: Optional[str] = Field(None, max_length=2000)


class End(BaseModel):
    end: Literal["right", "wrong", "unclear", "dropped"]
    lesson: str = Field(max_length=2000)


@contextmanager
def _said():
    try:
        yield
    except ideas.Refused as exc:
        raise HTTPException(422, str(exc)) from exc
    except LookupError as exc:
        raise HTTPException(404, str(exc)) from exc


@router.get("")
def every() -> Dict[str, Any]:
    return ideas.listing()


@router.get("/next")
def next_step() -> Dict[str, Any]:
    """The most urgent next step of all open ideas; `idea` is null when none is open."""
    got = ideas.listing()
    return {"idea": ideas.first(got["ideas"]), "count": got["count"]}


@router.post("")
def write(body: Idea) -> Dict[str, str]:
    with _said():
        return {"id": ideas.write(body.model_dump())}


@router.get("/{idea}")
def one(idea: str) -> Dict[str, Any]:
    with _said():
        got = ideas.one(idea)
    if got is None:
        raise HTTPException(404, "no such idea")
    return got


@router.put("/{idea}")
def rewrite(idea: str, body: Idea) -> Dict[str, str]:
    with _said():
        ideas.rewrite(idea, body.model_dump())
    return {"id": idea}


@router.post("/{idea}/steps")
def step(idea: str, body: Step) -> Dict[str, str]:
    with _said():
        if body.kind == "note":
            ideas.note(idea, body.text or "")
        elif not body.ref:
            raise HTTPException(422, f"which {body.kind}?")
        else:
            ideas.link(idea, body.kind, body.ref)
    return {"id": idea}


@router.post("/{idea}/close")
def close(idea: str, body: End) -> Dict[str, str]:
    with _said():
        ideas.close(idea, body.end, body.lesson)
    return {"id": idea}
