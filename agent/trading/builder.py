"""A portfolio that a person builds (plan AR3, O15, O17, GOR6).

Three ways to divide an amount over chosen names, long only:

    least     the smallest variance. No forecast: a choice about risk, not a prediction.
    equal     every name adds the same risk (Maillard, Roncalli and Teïletche 2010). No forecast either.
    growth    half Kelly on the forecasts that the agents have proven; the rest of the amount stays in cash, and without a proven
              forecast that is all of it.

Returns are joined by date over the last 250 days that all names share, with Ledoit and Wolf's covariance. Every set of weights
comes with the solver's proof or not at all. Nothing here sends an order: `orders` says what would be traded, `propose` hands the
list to the executor as a person's own, sales first, and the gate decides on each."""

from __future__ import annotations

import asyncio
import math
from datetime import timedelta
from typing import Any, Callable, Dict, List, Mapping, Optional, Sequence

import numpy as np
import pandas as pd
from quant_engine import portfolio as engine

from common import clock
from common.db import connect

from . import costs, market, prices, register, whole_book
from ._compat import agent_module
from .db import dict_cursor, jsonb

METHODS = ("least", "equal", "growth")
MOST, LEAST_ORDER = 200, 1.0           # names; dollars below which nothing is traded
DAYS, QUARTER, QUARTERS = whole_book.DAYS, 63, 12
YEAR = 252
AGENT = "orchestrator"                 # what the agent opened is the agent's to sell
OPEN = ("proposed", "pending_approval", "accepted", "submitted", "partially_filled", "unknown")


class CannotSolve(ValueError):
    """No honest answer; the text says why and is safe to show."""


def _percent(x: float) -> str:
    return f"{100 * x:.3g}%"


# ── weights ──────────────────────────────────────────────────────────────────
def divide(method: str, names: Sequence[str], cov: Sequence[Sequence[float]], *, cap: float = 1.0, sectors: Optional[Mapping[str, Optional[str]]] = None, sector_cap: Optional[float] = None,
           locked: Optional[Mapping[str, float]] = None, betas: Optional[Sequence[float]] = None, most_beta: Optional[float] = None) -> Dict[str, Any]:
    """{weights, prices, proof} for `least` and `equal`; weights add up to 1."""
    locked = {k: float(v) for k, v in (locked or {}).items()}
    sectors, n, free = sectors or {}, len(names), [i for i, x in enumerate(names) if x not in locked]
    left = 1 - sum(locked.values())
    if left < -1e-9:
        raise CannotSolve(f"what you fixed adds up to {_percent(sum(locked.values()))}, more than everything")
    if len(free) * cap < left - 1e-12:
        raise CannotSolve(f"{len(free)} names at most {_percent(cap)} each cannot reach {_percent(left)}: the limit must be at least {_percent(left / max(len(free), 1))}")
    groups: Dict[str, List[int]] = {}
    for i, x in enumerate(names):
        groups.setdefault(sectors.get(x) or "No sector", []).append(i)
    if method == "least":
        rows = [{"name": "invested", "coef": [1.0] * n, "lower": 1.0, "upper": 1.0}]
        if most_beta is not None and betas is not None:
            rows.append({"name": "market", "coef": list(betas), "upper": most_beta})
        assets = [{"name": x, **({"locked": locked[x]} if x in locked else {"cap": cap})} for x in names]
        try:
            got = engine.book(assets, cov, kelly=1.0, exposures=rows, groups=[{"name": g, "members": m, "limit": max(sector_cap, sum(locked.get(names[i], 0.0) for i in m))} for g, m in sorted(groups.items())] if sector_cap else [])
        except ValueError as exc:
            raise CannotSolve(f"no mix fits these limits: {exc}") from exc
        w = [float(x) for x in got["weights"]]
        if abs(sum(w) - 1) > 1e-6:
            raise CannotSolve("no mix fits these limits")
        sigma = math.sqrt(max(float(np.array(w) @ np.array(cov) @ np.array(w)), 1e-30))
        # The value is −½σ², so a limit's price is what its loosening takes off ½σ²; a tenth of the limit takes price·bound/10/σ off σ.
        prices_ = [{"limit": p["limit"], "bound": p["bound"], "used": p["used"], "risk_less": p["price"] * 0.1 * abs(p["bound"]) / sigma if p["price"] > 1e-9 else 0.0}
                   for p in got["prices"] if p["limit"] not in ("invested", "gross", "var")]
        return {"weights": w, "prices": sorted(prices_, key=lambda p: -p["risk_less"]), "proof": got["proof"]}
    pinned: Dict[int, float] = {}
    w = [0.0] * n
    for _ in range(n + 1):             # a name over its limit stays at it, and the rest share what is left by equal risk
        rest = [i for i in free if i not in pinned]
        room = left - sum(pinned.values())
        part = engine.equal_risk([[cov[i][j] for j in rest] for i in rest]) if len(rest) > 1 else [1.0] * len(rest)
        over = [i for i, x in zip(rest, part) if x * room > cap + 1e-12]
        if not over:
            w = [locked.get(x, 0.0) for x in names]
            for i, x in [*pinned.items(), *((i, x * room) for i, x in zip(rest, part))]:
                w[i] = float(x)
            break
        pinned.update({i: cap for i in over})
    for g, m in sorted(groups.items()):
        if sector_cap and sum(w[i] for i in m) > max(sector_cap, sum(locked.get(names[i], 0.0) for i in m)) + 1e-9:
            raise CannotSolve(f"equal risk puts {_percent(sum(w[i] for i in m))} in {g}: allow that much, or choose least risk")
    if most_beta is not None and betas is not None and float(np.dot(w, betas)) > most_beta + 1e-9:
        raise CannotSolve(f"equal risk moves {float(np.dot(w, betas)):.2f} times the market: allow that much, or choose least risk")
    return {"weights": w, "prices": [], "proof": None}


def later(method: str, r: pd.DataFrame, **limits: Any) -> Optional[Dict[str, Any]]:
    """The method on what came after: fitted on the 250 days before each quarter, held through it, beside equal parts. Overlap of
    fit and test there is none; costs are left out for both."""
    mine, same, x = [], [], r.to_numpy()
    starts = list(range(DAYS, len(x) - QUARTER + 1, QUARTER))[-QUARTERS:]
    for a in starts:
        try:
            w = divide(method, list(r), engine.covariance(x[a - DAYS:a].T.tolist()), **limits)["weights"]
        except ValueError:
            continue
        mine.append(x[a:a + QUARTER] @ np.array(w))
        same.append(x[a:a + QUARTER].mean(axis=1))
    if not mine:
        return None

    def figures(days: List[np.ndarray]) -> Dict[str, float]:
        d = np.concatenate(days)
        return {"return": float(d.mean() * YEAR), "error": float(d.std(ddof=1) / math.sqrt(len(d)) * YEAR), "volatility": float(d.std(ddof=1) * math.sqrt(YEAR)),
                "worst_fall": float(1 - (np.cumprod(1 + d) / np.maximum.accumulate(np.maximum(np.cumprod(1 + d), 1.0))).min())}
    return {"quarters": len(mine), "without_answer": len(starts) - len(mine), "method": figures(mine), "equal": figures(same)}


# ── what a portfolio is made of ──────────────────────────────────────────────
def _clean(asked: Mapping[str, Any], now: float) -> Dict[str, Any]:
    """Names in the register's spelling, without those that are left out, and why."""
    names = list(asked.get("names") or [])
    if asked.get("universe"):
        with connect() as conn:
            names += register.members(conn, asked["universe"])
    out = {prices.canonical(x) for x in asked.get("exclude") or []}
    names = [x for x in dict.fromkeys(prices.canonical(x.strip().upper()) for x in names if x.strip()) if x not in out]
    if len(names) > MOST:
        raise CannotSolve(f"{len(names)} names are chosen; {MOST} is the most")
    locked = {prices.canonical(k): float(v) for k, v in (asked.get("locked") or {}).items() if prices.canonical(k) in names}
    if any(not 0 <= v <= 1 for v in locked.values()):
        raise CannotSolve("a fixed part lies between 0 and 100%")
    why = register.problems(names, now)
    return {"names": [x for x in names if x not in why], "locked": {k: v for k, v in locked.items() if k not in why}, "left_out": dict(why)}


def _forecasts(now: float) -> Dict[str, Any]:
    """What the agents' last whole-book decision of this session expects of each name, net of costs."""
    with connect() as conn:
        plan = whole_book.latest(conn)
        b = whole_book.multiplier(conn)
    if plan is None or now - plan["at"].timestamp() > 86400:
        return {"means": {}, "b": b}
    return {"means": {prices.canonical(a["name"]): a for a in plan["request"]["assets"] if a.get("mean")}, "b": b}


def solve(asked: Mapping[str, Any], now: Optional[float] = None) -> Dict[str, Any]:
    """`asked`: names, universe, exclude, method, amount ($), cap, sector_cap, most_beta, locked. Raises CannotSolve."""
    now = clock.now() if now is None else now
    method, amount, cap = asked.get("method", "least"), float(asked.get("amount") or 0), float(asked.get("cap") or 1.0)
    if method not in METHODS:
        raise CannotSolve(f"choose one of {', '.join(METHODS)}")
    if not (0 < cap <= 1 and amount > 0 and math.isfinite(amount)):
        raise CannotSolve("a limit for one name between 0 and 100% and an amount above 0 are needed")
    got = _clean(asked, now)
    first = market.today(now) - timedelta(days=int(1.47 * (DAYS + QUARTER * QUARTERS)) + 30)
    frames = prices.load([*got["names"], market.MARKET], first, now=now) if got["names"] else {}
    close = {x: f["Close"] for x, f in frames.items()}
    for x in got["names"]:
        if x not in close or len(close[x].dropna()) <= DAYS:
            got["left_out"][x] = f"{0 if x not in close else len(close[x].dropna())} days of prices; {DAYS + 1} are needed"
    names = [x for x in got["names"] if x not in got["left_out"]]
    locked = {k: v for k, v in got["locked"].items() if k in names}
    if len(names) < 2:
        raise CannotSolve("at least two names with a year of prices are needed" + "".join(f"; {k}: {v}" for k, v in list(got["left_out"].items())[:5]))
    if market.MARKET not in close:
        raise CannotSolve(f"no prices of the market ({market.MARKET}) to measure against")
    sectors = register.sectors(names)
    funds = {s: f for s in {sectors[x] for x in names} if s and (f := market.SECTOR_FUND.get(s))}
    more = prices.load(need, first, now=now) if (need := [f for f in funds.values() if f not in close]) else {}
    close |= {f: more[f]["Close"] for f in more}
    every = list(dict.fromkeys([*names, market.MARKET, *(f for f in funds.values() if f in close)]))
    day = min(prices.last_final(x, now) for x in every)
    table = pd.concat({x: close[x] for x in every}, axis=1, join="inner").sort_index().dropna()
    table = table[[pd.Timestamp(d).date() <= day for d in table.index]]
    r = table.pct_change().iloc[1:]
    if len(r) < DAYS:
        raise CannotSolve(f"only {len(r)} days that all names have; {DAYS} are needed")
    last = r.iloc[-DAYS:]
    every_cov = pd.DataFrame(engine.covariance(last.to_numpy().T.tolist(), scale=math.sqrt(YEAR)), index=every, columns=every)
    cov = every_cov.loc[names, names].to_numpy().tolist()
    legs = [s for s in sorted(funds) if funds[s] in close]
    loads = engine.exposures(last[names].to_numpy().T.tolist(), last[market.MARKET].tolist(), [last[funds[s]].tolist() for s in legs], [legs.index(sectors[x]) if sectors[x] in legs else None for x in names])
    betas = loads["market"]
    limits = {"cap": cap, "sectors": sectors, "sector_cap": asked.get("sector_cap"), "betas": betas, "most_beta": asked.get("most_beta")}
    vols = {x: float(last[x].std(ddof=1)) for x in names}
    if method == "growth":
        answer = _growth(names, last, vols, sectors, cap, asked.get("sector_cap"), now)
    else:
        answer = divide(method, names, cov, locked=locked, **limits)
    w = answer["weights"]
    out = {"method": method, "amount": amount, "day": str(pd.Timestamp(r.index[-1]).date()), "shared_days": len(r), "left_out": got["left_out"], "proof": answer["proof"], "limits": answer["prices"],
           "invested": sum(w), "rows": [{"symbol": x, "sector": sectors[x], "weight": v, "dollars": v * amount, "price": float(close[x].iloc[-1]), "volatility": vols[x] * math.sqrt(YEAR), "beta": b, "locked": x in locked}
                                        for x, v, b in zip(names, w, betas)],
           "later": None if method == "growth" else later(method, r[names], locked=locked, cap=cap, sectors=sectors, sector_cap=asked.get("sector_cap"))}
    out["risk"] = _risk(w, names, every_cov, last, betas, legs, funds) if sum(w) > 1e-9 else None
    for row, share in zip(out["rows"], out["risk"]["names"] if out["risk"] else [0.0] * len(names)):
        row["risk_share"] = share
    return out


def _growth(names, last, vols, sectors, cap, sector_cap, now) -> Dict[str, Any]:
    f, cfg = _forecasts(now), agent_module("agency.config")
    bets = {x: {"mean": f["means"][x]["mean"], "cost": f["means"][x].get("cost") or 0.0} for x in names if x in f["means"] and f["means"][x]["mean"] > 0}
    limits = {"gross": 1.0, "name": cap, "sector": sector_cap or 1.0, "var": 1.0, "short": False}
    if not bets:
        return {"weights": [0.0] * len(names), "prices": [], "proof": None}
    req = whole_book.request(bets, {}, {}, (), last, vols, sectors, limits, kelly=cfg.KELLY_MULTIPLIER, horizon=cfg.HORIZON_DAYS, b=f["b"])
    try:
        got = whole_book.solve(req)
    except ValueError as exc:
        raise CannotSolve(f"no proven answer: {exc}") from exc
    held = whole_book.weights(req, got)
    return {"weights": [held.get(x, 0.0) for x in names], "proof": got["proof"],
            "prices": [{**p, "risk_less": None} for p in whole_book.limit_prices(req, got, 1.0, cfg.HORIZON_DAYS) if p["limit"] != "var"]}


def _risk(w, names, v, last, betas, legs, funds) -> Dict[str, Any]:
    """By cause: the market, each sector beyond the market, and what is each name's own (Euler shares of the variance, FPR3).
    Every name is explained by all causes at once, from the one covariance that the mix was solved with, so that what is left is
    its own and can never be below zero. The betas of the limits are another thing: they are drawn towards 1 and explain less."""
    m, t = market.MARKET, np.eye(1 + len(legs))
    t[1:, 0] = [-v.loc[funds[s], m] / v.loc[m, m] for s in legs]                    # the sector beyond the market
    sides = [m, *(funds[s] for s in legs)]
    f = t @ v.loc[sides, sides].to_numpy() @ t.T
    b = np.linalg.solve(f, t @ v.loc[sides, names].to_numpy())
    got = engine.causes(w, v.loc[names, names].to_numpy().tolist(), b.tolist(), f.tolist())
    past = last[names].to_numpy() @ np.array(w)
    return {"volatility": got["volatility"], "day": 2.326 * got["volatility"] / math.sqrt(YEAR), "worst_day": float(-past.min()), "largest_loss": sum(w), "bets": got["bets"], "names": got["names"],
            "beta": float(np.dot(w, betas)), "causes": [{"cause": c, "share": s} for c, s in zip(["The market", *legs, "Each name's own"], got["shares"])]}


# ── from a portfolio to orders ───────────────────────────────────────────────
def held(conn) -> Dict[str, Dict[str, Any]]:
    """By name: what the book holds without the agent's own part, and the spelling the ledger uses."""
    from . import marks

    own = marks.opened_by(conn, AGENT)["own"]
    with dict_cursor(conn) as cur:
        cur.execute(f"SELECT ticker, (quantity * {marks.SIGN_SQL})::float8 AS q FROM positions WHERE status = 'open' AND asset_class IN ('equity', 'crypto')")
        return {prices.canonical(r["ticker"]): {"ticker": r["ticker"], "quantity": r["q"] - own.get(r["ticker"], 0.0)} for r in cur.fetchall()}


def orders(answer: Mapping[str, Any], have: Mapping[str, Mapping[str, Any]], now: Optional[float] = None) -> List[Dict[str, Any]]:
    """Target less holding, sales first. Names outside the portfolio are not touched, nor what the agent holds."""
    now = clock.now() if now is None else now
    names = [r["symbol"] for r in answer["rows"]]
    frames = prices.load(names, market.today(now) - timedelta(days=40), now=now, today=True)
    out = []
    for r in answer["rows"]:
        f = frames.get(r["symbol"])
        if f is None or not len(f):
            raise CannotSolve(f"no price for {r['symbol']} now")
        price, mine = float(f["Close"].iloc[-1]), have.get(r["symbol"], {"ticker": r["symbol"], "quantity": 0.0})
        q = round(r["weight"] * answer["amount"] / price - mine["quantity"], 6)
        if abs(q) * price < LEAST_ORDER:
            continue
        vol, adv = costs.inputs(f["Close"], f["Volume"])
        side = "buy" if q > 0 else "sell"
        c = costs.trade(r["symbol"], price, abs(q), side, vol=vol or r["volatility"] / math.sqrt(YEAR), adv=adv)
        out.append({"symbol": mine["ticker"], "side": side, "quantity": abs(q), "price": price, "dollars": abs(q) * price, "cost": (c.half_spread + c.impact + c.fees) * abs(q) * price,
                    "thesis": "exit" if q < 0 and mine["quantity"] + q >= -1e-9 else "bet"})
    return sorted(out, key=lambda o: (o["side"] == "buy", -o["dollars"]))


# ── saved ────────────────────────────────────────────────────────────────────
def save(conn, name: str, asked: Mapping[str, Any], answer: Mapping[str, Any], portfolio_id: Optional[int] = None) -> Dict[str, int]:
    """A new portfolio, or the next version of one. Earlier versions stay."""
    with conn.cursor() as cur:
        if portfolio_id is None:
            cur.execute("INSERT INTO portfolios (name) VALUES (%s) ON CONFLICT DO NOTHING RETURNING id", (name.strip(),))
            row = cur.fetchone()
            if row is None:
                raise CannotSolve(f"there is a portfolio called {name.strip()} already")
            portfolio_id = row[0]
        else:
            cur.execute("UPDATE portfolios SET name = %s WHERE id = %s AND closed_at IS NULL RETURNING id", (name.strip(), portfolio_id))
            if cur.fetchone() is None:
                raise KeyError(portfolio_id)
        cur.execute("INSERT INTO portfolio_versions (portfolio_id, version, request, answer) SELECT %s, COALESCE(max(version), 0) + 1, %s, %s FROM portfolio_versions WHERE portfolio_id = %s RETURNING version",
                    (portfolio_id, jsonb(dict(asked)), jsonb(dict(answer)), portfolio_id))
        return {"id": portfolio_id, "version": cur.fetchone()[0]}


def close(conn, portfolio_id: int) -> None:
    """Off the list. Its versions, orders and holdings stay as they are."""
    with conn.cursor() as cur:
        cur.execute("UPDATE portfolios SET closed_at = now() WHERE id = %s AND closed_at IS NULL RETURNING id", (portfolio_id,))
        if cur.fetchone() is None:
            raise KeyError(portfolio_id)


def _version(conn, portfolio_id: int, version: Optional[int] = None) -> Dict[str, Any]:
    with dict_cursor(conn) as cur:
        cur.execute("""SELECT p.name, v.id AS version_id, v.version, v.at, v.request, v.answer FROM portfolios p JOIN portfolio_versions v ON v.portfolio_id = p.id
                       WHERE p.id = %s AND p.closed_at IS NULL AND (%s::int IS NULL OR v.version = %s) ORDER BY v.version DESC LIMIT 1""", (portfolio_id, version, version))
        row = cur.fetchone()
    if row is None:
        raise KeyError(portfolio_id)
    return dict(row)


def drift(answer: Mapping[str, Any], have: Mapping[str, Mapping[str, Any]], last: Mapping[str, float]) -> Dict[str, Any]:
    """What is held against what was chosen, as parts of the amount, and half the sum of the differences: what would be traded."""
    rows = []
    for r in answer["rows"]:
        q, p = have.get(r["symbol"], {}).get("quantity", 0.0), last.get(r["symbol"])
        now = q * (p or r["price"]) / answer["amount"]
        rows.append({"symbol": r["symbol"], "target": r["weight"], "now": now, "apart": now - r["weight"]})
    return {"rows": rows, "apart": sum(abs(x["apart"]) for x in rows) / 2, "held": sum(x["now"] for x in rows)}


def _last_prices(names: Sequence[str]) -> Dict[str, float]:
    got = prices.load(list(names), market.today(clock.now()) - timedelta(days=40), fetch=False) if names else {}
    return {k: float(f["Close"].iloc[-1]) for k, f in got.items() if len(f)}


def listed(conn) -> List[Dict[str, Any]]:
    with dict_cursor(conn) as cur:
        cur.execute("""SELECT DISTINCT ON (p.id) p.id, p.name, v.version, v.at, v.answer FROM portfolios p JOIN portfolio_versions v ON v.portfolio_id = p.id WHERE p.closed_at IS NULL ORDER BY p.id, v.version DESC""")
        rows = [dict(r) for r in cur.fetchall()]
    have, last = held(conn), _last_prices(sorted({x["symbol"] for r in rows for x in r["answer"]["rows"]}))
    return [{"id": r["id"], "name": r["name"], "version": r["version"], "at": r["at"], "method": r["answer"]["method"], "amount": r["answer"]["amount"], "names": sum(1 for x in r["answer"]["rows"] if x["weight"] > 0),
             "volatility": (r["answer"]["risk"] or {}).get("volatility"), **{k: v for k, v in drift(r["answer"], have, last).items() if k != "rows"}} for r in rows]


def one(conn, portfolio_id: int, version: Optional[int] = None) -> Dict[str, Any]:
    v = _version(conn, portfolio_id, version)
    with dict_cursor(conn) as cur:
        cur.execute("SELECT version, at, answer->>'method' AS method FROM portfolio_versions WHERE portfolio_id = %s ORDER BY version DESC", (portfolio_id,))
        versions = [dict(r) for r in cur.fetchall()]
        cur.execute("""SELECT p.id, p.at, v.version FROM portfolio_proposals p JOIN portfolio_versions v ON v.id = p.version_id WHERE v.portfolio_id = %s ORDER BY p.id DESC LIMIT 20""", (portfolio_id,))
        proposals = [dict(r) for r in cur.fetchall()]
        cur.execute("SELECT cycle_id, client_order_id, symbol, side, quantity::float8, state, reason, filled_qty::float8, avg_fill_price::float8 FROM orders WHERE cycle_id = ANY(%s) ORDER BY created_at, client_order_id", ([f"portfolio:{p['id']}" for p in proposals],))
        sent = [dict(r) for r in cur.fetchall()]
    for p in proposals:
        p["orders"] = [o for o in sent if o["cycle_id"] == f"portfolio:{p['id']}"]
    last = _last_prices([x["symbol"] for x in v["answer"]["rows"]])
    return {"id": portfolio_id, **v, "versions": versions, "proposals": proposals, "drift": drift(v["answer"], held(conn), last)}


async def propose(portfolio_id: int, version: int, who: str, executor: Optional[Any] = None, conn_factory: Callable = connect, now: Optional[float] = None) -> Dict[str, Any]:
    """One approval for the whole list: each order goes through the executor as a person's own, sales first. What the gate refuses
    stays out, and `after` is the portfolio that results without it."""
    from .executor import Executor, OrderIntent

    with conn_factory() as conn:
        v, have = _version(conn, portfolio_id, version), held(conn)
    todo = await asyncio.to_thread(orders, v["answer"], have, now)
    with conn_factory() as conn, conn.cursor() as cur:
        cur.execute("SELECT id FROM portfolios WHERE id = %s FOR UPDATE", (portfolio_id,))       # a second click waits here
        cur.execute("SELECT symbol FROM orders WHERE symbol = ANY(%s) AND agent_name = 'manual' AND state = ANY(%s) LIMIT 1", ([o["symbol"] for o in todo], list(OPEN)))
        if busy := cur.fetchone():
            raise CannotSolve(f"an order for {busy[0]} is still on its way: wait for it, or it would be sent twice")
        cur.execute("SELECT 1 FROM portfolio_proposals p JOIN portfolio_versions v ON v.id = p.version_id WHERE v.portfolio_id = %s AND p.at > now() - interval '15 seconds'", (portfolio_id,))
        if cur.fetchone():
            raise CannotSolve("its orders were sent a moment ago")
        cur.execute("INSERT INTO portfolio_proposals (version_id, targets) VALUES (%s, %s) RETURNING id", (v["version_id"], jsonb({"by": who, "orders": todo})))
        pid = cur.fetchone()[0]
    ex, done = executor or Executor(), []
    for o in todo:
        kind = "crypto" if prices.kind(o["symbol"]) == "crypto" else "equity"
        r = await ex.submit(OrderIntent("manual", o["symbol"], o["side"], o["quantity"], kind, cycle_id=f"portfolio:{pid}", client_order_id=f"portfolio:{pid}:{o['symbol']}", thesis=o["thesis"],
                                        meta={"portfolio": portfolio_id, "version": v["version"], "rationale": f"{v['name']}, version {v['version']}"}))
        done.append({**o, "state": r.state, "reason": r.reason, "filled": r.filled_qty})
    took = {prices.canonical(o["symbol"]): (o["quantity"] if o["side"] == "buy" else -o["quantity"]) * (o["state"] not in ("risk_rejected", "invalid", "submit_failed", "broker_rejected", "advisory")) for o in done}
    after = {r["symbol"]: {"quantity": have.get(r["symbol"], {}).get("quantity", 0.0) + took.get(r["symbol"], 0.0)} for r in v["answer"]["rows"]}
    return {"id": pid, "orders": done, "refused": [o for o in done if o["state"] in ("risk_rejected", "invalid", "submit_failed", "broker_rejected", "advisory")],
            "after": drift(v["answer"], after, {prices.canonical(o["symbol"]): o["price"] for o in done})}


__all__ = ["CannotSolve", "METHODS", "close", "divide", "drift", "held", "later", "listed", "one", "orders", "propose", "save", "solve"]
