"""News that can be tested later (plan TUR3).

An item is kept once with the moment we first saw it; a forecast may use nothing earlier. A published time that
has no zone, cannot be read or lies in our future is unknown, never guessed.

Score of a name = sum(tone * novelty * relevance) / sum(novelty * relevance) over its stories with a tone, where
  novelty   = 1 - the greatest likeness of titles in the last 5 days (sets of three-word groups, Jaccard: Broder 1997),
  relevance = 1 / (number of names in the story), and 0 above 10 names,
  a story whose novelty is .2 or less is a copy: it adds its names to the first report and does not count again.
Fewer than 3 stories: no signal. The reversal after news follows Tetlock (2007): the move over 3 days and the
opposite one over 5 are recorded as two sources, both without weight until their outcomes show skill.

Attention (plan DR8): is today's number of stories unusual for this name at these hours of the week? Articles per hour of the
week are Poisson with a Gamma rate that starts at the mean of all names (Martin, Bayesian Analysis with Python, ch. 8); the
surprise is the chance of so many or more under the negative binomial predictive. Under 8 weeks of the name's own record
there is none. The direction was fixed in advance: a name that gets unusual attention is bought (Barber & Odean 2008; Da,
Engelberg & Gao 2011). It is a third source without weight.
"""

from __future__ import annotations

import hashlib
import math
import re
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence, Tuple

from psycopg2.extras import RealDictCursor

from . import prices

LIKE_DAYS, COPY, MAX_NAMES, MIN_STORIES, WINDOW, OLD = 5, 0.2, 10, 3, timedelta(hours=24), timedelta(days=3)
SILENT = timedelta(hours=24)
WORD_LIST = "words-2"
MOVE, REVERSAL, ATTENTION = ("news_move_3d", 3), ("news_reversal_5d", 5), ("news_attention_5d", 5)
UNUSUAL, WEEK = 0.05, timedelta(days=7)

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


def attention(items: Iterable[Mapping[str, Any]], since: Mapping[str, datetime], now: datetime) -> Dict[str, Dict[str, Any]]:
    """{name: {count, expected, p, weeks}} for the last 24 hours against the name's own past; p is None under 8 weeks of record.

    `since`: from when each name was followed. A story counts once, at its published hour (when it came out, not when we were
    switched on again), and only if it was seen by `now`. What came out before the name was followed is not part of its record."""
    from .quant import alpha
    day = now - WINDOW
    cell = lambda t: int((t - datetime(2024, 1, 1, tzinfo=timezone.utc)) / timedelta(hours=1)) % 168  # noqa: E731
    past, today = {n: [0] * 168 for n in since}, {n: [0] * 168 for n in since}
    for s in stories(i for i in items if i["first_seen_at"] <= now):
        t = s["published_at"] or s["first_seen_at"]
        if len(s["tickers"]) > MAX_NAMES:
            continue
        for n in s["tickers"]:
            if n in since and since[n] <= t <= now:
                (today if t > day else past)[n][cell(t)] += 1
    weeks = {n: max(0.0, (day - a) / WEEK) for n, a in since.items()}
    hours = [cell(day + timedelta(hours=h)) for h in range(1, 25)]
    whole = sum(weeks.values())
    # One article in all names together where there was none: a rate of zero would make the first one impossible.
    rate = max(1, sum(map(sum, past.values()))) / (168 * whole) if whole else 1.0
    out = {}
    for n in since:
        got = alpha.surprise([{"past": past[n][h], "now": today[n][h]} for h in hours], weeks[n], rate)
        out[n] = {"count": got["count"] if got else sum(today[n]), "expected": got["expected"] if got else None, "p": got["p"] if got else None, "weeks": weeks[n]}
    return out


def noticed(found: Mapping[str, Mapping[str, Any]]) -> List[Tuple[str, int, str, float]]:
    """Forecasts of the names with an unusual number of stories: 0 at a chance of 1 in 20, 1 at 1 in 20,000."""
    return [(ATTENTION[0], ATTENTION[1], n, min(1.0, math.log10(UNUSUAL / max(a["p"], 1e-12)) / 3)) for n, a in sorted(found.items()) if a["p"] is not None and a["p"] < UNUSUAL]


def forecasts(scored: Mapping[str, Mapping[str, float]]) -> List[Tuple[str, int, str, float]]:
    """(source, days, name, score) for the two questions asked of a tone: does the move go on, does it turn."""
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


def followed(conn, now: datetime, names: Optional[Iterable[str]] = None) -> Dict[str, Dict[str, Any]]:
    """`attention` of every name with a feed of its own, from the store."""
    with conn.cursor(cursor_factory=RealDictCursor) as cur:
        cur.execute("SELECT substr(feed, 7) AS name, since FROM news_feeds WHERE feed LIKE 'yahoo:%%' AND since <= %s", (now,))
        since = {prices.canonical(r["name"]): r["since"] for r in cur.fetchall()}
        if names is not None:
            since = {n: a for n, a in since.items() if n in set(names)}
        if not since:
            return {}
        cur.execute("""SELECT id, first_seen_at, published_at, tickers, copy_of FROM news_items WHERE first_seen_at <= %s AND first_seen_at > %s AND tickers && %s""",
                    (now, now - timedelta(days=730), sorted(since)))
        return attention(cur.fetchall(), since, now)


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
