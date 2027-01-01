"""Our own daily price history, as it was known (plan HMR2, BR5).

The only place that downloads daily prices. Each source's bars are stored as traded; splits and
dividends stand beside them, and adjusted prices are computed at each reading:

    split of n for 1:   earlier prices ÷ n, earlier volume × n
    dividend D:         earlier prices × Sᵢ/(Sᵢ + D), so that Sᵢ'/Sᵢ₋₁' = (Sᵢ + D)/Sᵢ₋₁

which is the return of a holder who reinvests (Hull ch. 14; Baxter & Rennie 4.2: the reinvested share
is what can be traded). A correction by the source adds a row and closes the old one: `as_of` reads
the history as it was known at that moment. A missing session is named, never filled in.

A move of more than 10 daily standard deviations without a split or dividend is *held*: not used until
a second source shows the same price, or the next session confirms the level. A step that looks like a
split nobody recorded (1/2, 1/10, ...) is not confirmed by the next session, only by a source or the owner.
"""

from __future__ import annotations

import math
import os
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from typing import Any, Callable, Dict, Iterable, List, Mapping, NamedTuple, Optional, Tuple

import numpy as np
import pandas as pd
from loguru import logger
from psycopg2.extras import execute_values

from common import clock
from common.db import connect

from . import assets
from ._compat import agent_module

FIELDS = ["Open", "High", "Low", "Close", "Volume"]
FULL_AGAIN = 7 * 86400     # the whole range is read again after a week, to find corrections
ASK_AGAIN = 900            # seconds before a source that lacks the last session is asked again
AHEAD = 90                 # days ahead for which announced dividends and splits are asked
OVERLAP = 7                # days read again at each load
SAME = 1e-5                # a source's own rounding (Yahoo sends 32-bit numbers) is not a correction
APART = 0.0050             # two sources that differ by more than 50 bp are named
JUMP, JUMP_WINDOW, JUMP_MIN = 10.0, 60, 20
# What a split nobody recorded does to the price: 2 for 1, 3 for 2, ... and 1 for 2, 1 for 3, ... 5 for 4 is left out:
# a stock loses a fifth on bad news far more often than a source forgets such a split.
SPLITS = [2 / 3, *(1 / n for n in (2, 3, 4, 5, 6, 7, 8, 10, 15, 20, 25, 30, 40, 50)), *(2, 3, 4, 5, 6, 7, 8, 10, 12, 15, 20, 25, 30, 40, 50, 100)]


class Raw(NamedTuple):
    bars: pd.DataFrame                          # as traded, by date
    actions: List[Tuple[date, str, float]]      # (ex-date, 'split' | 'dividend', value as paid)


class NoPrices(LookupError):
    """No source knows this symbol in this range. Never answered with invented prices."""


# ── symbols and calendars ────────────────────────────────────────────────────
def kind(symbol: str) -> str:
    if str(symbol).startswith("^"):
        return "index"
    return "crypto" if symbol.upper() in ("BTC", "ETH") or assets.classify(symbol)[0] == "crypto" else "equity"


def canonical(symbol: str) -> str:
    """One spelling per name: BTC/USD, BRK.B, SPY, ^VIX."""
    s = str(symbol).strip().upper()
    if kind(s) == "crypto":
        base = s.replace("/", "-").split("-")[0] if ("/" in s or "-" in s) else s.removesuffix("USD")
        return {"XBT": "BTC"}.get(base, base) + "/USD"
    return s if s.startswith("^") else s.replace("-", ".").replace("/", ".")


def _sessions():
    return agent_module("agency.sessions")


def is_session(symbol: str, d: date) -> bool:
    return kind(symbol) == "crypto" or _sessions().is_session(d)


def last_final(symbol: str, now: float) -> date:
    """The latest day whose bar no longer changes."""
    t = datetime.fromtimestamp(now, tz=timezone.utc)
    if kind(symbol) == "crypto":
        return t.date() - timedelta(days=1)
    s = _sessions()
    d = t.astimezone(s.NEW_YORK).date()
    return d if s.is_session(d) and t >= s.settled_at(d) else s.add(d, -1)


def expected(symbol: str, start: date, end: date) -> List[date]:
    return [d.date() for d in pd.date_range(start, end) if is_session(symbol, d.date())]


# ── sources: symbols, start, now → Raw ───────────────────────────────────────
def _yahoo(symbols: List[str], start: date, now: float) -> Dict[str, Raw]:
    """Yahoo divides past prices by every later split. We always read up to today and undo that."""
    import yfinance as yf
    names = {s: s.replace("/", "-").replace(".", "-") for s in symbols}
    df = yf.download(sorted(set(names.values())), start=start.isoformat(), auto_adjust=False, actions=True,
                     progress=False, group_by="ticker")
    if df is None or df.empty:
        return {}
    out: Dict[str, Raw] = {}
    for s, y in names.items():
        if y not in df.columns.get_level_values(0):
            continue
        f = df[y].dropna(subset=["Close"]).copy()
        f.index = [pd.Timestamp(t).date() for t in f.index]
        f = f[~f.index.duplicated(keep="last")].sort_index()
        if f.empty:
            continue
        splits = f.get("Stock Splits", pd.Series(0.0, index=f.index)).fillna(0.0)
        paid = f.get("Dividends", pd.Series(0.0, index=f.index)).fillna(0.0)
        # product of the splits after each day
        later = splits.where(splits > 0, 1.0)[::-1].cumprod()[::-1].shift(-1).fillna(1.0)
        bars = f[["Open", "High", "Low", "Close"]].mul(later, axis=0)
        bars["Volume"] = f["Volume"].fillna(0.0) / (f["Close"] if kind(s) == "crypto" else later)  # crypto: dollars → coins
        actions = [(d, "split", float(v)) for d, v in splits.items() if v > 0]
        actions += [(d, "dividend", float(v * later[d])) for d, v in paid.items() if v > 0]
        out[s] = Raw(bars.round(6), actions)
    return out


def _alpaca(symbols: List[str], start: date, now: float) -> Dict[str, Raw]:
    provider = agent_module("alpaca_data").provider
    begin = datetime.combine(start, datetime.min.time())
    coins, stocks = [s for s in symbols if kind(s) == "crypto"], [s for s in symbols if kind(s) == "equity"]
    out: Dict[str, Raw] = {}
    from alpaca.data.requests import CryptoBarsRequest, StockBarsRequest
    from alpaca.data.timeframe import TimeFrame
    if coins:
        resp = provider.crypto_client.get_crypto_bars(CryptoBarsRequest(symbol_or_symbols=coins, timeframe=TimeFrame.Day, start=begin))
        out |= {s: Raw(f, []) for s in coins if (f := _alpaca_frame(provider, resp, s)) is not None}
    if stocks:
        from alpaca.data.enums import Adjustment, DataFeed
        # The free feed sees one exchange, a few percent of all volume; the full tape is
        # free for finished days, so it is asked first.
        for feed in (DataFeed.SIP, None):
            try:
                resp = provider.stock_client.get_stock_bars(StockBarsRequest(
                    symbol_or_symbols=stocks, timeframe=TimeFrame.Day, adjustment=Adjustment.RAW, feed=feed, start=begin,
                    end=datetime.fromtimestamp(now - 1200, tz=timezone.utc)))
                break
            except Exception as exc:
                if feed is None:
                    raise
                logger.warning(f"daily bars of the full tape failed: {type(exc).__name__}")
        actions = _alpaca_actions(provider, stocks, start, now)
        out |= {s: Raw(f, actions.get(s, [])) for s in stocks if (f := _alpaca_frame(provider, resp, s)) is not None}
    return out


def _alpaca_frame(provider, resp, symbol: str) -> Optional[pd.DataFrame]:
    f = provider._barset_to_frame(resp, symbol)
    if f is None or f.empty:
        return None
    f = f.copy()
    f.index = [pd.Timestamp(t).date() for t in f.index]
    return f


def _alpaca_actions(provider, stocks: List[str], start: date, now: float) -> Dict[str, List[Tuple[date, str, float]]]:
    """Without them prices would look adjusted and would not be, so an error is passed on."""
    from alpaca.data.historical.corporate_actions import CorporateActionsClient
    from alpaca.data.enums import CorporateActionsType as Kind
    from alpaca.data.requests import CorporateActionsRequest
    client = CorporateActionsClient(api_key=provider.key_id, secret_key=provider.secret_key)
    # Announced dividends too: options are priced with the ones still to come (pricing_context). Only what changes a price per
    # share: a takeover has a rate as well and would be read as a dividend. No limit: with one the rest is left out in silence.
    asked = [Kind.FORWARD_SPLIT, Kind.REVERSE_SPLIT, Kind.CASH_DIVIDEND, Kind.STOCK_DIVIDEND]
    got = client.get_corporate_actions(CorporateActionsRequest(symbols=stocks, types=asked, limit=None, start=start,
                                                               end=datetime.fromtimestamp(now, tz=timezone.utc).date() + timedelta(days=AHEAD)))
    out: Dict[str, List[Tuple[date, str, float]]] = {}
    for group in got.data.values():
        for a in group:
            if not (getattr(a, "symbol", None) and getattr(a, "ex_date", None)):
                continue
            rate, old = getattr(a, "rate", None), getattr(a, "old_rate", None)
            what = str(getattr(a, "corporate_action_type", ""))
            if old and getattr(a, "new_rate", None):
                out.setdefault(a.symbol, []).append((a.ex_date, "split", float(a.new_rate) / float(old)))
            elif rate and "stock" in what:
                out.setdefault(a.symbol, []).append((a.ex_date, "split", 1 + float(rate)))
            elif rate:
                out.setdefault(a.symbol, []).append((a.ex_date, "dividend", float(rate)))
    return out


SOURCES: Dict[str, Callable[[List[str], date, float], Dict[str, Raw]]] = {"alpaca": _alpaca, "yahoo": _yahoo}


def _order(symbol: str) -> List[str]:
    """The sources for a symbol, best first."""
    try:
        alpaca = kind(symbol) != "index" and agent_module("alpaca_data").provider.is_enabled()
    except Exception:
        alpaca = False
    return ["alpaca", "yahoo"] if alpaca else ["yahoo"]


# ── storing ──────────────────────────────────────────────────────────────────
def _ts(now: float) -> datetime:
    return datetime.fromtimestamp(now, tz=timezone.utc)


def _why_bad(row) -> Optional[str]:
    o, h, l, c, v = (float(x) for x in row)
    if not all(map(math.isfinite, (o, h, l, c, v))):
        return "a number is missing"
    if min(o, h, l, c) <= 0 or v < 0:
        return "a price is not positive"
    if h < max(o, c) * (1 - 1e-4) or l > min(o, c) * (1 + 1e-4):
        return f"high {h:g} and low {l:g} do not contain open {o:g} and close {c:g}"
    return None


def _issue(cur, symbol, session, source, what, detail, now):
    cur.execute("""INSERT INTO price_issues (symbol, session, source, kind, detail, seen_at) VALUES (%s, %s, %s, %s, %s, %s)
                   ON CONFLICT (symbol, session, source, kind) WHERE closed_at IS NULL DO NOTHING""",
                (symbol, session, source, what, detail, _ts(now)))


def store(conn, symbol: str, source: str, raw: Raw, start: date, end: date, now: float) -> int:
    """Rows added. Bars of unfinished days or outside the calendar are left out."""
    f = raw.bars.reindex(columns=FIELDS)
    f = f[[start <= d <= end and is_session(symbol, d) for d in f.index]].sort_index()
    f = f[~f.index.duplicated(keep="last")]
    with conn.cursor() as cur:
        cur.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))", (f"prices:{symbol}",))
        cur.execute("""SELECT session, id, open, high, low, close, volume, known_at FROM price_bars
                       WHERE symbol = %s AND source = %s AND replaced_at IS NULL AND session BETWEEN %s AND %s""", (symbol, source, start, end))
        old = {r[0]: r[1:] for r in cur.fetchall()}
        new, gone, at = [], [], _ts(now)
        for d, row in zip(f.index, f.itertuples(index=False, name=None)):
            if why := _why_bad(row):
                _issue(cur, symbol, d, source, "bad_bar", why, now)
                continue
            o, h, l, c, v = (float(x) for x in row)
            h, l = max(o, h, l, c), min(o, h, l, c)
            if d in old:
                was = old[d]
                same = all(math.isclose(a, b, rel_tol=SAME, abs_tol=1e-9) for a, b in zip((o, h, l, c), was[1:5]))
                if same and math.isclose(v, was[5], rel_tol=0.01, abs_tol=1.0):   # late trades change volume a little for days
                    continue
                if was[6] > at:
                    raise ValueError(f"{symbol} {d}: a price known later is already stored")
                gone.append(was[0])
            new.append((symbol, d, source, o, h, l, c, v, at))
        if gone:
            cur.execute("UPDATE price_bars SET replaced_at = %s WHERE id = ANY(%s)", (at, gone))
        if new:
            execute_values(cur, "INSERT INTO price_bars (symbol, session, source, open, high, low, close, volume, known_at) VALUES %s", new)
        cur.execute("""UPDATE price_issues i SET closed_at = %s WHERE i.symbol = %s AND i.source = %s AND i.kind = 'bad_bar' AND i.closed_at IS NULL
                       AND EXISTS (SELECT 1 FROM price_bars b WHERE b.symbol = i.symbol AND b.source = i.source AND b.session = i.session AND b.replaced_at IS NULL)""",
                    (at, symbol, source))
        _store_actions(cur, symbol, source, raw.actions, start, now)
    _hold(conn, symbol, source, start, now)
    return len(new)


def _store_actions(cur, symbol, source, actions, start: date, now: float) -> None:
    at, want = _ts(now), {}
    for d, k, v in actions:
        if start <= d and math.isfinite(v) and v > 0:   # two dividends on one day add up; two splits multiply
            want[(d, k)] = v if (d, k) not in want else want[(d, k)] + v if k == "dividend" else want[(d, k)] * v
    cur.execute("SELECT ex_date, kind, id, value FROM corporate_actions WHERE symbol = %s AND source = %s AND replaced_at IS NULL AND ex_date >= %s",
                (symbol, source, start))
    for d, k, i, v in cur.fetchall():
        if (d, k) in want and math.isclose(want[(d, k)], v, rel_tol=1e-4):
            del want[(d, k)]
        else:
            cur.execute("UPDATE corporate_actions SET replaced_at = %s WHERE id = %s", (at, i))
    if want:
        execute_values(cur, "INSERT INTO corporate_actions (symbol, ex_date, source, kind, value, known_at) VALUES %s",
                       [(symbol, d, source, k, v, at) for (d, k), v in sorted(want.items())])


def _like_a_split(ratio: float) -> bool:
    return any(abs(ratio / r - 1) < 0.015 for r in SPLITS)


def _hold(conn, symbol: str, source: str, start: date, now: float) -> None:
    """Hold back or release bars from `start` on (see the module text)."""
    if kind(symbol) == "index":
        return
    f = _read(conn, symbol, source, start - timedelta(days=130), date.max, None, held=True)
    if f is None or len(f) < JUMP_MIN + 2:
        return
    c, days = f["Close"].to_numpy(), list(f.index)
    r = np.diff(np.log(c))
    others = {}
    with conn.cursor() as cur:
        cur.execute("""SELECT session, close FROM price_bars WHERE symbol = %s AND source <> %s AND replaced_at IS NULL AND session >= %s""",
                    (symbol, source, start))
        others = dict(cur.fetchall())
        cur.execute("SELECT session FROM price_confirmations WHERE symbol = %s", (symbol,))
        confirmed = {r[0] for r in cur.fetchall()}
        as_traded = _raw_closes(cur, symbol, source, start)
        verdicts: List[Tuple[date, Optional[str]]] = []
        usual = [x for x in r[:JUMP_MIN]]    # returns that count for the usual size: no held one
        for i in range(JUMP_MIN, len(r)):
            d, sd = days[i + 1], float(np.std(usual[-JUMP_WINDOW:], ddof=1))
            why = None
            if sd > 0 and abs(r[i]) > JUMP * sd and d in as_traded:
                seen = others.get(d)
                if d in confirmed or seen is not None and abs(seen / as_traded[d] - 1) <= APART:
                    pass
                elif i + 1 < len(r) and abs(r[i + 1]) < abs(r[i]) / 2 and not _like_a_split(math.exp(r[i])):
                    pass
                else:
                    why = f"moved {math.expm1(r[i]):+.1%}, {abs(r[i]) / sd:.0f} times its usual day, with no split or dividend: not confirmed yet"
            if why is None:
                usual.append(r[i])
            if d >= start:
                verdicts.append((d, why))
        # One statement: a statement for each of 5,000 days held the lock for longer than others may wait.
        if verdicts:
            execute_values(cur, """UPDATE price_bars b SET held = v.why FROM (VALUES %s) v(symbol, source, session, why)
                                   WHERE b.symbol = v.symbol AND b.source = v.source AND b.session = v.session AND b.replaced_at IS NULL
                                     AND b.held IS DISTINCT FROM v.why""",
                           [(symbol, source, d, why) for d, why in verdicts], template="(%s, %s, %s::date, %s::text)", page_size=10000)


def confirm(conn, symbol: str, session: date, who: str, reason: str, now: float) -> None:
    """The owner has looked: this held price is right."""
    s = canonical(symbol)
    with conn.cursor() as cur:
        cur.execute("SELECT DISTINCT source FROM price_bars WHERE symbol = %s AND session = %s AND held IS NOT NULL AND replaced_at IS NULL", (s, session))
        sources = [r[0] for r in cur.fetchall()]
        if not sources:
            raise LookupError(f"no price of {s} on {session} is waiting")
        cur.execute("INSERT INTO price_confirmations (symbol, session, confirmed_by, reason) VALUES (%s, %s, %s, %s) ON CONFLICT DO NOTHING", (s, session, who, reason))
    for source in sources:
        _hold(conn, s, source, session, now)


def _raw_closes(cur, symbol, source, start) -> Dict[date, float]:
    cur.execute("SELECT session, close FROM price_bars WHERE symbol = %s AND source = %s AND replaced_at IS NULL AND session >= %s", (symbol, source, start))
    return dict(cur.fetchall())


def _compare(conn, symbol: str, start: date, now: float) -> None:
    with conn.cursor() as cur:
        cur.execute("""SELECT a.session, a.close, b.close FROM price_bars a JOIN price_bars b USING (symbol, session)
                       WHERE a.symbol = %s AND a.source = 'alpaca' AND b.source = 'yahoo' AND a.replaced_at IS NULL AND b.replaced_at IS NULL
                       AND a.session >= %s""", (symbol, start))
        for d, a, b in cur.fetchall():
            if abs(a / b - 1) > APART:
                _issue(cur, symbol, d, "alpaca", "sources_differ", f"Alpaca {a:g}, Yahoo {b:g}", now)
            else:
                cur.execute("""UPDATE price_issues SET closed_at = %s WHERE symbol = %s AND session = %s AND kind = 'sources_differ' AND closed_at IS NULL""",
                            (_ts(now), symbol, d))


# ── loading ──────────────────────────────────────────────────────────────────
def refresh(symbols: Iterable[str], start: date, now: Optional[float] = None) -> Dict[str, str]:
    """Bring the store up to date from `start`. Returns the symbols that no source answered, with the reason."""
    if clock.feed is not None:
        return {}
    now = clock.now() if now is None else now
    names = sorted({canonical(s) for s in symbols})
    with connect() as conn, conn.cursor() as cur:
        cur.execute("SELECT symbol, source, from_date, to_date, EXTRACT(EPOCH FROM full_at), EXTRACT(EPOCH FROM loaded_at) FROM price_loads WHERE symbol = ANY(%s)", (names,))
        loads = {(r[0], r[1]): r[2:] for r in cur.fetchall()}
    failed: Dict[str, str] = {}
    order = {s: _order(s) for s in names}
    for source in SOURCES:
        jobs: Dict[date, List[str]] = {}
        for s in names:
            if source not in order[s]:
                continue
            have, end = loads.get((s, source)), last_final(s, now)
            if have and have[0] <= start and (have[1] >= end or 0 <= now - float(have[3]) < ASK_AGAIN):
                continue
            if have and have[0] <= start and now - float(have[2]) < FULL_AGAIN:
                jobs.setdefault(have[1] - timedelta(days=OVERLAP), []).append(s)
            else:
                jobs.setdefault(min(start, have[0]) if have else start, []).append(s)
        for begin, group in jobs.items():
            try:
                got = SOURCES[source](group, begin, now)
            except Exception as exc:
                logger.warning(f"prices from {source} failed: {type(exc).__name__}: {str(exc)[:200]}")
                failed.update({s: f"{source} did not answer" for s in group if order[s][0] == source or s in failed})
                continue
            for s in group:
                if s not in got or got[s].bars.empty:
                    failed.setdefault(s, f"{source} has no prices")
                    continue
                full = (s, source) not in loads or begin <= loads[(s, source)][0]
                end = last_final(s, now)
                with connect() as conn:
                    store(conn, s, source, got[s], begin, end, now)
                    if len(order[s]) > 1 and source == order[s][-1]:
                        _compare(conn, s, begin, now)
                        _hold(conn, s, order[s][0], begin, now)
                    # A day the source does not have yet is asked for again next time.
                    last = max((d for d in got[s].bars.index if d <= end and is_session(s, d)), default=None)
                    if last is None:
                        continue
                    with conn.cursor() as cur:
                        cur.execute("""INSERT INTO price_loads (symbol, source, from_date, to_date, loaded_at, full_at) VALUES (%s, %s, %s, %s, %s, %s)
                                       ON CONFLICT (symbol, source) DO UPDATE SET from_date = LEAST(price_loads.from_date, EXCLUDED.from_date),
                                           to_date = GREATEST(price_loads.to_date, EXCLUDED.to_date), loaded_at = EXCLUDED.loaded_at,
                                           full_at = CASE WHEN %s THEN EXCLUDED.full_at ELSE price_loads.full_at END""",
                                    (s, source, begin, last, _ts(now), _ts(now), full))
                failed.pop(s, None)
    return failed


# ── reading ──────────────────────────────────────────────────────────────────
def _read(conn, symbol: str, source: str, start: date, end: date, as_of: Optional[float], held: bool = False,
          adjusted: bool = True) -> Optional[pd.DataFrame]:
    known = "replaced_at IS NULL" if as_of is None else "known_at <= %(at)s AND (replaced_at IS NULL OR replaced_at > %(at)s)"
    p = {"s": symbol, "src": source, "a": start, "b": end, "at": None if as_of is None else _ts(as_of)}
    with conn.cursor() as cur:
        cur.execute(f"""SELECT session, open, high, low, close, volume, held FROM price_bars
                        WHERE symbol = %(s)s AND source = %(src)s AND session BETWEEN %(a)s AND %(b)s AND {known} ORDER BY session""", p)
        rows = cur.fetchall()
        if not rows:
            return None
        cur.execute(f"SELECT ex_date, kind, value FROM corporate_actions WHERE symbol = %(s)s AND source = %(src)s AND ex_date > %(a)s AND {known} ORDER BY ex_date", p)
        actions = cur.fetchall()
    f = pd.DataFrame([r[1:6] for r in rows], columns=FIELDS, index=[r[0] for r in rows], dtype=float)
    waiting = {r[0]: r[6] for r in rows if r[6]}
    if adjusted:
        f = adjust(f, [a for a in actions if a[0] <= f.index[-1]])
    if not held and waiting:
        f = f[[d not in waiting for d in f.index]]
    f.attrs = {"source": source, "held": waiting}
    return f


def dividends(symbols: Iterable[str], start: date, now: float, fetch: bool = True) -> Dict[str, List[Tuple[date, float]]]:
    """Cash dividends per today's share from `start` on, with those already announced, by ex-date.

    A name that no source knows is left out: that is not the same as a name that pays nothing."""
    asked, today = list(dict.fromkeys(symbols)), datetime.fromtimestamp(now, tz=timezone.utc).date()
    if clock.feed is not None:
        return clock.feed.dividends(asked, start, now)
    if fetch:
        refresh(asked, start, now)
    out: Dict[str, List[Tuple[date, float]]] = {}
    with connect() as conn, conn.cursor() as cur:
        for name in asked:
            s = canonical(name)
            cur.execute("SELECT source FROM price_loads WHERE symbol = %s AND from_date <= %s", (s, start))
            known = {r[0] for r in cur.fetchall()}
            source = next((x for x in dict.fromkeys([*_order(s), *SOURCES]) if x in known), None)
            if source is None:
                continue
            cur.execute("SELECT ex_date, kind, value FROM corporate_actions WHERE symbol = %s AND source = %s AND ex_date >= %s AND replaced_at IS NULL ORDER BY ex_date",
                        (s, source, start))
            rows = cur.fetchall()
            splits = [(d, v) for d, k, v in rows if k == "split" and d <= today]
            out[name] = [(d, v / math.prod(x for e, x in splits if e > d)) for d, k, v in rows if k == "dividend"]
    return out


def actions(symbols: Iterable[str], after: date, until: date) -> Dict[str, List[Tuple[date, str, float]]]:
    """Splits and dividends as announced, with an ex-date after `after` and up to `until`, from the source in use."""
    out: Dict[str, List[Tuple[date, str, float]]] = {}
    with connect() as conn, conn.cursor() as cur:
        for name in dict.fromkeys(symbols):
            s = canonical(name)
            cur.execute("SELECT source FROM price_loads WHERE symbol = %s", (s,))
            known = {r[0] for r in cur.fetchall()}
            source = next((x for x in dict.fromkeys([*_order(s), *SOURCES]) if x in known), None)
            cur.execute("SELECT ex_date, kind, value FROM corporate_actions WHERE symbol = %s AND source = %s AND ex_date > %s AND ex_date <= %s AND replaced_at IS NULL "
                        "ORDER BY ex_date", (s, source, after, until))
            out[name] = [(d, k, float(v)) for d, k, v in cur.fetchall()]
    return out


def adjust(f: pd.DataFrame, actions: Iterable[Tuple[date, str, float]]) -> pd.DataFrame:
    """Prices with every action undone, so that each return is the holder's. The last price stays as traded."""
    price, shares = np.ones(len(f)), np.ones(len(f))
    days, close = np.array(f.index), f["Close"].to_numpy()
    for d, k, v in actions:
        before = days < d
        if not before.any() or before.all():
            continue
        if k == "split":
            price[before] /= v
            shares[before] *= v
        else:
            s = close[~before][0]           # the first close after the dividend left the price
            price[before] *= s / (s + v)
    out = f.copy()
    out[["Open", "High", "Low", "Close"]] = f[["Open", "High", "Low", "Close"]].mul(price, axis=0)
    out["Volume"] = f["Volume"] * shares
    return out


def load(symbols: Iterable[str], start: date, end: Optional[date] = None, now: Optional[float] = None, as_of: Optional[float] = None,
         fetch: bool = True, adjusted: bool = True, today: bool = False, held: bool = False) -> Dict[str, pd.DataFrame]:
    """Daily bars by date under the names asked for; a name without prices is left out.

    `attrs`: `source`, `held` (day → reason) and `missing` (sessions between the first and last bar that
    have no price). With `as_of` nothing is downloaded: the past does not change. `today` adds the running,
    unfinished day where the source has one: for a price now, never for a test or a forecast. `held` keeps the days
    that are held back (for `past.py`, which leaves them out itself)."""
    now = clock.now() if now is None else now
    asked = list(dict.fromkeys(symbols))
    if clock.feed is not None:          # a test over the past: the same days, as they stood then
        return clock.feed.load(asked, start, end, now, adjusted=adjusted, today=today)
    if fetch and as_of is None:
        refresh(asked, start, now)
    out: Dict[str, pd.DataFrame] = {}
    with connect() as conn:
        for name in asked:
            s, best = canonical(name), None
            for source in dict.fromkeys([*_order(s), *SOURCES]):
                f = _read(conn, s, source, start, end or date.max, as_of, held=held, adjusted=adjusted)
                # One source for the whole series: two never make one return. The first that reaches back far
                # enough and is as recent as any.
                if f is not None and len(f) and (best is None or f.index[0] < best.index[0] - timedelta(days=10)
                                                 and f.index[-1] >= best.index[-1]):
                    best = f
            if best is not None:
                have = {*best.index, *best.attrs["held"]}
                best.attrs["missing"] = [d for d in expected(s, best.index[0], best.index[-1]) if d not in have]
                out[name] = best
    if today and as_of is None:
        for name, raw in _running(asked, now).items():
            if name in out:
                f, attrs = out[name], out[name].attrs
                new = raw.bars[[d > f.index[-1] for d in raw.bars.index]]
                if len(new):
                    out[name] = adjust(pd.concat([f, new]), [a for a in raw.actions if a[0] > f.index[-1]])
                    out[name].attrs = attrs
    return out


_run: Dict[str, Tuple[float, Raw]] = {}
RUN_SECONDS = float(os.getenv("ALPACA_DATA_CACHE_TTL", 240))


def _running(names: Iterable[str], now: float) -> Dict[str, Raw]:
    """Bars after the last finished day, kept for a few minutes and never stored."""
    by = {n: canonical(n) for n in names}
    want: Dict[str, List[str]] = {}
    for s in sorted(set(by.values())):
        if s not in _run or not 0 <= now - _run[s][0] < RUN_SECONDS:
            want.setdefault(_order(s)[0], []).append(s)
    for source, group in want.items():
        try:
            got = SOURCES[source](group, min(last_final(s, now) for s in group), now)
        except Exception as exc:
            logger.warning(f"today's prices from {source} failed: {type(exc).__name__}")
            continue
        for s, raw in got.items():
            end = last_final(s, now)
            rows = raw.bars.reindex(columns=FIELDS)
            good = [d > end and _why_bad(r) is None for d, r in zip(rows.index, rows.itertuples(index=False, name=None))]
            _run[s] = (now, Raw(rows[good], [a for a in raw.actions if a[0] > end]))
    return {n: _run[s][1] for n, s in by.items() if s in _run and 0 <= now - _run[s][0] < RUN_SECONDS}


def table(symbols: Iterable[str], start: date, end: Optional[date] = None, **kw) -> Tuple[pd.DataFrame, pd.DataFrame]:
    """(adjusted closes, volumes) side by side, joined by date. A day that a name should have and has not is
    left out for all, so weekends of a coin beside a stock go. Before a name's first price it is empty."""
    names = list(dict.fromkeys(symbols))
    got = load(names, start, end, **kw)
    if lost := [n for n in names if n not in got]:
        raise NoPrices(f"no prices for {', '.join(lost)} from {start}{f' to {end}' if end else ''}")
    c, v = (pd.concat({n: got[n][k] for n in names}, axis=1).sort_index() for k in ("Close", "Volume"))
    keep = (c.notna() | c.ffill().isna()).all(axis=1) & c.notna().any(axis=1)
    c, v = c[keep], v[keep]
    c.index = v.index = pd.DatetimeIndex(c.index)
    return c, v


def closes(symbols: Iterable[str], start: date, end: Optional[date] = None, **kw) -> pd.DataFrame:
    """Adjusted closes on the days that every name has: joined by date, never by position."""
    return table(symbols, start, end, **kw)[0].dropna()


# ── volatility on the instrument's own clock (BR5) ───────────────────────────
@dataclass(frozen=True)
class Vol:
    daily: float
    annual: float
    error: float      # standard error of `annual`: σ/√(2n), Hull 15.4
    n: int


def annualise(close: pd.Series, asset_class: str = "equity") -> Vol:
    """σ = s·√N from log returns; N = 252 sessions for stocks, 365 days for crypto (Hull 15.4).

    At least 20 returns. A duplicate or missing day, or a price that is not positive, is an error."""
    s = close.astype(float)
    days = [pd.Timestamp(d).date() for d in s.index]
    if len(set(days)) != len(days) or sorted(days) != days:
        raise ValueError("a day appears twice or out of order")
    if not (np.isfinite(s).all() and (s > 0).all()):
        raise ValueError("a price is missing or not positive")
    if len(s) < 21:
        raise ValueError(f"{max(len(s) - 1, 0)} returns; 20 are needed")
    crypto = asset_class == "crypto"
    want = [d.date() for d in pd.date_range(days[0], days[-1]) if crypto or _sessions().is_session(d.date())]
    if lost := sorted(set(want) ^ set(days)):
        raise ValueError(f"{len(lost)} days do not match the calendar, first {lost[0]}")
    return _vol(np.diff(np.log(s.to_numpy())), 365 if crypto else 252)


def _vol(u: np.ndarray, per_year: int) -> Vol:
    sd = float(np.std(u, ddof=1))
    annual = sd * math.sqrt(per_year)
    return Vol(sd, annual, annual / math.sqrt(2 * len(u)), len(u))


# ── what needs a look ────────────────────────────────────────────────────────
def issues(conn) -> List[Dict[str, Any]]:
    with conn.cursor() as cur:
        cur.execute("""SELECT symbol, session, source, 'held', held, known_at FROM price_bars WHERE held IS NOT NULL AND replaced_at IS NULL
                       UNION ALL SELECT symbol, session, source, kind, detail, seen_at FROM price_issues WHERE closed_at IS NULL
                       ORDER BY 2 DESC, 1 LIMIT 200""")
        return [{"symbol": r[0], "session": r[1].isoformat(), "source": r[2], "kind": r[3], "detail": r[4], "at": r[5].isoformat()} for r in cur.fetchall()]
