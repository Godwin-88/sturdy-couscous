"""One asset register (plan AR2): what each name is, on which calendar it trades, and whether it can be traded.

Filled from the broker's own list when Alpaca is set up, and name by name from Yahoo's profile otherwise.
A name nobody knows, one not quoted in dollars and one whose record is over 3 days old take no new risk;
the gate asks through `problems`. Universes are named lists or saved filters whose members carry dates.
"""

from __future__ import annotations

import json
from datetime import date, datetime, timedelta, timezone
from typing import Any, Dict, Iterable, List, Mapping, Optional

from loguru import logger
from psycopg2.extras import RealDictCursor, execute_values

from common import clock
from common.db import connect

from . import assets, prices
from ._compat import agent_module

AGENT = "Agent"            # the universe the agent may take new positions in
STALE_DAYS = 3
REFRESH_SECONDS = 20 * 3600
OPTIMISE_DAYS = 250
VOLUME_DAYS = 20

# Names that work before any source was asked (tests, backtests without a database), with their sector.
# Everything else, and everything after the first refresh, comes from the table.
STARTER: Dict[str, tuple] = {
    "SPY": ("SPDR S&P 500 ETF", "fund", "Broad market"), "QQQ": ("Invesco QQQ Trust", "fund", "Broad market"),
    "IWM": ("iShares Russell 2000 ETF", "fund", "Broad market"), "DIA": ("SPDR Dow Jones ETF", "fund", "Broad market"),
    "XLK": ("Technology Select Sector SPDR", "fund", "Technology"), "XLF": ("Financial Select Sector SPDR", "fund", "Financials"),
    "XLE": ("Energy Select Sector SPDR", "fund", "Energy"), "XLV": ("Health Care Select Sector SPDR", "fund", "Health Care"),
    "XLI": ("Industrial Select Sector SPDR", "fund", "Industrials"), "XLY": ("Consumer Discretionary Select Sector SPDR", "fund", "Consumer Discretionary"),
    "XLP": ("Consumer Staples Select Sector SPDR", "fund", "Consumer Staples"), "XLU": ("Utilities Select Sector SPDR", "fund", "Utilities"),
    "XLB": ("Materials Select Sector SPDR", "fund", "Materials"), "XLRE": ("Real Estate Select Sector SPDR", "fund", "Real Estate"),
    "XLC": ("Communication Services Select Sector SPDR", "fund", "Communication Services"),
    "GLD": ("SPDR Gold Shares", "fund", "Commodities"), "SLV": ("iShares Silver Trust", "fund", "Commodities"),
    "USO": ("United States Oil Fund", "fund", "Commodities"), "UNG": ("United States Natural Gas Fund", "fund", "Commodities"),
    "TLT": ("iShares 20+ Year Treasury Bond ETF", "fund", "Bonds"), "IEF": ("iShares 7-10 Year Treasury Bond ETF", "fund", "Bonds"),
    "HYG": ("iShares High Yield Corporate Bond ETF", "fund", "Bonds"), "LQD": ("iShares Investment Grade Corporate Bond ETF", "fund", "Bonds"),
    "BTC/USD": ("Bitcoin", "crypto", "Crypto"), "ETH/USD": ("Ethereum", "crypto", "Crypto"),
}
_SAME = {"Financial Services": "Financials", "Consumer Cyclical": "Consumer Discretionary", "Consumer Defensive": "Consumer Staples",
         "Basic Materials": "Materials", "Healthcare": "Health Care"}
_FUND = [("energy", "Energy"), ("technology", "Technology"), ("financial", "Financials"), ("health", "Health Care"), ("utilities", "Utilities"),
         ("real estate", "Real Estate"), ("industrial", "Industrials"), ("communication", "Communication Services"), ("consumer cyclical", "Consumer Discretionary"),
         ("consumer defensive", "Consumer Staples"), ("natural resources", "Materials"), ("commodit", "Commodities"), ("precious metals", "Commodities"),
         ("digital assets", "Crypto"), ("government", "Bonds"), ("bond", "Bonds"), ("treasury", "Bonds"), ("credit", "Bonds")]


def sector_of(kind: str, sector: Optional[str], category: Optional[str]) -> Optional[str]:
    """One vocabulary for all sources. An ordinary fund is 'Broad market'; an unknown sector stays unknown."""
    if kind == "crypto":
        return "Crypto"
    if kind == "fund":
        c = (category or "").lower()
        return next((name for key, name in _FUND if key in c), "Broad market" if c else None)
    return _SAME.get(sector or "", sector or None)


def _ts(now: float) -> datetime:
    return datetime.fromtimestamp(now, tz=timezone.utc)


# ── sources ──────────────────────────────────────────────────────────────────
def _profile(symbol: str) -> Optional[Dict[str, Any]]:
    """Yahoo's profile, or None if it does not know the name. A connection error is raised."""
    import yfinance as yf
    try:
        i = yf.Ticker(symbol.replace("/", "-").replace(".", "-")).info or {}
    except Exception as exc:
        if "404" in str(exc) or "Not Found" in str(exc):
            return None
        raise
    kind = {"EQUITY": "stock", "ETF": "fund", "MUTUALFUND": None, "CRYPTOCURRENCY": "crypto"}.get(i.get("quoteType") or "")
    if kind is None or (kind == "crypto") != symbol.endswith("/USD"):
        return None
    return {"symbol": symbol, "name": i.get("longName") or i.get("shortName") or symbol, "class": kind, "exchange": i.get("exchange"),
            "currency": i.get("currency") or "?", "sector": sector_of(kind, i.get("sector"), i.get("category"))}


def _broker_list() -> Optional[List[Dict[str, Any]]]:
    """Every active name at Alpaca, or None if it is not set up."""
    client = agent_module("alpaca_client").alpaca
    if not client.is_configured():
        return None
    out = []
    # As plain data: alpaca-py refuses the whole list when it holds one exchange it does not know (TXSE, 2026).
    for a in client.client.get("/assets", {"status": "active"}):
        cls, s = a.get("class"), prices.canonical(str(a.get("symbol") or ""))
        if cls not in ("us_equity", "crypto") or assets.classify(s)[0] != ("crypto" if cls == "crypto" else "equity"):
            continue
        out.append({"symbol": s, "name": a.get("name") or s, "class": "crypto" if cls == "crypto" else "stock", "exchange": a.get("exchange"),
                    "currency": "USD", "tradable": a.get("tradable") is True, "shortable": a.get("shortable") is True,
                    "fractionable": a.get("fractionable") is True, "sector": "Crypto" if cls == "crypto" else None})
    return out


def _put(cur, rows: Iterable[Mapping[str, Any]], source: str, now: float) -> None:
    cols = ("symbol", "name", "class", "exchange", "currency", "sector", "tradable", "shortable", "fractionable")
    data = [tuple(r.get(c) for c in cols) + ("every_day" if r["class"] == "crypto" else "nyse", source, _ts(now)) for r in rows]
    # The broker does not say what is a fund or which sector; Yahoo does not say what the broker trades. Each keeps the other's facts.
    keep_class = "assets.class" if source == "alpaca" else "EXCLUDED.class"
    execute_values(cur, f"""INSERT INTO assets ({', '.join(cols)}, calendar, source, updated_at) VALUES %s
        ON CONFLICT (symbol) DO UPDATE SET name = EXCLUDED.name, class = {keep_class}, exchange = COALESCE(EXCLUDED.exchange, assets.exchange),
            currency = EXCLUDED.currency, sector = COALESCE(EXCLUDED.sector, assets.sector), tradable = COALESCE(EXCLUDED.tradable, assets.tradable),
            shortable = COALESCE(EXCLUDED.shortable, assets.shortable), fractionable = COALESCE(EXCLUDED.fractionable, assets.fractionable),
            source = EXCLUDED.source, updated_at = EXCLUDED.updated_at""", data, page_size=1000)


# ── keeping it up to date ────────────────────────────────────────────────────
def ensure(symbols: Iterable[str], now: Optional[float] = None) -> Dict[str, str]:
    """Look up what is missing or a day old. Returns the names without a record, with the reason."""
    now = clock.now() if now is None else now
    names = sorted({prices.canonical(s) for s in symbols})
    with connect() as conn, conn.cursor() as cur:
        cur.execute("SELECT symbol, EXTRACT(EPOCH FROM updated_at), profile_at IS NOT NULL FROM assets WHERE symbol = ANY(%s)", (names,))
        have = {s: float(t) if profiled else 0.0 for s, t, profiled in cur.fetchall()}
    why: Dict[str, str] = {}
    for s in names:
        if s in have and now - have[s] < REFRESH_SECONDS:
            continue
        try:
            found = _profile(s)
        except Exception as exc:
            logger.warning(f"asset register: {s} could not be looked up: {type(exc).__name__}")
            if s not in have:
                why[s] = "not in the asset register, and its source did not answer"
            continue
        if found is None:
            if s not in have:
                why[s] = "not in the asset register: no source knows it"
            continue   # an old record goes stale and then refuses new risk
        with connect() as conn, conn.cursor() as cur:
            _put(cur, [found], "yahoo", now)
            cur.execute("UPDATE assets SET profile_at = updated_at WHERE symbol = %s", (s,))
    return why


def refresh_all(now: Optional[float] = None) -> Dict[str, int]:
    """Once a day (agent): the broker's whole list, then the names in use with their volume and first price."""
    now = clock.now() if now is None else now
    listed = None
    try:
        listed = _broker_list()
    except Exception as exc:
        logger.warning(f"asset register: the broker's list is not available: {type(exc).__name__}")
    if listed:
        with connect(60) as conn, conn.cursor() as cur:
            _put(cur, listed, "alpaca", now)
            # A name that left the list can no longer be traded. Half a list is not believed.
            cur.execute("SELECT count(*) FROM assets WHERE tradable")
            if len(listed) >= cur.fetchone()[0] / 2:
                cur.execute("UPDATE assets SET tradable = FALSE, updated_at = %s WHERE tradable AND NOT (symbol = ANY(%s))", (_ts(now), [a["symbol"] for a in listed]))
    with connect() as conn, conn.cursor() as cur:
        cur.execute("""SELECT symbol FROM universe_members WHERE to_date IS NULL
                       UNION SELECT ticker FROM positions WHERE status = 'open' AND asset_class NOT ILIKE '%%option%%' AND ticker NOT LIKE 'EC:%%'""")
        used = sorted({prices.canonical(r[0]) for r in cur.fetchall()})
    ensure(used, now)
    measure(used, now)
    with connect() as conn, conn.cursor() as cur:
        for uid, _, f in _universes(cur):
            if f:
                _follow(cur, uid, f, _day(now))
    return {"listed": len(listed or []), "used": len(used)}


def measure(symbols: Iterable[str], now: Optional[float] = None) -> None:
    """Median dollar volume of the last 20 finished days, and the first price we hold."""
    now = clock.now() if now is None else now
    names = list(symbols)
    if not names:
        return
    got = prices.load(names, _day(now) - timedelta(days=760), now=now, adjusted=False)
    with connect() as conn, conn.cursor() as cur:
        for s, f in got.items():
            traded = float((f["Close"] * f["Volume"]).iloc[-VOLUME_DAYS:].median()) if len(f) >= VOLUME_DAYS else None
            cur.execute("""UPDATE assets SET dollar_volume = COALESCE(%s, dollar_volume), first_price = LEAST(first_price, %s) WHERE symbol = %s""",
                        (traded, f.index[0], prices.canonical(s)))


def _day(now: float) -> date:
    from . import market
    return market.today(now)


# ── questions ────────────────────────────────────────────────────────────────
_answers: Dict[str, tuple] = {}


def problems(symbols: Iterable[str], now: float, fetch: bool = True) -> Dict[str, str]:
    """Why a name takes no new risk; empty if all may. With `fetch` False only what an earlier call found is used."""
    out: Dict[str, str] = {}
    names = {s: prices.canonical(s) for s in symbols}
    if fetch and names:
        try:
            lost = ensure(names.values(), now)
            with connect() as conn, conn.cursor(cursor_factory=RealDictCursor) as cur:
                cur.execute("SELECT symbol, currency, tradable, EXTRACT(EPOCH FROM updated_at) AS at FROM assets WHERE symbol = ANY(%s)", (list(names.values()),))
                rows = {r["symbol"]: r for r in cur.fetchall()}
            for s in set(names.values()):
                _answers[s] = (now, _judge(rows.get(s), lost.get(s), now))
        except Exception as exc:
            logger.error(f"asset register unavailable: {exc}")
            for s in names.values():
                _answers[s] = (now, "asset register unavailable")
    for asked, s in names.items():
        at, why = _answers.get(s, (0.0, None))
        if s not in _answers or now - at > 86400:
            why = "not looked up in the asset register"
        if why:
            out[asked] = why
    return out


def _judge(r: Optional[Mapping[str, Any]], lost: Optional[str], now: float) -> Optional[str]:
    if r is None:
        return lost or "not in the asset register"
    if r["currency"] != "USD":
        return f"quoted in {r['currency']}, not in dollars"
    if r["tradable"] is False:
        return "the broker does not trade it"
    days = (now - float(r["at"])) / 86400
    return f"its asset record is {days:.0f} days old" if days > STALE_DAYS else None


def funds(symbols: Iterable[str]) -> set:
    """The names known to be funds, by the name asked for. Unknown: not a fund."""
    names = {s: prices.canonical(s) for s in symbols}
    try:
        with connect() as conn, conn.cursor() as cur:
            cur.execute("SELECT symbol, class FROM assets WHERE symbol = ANY(%s)", (list(names.values()),))
            got = dict(cur.fetchall())
    except Exception as exc:
        logger.warning(f"asset register unavailable: {type(exc).__name__}")
        got = {}
    return {asked for asked, s in names.items() if (got.get(s) or (STARTER[s][1] if s in STARTER else None)) == "fund"}


def sectors(symbols: Iterable[str]) -> Dict[str, Optional[str]]:
    """Sector by the name asked for; the starter list answers when the table cannot."""
    names = {s: prices.canonical(s) for s in symbols}
    got: Dict[str, Optional[str]] = {}
    try:
        with connect() as conn, conn.cursor() as cur:
            cur.execute("SELECT symbol, sector FROM assets WHERE symbol = ANY(%s)", (list(names.values()),))
            got = dict(cur.fetchall())
    except Exception as exc:
        logger.warning(f"asset register unavailable: {type(exc).__name__}")
    return {asked: got.get(s) or (STARTER[s][2] if s in STARTER else None) for asked, s in names.items()}


FIGURES = ("price", "day", "month", "quarter", "year", "volatility", "drawdown", "beta", "from_high")   # measured daily (screener.py)
RANGES = {f"{side}_{c}": (f"s.{c}", op) for c in FIGURES for side, op in (("min", ">="), ("max", "<="))}
RANGES |= {"min_dollar_volume": ("a.dollar_volume", ">="), "max_dollar_volume": ("a.dollar_volume", "<=")}
SORTS = {"symbol": "a.symbol", "name": "a.name", "sector": "a.sector", "dollar_volume": "a.dollar_volume", **{c: f"s.{c}" for c in FIGURES}}
FILTERS = {"q", "class", "sector", "tradable", "venue", "limit", *RANGES}


def _where(f: Mapping[str, Any]) -> tuple:
    sql, args = ["TRUE"], []
    if q := str(f.get("q") or "").strip():
        sql.append("(a.symbol ILIKE %s OR a.name ILIKE %s)")
        safe = q.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        args += [f"{safe}%", f"%{safe}%"]
    for k in ("class", "sector"):
        if f.get(k):
            sql.append(f"a.{k} = %s")
            args.append(f[k])
    for k, (column, op) in RANGES.items():
        if f.get(k) is not None:
            sql.append(f"{column} {op} %s")     # a name without the figure does not pass
            args.append(float(f[k]))
    if f.get("venue"):
        sql.append("EXISTS (SELECT 1 FROM asset_venues v WHERE v.symbol = a.symbol AND v.venue = %s)")
        args.append(f["venue"])
    if f.get("tradable"):
        sql.append("a.tradable IS NOT FALSE")
    return " AND ".join(sql), args


def _in(f: Mapping[str, Any], universe: Optional[str], symbol: Optional[str] = None) -> tuple:
    where, args = _where(f)
    if symbol:
        where, args = where + " AND a.symbol = %s", [*args, prices.canonical(symbol)]
    if universe:
        where += " AND EXISTS (SELECT 1 FROM universe_members m JOIN universes u ON u.id = m.universe_id WHERE u.name = %s AND m.symbol = a.symbol AND m.to_date IS NULL)"
        args.append(universe)
    return where, args


def count(conn, universe: Optional[str] = None, **f: Any) -> int:
    where, args = _in(f, universe)
    with conn.cursor() as cur:
        cur.execute(f"SELECT count(*) FROM assets a LEFT JOIN asset_stats s ON s.symbol = a.symbol WHERE {where}", args)
        return cur.fetchone()[0]


def search(conn, limit: int = 100, universe: Optional[str] = None, symbol: Optional[str] = None, sort: str = "dollar_volume", down: bool = True,
           offset: int = 0, **f: Any) -> List[Dict[str, Any]]:
    """One page of names with their daily figures. An exact symbol comes first; names without the sorted figure come last."""
    where, args = _in(f, universe, symbol)
    order = f"(upper(a.symbol) = upper(%s)) DESC, {SORTS[sort]} {'DESC' if down else 'ASC'} NULLS LAST, a.symbol"
    with conn.cursor(cursor_factory=RealDictCursor) as cur:
        cur.execute(f"""SELECT a.*, COALESCE(p.days, 0) AS days, p.last, s.session AS stats_day, s.trend, s.days AS stats_days, {', '.join(f's.{c}' for c in FIGURES)},
                          ARRAY(SELECT DISTINCT v.venue FROM asset_venues v WHERE v.symbol = a.symbol ORDER BY 1) AS venues,
                          ARRAY(SELECT u.name FROM universe_members m JOIN universes u ON u.id = m.universe_id WHERE m.symbol = a.symbol AND m.to_date IS NULL ORDER BY 1) AS universes
                        FROM (SELECT a.* FROM assets a LEFT JOIN asset_stats s ON s.symbol = a.symbol WHERE {where} ORDER BY {order} LIMIT %s OFFSET %s) a
                        LEFT JOIN asset_stats s ON s.symbol = a.symbol
                        LEFT JOIN LATERAL (SELECT max(n) AS days, max(last) AS last FROM (SELECT count(*) AS n, max(session) AS last FROM price_bars b
                                             WHERE b.symbol = a.symbol AND b.replaced_at IS NULL AND b.held IS NULL GROUP BY source) x) p ON TRUE ORDER BY {order}""",
                    [*args, str(f.get("q") or ""), limit, offset, str(f.get("q") or "")])
        return [{**r, "status": status(r)} for r in cur.fetchall()]


def status(r: Mapping[str, Any], now: Optional[float] = None) -> Dict[str, Optional[str]]:
    """What can be done with it: None is yes, a text says why not. The live quote is checked with each order."""
    now = clock.now() if now is None else now
    fresh = _judge({**r, "at": r["updated_at"].timestamp()}, None, now)
    held = max(r["days"], r.get("stats_days") or 0)   # measured daily, or already in our own history
    view = None if held else "no prices loaded yet"
    return {"view": view, "optimise": view or (None if held >= OPTIMISE_DAYS else f"{held} days of prices; {OPTIMISE_DAYS} are needed"),
            "trade": fresh or view or (None if (r["dollar_volume"] or 0) > 0 else "its trading volume is not known")}


# ── universes ────────────────────────────────────────────────────────────────
def _universes(cur) -> List[tuple]:
    cur.execute("SELECT id, name, filter FROM universes ORDER BY name <> %s, name", (AGENT,))
    return cur.fetchall()


def members(conn, name: str, on: Optional[date] = None) -> List[str]:
    """The members now, or as they were on a day."""
    with conn.cursor() as cur:
        cur.execute("""SELECT m.symbol FROM universe_members m JOIN universes u ON u.id = m.universe_id WHERE u.name = %s
                       AND CASE WHEN %s::date IS NULL THEN m.to_date IS NULL ELSE m.from_date <= %s AND (m.to_date IS NULL OR m.to_date > %s) END ORDER BY 1""",
                    (name, on, on, on))
        return [r[0] for r in cur.fetchall()]


def agent_names() -> List[str]:
    """What the agent may open a position in, in the spelling its strategies use."""
    with connect() as conn:
        return [s.replace("/", "-") for s in members(conn, AGENT)]


def create(conn, name: str, f: Optional[Mapping[str, Any]] = None) -> int:
    if f is not None and (bad := set(f) - FILTERS):
        raise ValueError(f"unknown filter: {', '.join(sorted(bad))}")
    with conn.cursor() as cur:
        cur.execute("INSERT INTO universes (name, filter) VALUES (%s, %s) RETURNING id", (name.strip(), json.dumps(f) if f else None))
        return cur.fetchone()[0]


def set_member(conn, name: str, symbol: str, member: bool, who: str, day: date) -> bool:
    """Add or take out from today on. True if something changed."""
    s = prices.canonical(symbol)
    with conn.cursor() as cur:
        cur.execute("SELECT id, filter FROM universes WHERE name = %s FOR UPDATE", (name,))
        row = cur.fetchone()
        if row is None:
            raise LookupError(f"there is no universe called {name}")
        if row[1]:
            raise ValueError(f"{name} follows a filter; its members are not kept by hand")
        return _set(cur, row[0], s, member, who, day)


def _set(cur, uid: int, s: str, member: bool, who: str, day: date) -> bool:
    if member:
        cur.execute("SELECT 1 FROM universe_members WHERE universe_id = %s AND symbol = %s AND to_date IS NULL", (uid, s))
        if cur.fetchone():
            return False
        cur.execute("""INSERT INTO universe_members (universe_id, symbol, from_date, changed_by) VALUES (%s, %s, %s, %s)
                       ON CONFLICT (universe_id, symbol, from_date) DO UPDATE SET to_date = NULL, changed_by = EXCLUDED.changed_by""", (uid, s, day, who))
        return True
    cur.execute("UPDATE universe_members SET to_date = GREATEST(%s, from_date), changed_by = %s WHERE universe_id = %s AND symbol = %s AND to_date IS NULL", (day, who, uid, s))
    return cur.rowcount > 0


def _follow(cur, uid: int, f: Mapping[str, Any], day: date) -> None:
    """Today's members of a saved filter."""
    where, args = _where(f)
    cur.execute(f"SELECT a.symbol FROM assets a LEFT JOIN asset_stats s ON s.symbol = a.symbol WHERE {where} ORDER BY a.dollar_volume DESC NULLS LAST, a.symbol LIMIT %s", [*args, int(f.get("limit") or 200)])
    want = {r[0] for r in cur.fetchall()}
    cur.execute("SELECT symbol FROM universe_members WHERE universe_id = %s AND to_date IS NULL", (uid,))
    have = {r[0] for r in cur.fetchall()}
    for s in want - have:
        _set(cur, uid, s, True, "filter", day)
    for s in have - want:
        _set(cur, uid, s, False, "filter", day)
