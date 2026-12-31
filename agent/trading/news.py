"""News that can be tested later (plan TUR3).

An item is kept once with the moment we first saw it; a forecast may use nothing earlier. A published time that
has no zone, cannot be read or lies in our future is unknown, never guessed.

Score of a name = sum(tone * novelty * relevance) / sum(novelty * relevance) over its stories with a tone, where
  novelty   = 1 - the greatest likeness of titles in the last 5 days (sets of three-word groups, Jaccard: Broder 1997),
  relevance = 1 / (number of names in the story), and 0 above 10 names,
  a story whose novelty is .2 or less is a copy: it adds its names to the first report and does not count again.
Fewer than 3 stories: no signal. The reversal after news follows Tetlock (2007): the move over 3 days and the
opposite one over 5 are recorded as two sources, both without weight until their outcomes show skill.
"""

from __future__ import annotations

import hashlib
import re
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence, Tuple

from psycopg2.extras import RealDictCursor

LIKE_DAYS, COPY, MAX_NAMES, MIN_STORIES, WINDOW, OLD = 5, 0.2, 10, 3, timedelta(hours=24), timedelta(days=3)
SILENT = timedelta(hours=24)
WORD_LIST = "words-2"
MOVE, REVERSAL = ("news_move_3d", 3), ("news_reversal_5d", 5)

UP = frozenset("surge surges surged rally rallies rallied soar soars soared gain gains gained rise rises rose beat beats exceed exceeds exceeded strong stronger "
               "bullish upgrade upgrades upgraded outperform outperforms growth recovery boom robust accelerate accelerates upside breakout jump jumps jumped "
               "climb climbs climbed record profit profits".split())
DOWN = frozenset("crash crashes crashed plunge plunges plunged fall falls fell drop drops dropped miss misses missed weak weaker bearish downgrade downgrades "
                 "downgraded underperform underperforms recession decline declines declined loss losses fear fears crisis hawkish default defaults slump slumps "
                 "slumped tumble tumbles tumbled sink sinks sank lawsuit fraud bankruptcy cut cuts layoffs".split())
CONCEPTS = {"Interest Rates": "rate rates fed fomc yield yields treasury treasuries monetary", "Inflation": "inflation cpi ppi deflation",
            "Volatility": "vix volatility volatile", "Credit Risk": "credit spread spreads default defaults bond bonds debt",
            "Market Momentum": "momentum trend breakout", "Earnings": "earnings eps revenue guidance profit profits",
            "Geopolitical Risk": "war sanction sanctions conflict tariff tariffs geopolitical", "Liquidity": "liquidity repo funding"}
_CONCEPTS = {k: frozenset(v.split()) for k, v in CONCEPTS.items()}


# ── pure ─────────────────────────────────────────────────────────────────────
def words(text: str) -> List[str]:
    return re.findall(r"[a-z0-9]+", text.lower())


def tone_of_words(text: str) -> Optional[float]:
    """(good - bad) / (good + bad), or None when no word of the list appears: silence is not a neutral opinion."""
    w = words(text)
    up, down = sum(x in UP for x in w), sum(x in DOWN for x in w)
    return round((up - down) / (up + down), 3) if up + down else None


def concepts(text: str) -> List[str]:
    w = set(words(text))
    return sorted(k for k, v in _CONCEPTS.items() if v & w)


def published(raw: Any, seen: datetime) -> Optional[datetime]:
    """In UTC, or None: no zone, unreadable, or after we saw it."""
    t = None
    for read in (parsedate_to_datetime, lambda s: datetime.fromisoformat(s.replace("Z", "+00:00"))):
        try:
            t = read(str(raw or "").strip())
            break
        except (ValueError, TypeError, IndexError, OverflowError):
            continue
    if t is None or t.tzinfo is None:
        return None
    t = t.astimezone(timezone.utc)
    return t if t <= seen else None


def _groups(title: str) -> frozenset:
    w = words(title)
    return frozenset(tuple(w[i:i + 3]) for i in range(len(w) - 2)) or frozenset([tuple(w)])


def likeness(a: str, b: str) -> float:
    x, y = _groups(a), _groups(b)
    return len(x & y) / len(x | y)


def novelty(title: str, earlier: Iterable[Tuple[str, str, Optional[str]]]) -> Tuple[float, Optional[str]]:
    """(novelty, id of the first report if this is a copy). `earlier` holds (id, title, copy_of)."""
    x, best, first = _groups(title), 0.0, None
    for id_, other, copy_of in earlier:
        y = _groups(other)
        z = len(x & y) / len(x | y)
        if z > best:
            best, first = z, copy_of or id_
    n = round(1.0 - best, 6)
    return n, (first if n <= COPY else None)


def stories(items: Iterable[Mapping[str, Any]]) -> List[Dict[str, Any]]:
    """Copies folded into the first report: one tone, one novelty, all the names."""
    rows = list(items)
    out = {r["id"]: {**r, "tickers": set(r["tickers"])} for r in rows if not r["copy_of"]}
    for r in rows:
        if r["copy_of"] in out:
            out[r["copy_of"]]["tickers"] |= set(r["tickers"])
    return list(out.values())


def scores(items: Iterable[Mapping[str, Any]]) -> Dict[str, Dict[str, float]]:
    """{name: {score, stories}}; a name with fewer than MIN_STORIES stories that have a tone is left out."""
    top: Dict[str, List[float]] = {}
    for s in stories(items):
        k = len(s["tickers"])
        w = s["novelty"] / k if 0 < k <= MAX_NAMES else 0.0
        if s["tone"] is None or w <= 0:
            continue
        for name in s["tickers"]:
            a = top.setdefault(name, [0.0, 0.0, 0])
            a[0] += s["tone"] * w
            a[1] += w
            a[2] += 1
    return {n: {"score": round(a / b, 4), "stories": k} for n, (a, b, k) in sorted(top.items()) if k >= MIN_STORIES}


def current(items: Iterable[Mapping[str, Any]], now: datetime) -> List[Mapping[str, Any]]:
    """Without what was published over three days ago: a feed read for the first time is full of old news."""
    return [r for r in items if r["published_at"] is None or now - r["published_at"] <= OLD]


def forecasts(scored: Mapping[str, Mapping[str, float]]) -> List[Tuple[str, int, str, float]]:
    """(source, days, name, score) for the two questions asked of news: does the move go on, does it turn."""
    out = []
    for name, s in scored.items():
        z = float(s["score"])
        if z:
            out += [(MOVE[0], MOVE[1], name, z), (REVERSAL[0], REVERSAL[1], name, -z)]
    return out


def item_id(link: str, title: str) -> str:
    return hashlib.sha256(f"{link}\n{title}".encode()).hexdigest()[:24]


# ── store ────────────────────────────────────────────────────────────────────
def unseen(conn, items: Sequence[Mapping[str, Any]]) -> List[Dict[str, Any]]:
    """The items we do not have, each once."""
    with conn.cursor() as cur:
        cur.execute("SELECT id FROM news_items WHERE id = ANY(%s)", ([i["id"] for i in items],))
        have = {r[0] for r in cur.fetchall()}
    out: Dict[str, Dict[str, Any]] = {}
    for i in items:
        if i["id"] in have:
            continue
        if i["id"] in out:      # the same report in two feeds of one publisher
            out[i["id"]]["tickers"] = sorted(set(out[i["id"]]["tickers"]) | set(i["tickers"]))
        else:
            out[i["id"]] = dict(i)
    return list(out.values())


def add(conn, items: Sequence[Mapping[str, Any]], now: datetime) -> List[Dict[str, Any]]:
    """Store new items with their novelty against the last five days. Returns the rows as stored."""
    with conn.cursor() as cur:
        cur.execute("SELECT id, title, copy_of FROM news_items WHERE first_seen_at > %s ORDER BY first_seen_at, id", (now - timedelta(days=LIKE_DAYS),))
        earlier = list(cur.fetchall())
        out = []
        for i in items:
            n, first = novelty(i["title"], earlier)
            row = {**i, "first_seen_at": now, "novelty": n, "copy_of": first, "word_list": WORD_LIST}
            cur.execute("""INSERT INTO news_items (id, first_seen_at, published_at, feed, link, title, tickers, concepts, event, tone, tone_words, reader, model, word_list, novelty, copy_of)
                           VALUES (%(id)s, %(first_seen_at)s, %(published_at)s, %(feed)s, %(link)s, %(title)s, %(tickers)s, %(concepts)s, %(event)s, %(tone)s, %(tone_words)s,
                                   %(reader)s, %(model)s, %(word_list)s, %(novelty)s, %(copy_of)s) ON CONFLICT (id) DO NOTHING""", row)
            if cur.rowcount:
                earlier.append((row["id"], row["title"], first))
                out.append(row)
    return out


def recent(conn, now: datetime, window: timedelta = WINDOW, name: Optional[str] = None, limit: int = 2000) -> List[Dict[str, Any]]:
    """Items first seen in the window up to `now`: what a forecast made at `now` could know."""
    with conn.cursor(cursor_factory=RealDictCursor) as cur:
        cur.execute("""SELECT * FROM news_items WHERE first_seen_at > %s AND first_seen_at <= %s AND (%s::text IS NULL OR %s = ANY(tickers))
                       ORDER BY first_seen_at DESC, id LIMIT %s""", (now - window, now, name, name, limit))
        return [dict(r) for r in cur.fetchall()]


def heard(conn, feed: str, now: datetime, new: bool, problem: Optional[str]) -> None:
    with conn.cursor() as cur:
        cur.execute("""INSERT INTO news_feeds (feed, since, last_answer, last_new, problem) VALUES (%s, %s, %s, %s, %s)
                       ON CONFLICT (feed) DO UPDATE SET last_answer = COALESCE(EXCLUDED.last_answer, news_feeds.last_answer),
                           last_new = COALESCE(EXCLUDED.last_new, news_feeds.last_new), problem = EXCLUDED.problem""",
                    (feed, now, None if problem else now, now if new else None, problem))


def feeds(conn, now: datetime, asked: Optional[Iterable[str]] = None) -> List[Dict[str, Any]]:
    """Every feed in use, with `silent` when nothing new came for a day."""
    with conn.cursor(cursor_factory=RealDictCursor) as cur:
        cur.execute("SELECT * FROM news_feeds ORDER BY feed")
        rows = [dict(r) for r in cur.fetchall()]
    keep = None if asked is None else set(asked)
    return [{**r, "silent": now - (r["last_new"] or r["since"]) >= SILENT} for r in rows if keep is None or r["feed"] in keep]


def forget_feeds(conn, asked: Iterable[str]) -> None:
    """A feed that is no longer read is not a silent one."""
    with conn.cursor() as cur:
        cur.execute("DELETE FROM news_feeds WHERE NOT (feed = ANY(%s))", (list(asked),))
