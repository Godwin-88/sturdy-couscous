"""Where the risk of what is held comes from (plan FPR3, GDR4, PCR1). Shown on Protect, Risk, By cause; no order and no limit reads it.

  named causes   the market, each sector beyond the market, and each name's own: shares of the variance that add up to 1.
  one bet        groups of names that the dated links between companies tie together (Louvain), and the one with most of the risk.
  a shock        what a fall of the heaviest name would do to the others, if half of it passed on along the links: an assumption.
  unnamed        movements that the agent's names share (principal components). They have no meaning of their own, so they are
                 tied to those of the day before, or a factor would change its sign and its place without anything having happened.
"""

from __future__ import annotations

import math
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Mapping, Optional, Sequence

import numpy as np
import pandas as pd
from loguru import logger
from psycopg2.extras import RealDictCursor

from common import clock
from common.db import connect

from . import builder, edges, market, prices, register
from .db import jsonb
from .quant import portfolio as engine

DAYS = builder.DAYS
ONE_CAUSE = 0.5             # more than half of the risk in one cause is worth a sentence
SHOCK, PASSED_ON = -0.20, 0.5
SAMPLES = 40


def returns(names: Sequence[str], now: float) -> pd.DataFrame:
    """Daily returns on the days that all names have, finished days only."""
    got = prices.load(list(names), market.last_session(now) - timedelta(days=int(DAYS * 1.6) + 30), now=now)
    lost = [n for n in names if n not in got]
    if lost:
        raise prices.NoPrices(f"no prices of {', '.join(lost)}")
    table = pd.concat({n: got[n]["Close"] for n in names}, axis=1, join="inner").sort_index().dropna()
    return table.pct_change().iloc[1:]


def by_cause(moves: Mapping[str, float], sectors: Mapping[str, Optional[str]], r: pd.DataFrame) -> Dict[str, Any]:
    """`moves`: dollars that each name's position moves like. Shares of the book's variance by cause and by name."""
    names = sorted(moves)
    gross = sum(abs(v) for v in moves.values())
    w = [moves[n] / gross for n in names]
    funds = {s: f for s in {sectors.get(n) for n in names} if s and (f := market.SECTOR_FUND.get(s)) and f in r}
    legs, every = sorted(funds), list(dict.fromkeys([*names, market.MARKET, *funds.values()]))
    last = r[every].iloc[-DAYS:]
    v = pd.DataFrame(engine.covariance(last.to_numpy().T.tolist(), scale=math.sqrt(252)), index=every, columns=every)
    loads = engine.exposures(last[names].to_numpy().T.tolist(), last[market.MARKET].tolist(), [last[funds[s]].tolist() for s in legs],
                             [legs.index(sectors[n]) if sectors.get(n) in legs else None for n in names])
    got = builder._risk(w, names, v, last, loads["market"], legs, funds)
    most = max(got["causes"][:-1], key=lambda c: c["share"])
    return {"causes": got["causes"], "names": dict(zip(names, got["names"])), "bets": got["bets"], "beta": got["beta"], "volatility": got["volatility"], "gross": gross,
            "one_cause": most["cause"] if most["share"] > ONE_CAUSE else None, "days": len(last)}


def one_bet(risk: Mapping[str, float], weight: Mapping[str, float], links: Sequence[Mapping[str, Any]]) -> Optional[Dict[str, Any]]:
    """Groups of linked names, the group with most of the risk, and the spread of a shock to the heaviest name. None without a link
    of a held name: no link known is not "independent"."""
    if not any(risk.get(e["from_symbol"]) or risk.get(e["to_symbol"]) for e in links):
        return None
    names = sorted({*risk, *(e["from_symbol"] for e in links), *(e["to_symbol"] for e in links)})
    at = {n: i for i, n in enumerate(names)}
    both = [(at[e["from_symbol"]], at[e["to_symbol"]], float(e["weight"])) for e in links if e["weight"] > 0]
    first = max(risk, key=lambda n: abs(weight[n]))
    got = engine.concentration(names, both, [risk.get(n, 0.0) for n in names])
    # A fall passes along a link in both directions.
    fall = engine.concentration(names, both + [(b, a, w) for a, b, w in both], [risk.get(n, 0.0) for n in names], shock=[SHOCK if n == first else 0.0 for n in names], passed_on=PASSED_ON, starts=1)["loss"]
    group, share, held = got["largest"]
    return {"names": held, "share": share, "of": len(risk), "one": len(held) > 1 and share > ONE_CAUSE, "groups": len({got["groups"]["group"][at[n]] for n in risk}),
            "modularity": got["groups"]["modularity"], "links": sum(e["from_symbol"] in risk or e["to_symbol"] in risk for e in links), "kinds": sorted({e["type"] for e in links if e["from_symbol"] in risk or e["to_symbol"] in risk}),
            "central": [n for _, n in sorted(((-got["importance"][at[n]], n) for n in risk))][:3],
            "shock": {"name": first, "fall": SHOCK, "passed_on": PASSED_ON, "alone": SHOCK * weight[first], "with_others": sum(weight[n] * fall[at[n]] for n in risk),
                      "others": sorted(({"symbol": n, "fall": fall[at[n]]} for n in risk if n != first and abs(fall[at[n]]) > 0.001), key=lambda x: x["fall"])[:5]}}


def view(now: Optional[float] = None) -> Dict[str, Any]:
    """The held book by cause. What cannot be measured is None with its reason, never 0."""
    from . import book_view
    now = clock.now() if now is None else now
    book = book_view.view(now)
    moves = {u: d for u, d in book["moves"].items() if d}
    with connect() as conn:
        factors = unnamed(conn)
    out: Dict[str, Any] = {"held": len(book["positions"]), "worth": book["worth"], "risk": None, "one_bet": None, "why": None, "no_links": None, "factors": factors}
    if book["unknown"]:
        return {**out, "why": "; ".join(book["unknown"])}
    if not moves:
        return out
    sectors = register.sectors(list(moves))
    funds = {f for s in sectors.values() if s and (f := market.SECTOR_FUND.get(s))}
    try:
        r = returns(list(dict.fromkeys([*sorted(moves), market.MARKET, *sorted(funds)])), now)
        if len(r) < 60:
            return {**out, "why": f"the names share only {len(r)} days of prices; 60 are needed"}
        out["risk"] = risk = by_cause(moves, sectors, r)
    except (prices.NoPrices, ValueError) as exc:
        return {**out, "why": str(exc)}
    with connect() as conn:
        links = edges.at(conn, datetime.fromtimestamp(now, timezone.utc))
    out["one_bet"] = one_bet(risk["names"], {n: d / risk["gross"] for n, d in moves.items()}, links)
    if out["one_bet"] is None:
        out["no_links"] = "No link of these names to others is known yet. Links are looked for once a week."
    return out


# ── movements without a name ─────────────────────────────────────────────────
def more_than_chance(std: np.ndarray, variances: Sequence[float], samples: int = SAMPLES) -> int:
    """How many components are more than chance (FPR4; Horn 1965): variance k must exceed the 95th percentile of variance k when each
    name's days are shuffled by themselves, which keeps its own ups and downs and breaks what it shares with others."""
    rng = np.random.default_rng(0)
    chance = np.array([engine.components([rng.permutation(std[:, j]).tolist() for j in range(std.shape[1])])["variances"] for _ in range(samples)])
    limit = np.percentile(chance, 95, axis=0)
    n = 0
    while n < len(variances) and variances[n] > limit[n]:
        n += 1
    return n


def follow(last: Optional[Mapping[str, Any]], names: Sequence[str], got: Mapping[str, Any], session: str, keep: int = 8) -> Dict[str, Any]:
    """Tie today's components to those of the last fit: same place by one-to-one assignment, same sign; under .9 of likeness it is
    another factor and its history starts again. On the first fit the largest loading of each is positive."""
    loads, var = [list(x) for x in got["loadings"]][:keep], list(got["variances"])
    same = last is not None and list(last["names"]) == list(names)
    m = engine.matched(last["loadings"] if same else [], loads, var[:len(loads)])
    top = max((f["number"] for f in last["factors"]), default=0) if last else 0
    factors = []
    for k, x in enumerate(loads):
        new = not same or m["continues"][k] is None or m["changed"][k]
        if new:
            top += 1
            sign = 1.0 if x[int(np.argmax(np.abs(x)))] >= 0 else -1.0           # a new one has no past to follow
            factors.append({"number": top, "since": session, "likeness": None if not same else m["likeness"][k], "changed": same})
        else:
            sign, old = m["sign"][k], last["factors"][m["continues"][k]]
            factors.append({"number": old["number"], "since": old["since"], "likeness": m["likeness"][k], "changed": False})
        loads[k] = [sign * v for v in x]
    return {"loadings": loads, "variances": var, "factors": factors, "pairs": [list(p) for p in m["pairs"]]}


def refresh(now: Optional[float] = None) -> bool:
    """Fit once after each session."""
    now = clock.now() if now is None else now
    day = prices.last_final(market.MARKET, now)
    with connect() as conn, conn.cursor(cursor_factory=RealDictCursor) as cur:
        cur.execute("SELECT * FROM factor_fits WHERE session <= %s ORDER BY session DESC LIMIT 1", (day,))
        last = cur.fetchone()
    names = sorted(n for n in register.agent_names() if prices.kind(n) == "equity")
    if (last and last["session"] == day) or len(names) < 3:
        return False
    r = returns(names, now).iloc[-DAYS:]
    std = ((r - r.mean()) / r.std(ddof=1)).to_numpy()
    got = engine.components(std.T.tolist())
    new = follow(last, names, got, day.isoformat())
    with connect() as conn, conn.cursor() as cur:
        cur.execute("""INSERT INTO factor_fits (session, names, loadings, variances, factors, pairs, more_than_chance) VALUES (%s, %s, %s, %s, %s, %s, %s) ON CONFLICT DO NOTHING""",
                    (day, jsonb(names), jsonb(new["loadings"]), jsonb(new["variances"]), jsonb(new["factors"]), jsonb(new["pairs"]), more_than_chance(std, got["variances"])))
    if any(f["changed"] for f in new["factors"][:2]):
        logger.info(f"causes: a shared movement of {len(names)} names is another one since {day}")
    return True


def unnamed(conn) -> Optional[Dict[str, Any]]:
    """The newest fit: the movements that are more than chance, with the names that take part most."""
    with conn.cursor(cursor_factory=RealDictCursor) as cur:
        cur.execute("SELECT * FROM factor_fits ORDER BY session DESC LIMIT 1")
        f = cur.fetchone()
    if f is None:
        return None
    total, rows = sum(f["variances"]), []
    for k, x in enumerate(f["loadings"][:f["more_than_chance"]]):
        order: List[int] = sorted(range(len(x)), key=lambda i: -abs(x[i]))[:4]
        rows.append({**f["factors"][k], "share": f["variances"][k] / total, "names": [{"symbol": f["names"][i], "loading": x[i]} for i in order], "pair": next((p for p in f["pairs"] if k in p), None) is not None})
    return {"session": f["session"].isoformat(), "names": len(f["names"]), "factors": rows}
