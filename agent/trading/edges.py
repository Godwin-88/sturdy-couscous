"""Links between companies and funds, each with its dates (plan GDR3).

A link is a statement that was true from one day to another and known from a third moment on. Whoever tests
something at time t may use only what was known at t: `at(conn, t)` gives exactly that, and `known_by` refuses the rest.
Postgres holds the truth; the picture in Neo4j is redrawn from it. Built once a week for the companies of the S&P 500
(from the fund's own daily list) and every name in use.

  SAME_SECTOR   weight 1
  HELD_WITH     sum over funds of the smaller of the two holdings, each fund divided by its number of holdings, so
                that a fund of everything says little. The nearest TOP for each name.
  NAMED_WITH    number of stories that name both, at least 3 in 20 sessions
  MOVES_WITH    the 6 nearest by correlation of daily returns over 252 sessions *after* removing the market
                (residuals of the regression on SPY; what is left of the market's correlation would link everything)
  SUPPLIES      a company to a customer its annual report names, weight = the share of revenue it states. The SEC wants
                a contact address from automated readers: off until the owner enters one (Settings, SEC EDGAR).
"""

from __future__ import annotations

import io
import re
import time
import zipfile
from datetime import date, datetime, timedelta, timezone
from html import unescape
from itertools import combinations
from typing import Any, Callable, Dict, Iterable, List, Mapping, NamedTuple, Optional, Sequence, Tuple
from xml.etree import ElementTree

import httpx
import numpy as np
from loguru import logger
from psycopg2.extras import RealDictCursor, execute_values

from common import clock
from common.connectors import values
from common.db import connect

from . import market, names, news, prices, register, screener
from ._compat import agent_module

WEEK_S = 6.9 * 86400
SESSIONS, NEAREST, TOP, MIN_WEIGHT, MIN_STORIES, NAMED_DAYS = 252, 6, 10, 1e-4, 3, 20
MARKET = "SPY"
FUNDS = ("SPY", "DIA", "XLK", "XLF", "XLE", "XLV", "XLI", "XLY", "XLP", "XLU", "XLB", "XLRE", "XLC")
_FUND_URL = "https://www.ssga.com/us/en/intermediary/library-content/products/fund-data/etfs/us/holdings-daily-us-en-{}.xlsx"
_MAX_FILE = 8_000_000


class Edge(NamedTuple):
    a: str
    b: str
    weight: float
    since: Optional[date] = None      # None: not known, so from today
    known: Optional[datetime] = None  # when the source made it public; None: now


# ── pure ─────────────────────────────────────────────────────────────────────
def _pair(a: str, b: str) -> Tuple[str, str]:
    return (a, b) if a < b else (b, a)


def same_sector(sectors: Mapping[str, Optional[str]]) -> List[Edge]:
    by: Dict[str, List[str]] = {}
    for s, sector in sectors.items():
        if sector:
            by.setdefault(sector, []).append(s)
    return [Edge(a, b, 1.0) for v in by.values() for a, b in combinations(sorted(v), 2)]


def held_with(funds: Mapping[str, Tuple[date, Mapping[str, float]]], top: int = TOP) -> List[Edge]:
    """`funds`: {fund: (day, {name: share of the fund, 0 to 1})}."""
    w: Dict[Tuple[str, str], float] = {}
    since: Dict[Tuple[str, str], date] = {}
    for day, held in funds.values():
        own = {k: v for k, v in held.items() if v > 0}
        for a, b in combinations(sorted(own), 2):
            w[a, b] = w.get((a, b), 0.0) + min(own[a], own[b]) / len(own)
            since[a, b] = min(since.get((a, b), day), day)
    near: Dict[str, List[Tuple[float, str]]] = {}
    for (a, b), x in w.items():
        near.setdefault(a, []).append((x, b))
        near.setdefault(b, []).append((x, a))
    keep = {_pair(s, o) for s, v in near.items() for x, o in sorted(v, key=lambda t: (-t[0], t[1]))[:top] if x >= MIN_WEIGHT}
    return [Edge(a, b, round(w[a, b], 8), since[a, b]) for a, b in sorted(keep)]


def moves_with(returns: Mapping[str, Sequence[float]], market: Sequence[float], nearest: int = NEAREST) -> List[Edge]:
    """Correlation of what is left of each name's returns after a regression on the market. All series on the same days."""
    syms = sorted(returns)
    if len(syms) < 2:
        return []
    m = np.asarray(market, float) - np.mean(market)
    x = np.asarray([returns[s] for s in syms], float)
    x = x - x.mean(axis=1, keepdims=True)
    e = x - np.outer(x @ m / (m @ m), m)
    size = np.sqrt((e * e).sum(axis=1))
    ok = size > 1e-9 * np.sqrt((x * x).sum(axis=1) + 1e-300)      # the market itself leaves nothing
    size[~ok] = 1.0
    c = (e @ e.T) / np.outer(size, size)
    c[~ok, :] = c[:, ~ok] = -2.0
    np.fill_diagonal(c, -2.0)
    out = {}
    for i, s in enumerate(syms):
        if ok[i]:
            for j in np.argsort(-c[i], kind="stable")[:nearest]:
                if c[i, j] > 0:
                    out[_pair(s, syms[j])] = round(float(c[i, j]), 6)
    return [Edge(a, b, v) for (a, b), v in sorted(out.items())]


def named_with(stories: Iterable[Mapping[str, Any]], least: int = MIN_STORIES) -> List[Edge]:
    n: Dict[Tuple[str, str], int] = {}
    for s in stories:
        if 2 <= len(s["tickers"]) <= news.MAX_NAMES:
            for p in combinations(sorted(s["tickers"]), 2):
                n[p] = n.get(p, 0) + 1
    return [Edge(a, b, float(k)) for (a, b), k in sorted(n.items()) if k >= least]


_SHARE = re.compile(r"(\d{1,2}(?:\.\d+)?)\s?%\s+(?:and \d[\d.]*\s?%\s+)?of\s+(?:our|its|the company['\u2019]s|total|consolidated|net|\s)*\s*(?:revenues?|sales)", re.I)


def supplies(report: str, company: str, find: Callable[[str], Iterable[str]]) -> Dict[str, float]:
    """{customer: share of revenue} from the text of an annual report: a sentence that names a customer we know and a
    share of revenue. Two names or two shares in one sentence leave open which belongs to which, so it is skipped."""
    text = re.sub(r"\s+", " ", unescape(re.sub(r"<[^>]+>", " ", report)))
    out: Dict[str, float] = {}
    for s in re.split(r"(?<=[a-z)%\d][.;])\s+(?=[A-Z])", text):
        if len(s) > 1200 or not re.search(r"customer|accounted for|represented", s, re.I):
            continue
        share = _SHARE.findall(s)
        who = [n for n in find(s) if n != company]
        if len(share) == 1 and len(who) == 1 and 0 < float(share[0]) <= 100:
            out[who[0]] = max(out.get(who[0], 0.0), round(float(share[0]) / 100, 6))
    return out


def read_fund(data: bytes) -> Tuple[date, Dict[str, float]]:
    """(day, {name: share}) from the fund's own Excel file. Raises ValueError if it does not look like one."""
    ns = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
    z = zipfile.ZipFile(io.BytesIO(data))
    if sum(i.file_size for i in z.infolist()) > 10 * _MAX_FILE:
        raise ValueError("the file is too large")
    shared = ["".join(t.text or "" for t in si.iter(ns + "t")) for si in ElementTree.fromstring(z.read("xl/sharedStrings.xml"))]
    day, cols, held = None, None, {}
    for r in ElementTree.fromstring(z.read("xl/worksheets/sheet1.xml")).iter(ns + "row"):
        cell = {}
        for c in r:
            v = c.find(ns + "v")
            text = "".join(t.text or "" for t in c.iter(ns + "t")) if v is None else shared[int(v.text)] if c.get("t") == "s" else v.text
            cell[re.sub(r"\d", "", c.get("r") or "")] = (text or "").strip()
        if m := re.search(r"As of (\d{1,2}-\w{3}-\d{4})", " ".join(cell.values())):
            day = datetime.strptime(m.group(1), "%d-%b-%Y").date()
        elif cols is None and {"Ticker", "Weight"} <= set(cell.values()):
            cols = {v: k for k, v in cell.items()}
        elif cols:
            s, w = cell.get(cols["Ticker"], ""), cell.get(cols["Weight"], "")
            if re.fullmatch(r"[A-Z]{1,5}([./][A-Z])?", s) and re.fullmatch(r"[\d.]+(E-?\d+)?", w):
                held[prices.canonical(s)] = held.get(prices.canonical(s), 0.0) + float(w) / 100
    if day is None or len(held) < 10 or not 0.9 <= sum(held.values()) <= 1.05:
        raise ValueError("the list of holdings is not complete")
    return day, held


# ── store ────────────────────────────────────────────────────────────────────
def keep(conn, type_: str, edges: Iterable[Edge], source: str, now: datetime, tolerance: float = 0.0) -> Dict[str, int]:
    """Today's links of one type. New ones are added; a changed or ended one closes its row and adds the next."""
    want = {(e.a, e.b): e for e in edges}
    today = now.astimezone(timezone.utc).date()
    with conn.cursor() as cur:
        cur.execute("SELECT pg_advisory_xact_lock(hashtext('graph_edges:' || %s))", (type_,))
        cur.execute("SELECT id, from_symbol, to_symbol, weight, source, valid_from FROM graph_edges WHERE type = %s AND replaced_at IS NULL AND valid_to IS NULL", (type_,))
        have = {(a, b): (i, w, s, d) for i, a, b, w, s, d in cur.fetchall()}
        ended = [k for k in have if k not in want]
        moved = [k for k in have if k in want and abs(want[k].weight - have[k][1]) > tolerance]
        gone = [have[k][0] for k in ended + moved]
        if gone:
            cur.execute("UPDATE graph_edges SET replaced_at = %s WHERE id = ANY(%s)", (now, gone))
        # What ended was true until today, with the weight it had; a change of weight starts a new stretch today.
        rows = [(*k, type_, have[k][1], have[k][2], have[k][3], max(today, have[k][3]), now) for k in ended + moved]
        rows += [(*k, type_, want[k].weight, source, today, None, now) for k in moved]
        rows += [(*k, type_, e.weight, source, min(e.since or today, today), None, min(e.known or now, now)) for k, e in want.items() if k not in have]
        if rows:
            execute_values(cur, "INSERT INTO graph_edges (from_symbol, to_symbol, type, weight, source, valid_from, valid_to, known_at) VALUES %s", rows, page_size=2000)
    return {"new": len(want) - len(have) + len(ended), "changed": len(moved), "ended": len(ended), "links": len(want)}


def at(conn, known: datetime, on: Optional[date] = None, types: Optional[Sequence[str]] = None, symbol: Optional[str] = None) -> List[Dict[str, Any]]:
    """The links that were true on a day (default: that of `known`), as they were known at a moment."""
    if known.tzinfo is None:
        raise ValueError("the moment needs a time zone")
    on = on or known.astimezone(timezone.utc).date()
    with conn.cursor(cursor_factory=RealDictCursor) as cur:
        cur.execute("""SELECT from_symbol, to_symbol, type, weight, source, valid_from, valid_to, known_at FROM graph_edges
                       WHERE known_at <= %(k)s AND (replaced_at IS NULL OR replaced_at > %(k)s) AND valid_from <= %(d)s AND (valid_to IS NULL OR valid_to > %(d)s)
                         AND (%(t)s::text[] IS NULL OR type = ANY(%(t)s)) AND (%(s)s::text IS NULL OR %(s)s IN (from_symbol, to_symbol))
                       ORDER BY type, weight DESC, from_symbol, to_symbol""",
                    {"k": known, "d": on, "t": list(types) if types else None, "s": prices.canonical(symbol) if symbol else None})
        return [dict(r) for r in cur.fetchall()]


class LookAhead(ValueError):
    """A test used something that nobody knew yet."""


def known_by(edges: Iterable[Mapping[str, Any]], t: datetime) -> List[Mapping[str, Any]]:
    """The same links, or LookAhead if one was not known at `t`. For whoever gets links from somewhere else than `at`."""
    rows = list(edges)
    for e in rows:
        if e["known_at"] > t:
            raise LookAhead(f"the link {e['from_symbol']}, {e['to_symbol']} was known from {e['known_at']:%Y-%m-%d %H:%M}, not at {t:%Y-%m-%d %H:%M}")
    return rows


# ── building ─────────────────────────────────────────────────────────────────
def _used(conn) -> List[str]:
    with conn.cursor() as cur:
        cur.execute("""SELECT symbol FROM universe_members WHERE to_date IS NULL
                       UNION SELECT ticker FROM positions WHERE status = 'open' AND asset_class NOT ILIKE '%%option%%' AND ticker NOT LIKE 'EC:%%'""")
        return sorted({prices.canonical(r[0]) for r in cur.fetchall()})


def _funds() -> Dict[str, Tuple[date, Dict[str, float]]]:
    out = {}
    with httpx.Client(timeout=30.0, follow_redirects=True, headers={"User-Agent": "Mozilla/5.0"}) as http:
        for f in FUNDS:
            for wait in (2, 5, None):           # the site now and then drops an open connection
                try:
                    r = http.get(_FUND_URL.format(f.lower()))
                    break
                except httpx.TransportError:
                    if wait is None:
                        raise
                    time.sleep(wait)
            r.raise_for_status()
            if len(r.content) > _MAX_FILE:
                raise ValueError(f"the list of {f} is too large")
            out[f] = read_fund(r.content)
    return out


def _returns(symbols: Sequence[str], now: float) -> Tuple[Dict[str, List[float]], List[float]]:
    """Daily returns on the days that every kept name has, and the market's. A name with a gap is left out."""
    end = market.last_session(now)
    start = end - timedelta(days=int(SESSIONS * 1.5) + 10)
    http = screener._http() if screener.connected() else None
    if http is not None:
        with http:
            got = {s: {day: close for day, close, _ in v} for s, v in screener.bars(http, sorted({s for s in symbols if "/" not in s} | {MARKET}), start, end).items()}
    else:
        with connect() as conn:
            used = _used(conn)
        got = {s: {d: float(v) for d, v in f["Close"].items()} for s, f in prices.load([*used, MARKET], start, now=now).items()}
    days = sorted(got.get(MARKET, {}))[-(SESSIONS + 1):]
    if len(days) < SESSIONS + 1:
        raise ValueError(f"the market has only {len(days)} days of prices")
    line = lambda c: [c[b] / c[a] - 1.0 for a, b in zip(days, days[1:])]
    full = {s: line(c) for s, c in got.items() if s != MARKET and all(d in c and c[d] > 0 for d in days)}
    return full, line(got[MARKET])


def _customers(symbols: Sequence[str], contact: str) -> Dict[str, List[Edge]]:
    """{company: links} from the newest annual report of each stock. The SEC allows 10 requests a second."""
    out: Dict[str, List[Edge]] = {}
    with httpx.Client(timeout=60.0, follow_redirects=True, headers={"User-Agent": f"GraphAlpha {contact}"}) as http:
        def get(url: str) -> httpx.Response:
            time.sleep(0.15)
            r = http.get(url)
            r.raise_for_status()
            return r

        cik = {str(v["ticker"]).upper().replace("-", "."): int(v["cik_str"]) for v in get("https://www.sec.gov/files/company_tickers.json").json().values()}
        for s in symbols:
            if s not in cik:
                continue
            try:
                f = get(f"https://data.sec.gov/submissions/CIK{cik[s]:010d}.json").json()["filings"]["recent"]
                i = f["form"].index("10-K")
                text = get(f"https://www.sec.gov/Archives/edgar/data/{cik[s]}/{f['accessionNumber'][i].replace('-', '')}/{f['primaryDocument'][i]}").text
            except (ValueError, KeyError, httpx.HTTPError) as exc:
                logger.info(f"annual report of {s} not read: {type(exc).__name__}")
                continue
            public = datetime.fromisoformat(f["acceptanceDateTime"][i].replace("Z", "+00:00"))
            out[s] = [Edge(s, c, w, date.fromisoformat(f["reportDate"][i]), public) for c, w in supplies(text, s, names.company).items()]
    return out


def _run(type_: str, now: datetime, work: Callable[[], str], every: float = WEEK_S) -> None:
    """Once a week; one kind that fails is tried again after 6 hours and does not stop the others."""
    with connect() as conn, conn.cursor() as cur:
        cur.execute("SELECT EXTRACT(EPOCH FROM %s - ran_at), says FROM graph_edge_runs WHERE type = %s", (now, type_))
        r = cur.fetchone()
    if r and float(r[0]) < (6 * 3600 if r[1].startswith("Failed") else every):
        return
    try:
        says = work()
    except Exception as exc:
        says = f"Failed: {type(exc).__name__}: {str(exc)[:200]}"
        logger.warning(f"links {type_}: {says}")
    with connect() as conn, conn.cursor() as cur:
        cur.execute("""INSERT INTO graph_edge_runs (type, ran_at, says) VALUES (%s, %s, %s)
                       ON CONFLICT (type) DO UPDATE SET ran_at = EXCLUDED.ran_at, says = EXCLUDED.says""", (type_, now, says))


def refresh(now: Optional[datetime] = None) -> None:
    """What is due. Downloads happen outside a transaction."""
    now = now or clock.utc()
    funds: Dict[str, Tuple[date, Dict[str, float]]] = {}

    def scope() -> List[str]:
        if not funds:
            funds.update(_funds())
        with connect() as conn:
            return sorted(set(funds[MARKET][1]) | set(_used(conn)))

    def store(type_: str, edges: Iterable[Edge], source: str, tolerance: float = 0.0) -> str:
        with connect(60) as conn:
            r = keep(conn, type_, edges, source, now, tolerance)
        return f"{r['links']} links: {r['new']} new, {r['changed']} changed, {r['ended']} ended"

    def sectors() -> str:
        return store("SAME_SECTOR", same_sector(register.sectors(scope())), "asset register")

    def holdings() -> str:
        scope()
        return store("HELD_WITH", held_with(funds), "State Street funds", 1e-3)

    def moves() -> str:
        r, m = _returns(scope(), now.timestamp())
        return store("MOVES_WITH", moves_with(r, m), "daily prices", 0.02) + f"; {len(r)} names with a full year"

    def named() -> str:
        first = agent_module("agency.sessions").add(market.last_session(now.timestamp()), -NAMED_DAYS)
        with connect() as conn:
            rows = news.recent(conn, now, now - datetime(first.year, first.month, first.day, tzinfo=timezone.utc), limit=50_000)
        return store("NAMED_WITH", named_with(news.stories(rows)), "news")

    def customers() -> str:
        contact = values("sec_edgar").get("contact")
        if not contact:
            return "Off: the SEC wants a contact address (Settings, Connections, SEC EDGAR)"
        with connect() as conn, conn.cursor() as cur:
            cur.execute("SELECT symbol FROM assets WHERE class = 'stock' AND symbol = ANY(%s)", (_used(conn),))
            mine = [r[0] for r in cur.fetchall()]
        got = _customers(mine, contact)
        return store("SUPPLIES", [e for v in got.values() for e in v], "annual reports") + f"; {len(got)} reports read"

    for type_, work in (("SAME_SECTOR", sectors), ("HELD_WITH", holdings), ("MOVES_WITH", moves), ("NAMED_WITH", named), ("SUPPLIES", customers)):
        _run(type_, now, work)
