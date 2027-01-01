"""
Agentic option signal engine - GraphAlpha.

Computes ranked, KG-grounded strategy suggestions for any Alpaca-listed option
chain the user selects. Every suggestion is derived from LIVE contract metrics
(greeks, IV, spread, OI), gated to the strategies the knowledge graph has
activated for the CURRENT market regime (ACTIVATED_BY edges), and cites its
graph trail (DERIVED_FROM concepts).

This is the "select an option symbol -> the agent renders suggestions" path
driving the frontend Options tab (GET/POST /options/suggestions).
"""
from __future__ import annotations

import asyncio
import os
import time
from datetime import date, datetime
from typing import Any

import numpy as np
import pandas as pd  # noqa: F401  (used by _underlying_tape_idx)
from loguru import logger

try:
    from agent.options_market import options_provider
except ImportError:  # pragma: no cover - api container mounts agent/ as package
    from options_market import options_provider  # type: ignore

try:
    from agent.option_utils import build_contract_symbol, parse_contract_symbol
except ImportError:  # pragma: no cover
    from option_utils import build_contract_symbol, parse_contract_symbol  # type: ignore

try:
    from agent.trading import agenda, controls, marks, option_edge as edges, option_view as view, premium, vol
except ModuleNotFoundError as e:
    if e.name not in ("agent", "agent.trading"):
        raise
    from trading import agenda, controls, marks, option_edge as edges, option_view as view, premium, vol  # type: ignore

from common import clock
from common.db import connect
from common.graph import get_db

SELLS_VOLATILITY = {"short_straddle", "short_strangle", "iron_condor", "covered_call", "cash_secured_put", "put_credit_spread",
                    "call_credit_spread", "short_butterfly"}
REGIME_CACHE_TTL = float(os.getenv("OPTION_REGIME_CACHE_TTL", "300"))
_regime_cache: dict = {"at": 0.0, "regime": "Unknown", "confidence": 0.0}

MULT = 100

# Hard gates: max_loss as % of NAV above these caps is EXCLUDED before ranking.
MAX_LOSS_CAP_PCT_AVERAGE = float(os.getenv("OPTION_MAX_LOSS_CAP_PCT_AVERAGE", "10.0"))
MAX_LOSS_CAP_PCT_DEFENSIVE = float(os.getenv("OPTION_MAX_LOSS_CAP_PCT_DEFENSIVE", "5.0"))

SUGGESTIONS_CACHE_TTL = float(os.getenv("OPTION_SUGGESTIONS_CACHE_TTL", "60"))
_suggestions_cache: dict[str, tuple[float, dict]] = {}


def _mid(row: dict) -> float:
    if row.get("mid") is not None:
        return float(row["mid"])
    b = row.get("bid")
    a = row.get("ask")
    if b is not None and a is not None:
        return (float(b) + float(a)) / 2.0
    return float(row.get("last") or 0.0)


def _abs_delta(row: dict) -> float | None:
    g = row.get("greeks") or {}
    d = g.get("delta")
    return abs(float(d)) if d is not None else None


def _dte(expiration: str) -> int:
    try:
        exp = datetime.strptime(str(expiration)[:10], "%Y-%m-%d").date()
        return max((exp - date.today()).days, 0)
    except Exception:
        return 0


async def current_regime() -> dict:
    """Best-effort current regime via RegimeAgent (cached)."""
    global _regime_cache
    now = time.time()
    if now - _regime_cache["at"] < REGIME_CACHE_TTL:
        return {"regime": _regime_cache["regime"], "confidence": _regime_cache["confidence"]}
    try:
        try:
            from agent.regime_agent import RegimeAgent
        except ModuleNotFoundError:
            import sys as _sys
            _agent_dir = os.path.dirname(os.path.abspath(__file__))
            if _agent_dir not in _sys.path:
                _sys.path.insert(0, _agent_dir)
            from regime_agent import RegimeAgent
        agent = RegimeAgent()
        out = await agent.run()
        _regime_cache = {
            "at": now,
            "regime": out.get("regime", "Unknown"),
            "confidence": float(out.get("confidence") or 0.0),
        }
    except Exception as e:
        logger.warning(f"regime lookup failed for options suggestions: {e}")
        _regime_cache = {"at": now, "regime": "Unknown", "confidence": 0.0}
    return {"regime": _regime_cache["regime"], "confidence": _regime_cache["confidence"]}


def _underlying_tape_idx(underlying: str) -> dict:
    """Tape indices from the UNDERLYING's own daily series (features-only).

    Used to classify a per-underlying regime so options suggestions do not
    inherit the global SPY/equity label (e.g. MeanReverting 1.0 for every
    underlying, which was the bug: TSLA/MCHP/XRP all got the SPY label).
    """
    idx: dict[str, Any] = {}
    try:
        try:
            from agent.alpaca_data import provider as _prov
        except ModuleNotFoundError:
            from alpaca_data import provider as _prov  # type: ignore
        df = _prov.get_ohlcv(underlying, days=500)
        if df is None or getattr(df, "empty", True):
            return idx
        if isinstance(df.columns, pd.MultiIndex):
            df.columns = [c[0] for c in df.columns]
        close = df["Close"].astype(float)
        if len(close) < 40:
            return idx
        rets = close.pct_change().dropna()
        rv = rets.rolling(21).std().dropna() * np.sqrt(252)
        if len(rv) >= 2 and rv.iloc[-1] == rv.iloc[-1]:
            idx["spot"] = float(close.iloc[-1])
            idx["rv_21"] = round(float(rv.iloc[-1]), 4)
            idx["rv_pctile"] = round(float((rv <= rv.iloc[-1]).mean()), 4)
            idx["rv_21_z"] = round(float((rv.iloc[-1] - rv.mean()) / (rv.std() or 1)), 2)
        m12 = close.pct_change(12).dropna()
        if len(m12) >= 21:
            idx["mom_12_1_z"] = round(float((m12.iloc[-1] - m12.mean()) / (m12.std() or 1)), 2)
        m21 = (close.rolling(21).mean() / close.rolling(7).mean() - 1).dropna()
        if len(m21) >= 21:
            idx["mom_21_7_z"] = round(float((m21.iloc[-1] - m21.mean()) / (m21.std() or 1)), 2)
        ma200 = close.rolling(200).mean()
        if len(close) >= 200 and not np.isnan(ma200.iloc[-1]):
            idx["above_200ma"] = bool(close.iloc[-1] > ma200.iloc[-1])
            idx["dist_200ma_pct"] = round(float(close.iloc[-1] / ma200.iloc[-1] - 1), 4)
        else:
            ma50 = close.rolling(50).mean()
            ma20 = close.rolling(20).mean()
            if len(close) >= 50 and ma50.iloc[-1] == ma50.iloc[-1]:
                idx["ma_cross"] = bool(ma50.iloc[-1] > ma20.iloc[-1])
    except Exception as e:
        logger.warning(f"_underlying_tape_idx failed for {underlying}: {e}")
    return idx


def classify_underlying_regime(underlying: str) -> tuple[str, float]:
    """Per-underlying regime from its OWN tape (past data, no lookahead).

    Deterministic, mirrors the crypto per-pair classifier so equity/ETF
    underlyings are not forced into the global SPY label. Same thresholds:
    crypto/underlyings are rarely 'mean-reverting' — MeanReverting is only
    issued when vol is compressed AND price is range-bound.
    """
    idx = _underlying_tape_idx(underlying)
    rvp = idx.get("rv_pctile")
    mz = idx.get("mom_12_1_z", 0.0) or 0.0
    above = idx.get("above_200ma")
    cross = idx.get("ma_cross")
    if above is None:
        above = cross
    dist = abs(float(idx.get("dist_200ma_pct") or 0.0))
    if rvp is None or idx.get("spot") is None:
        return "Neutral", 0.3

    if rvp >= 0.9 and mz <= -1.0:
        return "Crisis", 0.75
    if rvp >= 0.8:
        return "HighVolatility", 0.7
    if abs(mz) >= 0.8 and rvp <= 0.75:
        if above is not None:
            aligned = (mz > 0 and above) or (mz < 0 and not above)
        else:
            aligned = True
        if aligned:
            return "Trending", 0.65
    if rvp <= 0.25 and abs(mz) < 0.5:
        return "LowVolatility", 0.6
    if rvp <= 0.4 and abs(mz) < 0.7 and dist < 0.06:
        return "MeanReverting", 0.5
    return "Neutral", 0.4


def _kg_option_strategies(regime: str) -> list[dict]:
    """Active option strategies for `regime`, with params + graph trail."""
    out: list[dict] = []
    try:
        db = get_db()
        q = """
        MATCH (s:Strategy {status:'active', tradeable_venue:'alpaca_options'})
              -[a:ACTIVATED_BY]->(r:Regime {name: $regime})
        OPTIONAL MATCH (s)-[:DERIVED_FROM]->(c:Concept)
        RETURN s.name AS name,
               s.signal_method AS method,
               a.weight AS weight,
               s.param_budget_pct AS budget,
               s.param_delta_lo AS dlo,
               s.param_delta_hi AS dhi,
               s.param_dte_lo AS tlo,
               s.param_dte_hi AS thi,
               collect(DISTINCT c.name) AS concepts
        ORDER BY a.weight DESC
        """
        for row in db.execute_and_fetch(q, {"regime": regime}):
            if not row.get("name"):
                continue
            out.append({
                "name": row["name"],
                "method": row.get("method"),
                "weight": float(row.get("weight") or 0.0),
                "budget_pct": float(row.get("budget") or 0.05),
                "delta_lo": float(row.get("dlo") or 0.0),
                "delta_hi": float(row.get("dhi") or 0.5),
                "dte_lo": int(row.get("tlo") or 7),
                "dte_hi": int(row.get("thi") or 60),
                "concepts": [c for c in (row.get("concepts") or []) if c],
            })
    except Exception as e:
        logger.warning(f"_kg_option_strategies failed: {e}")
    return out


def _all_option_strategies() -> list[dict]:
    """Every executable (alpaca_options) strategy in the KG, regardless of regime.

    Powers the UI's "select any strategy" picker: the user can force-score a
    strategy even when it is not active in the current regime.
    """
    out: list[dict] = []
    try:
        db = get_db()
        q = """
        MATCH (s:Strategy {status:'active', tradeable_venue:'alpaca_options'})
        OPTIONAL MATCH (s)-[:ACTIVATED_BY]->(r:Regime)
        RETURN s.name AS name, s.signal_method AS method,
               collect(DISTINCT r.name) AS regimes,
               s.param_budget_pct AS budget,
               s.param_delta_lo AS dlo, s.param_delta_hi AS dhi,
               s.param_dte_lo AS tlo, s.param_dte_hi AS thi
        ORDER BY s.name
        """
        for row in db.execute_and_fetch(q):
            if not row.get("name"):
                continue
            out.append({
                "name": row["name"],
                "method": row.get("method"),
                "regimes": [r for r in (row.get("regimes") or []) if r],
                "budget_pct": float(row.get("budget") or 0.05),
                "delta_lo": float(row.get("dlo") or 0.0),
                "delta_hi": float(row.get("dhi") or 0.5),
                "dte_lo": int(row.get("tlo") or 7),
                "dte_hi": int(row.get("thi") or 60),
            })
    except Exception as e:
        logger.warning(f"_all_option_strategies failed: {e}")
    return out


def _get_strategy_by_name(name: str) -> dict | None:
    """Fetch a single option strategy's params by name (regime-independent)."""
    name = str(name or "").strip()
    if not name:
        return None
    try:
        db = get_db()
        q = """
        MATCH (s:Strategy {status:'active', tradeable_venue:'alpaca_options',
                           name: $name})
        OPTIONAL MATCH (s)-[:ACTIVATED_BY]->(r:Regime)
        OPTIONAL MATCH (s)-[:DERIVED_FROM]->(c:Concept)
        RETURN s.name AS name, s.signal_method AS method,
               collect(DISTINCT r.name) AS regimes,
               s.param_budget_pct AS budget,
               s.param_delta_lo AS dlo, s.param_delta_hi AS dhi,
               s.param_dte_lo AS tlo, s.param_dte_hi AS thi,
               collect(DISTINCT c.name) AS concepts
        """
        for row in db.execute_and_fetch(q, {"name": name}):
            if not row.get("name"):
                return None
            return {
                "name": row["name"],
                "method": row.get("method"),
                "weight": 0.5,
                "regimes": [r for r in (row.get("regimes") or []) if r],
                "budget_pct": float(row.get("budget") or 0.05),
                "delta_lo": float(row.get("dlo") or 0.0),
                "delta_hi": float(row.get("dhi") or 0.5),
                "dte_lo": int(row.get("tlo") or 7),
                "dte_hi": int(row.get("thi") or 60),
                "concepts": [c for c in (row.get("concepts") or []) if c],
            }
    except Exception as e:
        logger.warning(f"_get_strategy_by_name failed: {e}")
    return None


def _prune_strategy_meta(s: dict) -> dict:
    """Trim a strategy dict to just the fields the UI picker needs."""
    return {
        "name": s.get("name"),
        "method": s.get("method"),
        "regimes": s.get("regimes") or [],
    }


def _pick_near_delta(rows: list[dict], target_delta: float, want_call: bool,
                     exclude_strike: float | None = None) -> dict | None:
    """Pick the row whose |delta| is closest to target (of the given type)."""
    best, best_err = None, 1e9
    for r in rows:
        rt = (r.get("contract_type") or "").lower()
        if want_call and rt != "call":
            continue
        if not want_call and rt != "put":
            continue
        if exclude_strike is not None and abs(float(r.get("strike_price") or 0) - exclude_strike) < 1e-6:
            continue
        d = _abs_delta(r)
        if d is None or d <= 0 or d > 0.99:
            continue
        err = abs(d - target_delta)
        if err < best_err:
            best, best_err = r, err
    return best


def _chain_rows(underlying: str, expiration: str | None, contract_type: str | None) -> list[dict]:
    rows: list[dict] = []
    for ct in (["call", "put"] if contract_type is None else [contract_type]):
        got = options_provider.get_chain(underlying, expiration=expiration,
                                         contract_type=ct, with_snapshots=True)
        if got:
            rows.extend(got)
    # A quote that failed its tests, or gives no volatility, is no basis for an idea.
    rows = [r for r in rows if view.usable(r) is None]
    rows.sort(key=lambda r: float(r.get("strike_price") or 0))
    return rows


def _spot(rows: list[dict]) -> float | None:
    """The underlying's own quote, the one the chain was priced with."""
    return next((float(r["spot"]) for r in rows if r.get("spot")), None)


def _liquidity(row: dict) -> bool:
    spread_pct = row.get("spread_pct")
    if spread_pct is not None and float(spread_pct) > 0.05:
        return False
    oi = row.get("open_interest")
    if oi is not None and float(oi) < 200:
        return False
    return _mid(row) > 0


def _card(name: str, method: str, weight: float, budget_pct: float, regime: str,
          confidence: float, concepts: list[str], legs: list[dict], max_loss: float,
          max_profit: float | None, notes: list[str],
          nav: float | None = None) -> dict:
    roi = None
    if max_loss > 0 and max_profit is not None:
        roi = (max_profit / max_loss) * 100.0
    max_loss_pct_nav = round((max_loss / nav) * 100.0, 2) if nav and nav > 0 else None
    return {
        "strategy": name,
        "signal_method": method,
        "regime": regime,
        "regime_weight": weight,
        "confidence": round(confidence, 3),
        "graph_path": concepts,
        "legs": legs,
        "est_premium": round(sum(_mid(l) * MULT * int(l.get("contracts") or 1) for l in legs), 2),
        "max_profit_low": round(max_profit, 2) if max_profit is not None else None,  # None: unlimited
        "max_loss": round(max_loss, 2),
        "max_loss_pct_nav": max_loss_pct_nav,
        "risk_reward_pct": round(roi, 1) if roi is not None else None,
        "notes": notes,
        "budget_pct": budget_pct,
        "liquidity_ok": all(_liquidity(l) for l in legs),
    }


def _valued(underlying: str, expiration: str) -> dict:
    """What the structures of one expiry are weighed with: our volatility up to it, the forecast of the agents, one surface."""
    now, out = clock.now(), {"now": clock.now(), "sigma": None, "why": None, "opinion": None, "surface": None}
    try:
        out["sigma"] = vol.forecast(underlying, edges.sessions_to(date.fromisoformat(expiration), now), now)["vol"]
    except (ValueError, LookupError) as exc:
        out["why"] = f"no volatility forecast: {exc}"
        return out
    with connect() as conn:
        out["opinion"] = edges.view(conn, underlying)
    try:
        out["surface"] = vol.surface(underlying, now)
    except Exception as exc:      # the models cannot be compared, and the card says so
        logger.info(f"{underlying}: no surface ({exc})")
    return out


def _edge(method: str, legs: list[dict], rows: dict, seen: dict, cost: float, max_loss: float, nav: float) -> dict:
    """Plan BR8: expected payoff under our view, less price, costs and what two models disagree about. Never raises: no value is a reason."""
    try:
        if seen["sigma"] is None:
            raise ValueError(seen["why"])
        mine = [(l["symbol"], int(l.get("contracts") or 1) * (1 if str(l["side"]).startswith("buy") else -1), rows[l["symbol"]]) for l in legs]
        if bad := next((w for _, _, r in mine if (w := view.usable(r))), None):
            raise ValueError(bad)
        got = edges.value(mine, seen["now"], seen["sigma"], cost, opinion=seen["opinion"], s=seen["surface"], shares=MULT if method in _WITH_SHARES else 0.0, risk=max_loss, nav=nav)
        implied = [float(r["implied_volatility"]) for _, _, r in mine]
        return {**got, "implied": sum(implied) / len(implied)}
    except (ValueError, LookupError, KeyError) as exc:
        return {"edge": None, "why_not": f"it cannot be valued: {exc}"}


def _selling(underlying: str, nav: float) -> dict:
    """What decides whether volatility of this name may be sold now: its verdict, what is already at risk, the owner's limits."""
    now = clock.now()
    try:
        verdict = vol.premium(underlying, now)["verdict"]
    except (ValueError, LookupError) as exc:
        verdict = {"says": None, "why": str(exc)}
    with connect() as conn:
        return {"verdict": verdict, "held": premium.held_loss(conn, now), "trade": float(controls.setting(conn, "short_vol_trade_pct")), "total": float(controls.setting(conn, "short_vol_total_pct"))}


def _hedge_requirement(method: str, legs: list[dict], regime: str) -> dict:
    """Flag structures that need a dynamic delta hedge or a tail-hedge sleeve.

    Taleb posture: naked/gamma-negative shorts are never run un-hedged in
    HighVol/Crisis; long volatility (straddle) is self-hedging directionally
    but gamma-positive — a small delta hedge may still be warranted.
    """
    need_hedge = False
    reason = ""
    if regime in ("HighVolatility", "Crisis", "SystemicStress"):
        if method in ("short_straddle", "short_strangle", "short_butterfly",
                      "covered_call", "cash_secured_put"):
            need_hedge = True
            reason = f"{method} carries short gamma in {regime} — dynamic delta hedge required"
        if method in ("put_spread_hedge", "protective_put"):
            need_hedge = False  # already a hedge vehicle
    elif method in ("short_straddle", "short_strangle"):
        need_hedge = True
        reason = f"{method} is short vega+gamma — band-triggered delta hedge recommended"
    return {"hedge_req": need_hedge, "hedge_reason": reason}


def _build_legs(strat: dict, rows_c: list[dict], rows_p: list[dict], underlying: str) -> list[dict] | None:
    """Construct concrete option orders for a KG strategy from the live chain.

    Returns a list of leg dicts, or None when the chain cannot support the strategy.
    Profit and loss come from `payoff`, never from a formula per strategy.
    """
    method = strat["method"]
    mid_delta = (strat["delta_lo"] + strat["delta_hi"]) / 2.0
    legs: list[dict] = []

    # Two-expiration constructs (calendar/diagonal/reverse-calendar) and the
    # American box spread (Hull Ch11 BS11.1 early-assignment risk) are not
    # built on a single-expiry chain — they stay in the KG as research_only.
    if method in ("calendar_spread", "diagonal_spread", "reverse_calendar", "box_spread"):
        return None

    def _leg(r: dict, side: str) -> dict:
        return {
            "symbol": r["symbol"],
            "strike": r["strike_price"],
            "contract_type": (r.get("contract_type") or "").lower(),
            "side": side,
            "contracts": 1,
            "mid": round(_mid(r), 2),
            "delta": round(_abs_delta(r), 3) if _abs_delta(r) is not None else None,
            "bid": r.get("bid"),
            "ask": r.get("ask"),
            "spread_pct": r.get("spread_pct"),
            "open_interest": r.get("open_interest"),
            "implied_volatility": r.get("implied_volatility"),
            "round_trip": view.round_trip(r, 1 if side.startswith("buy") else -1)["round_trip_usd"] if view.usable(r) is None else None,
        }

    if method == "covered_call":
        r = _pick_near_delta(rows_c, mid_delta, True)
        if r is None:
            return None
        premium = _mid(r) * MULT
        leg = _leg(r, "sell_to_open")
        leg["premium_total"] = round(premium, 2)
        return [leg]

    if method == "cash_secured_put":
        r = _pick_near_delta(rows_p, mid_delta, False)
        if r is None:
            return None
        prem = _mid(r) * MULT
        collat = float(r["strike_price"]) * MULT
        leg = _leg(r, "sell_to_open")
        leg["premium_total"] = round(prem, 2)
        leg["collateral_required"] = round(collat, 2)
        return [leg]

    if method == "put_credit_spread":
        short_r = _pick_near_delta(rows_p, mid_delta, False)
        long_r = _pick_near_delta(rows_p, 0.10, False,
                                  exclude_strike=short_r["strike_price"] if short_r else None)
        if short_r is None or long_r is None:
            return None
        credit = (_mid(short_r) - _mid(long_r)) * MULT
        if credit <= 0:
            return None
        legs = [_leg(short_r, "sell_to_open"), _leg(long_r, "buy_to_open")]
        legs[0]["net_credit"] = round(credit, 2)
        return legs

    if method == "call_debit_spread":
        buy = _pick_near_delta(rows_c, 0.30, True)
        sell = _pick_near_delta(rows_c, 0.15, True,
                                exclude_strike=buy["strike_price"] if buy else None)
        if buy is None or sell is None:
            return None
        debit = (_mid(buy) - _mid(sell)) * MULT
        if debit <= 0:
            return None
        legs = [_leg(buy, "buy_to_open"), _leg(sell, "sell_to_open")]
        legs[0]["net_debit"] = round(debit, 2)
        return legs

    if method == "put_debit_spread":
        buy = _pick_near_delta(rows_p, 0.30, False)
        sell = _pick_near_delta(rows_p, 0.15, False,
                                exclude_strike=buy["strike_price"] if buy else None)
        if buy is None or sell is None:
            return None
        debit = (_mid(buy) - _mid(sell)) * MULT
        if debit <= 0:
            return None
        legs = [_leg(buy, "buy_to_open"), _leg(sell, "sell_to_open")]
        legs[0]["net_debit"] = round(debit, 2)
        return legs

    if method == "iron_condor":
        sc = _pick_near_delta(rows_c, 0.20, True)
        lc = _pick_near_delta(rows_c, 0.10, True,
                              exclude_strike=sc["strike_price"] if sc else None)
        sp = _pick_near_delta(rows_p, 0.20, False)
        lp = _pick_near_delta(rows_p, 0.10, False,
                              exclude_strike=sp["strike_price"] if sp else None)
        if any(x is None for x in (sc, lc, sp, lp)):
            return None
        credit = (_mid(sc) - _mid(lc) + _mid(sp) - _mid(lp)) * MULT
        if credit <= 0:
            return None
        legs = [_leg(sc, "sell_to_open"), _leg(lc, "buy_to_open"),
                _leg(sp, "sell_to_open"), _leg(lp, "buy_to_open")]
        legs[0]["net_credit"] = round(credit, 2)
        return legs

    # Hull Ch11 §11.3 — Long Butterfly: buy K1 + K3 wings, sell 2× ATM K2.
    if method == "butterfly":
        atm = _pick_near_delta(rows_c, 0.5, True) if rows_c else None
        if atm is None:
            return None
        spot_k = float(atm["strike_price"])
        width = max(spot_k * 0.02, 1.0) if rows_c else 1.0
        k1 = min(rows_c, key=lambda r: abs(float(r["strike_price"]) - (spot_k - width)))
        k2 = min(rows_c, key=lambda r: abs(float(r["strike_price"]) - spot_k))
        k3 = min(rows_c, key=lambda r: abs(float(r["strike_price"]) - (spot_k + width)))
        if not (float(k1["strike_price"]) < float(k2["strike_price"]) < float(k3["strike_price"])):
            return None
        debit = (_mid(k1) + _mid(k3) - 2 * _mid(k2)) * MULT
        if debit <= 0:
            return None
        k1l = _leg(k1, "buy_to_open"); k1l["contracts"] = 1
        k2l = _leg(k2, "sell_to_open"); k2l["contracts"] = 2  # Alpaca ratio_qty=2
        k3l = _leg(k3, "buy_to_open"); k3l["contracts"] = 1
        legs = [k1l, k2l, k3l]
        legs[0]["net_debit"] = round(debit, 2)
        return legs

    # Hull Ch11 §11.3 — Short Butterfly: reverse of the long butterfly.
    if method == "short_butterfly":
        atm = _pick_near_delta(rows_c, 0.5, True) if rows_c else None
        if atm is None:
            return None
        spot_k = float(atm["strike_price"])
        width = max(spot_k * 0.02, 1.0) if rows_c else 1.0
        k1 = min(rows_c, key=lambda r: abs(float(r["strike_price"]) - (spot_k - width)))
        k2 = min(rows_c, key=lambda r: abs(float(r["strike_price"]) - spot_k))
        k3 = min(rows_c, key=lambda r: abs(float(r["strike_price"]) - (spot_k + width)))
        if not (float(k1["strike_price"]) < float(k2["strike_price"]) < float(k3["strike_price"])):
            return None
        # Prices are convex in the strike, so the wings sold cost more than the body bought.
        credit = (_mid(k1) + _mid(k3) - 2 * _mid(k2)) * MULT
        if credit <= 0:
            return None
        k1l = _leg(k1, "sell_to_open"); k1l["contracts"] = 1
        k2l = _leg(k2, "buy_to_open"); k2l["contracts"] = 2
        k3l = _leg(k3, "sell_to_open"); k3l["contracts"] = 1
        legs = [k1l, k2l, k3l]
        legs[0]["net_credit"] = round(credit, 2)
        return legs

    # Hull Ch11 §11.4 — Strip: 1 call + 2 puts (bearish big-move bet).
    if method == "strip":
        c = _pick_near_delta(rows_c, 0.5, True) if rows_c else None
        p = _pick_near_delta(rows_p, 0.5, False) if rows_p else None
        if c is None or p is None:
            return None
        debit = (_mid(c) + 2 * _mid(p)) * MULT
        cl = _leg(c, "buy_to_open"); cl["contracts"] = 1
        pl = _leg(p, "buy_to_open"); pl["contracts"] = 2  # 2 puts in a strip
        legs = [cl, pl]
        legs[0]["net_debit"] = round(debit, 2)
        return legs

    # Hull Ch11 §11.4 — Strap: 2 calls + 1 put (bullish big-move bet).
    if method == "strap":
        c = _pick_near_delta(rows_c, 0.5, True) if rows_c else None
        p = _pick_near_delta(rows_p, 0.5, False) if rows_p else None
        if c is None or p is None:
            return None
        debit = (2 * _mid(c) + _mid(p)) * MULT
        cl = _leg(c, "buy_to_open"); cl["contracts"] = 2  # 2 calls in a strap
        pl = _leg(p, "buy_to_open"); pl["contracts"] = 1
        legs = [cl, pl]
        legs[0]["net_debit"] = round(debit, 2)
        return legs

    # Hull Ch11 §11.4 — Short Strangle: sell OTM call + OTM put, range income.
    if method == "short_strangle":
        sc = _pick_near_delta(rows_c, 0.2, True) if rows_c else None
        sp = _pick_near_delta(rows_p, 0.2, False) if rows_p else None
        if sc is None or sp is None:
            return None
        credit = (_mid(sc) + _mid(sp)) * MULT
        if credit <= 0:
            return None
        legs = [_leg(sc, "sell_to_open"), _leg(sp, "sell_to_open")]
        legs[0]["net_credit"] = round(credit, 2)
        return legs

    # Hull Ch11 §11.2 — Bear Call Credit Spread: sell low call, buy high call.
    if method == "call_credit_spread":
        short_r = _pick_near_delta(rows_c, mid_delta, True)
        long_r = _pick_near_delta(rows_c, 0.10, True,
                                  exclude_strike=short_r["strike_price"] if short_r else None)
        if short_r is None or long_r is None:
            return None
        credit = (_mid(short_r) - _mid(long_r)) * MULT
        if credit <= 0:
            return None
        legs = [_leg(short_r, "sell_to_open"), _leg(long_r, "buy_to_open")]
        legs[0]["net_credit"] = round(credit, 2)
        return legs

    # Protections / hedges: single long put at a lower OTM delta.
    if method in ("protective_put", "put_spread_hedge", "long_straddle",
                  "long_strangle", "calendar_spread", "diagonal_spread",
                  "short_straddle", "collar"):
        # Basic single-leg construction for hedges/direction.
        if method in ("protective_put", "put_spread_hedge"):
            r = _pick_near_delta(rows_p, strat["delta_lo"], False)
            if r is None:
                return None
            debit = _mid(r) * MULT
            leg = _leg(r, "buy_to_open")
            leg["net_debit"] = round(debit, 2)
            return [leg]
        if method == "long_straddle":
            c = _pick_near_delta(rows_c, 0.5, True) if rows_c else None
            p = _pick_near_delta(rows_p, 0.5, False) if rows_p else None
            if c is None or p is None:
                return None
            debit = (_mid(c) + _mid(p)) * MULT
            legs = [_leg(c, "buy_to_open"), _leg(p, "buy_to_open")]
            legs[0]["net_debit"] = round(debit, 2)
            return legs
        if method == "short_straddle":
            c = _pick_near_delta(rows_c, 0.5, True) if rows_c else None
            p = _pick_near_delta(rows_p, 0.5, False) if rows_p else None
            if c is None or p is None:
                return None
            credit = (_mid(c) + _mid(p)) * MULT
            legs = [_leg(c, "sell_to_open"), _leg(p, "sell_to_open")]
            legs[0]["net_credit"] = round(credit, 2)
            return legs
        if method == "collar":
            p = _pick_near_delta(rows_p, 0.25, False)
            c = _pick_near_delta(rows_c, 0.20, True)
            if p is None or c is None:
                return None
            credit = _mid(c) - _mid(p)
            legs = [_leg(p, "buy_to_open"), _leg(c, "sell_to_open")]
            legs[0]["net_credit"] = round(credit * MULT, 2)
            return legs
        return None

    return None


# Structures that include 100 shares of the underlying per contract.
_WITH_SHARES = {"covered_call", "protective_put", "collar"}


def payoff(method: str, legs: list[dict], spot: float | None, expiration: str) -> dict:
    """Best and worst result at expiry in $, from the Rust engine (Hull ch. 11).

    `max_profit` / `max_loss` are None when unlimited; `stress_loss` is the loss if the
    price doubles or goes to zero. Shares are taken at today's price.
    """
    try:
        from agent.trading.quant import gateway
    except ModuleNotFoundError as e:
        if e.name not in ("agent", "agent.trading"):
            raise
        from trading.quant import gateway
    if not spot:
        raise ValueError("no price for the underlying")
    return gateway.payoff_bounds(
        [{"strike": float(l["strike"]), "is_call": str(l["contract_type"]).lower().startswith("c"),
          "quantity": float(l.get("contracts") or 1) * (1 if str(l["side"]).startswith("buy") else -1),
          "multiplier": MULT, "price": float(l["mid"]), "expiry": str(expiration or "")} for l in legs],
        spot, shares=MULT if method in _WITH_SHARES else 0.0, share_cost=spot)


def _build_cards(rows_c: list[dict], rows_p: list[dict], kg: list[dict],
                 underlying: str, expiration: str, contract_type: str,
                 regime: str, confidence: float, dte: int,
                 nav: float, max_loss_cap_pct: float, lens: str) -> tuple[list[dict], list[dict]]:
    """Run the KG strategy library against a single chain.

    Returns (cards, rejected). Each card is tagged with the expiration /
    contract_type it was built from so the caller can dedupe across chains
    and surface the alt-expiry variants to the user as comparable plays.
    """
    cards: list[dict] = []
    rejected: list[dict] = []
    chain_label = f"{dte}DTE/{contract_type}"
    spot, seen, rule, quoted = _spot(rows_c + rows_p), None, None, {r.get("symbol"): r for r in rows_c + rows_p}

    for strat in kg:
        method = strat["method"]
        try:
            legs = _build_legs(strat, rows_c, rows_p, underlying)
        except Exception:
            legs = None
        if not legs:
            continue
        if len(legs) == 4:
            notes = [f"Condor {legs[0]['strike']}/{legs[1]['strike']} calls + "
                     f"{legs[2]['strike']}/{legs[3]['strike']} puts"]
        elif len(legs) == 2:
            notes = [f"Long {legs[0]['strike']} {legs[0]['contract_type']} / "
                     f"short {legs[1]['strike']} {legs[1]['contract_type']}"]
        else:
            notes = [f"Trade {underlying} {legs[0]['strike']} {legs[0]['contract_type']}"]
        if legs[0].get("collateral_required"):
            notes.append(f"Collateral required: {legs[0]['collateral_required']:.0f}")
        if legs[0].get("net_credit") is not None:
            notes.append(f"Net credit: {legs[0]['net_credit']:.0f}")
        if legs[0].get("net_debit") is not None:
            notes.append(f"Net debit: {legs[0]['net_debit']:.0f}")
        try:
            bounds = payoff(method, legs, spot, expiration)
        except ValueError as exc:
            rejected.append({"strategy": strat["name"], "signal_method": method, "max_loss": None,
                             "max_loss_pct_nav": None, "reason": f"payoff unknown: {exc}",
                             "expiration": expiration, "contract_type": contract_type})
            continue
        # Plan SR4: what it costs to get in and out must leave something to win.
        parts = [None if l.get("round_trip") is None else l["round_trip"] * int(l.get("contracts") or 1) for l in legs]
        cost = None if None in parts else sum(parts)
        best = bounds["max_profit"]
        if cost is None or (best is not None and cost >= best):
            rejected.append({"strategy": strat["name"], "signal_method": method, "max_loss": None, "max_loss_pct_nav": None,
                             "reason": "its cost is not known" if cost is None else f"getting in and out costs ${cost:.0f}, it can win ${best:.0f} at most",
                             "expiration": expiration, "contract_type": contract_type})
            continue
        # Plan HR11: volatility is not sold over results, or when nobody knows their date, unless it pays for them.
        if method in SELLS_VOLATILITY and expiration and (why := agenda.sells_event(underlying, date.fromisoformat(expiration), lambda: vol.surface(underlying), cost / (spot * MULT) if spot else 0.0)):
            rejected.append({"strategy": strat["name"], "signal_method": method, "max_loss": None, "max_loss_pct_nav": None,
                             "reason": why, "expiration": expiration, "contract_type": contract_type})
            continue
        sells = method in SELLS_VOLATILITY
        seen = seen or _valued(underlying, expiration)
        if sells:      # plan SR6: only when dear, only with a limited loss, only within the owner's limits
            rule = rule or _selling(underlying, nav)
            one = None if bounds["max_loss"] is None else bounds["max_loss"] + cost / 2
            why = premium.may_sell(rule["verdict"], date.fromisoformat(expiration), one, nav, rule["held"], rule["trade"], rule["total"], seen["now"])
            if why is None:
                value = _edge(method, legs, quoted, seen, cost, one, nav)
                why = value["why_not"]
            if why:
                rejected.append({"strategy": strat["name"], "signal_method": method, "max_loss": None if one is None else round(one, 2), "max_loss_pct_nav": None,
                                 "reason": why, "expiration": expiration, "contract_type": contract_type})
                continue
        # An unlimited loss is ranked and capped on its stress loss, never on 0. Profit and loss are after the way in.
        unlimited = bounds["max_loss"] is None
        max_loss = (bounds["stress_loss"] if unlimited else bounds["max_loss"]) + cost / 2
        max_profit = None if best is None else best - cost / 2
        if unlimited:
            notes.append(f"Unlimited loss; {max_loss:.0f} if the price doubles")
        # ── Loss-aversion hard gate (leave the account, not the strategy) ─────
        max_loss_pct_nav = (max_loss / nav) * 100.0 if nav > 0 and max_loss > 0 else 0.0
        if max_loss_pct_nav > max_loss_cap_pct:
            rejected.append({
                "strategy": strat["name"], "signal_method": method,
                "max_loss": round(max_loss, 2),
                "max_loss_pct_nav": round(max_loss_pct_nav, 2),
                "reason": f"{'unlimited loss, stress ' if unlimited else 'max loss '}{max_loss_pct_nav:.1f}% > {max_loss_cap_pct:.0f}% NAV cap ({lens} lens)",
                "expiration": expiration,
                "contract_type": contract_type,
            })
            continue
        card = _card(strat["name"], method, strat["weight"], strat["budget_pct"],
                     regime, confidence, strat["concepts"], legs,
                     max_loss, max_profit, notes, nav=nav)
        card["value"] = _edge(method, legs, quoted, seen, cost, max_loss, nav)
        card["worth_it"] = card["value"]["why_not"] is None
        if sells and card["value"].get("contracts"):
            card["value"]["contracts"] = min(card["value"]["contracts"], premium.sets(max_loss, nav, rule["held"], rule["trade"], rule["total"]))
        card["lens"] = lens
        card["loss_unlimited"] = unlimited
        card["round_trip"] = round(cost, 2)
        card["break_evens"] = [round(x, 2) for x in bounds["break_evens"]]
        card["hedge"] = _hedge_requirement(method, legs, regime)
        # Tag with the chain this card was built from — the UI uses this to
        # surface "compare with next-nearest expiry" without re-querying.
        card["expiration"] = expiration
        card["contract_type"] = contract_type
        card["dte"] = dte
        card["chain_label"] = chain_label
        card["chain_source"] = "primary"
        cards.append(card)

    return cards, rejected


def _nearby_expirations(underlying: str, primary: str, n: int = 2) -> list[str]:
    """Return up to `n` additional expirations nearest to `primary`.

    Used by compute_suggestions to evaluate the same KG strategies against
    near-expiry chains so the user can compare plays at 2 DTE vs 9 DTE vs
    16 DTE side-by-side. Excludes 0-DTE and the primary itself.
    """
    if not primary:
        return []
    try:
        all_exps = options_provider.get_expirations(underlying) or []
    except Exception:
        return []
    primary_dte = _dte(primary)
    out: list[tuple[int, str]] = []
    for e in all_exps:
        if e == primary:
            continue
        ed = _dte(e)
        if ed < 1:
            continue
        out.append((abs(ed - primary_dte), e))
    out.sort(key=lambda t: t[0])
    return [e for _, e in out[:n]]


def _rank(c: dict) -> tuple:
    """Those worth their price first, then by edge for each dollar at risk; what cannot be valued comes last."""
    e = (c.get("value") or {}).get("edge")
    return (not c.get("worth_it"), e is None, -(e or 0.0) / max(float(c.get("max_loss") or 0), 1.0))


def _dedupe_cards(cards: list[dict]) -> list[dict]:
    """Drop duplicate (strategy, expiration, contract_type) cards, keep best."""
    best: dict[tuple[str, str, str], dict] = {}
    for c in cards:
        key = (c.get("strategy", ""), c.get("expiration", ""), c.get("contract_type", ""))
        prev = best.get(key)
        if prev is None or _rank(c) < _rank(prev):
            best[key] = c
    return list(best.values())


def compute_suggestions(underlying: str, expiration: str | None,
                        contract_type: str | None, regime: str | None = None,
                        confidence: float = 0.0,
                        lens: str = "average", nav: float | None = None,
                        strategy_filter: str | None = None) -> dict[str, Any]:
    """Ranked, KG-grounded option strategy suggestions for the selected chain.

    `lens` selects the ranking lens:
      - "average"   — at most 10% of the account can be lost with one set.
      - "defensive" — at most 5%.
    Every card carries its `value`: the edge after costs, where it comes from, and why it is not worth it if it is not.
    `nav` is the account equity used to express max_loss as %NAV.
    """
    cache_key = "|".join([
        str(underlying or "").strip().upper(), str(expiration or ""),
        str(contract_type or ""), str(regime or ""), lens, f"{float(nav or 0):.0f}",
        str(strategy_filter or ""),
    ])
    now = time.time()
    hit = _suggestions_cache.get(cache_key)
    if hit and now - hit[0] < SUGGESTIONS_CACHE_TTL:
        return hit[1]

    if lens not in ("average", "defensive"):
        lens = "average"
    if not nav or nav <= 0:
        with connect() as conn:
            nav = marks.net_worth(conn)
    nav = float(nav)
    max_loss_cap_pct = MAX_LOSS_CAP_PCT_DEFENSIVE if lens == "defensive" else MAX_LOSS_CAP_PCT_AVERAGE

    underlying = str(underlying or "").strip().upper()
    if expiration is None:
        try:
            exps = options_provider.get_expirations(underlying)
            # Prefer an expiration with real time left (skip 0-DTE). Nearest to
            # ~40 DTE wins; in short-horizon sandboxes fall back to the longest
            # listed expiry.
            if not exps:
                expiration = None
            else:
                usable = [e for e in exps if _dte(e) >= 1]
                if not usable:
                    usable = exps
                usable.sort(key=lambda e: abs(_dte(e) - 40))
                expiration = usable[0] if _dte(usable[0]) <= 60 else max(usable, key=_dte)
        except Exception:
            expiration = None

    regime_state = {"regime": "Neutral", "confidence": 0.0, "source": "underlying_tape"}
    if regime:
        regime = str(regime).strip()
        regime_state = {"regime": regime, "confidence": confidence or 0.9, "source": "user_override"}
    else:
        # Per-underlying regime from its OWN tape — NOT the global SPY label.
        # (Previously this called current_regime() = RegimeAgent = SPY, which
        # labelled EVERY underlying MeanReverting at 1.0. Bug fixed.)
        reg, conf = classify_underlying_regime(underlying)
        regime = reg
        regime_state = {"regime": reg, "confidence": conf, "source": "underlying_tape"}
    confidence = confidence or float(regime_state["confidence"])
    regime_source = str(regime_state.get("source") or "underlying_tape")

    rows = _chain_rows(underlying, expiration, contract_type)
    by_key: dict[str, dict] = {}
    for r in rows:
        by_key[r.get("symbol") or (str(r.get("contract_type")) + str(r.get("strike_price")))] = r
    rows = list(by_key.values())
    rows.sort(key=lambda r: float(r.get("strike_price") or 0))
    # When the user force-selects a SPECIFIC strategy, fetch BOTH call and put
    # chains so multi-sided structures (Iron Condor, Strap, Straddle, Collar…)
    # can be built accurately even if the user is browsing a call-only chain.
    if strategy_filter:
        both = _chain_rows(underlying, expiration, None)
        if both:
            bkey: dict[str, dict] = {}
            for r in both:
                bkey[r.get("symbol") or (str(r.get("contract_type")) + str(r.get("strike_price")))] = r
            both = list(bkey.values())
            both.sort(key=lambda r: float(r.get("strike_price") or 0))
            rows = both
    rows_c = [r for r in rows if (r.get("contract_type") or "").lower() == "call"]
    rows_p = [r for r in rows if (r.get("contract_type") or "").lower() == "put"]
    spot = _spot(rows)
    dte = _dte(expiration or "")

    kg = _kg_option_strategies(regime)
    primary_ct = (contract_type or "call").lower()

    # ── "Select any strategy" support ──────────────────────────────────────────
    # When the UI asks for a SPECIFIC strategy (strategy_filter), inject it into
    # the scoring set even if it is not ACTIVATED_BY the current regime, so its
    # accurate chain-based metrics are computed and returned. This is what lets
    # the user pick any strategy from the full KG library and see real numbers.
    # Also expose the full selectable library for the picker.
    all_strategies = _all_option_strategies()
    if strategy_filter:
        sf = str(strategy_filter).strip().lower()
        # 1) exact name match
        matched = next((s for s in kg if (s.get("name") or "").lower() == sf), None)
        if matched is None:
            # 2) try the by-name fetch (regime-independent) and inject
            named = _get_strategy_by_name(strategy_filter)
            if named is not None:
                named["weight"] = 0.5
                kg = [named] + kg
            else:
                # 3) allow method-name filter (e.g. "put_credit_spread")
                method_match = next(
                    (s for s in all_strategies if (s.get("method") or "").lower() == sf),
                    None,
                )
                if method_match is not None:
                    named = _get_strategy_by_name(method_match["name"])
                    if named is not None:
                        named["weight"] = 0.5
                        kg = [named] + kg

    cards, rejected = _build_cards(
        rows_c, rows_p, kg, underlying, expiration or "", primary_ct,
        regime, confidence, dte, nav, max_loss_cap_pct, lens,
    )

    # ── Nearby-strike + nearby-expiry expansion ────────────────────────────────
    # Evaluate the same KG strategy library against the next-nearest expiries
    # so the user can compare e.g. 2-DTE vs 9-DTE vs 16-DTE plays for the same
    # underlying side-by-side. This is what makes the strategy filter chips
    # actually useful — without it, most queries return a single card.
    alt_exps = _nearby_expirations(underlying, expiration or "", n=2)
    primary_idx = 0
    for alt_idx, alt_exp in enumerate(alt_exps, start=1):
        try:
            alt_rows = _chain_rows(underlying, alt_exp, contract_type)
        except Exception:
            continue
        if not alt_rows:
            continue
        alt_rows.sort(key=lambda r: float(r.get("strike_price") or 0))
        alt_c = [r for r in alt_rows if (r.get("contract_type") or "").lower() == "call"]
        alt_p = [r for r in alt_rows if (r.get("contract_type") or "").lower() == "put"]
        alt_dte = _dte(alt_exp)
        alt_cards, alt_rej = _build_cards(
            alt_c, alt_p, kg, underlying, alt_exp, primary_ct,
            regime, confidence, alt_dte, nav, max_loss_cap_pct, lens,
        )
        for c in alt_cards:
            c["chain_source"] = f"alt_expiry_{alt_idx}"
        cards.extend(alt_cards)
        rejected.extend(alt_rej)

    # Also try the OPPOSITE contract type on the primary expiry (e.g. user
    # picked a call, but the regime favors puts). Gives one more comparison
    # axis without re-hitting the network twice.
    opposite_ct = "put" if primary_ct == "call" else "call"
    try:
        opp_rows = _chain_rows(underlying, expiration or "", opposite_ct)
    except Exception:
        opp_rows = []
    if opp_rows:
        opp_rows.sort(key=lambda r: float(r.get("strike_price") or 0))
        opp_c = [r for r in opp_rows if (r.get("contract_type") or "").lower() == "call"]
        opp_p = [r for r in opp_rows if (r.get("contract_type") or "").lower() == "put"]
        opp_cards, opp_rej = _build_cards(
            opp_c, opp_p, kg, underlying, expiration or "", opposite_ct,
            regime, confidence, dte, nav, max_loss_cap_pct, lens,
        )
        for c in opp_cards:
            c["chain_source"] = "alt_type"
        cards.extend(opp_cards)
        rejected.extend(opp_rej)

    # Dedupe (strategy, expiration, contract_type) — keep the highest-ranked.
    cards = _dedupe_cards(cards)
    primary_idx = len(cards)

    # Plan BR8: ranked by what each is worth to us after costs, whatever expiry or side it came from.
    cards.sort(key=_rank)
    for i, c in enumerate(cards, start=1):
        c["rank"] = i

    # Cap to the top MAX_SUGGESTIONS so the UI doesn't get a wall of cards.
    MAX_SUGGESTIONS = int(os.getenv("OPTION_MAX_SUGGESTIONS", "10"))
    primary_count = sum(1 for c in cards if c.get("chain_source") == "primary")
    truncated = cards[:MAX_SUGGESTIONS]
    alt_count = len(truncated) - primary_count

    # Optional client-side strategy filter (UI-driven; non-empty value
    # narrows the response to only the named strategy).
    if strategy_filter:
        sf = strategy_filter.strip().lower()
        cards = [c for c in cards if (c.get("strategy") or "").lower() == sf]
        primary_count = sum(1 for c in cards if c.get("chain_source") == "primary")
        truncated = cards[:MAX_SUGGESTIONS]
        alt_count = len(truncated) - primary_count

    out: dict[str, Any] = {
        "underlying": underlying,
        "expiration": expiration,
        "regime": regime,
        "regime_confidence": confidence,
        "regime_source": regime_source,
        "spot_estimate": spot,
        "dte": dte,
        "chain_size": len(rows),
        "lens": lens,
        "nav": nav,
        "max_loss_cap_pct": max_loss_cap_pct,
        "active_strategies": [s["name"] for s in kg],
        "all_strategies": [_prune_strategy_meta(s) for s in all_strategies],
        "suggestions": truncated,
        "rejected": rejected,
        "alt_expirations": alt_exps,
        "alt_count": alt_count,
        "primary_count": primary_count,
    }
    _suggestions_cache[cache_key] = (time.time(), out)
    return out


__all__ = ["compute_suggestions", "current_regime"]
