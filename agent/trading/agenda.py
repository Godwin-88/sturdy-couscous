"""Scheduled events and the move that options expect of them (plan HR11, SR5).

Sources: the Federal Reserve's own page, the release dates of FRED (St. Louis Fed; needs the owner's free key, the Bureau of
Labor Statistics' own page shuts programs out), and Yahoo for company results.
No date is ever guessed: a calendar that could not be read, or is over a week old, is *unknown*, which is not the same as
"nothing is planned". Who sells volatility must ask `coming` and refuse when it says unknown."""

from __future__ import annotations

import html
import re
import time
from datetime import date, datetime, timedelta, timezone
from statistics import median
from typing import Any, Callable, Dict, Iterable, List, Mapping, NamedTuple, Optional, Sequence, Tuple

from loguru import logger

from common.connectors import env
from common.db import connect

from . import prices
from ._compat import agent_module
from .quant import vol as engine

US = "US"
AGAIN, OLD = 86400.0, 7 * 86400.0      # seconds: read again after a day, unknown after a week
ENOUGH = 8                              # past events before a move can be called large or small
FED = "https://www.federalreserve.gov/monetarypolicy/fomccalendars.htm"
FRED = "https://api.stlouisfed.org/fred/release/dates"
REPORTS = {10: "Consumer prices (CPI)", 50: "Jobs report", 46: "Producer prices (PPI)"}      # FRED's release numbers
MACRO = {"fed": "Fed decisions", "fred": "price and jobs reports"}
WEIGHT = {"Fed decision": "HIGH", "Consumer prices (CPI)": "HIGH", "Jobs report": "HIGH", "Producer prices (PPI)": "MEDIUM"}
MONTHS = {m: i for i, m in enumerate(("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"), 1)}


class Event(NamedTuple):
    title: str
    day: date
    at: Optional[str]
    estimated: bool = False


class NotSet(LookupError):
    """The source needs a key that the owner has not entered."""


class Unknown(LookupError):
    """Nobody can say what is planned. The text says why."""


# ── sources ──────────────────────────────────────────────────────────────────
def _get(url: str) -> str:
    import httpx
    r = httpx.get(url, timeout=20, follow_redirects=True, headers={"User-Agent": "Mozilla/5.0 (compatible; calendar reader)"})
    r.raise_for_status()
    return r.text


def read_fed(text: str) -> List[Event]:
    """The day a meeting ends, when the decision is published at 14:00. A meeting over two months ends in the second."""
    parts, out = re.split(r"(\d{4}) FOMC Meetings", text), []
    for year, body in zip(parts[1::2], parts[2::2]):
        for month, days in re.findall(r'fomc-meeting__month[^>]*>\s*<strong>([^<]+)</strong>.*?fomc-meeting__date[^>]*>([^<]+)<', body, re.S):
            m = MONTHS.get(html.unescape(month).strip().split("/")[-1].strip()[:3].lower())
            d = re.fullmatch(r"(?:\d{1,2}\s*[-–]\s*)?(\d{1,2})\*?", html.unescape(days).strip())      # "22 (notation vote)" is no meeting
            if m and d:
                out.append(Event("Fed decision", date(int(year), m, int(d[1])), "during"))
    if len(out) < 8:
        raise ValueError(f"{len(out)} Fed meetings found; the page has changed")
    return out


def fred(key: str, now: float, get: Callable[..., Any]) -> List[Event]:
    """Release dates from a month back to a year ahead. These reports come at 8:30, before the session."""
    day, out = _today(now), []
    for number, title in REPORTS.items():
        answer = get(FRED, params={"release_id": number, "api_key": key, "file_type": "json", "sort_order": "asc", "include_release_dates_with_no_data": "true",
                                   "realtime_start": str(day - timedelta(days=31)), "realtime_end": str(day + timedelta(days=366))})
        if answer.status_code != 200:
            raise ConnectionError(f"FRED answered {answer.status_code}")        # the address holds the key: it is never part of an error
        days = {date.fromisoformat(x["date"]) for x in answer.json()["release_dates"]}
        if not any(d >= day for d in days):
            raise ValueError(f"no coming date for {title}")
        out += [Event(title, d, "before") for d in sorted(days)]
    return out


def _fred() -> List[Event]:
    import httpx
    key = env("FRED_API_KEY")
    if not key:
        raise NotSet("FRED")
    try:
        return fred(key, time.time(), lambda url, params: httpx.get(url, params=params, timeout=20))
    except httpx.HTTPError as exc:
        raise ConnectionError(type(exc).__name__) from None


def _part(hhmm: Optional[str]) -> Optional[str]:
    return None if not hhmm else "before" if hhmm < "0930" else "during" if hhmm < "1600" else "after"


def results(symbol: str) -> List[Event]:
    """Past and next results of a company, newest known date of each."""
    import yfinance as yf
    f = yf.Ticker(symbol.replace(".", "-")).get_earnings_dates(limit=24)
    if f is None or f.empty:
        raise ValueError("no dates of results")
    now, out = datetime.now(timezone.utc), {}
    for t in f.index:
        t = t.tz_convert("America/New_York")
        # Midnight stands for "time not known". A date ahead comes without a confirmation, so it is an estimate.
        e = Event("Results", t.date(), _part(t.strftime("%H%M")) if t.hour or t.minute else None, t > now)
        out[e.day] = e
    return sorted(out.values(), key=lambda e: e.day)


SOURCES: Dict[str, Callable[[], List[Event]]] = {"fed": lambda: read_fed(_get(FED)), "fred": _fred}


# ── the store ────────────────────────────────────────────────────────────────
def save(conn, name: str, kind: str, source: str, events: Sequence[Event], now: float) -> int:
    """New dates are added; a day ahead that the source no longer names is closed. The past is never closed."""
    at, day, added = datetime.fromtimestamp(now, timezone.utc), _today(now), 0
    with conn.cursor() as cur:
        cur.execute("SELECT id, title, day, at, estimated FROM calendar_events WHERE name = %s AND source = %s AND dropped_at IS NULL", (name, source))
        have = {(t, d): (i, a, e) for i, t, d, a, e in cur.fetchall()}
        want = {(e.title, e.day): e for e in events}
        for k, (i, a, est) in have.items():
            e = want.get(k)
            if (e is None and k[1] >= day) or (e is not None and ((e.at and e.at != a) or e.estimated != est)):
                cur.execute("UPDATE calendar_events SET dropped_at = %s WHERE id = %s", (at, i))
            elif e is not None:
                del want[k]
        for e in want.values():
            cur.execute("""INSERT INTO calendar_events (name, kind, title, day, at, estimated, source, known_at) VALUES (%s,%s,%s,%s,%s,%s,%s,%s)
                           ON CONFLICT DO NOTHING""", (name, kind, e.title, e.day, e.at, e.estimated, source, at))
            added += cur.rowcount
        cur.execute("""INSERT INTO calendar_loads (name, source, loaded_at, until) VALUES (%s,%s,%s,%s)
                       ON CONFLICT (name, source) DO UPDATE SET loaded_at = EXCLUDED.loaded_at, until = EXCLUDED.until""",
                    (name, source, at, max((e.day for e in events), default=None) if kind == "macro" else None))
    return added


def _today(now: float) -> date:
    return datetime.fromtimestamp(now, timezone.utc).astimezone(agent_module("agency.sessions").NEW_YORK).date()


def _loaded(names: Iterable[str]) -> Dict[Tuple[str, str], Tuple[datetime, Optional[date]]]:
    with connect() as conn, conn.cursor() as cur:
        cur.execute("SELECT name, source, loaded_at, until FROM calendar_loads WHERE name = ANY(%s)", (list(names),))
        return {(n, s): (t, u) for n, s, t, u in cur.fetchall()}


def _class(symbol: str) -> Optional[str]:
    with connect() as conn, conn.cursor() as cur:
        cur.execute("SELECT class FROM assets WHERE symbol = %s", (prices.canonical(symbol),))
        row = cur.fetchone()
    return row[0] if row else None


def refresh(symbols: Iterable[str] = (), now: Optional[float] = None) -> Dict[str, str]:
    """Read what is over a day old: the economic calendar, and the results of these companies. {source or symbol: what happened}"""
    now = time.time() if now is None else now
    stocks = [s for s in dict.fromkeys(symbols) if _class(s) == "stock"]
    have, out = _loaded([US, *stocks]), {}
    due = lambda name, source: (name, source) not in have or now - have[(name, source)][0].timestamp() > AGAIN      # noqa: E731
    jobs = [(US, "macro", s, f) for s, f in SOURCES.items() if due(US, s)] + [(s, "results", "yahoo", lambda s=s: results(s)) for s in stocks if due(s, "yahoo")]
    for name, kind, source, read in jobs:
        key = source if name == US else name
        try:
            events = read()
            with connect() as conn:
                out[key] = f"{save(conn, name, kind, source, events, now)} new"
        except NotSet:
            out[key] = "not set up"
        except Exception as exc:
            logger.warning(f"calendar of {key} not read: {type(exc).__name__}: {str(exc)[:120]}")
            out[key] = "failed"
    return out


def _rows(name: str, day: date, until: date, sources: Sequence[str]) -> List[Dict[str, Any]]:
    with connect() as conn, conn.cursor() as cur:
        cur.execute("""SELECT title, day, at, estimated, source FROM calendar_events WHERE name = %s AND source = ANY(%s) AND dropped_at IS NULL
                       AND day BETWEEN %s AND %s ORDER BY day, title""", (name, list(sources), day, until))
        return [dict(zip(("title", "day", "at", "estimated", "source"), r)) for r in cur.fetchall()]


def reports(until: date, now: Optional[float] = None) -> Tuple[List[Dict[str, Any]], List[str]]:
    """(economic reports from today to `until`, what is not known and why)."""
    now = time.time() if now is None else now
    have, good, unknown = _loaded([US]), [], []
    for s, what in MACRO.items():
        t, reach = have.get((US, s), (None, None))
        if t is not None and now - t.timestamp() <= OLD and reach and reach >= until:
            good.append(s)
        elif s == "fred" and not env("FRED_API_KEY"):
            unknown.append(f"the dates of {what} are not known: enter a free FRED key under Settings, Connections")
        else:
            unknown.append(f"the dates of {what} are not known: their source did not answer or does not reach that far")
    return _rows(US, _today(now), until, good), unknown


def coming(symbol: str, until: date, now: Optional[float] = None) -> List[Dict[str, Any]]:
    """Results of `symbol` from today to `until`. Raises `Unknown`."""
    now = time.time() if now is None else now
    name, day = prices.canonical(symbol), _today(now)
    kind = _class(name)
    if kind in ("fund", "crypto"):
        return []                        # has no results of its own
    if kind is None:
        raise Unknown(f"{name} is not in the asset list")
    t, _ = _loaded([name]).get((name, "yahoo"), (None, None))
    if t is None or now - t.timestamp() > OLD:
        raise Unknown(f"the calendar of {name} could not be read{'' if t is None else ' for a week'}")
    rows = _rows(name, day, until, ["yahoo"])
    if not rows:
        # No date although a quarter has gone by since the last results: the next ones are not announced, so unknown.
        with connect() as conn, conn.cursor() as cur:
            cur.execute("SELECT min(day) FILTER (WHERE day >= %s), max(day) FILTER (WHERE day < %s) FROM calendar_events WHERE name = %s AND dropped_at IS NULL", (day, day, name))
            ahead, last = cur.fetchone()
        if ahead is None and (last is None or until >= last + timedelta(days=80)):
            raise Unknown(f"the next results of {name} have no date yet")
    return rows


# ── the move ─────────────────────────────────────────────────────────────────
def past_moves(symbol: str, now: Optional[float] = None) -> List[Dict[str, Any]]:
    """Close-to-close move over each past publication of results, oldest first. One without a time of day is left out."""
    now = time.time() if now is None else now
    name, day = prices.canonical(symbol), _today(now)
    with connect() as conn, conn.cursor() as cur:
        cur.execute("""SELECT day, at FROM calendar_events WHERE name = %s AND kind = 'results' AND dropped_at IS NULL AND NOT estimated AND day < %s
                       AND at IS NOT NULL ORDER BY day""", (name, day))
        rows = cur.fetchall()
    if not rows:
        return []
    f = prices.load([name], rows[0][0] - timedelta(days=10), now=now).get(name)
    if f is None:
        return []
    s, close, out = agent_module("agency.sessions"), f["Close"], []
    for d, at in rows:
        first = s.add(d, 0) if at == "after" else s.add(s.add(d, 0), -1)        # the last close that did not know them
        a, b = close.get(first), close.get(s.add(first, 1))
        if a and b:
            out.append({"day": d, "move": float(b / a - 1)})
    return out


def move(symbol: str, fitted: Optional[Mapping[str, Any]], until: date, now: Optional[float] = None) -> Optional[Dict[str, Any]]:
    """The next results up to `until`, what options expect of them and what they did before; None without one. Raises `Unknown`.

    Expected move from two expiries after the event (engine `vol.event`): σ_E² = (σ₁² − σ₂²)·T₁T₂/(T₂ − T₁), and the mean
    absolute move is √(2/π)·σ_E (Sinclair 3.2 to 3.4)."""
    ahead = coming(symbol, until, now)
    if not ahead:
        return None
    e, past = ahead[0], [abs(m["move"]) for m in past_moves(symbol, now)]
    out: Dict[str, Any] = {**e, "past": {"n": len(past), "median": median(past), "low": min(past), "high": max(past)} if past else {"n": 0},
                           "implied_move": None, "between": None, "why": None}
    after = [x for x in (fitted or {}).get("expiries", []) if date.fromisoformat(x["expiry"]) > e["day"]
             or (date.fromisoformat(x["expiry"]) == e["day"] and e["at"] in ("before", "during"))]
    if len(after) < 2:
        out["why"] = "two expiries after the results are needed"
        return out
    a, b = after[0], after[1]
    near, far = engine.at(fitted["surface"], [(0.0, a["tau"]), (0.0, b["tau"])])
    got = engine.event(near, a["tau"], far, b["tau"])
    out.update(implied_move=got["move"], between=got["between"], why=None if got["move"] else "no event is priced")
    return out


def sells_event(symbol: str, expiry: date, fitted: Callable[[], Optional[Mapping[str, Any]]], cost: float, now: Optional[float] = None) -> Optional[str]:
    """Why volatility of `symbol` must not be sold to `expiry`, or None. `cost`: the round trip as a share of the price.

    Sold over results only when options expect a larger move than the median of at least eight past ones, costs included."""
    try:
        if not coming(symbol, expiry, now):
            return None
        m = move(symbol, fitted(), expiry, now)
    except Unknown as exc:
        return str(exc)
    when = f"results on {m['day']:%d %b} are before the expiry"
    if m["past"]["n"] < ENOUGH:
        return f"{when}, and only {m['past']['n']} past moves are known"
    if m["implied_move"] is None:
        return f"{when}, and {m['why']}"
    if m["implied_move"] <= m["past"]["median"] + cost:
        return f"{when}: options expect {m['implied_move']:.1%}, past results moved it {m['past']['median']:.1%}"
    return None
