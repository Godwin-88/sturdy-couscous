"""
News from our own store (agent/trading/news.py) and the macro calendar the agent keeps in Redis.
"""

import json
import os
from datetime import datetime, timedelta, timezone
from typing import Dict, List, Optional

import redis
from fastapi import APIRouter, Query

from agent.trading import news, prices
from agent.trading.db import connect

router = APIRouter(prefix="/intelligence", tags=["intelligence"])


def _redis():
    return redis.Redis(
        host=os.getenv("REDIS_HOST", "redis"),
        port=int(os.getenv("REDIS_PORT", 6379)),
        decode_responses=True,
    )


@router.get("/news")
def get_news(name: Optional[str] = Query(None, max_length=12), hours: int = Query(24, ge=1, le=120)):
    """Stories first seen in the period, one per event, with the scores a forecast made now would use."""
    now = datetime.now(timezone.utc)
    with connect() as conn:
        rows = news.recent(conn, now, timedelta(hours=hours), prices.canonical(name) if name else None)
        day = rows if hours == 24 and not name else news.recent(conn, now)
        feeds = news.feeds(conn, now)
    copies: Dict[str, List[str]] = {}
    for r in rows:
        if r["copy_of"]:
            copies.setdefault(r["copy_of"], []).append(r["feed"])
    items = [{k: r[k] for k in ("id", "title", "link", "feed", "tickers", "concepts", "event", "tone", "tone_words", "reader", "model", "novelty", "published_at", "first_seen_at")}
             | {"also": copies.get(r["id"], [])} for r in rows if not r["copy_of"]]
    return {"items": items, "scores": news.scores(news.current(day, now)), "min_stories": news.MIN_STORIES, "feeds": feeds, "failed": sum(r["reader"] == "failed" for r in rows)}


@router.get("/macro")
def get_macro():
    """Upcoming macro events and pre-event signals written by MacroCalendarAgent."""
    r   = _redis()
    raw = r.get("graphalpha:macro_calendar")
    if not raw:
        return {"events": 0, "pre_event_signals": {}, "upcoming": []}
    return json.loads(raw)
