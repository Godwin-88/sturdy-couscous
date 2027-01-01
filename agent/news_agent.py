"""
News Agent: reads the feeds, stores each item once (agent/trading/news.py) and scores names.

A headline is written by strangers. It is read by a model without tools (common/reader.py), stored as data, and
reaches the graph only as a parameter. Without a model the tone comes from a list of words.
"""

import asyncio
import re
from datetime import datetime, timezone
from typing import Any, Dict, List

import feedparser
import httpx
from common import reader
from common.connectors import llm
from common.graph import get_db
from loguru import logger

try:
    from agent.trading import names, news, register
    from agent.trading.db import connect
except ModuleNotFoundError as e:
    if e.name not in ("agent", "agent.trading"):
        raise
    from trading import names, news, register
    from trading.db import connect

# Checked on 2026-12-31. Reuters closed its feeds; the general ones of Yahoo and the WSJ answer 404.
RSS_FEEDS = {
    "seeking_alpha": "https://seekingalpha.com/market_currents.xml",
    "ft_markets":    "https://www.ft.com/markets?format=rss",
    "cnbc_markets":  "https://www.cnbc.com/id/20910258/device/rss/rss.html",
    "fed_press":     "https://www.federalreserve.gov/feeds/press_all.xml",
}
TICKER_FEED = "https://finance.yahoo.com/rss/headline?s="
PER_FEED, READ_AT_ONCE = 20, 60


def feed_list(symbols: List[str]) -> Dict[str, str]:
    return {**RSS_FEEDS, **{f"yahoo:{s}": TICKER_FEED + s for s in symbols}}


def items_of(feed: str, text: str, now: datetime) -> List[Dict[str, Any]]:
    """The items of one feed. A name's own feed says what the item is about."""
    hint = {names.prices.canonical(feed.split(":", 1)[1])} if feed.startswith("yahoo:") else set()
    out = []
    for e in feedparser.parse(text).entries[:PER_FEED]:
        title = re.sub(r"\s+", " ", re.sub(r"<[^>]*>", " ", str(getattr(e, "title", "")))).strip()[:300]
        link = str(getattr(e, "link", ""))[:500]
        if not title:
            continue
        out.append({"id": news.item_id(link, title), "feed": feed, "link": link, "title": title,
                    "published_at": news.published(getattr(e, "published", None) or getattr(e, "updated", None), now),
                    "tickers": sorted(hint | names.in_text(title)), "concepts": news.concepts(title), "tone_words": news.tone_of_words(title)})
    return out


def label(items: List[Dict[str, Any]], ai) -> int:
    """Tone and event of each item. Returns how many the model failed on; those keep the tone of the word list."""
    got = reader.read([i["title"] for i in items], reader.with_model(ai), names.known) if ai else [None] * len(items)
    for i, g in zip(items, got):
        i.update(tone=i["tone_words"], event=None, reader="off" if not ai else "failed", model=ai.model if ai else None)
        if g:
            i.update(tone=g["tone"], event=g["event"], reader="ok", tickers=sorted(set(i["tickers"]) | set(g["tickers"])))
    return sum(i["reader"] == "failed" for i in items)


class NewsAgent:
    def __init__(self):
        self.db = get_db(write=True)

    async def run(self) -> Dict[str, Any]:
        now = datetime.now(timezone.utc)
        feeds = feed_list(await asyncio.to_thread(register.agent_names))
        answers = await self._fetch(feeds)
        return await asyncio.to_thread(self._keep, feeds, answers, now)

    async def _fetch(self, feeds: Dict[str, str]) -> Dict[str, Any]:
        """{feed: text or the exception}"""
        async def one(client, url):
            try:
                r = await client.get(url, headers={"User-Agent": "Mozilla/5.0"})
                r.raise_for_status()
                return r.text
            except httpx.HTTPStatusError as e:
                return RuntimeError(f"answered {e.response.status_code}")
            except Exception as e:
                return RuntimeError(f"did not answer ({type(e).__name__})")

        async with httpx.AsyncClient(timeout=10.0, follow_redirects=True) as client:
            return dict(zip(feeds, await asyncio.gather(*(one(client, u) for u in feeds.values()))))

    def _keep(self, feeds: Dict[str, str], answers: Dict[str, Any], now: datetime) -> Dict[str, Any]:
        found: Dict[str, List[Dict[str, Any]]] = {}
        problems = {f: str(a) for f, a in answers.items() if isinstance(a, Exception)}
        for f, a in answers.items():
            if f not in problems:
                found[f] = items_of(f, a, now)
                if not found[f]:
                    problems[f] = "answered without any news"
        with connect() as conn:
            fresh = news.unseen(conn, [i for v in found.values() for i in v])[:READ_AT_ONCE]
        failed = label(fresh, llm.active()) if fresh else 0
        with connect() as conn:
            stored = news.add(conn, fresh, now)
            new = {i["feed"] for i in stored}
            for f in feeds:
                news.heard(conn, f, now, f in new, problems.get(f))
            news.forget_feeds(conn, feeds)
        with connect() as conn:
            rows = news.current(news.recent(conn, now), now)
            noticed = news.followed(conn, now)
        self._write_to_kg(stored)
        scored = news.scores(rows)
        by_concept: Dict[str, List[float]] = {}
        for s in news.stories(rows):
            for c in s["concepts"] if s["tone"] is not None else ():
                by_concept.setdefault(c, []).append(s["tone"])
        logger.info(f"news: {len(stored)} new, {len(rows)} in a day, {len(scored)} names scored, reader failed on {failed}")
        return {
            "ticker_sentiment": {k.replace("/", "-"): v["score"] for k, v in scored.items()},
            "attention": {k.replace("/", "-"): v for k, v in noticed.items() if v["p"] is not None},
            "concept_sentiment": {k: round(sum(v) / len(v), 3) for k, v in sorted(by_concept.items())},
            "articles": len(rows), "new": len(stored), "reader_failed": failed, "feeds_down": sorted(problems), "all_down": bool(feeds) and len(problems) == len(feeds),
            "top_headlines": [r["title"] for r in rows if not r["copy_of"]][:5],
        }

    # A headline is written by strangers: it only ever travels as a parameter. The graph keeps a link to the row.
    _MERGE_NEWS = """
        MERGE (n:NewsEvent {id: $id})
        SET n.title = $title, n.sentiment = $score, n.source = $source,
            n.pub_date = $pub_date, n.fetched_at = $fetched_at
    """
    _LINK_TICKER = """
        MATCH (t:Ticker {symbol: $symbol}) MATCH (n:NewsEvent {id: $id})
        MERGE (n)-[:SENTIMENT_ON {score: $score}]->(t)
    """
    _LINK_CONCEPT = """
        MATCH (c:Concept {name: $concept}) MATCH (n:NewsEvent {id: $id})
        MERGE (n)-[:RELATED_TO {score: $score}]->(c)
    """

    def _write_to_kg(self, items: List[Dict[str, Any]]) -> int:
        written = 0
        for i in items:
            if i.get("tone") is None:       # nothing to say about a name
                continue
            key = {"id": i["id"], "score": float(i["tone"])}
            day = i["published_at"].date().isoformat() if i.get("published_at") else "unknown"
            try:
                self.db.execute(self._MERGE_NEWS, {**key, "title": str(i["title"])[:200], "source": str(i["feed"]),
                                                   "pub_date": day, "fetched_at": i["first_seen_at"].date().isoformat()})
                written += 1
                for tk in i["tickers"]:
                    self.db.execute(self._LINK_TICKER, {**key, "symbol": tk.split("/")[0]})
                for c in i["concepts"]:
                    self.db.execute(self._LINK_CONCEPT, {**key, "concept": c})
            except Exception as e:
                logger.warning(f"graph: news item {i['id']} not written: {type(e).__name__}")
        return written
