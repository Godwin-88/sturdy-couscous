"""
Risk book aggregation \u2014 broker-true exposure metrics.

Builds portfolio risk metrics from *broker* positions (equity + option +
crypto legs as Alpaca reports them) so the risk engine / /agent/risk never
reports gross_exposure:0 while the brokerage holds live option legs.

Pure functions; every caller passes in already-fetched positions + NAV.
"""
from __future__ import annotations

import os
from datetime import datetime

RISK_FREE_RATE = float(os.getenv("OPTION_RISK_FREE_RATE", "0.05"))
IV_FALLBACK = float(os.getenv("OPTION_IV_FALLBACK", "0.40"))
DIVIDEND_YIELD = float(os.getenv("OPTION_DIVIDEND_YIELD", "0.0"))
OPTION_STYLE = os.getenv("OPTION_STYLE", "american").lower()
MULT = 100


def _is_option_symbol(symbol: str) -> bool:
    s = str(symbol or "").upper().lstrip("$")
    return ("-" in s) or len(s) > 6


def _is_crypto(symbol: str) -> bool:
    s = str(symbol or "").upper()
    return "/" in s or s in {"BTC-USD", "ETH-USD", "BTCUSD", "ETHUSD"}


def _quant():
    """agent/trading/quant.py (the Rust quant_engine), under either import root."""
    try:
        from agent.trading import quant
    except ModuleNotFoundError as e:
        if e.name not in ("agent", "agent.trading"):
            raise
        from trading import quant
    return quant


def black_scholes_greeks(S: float, K: float, T: float, sig: float,
                         r: float = RISK_FREE_RATE, right: str = "C",
                         q: float = DIVIDEND_YIELD) -> dict:
    """Black-Scholes-Merton greeks for one leg (Rust engine), with dividend yield q.

    Units: theta per calendar day, vega per vol point, rho per 1% rate move.
    Returns zeros for invalid inputs.
    """
    return _quant().bsm_greeks(S or 0.0, K or 0.0, T or 0.0, sig or 0.0, r, q, right)


def option_greeks(S: float, K: float, T: float, sig: float,
                  r: float = RISK_FREE_RATE, right: str = "C",
                  q: float = DIVIDEND_YIELD, style: str = OPTION_STYLE) -> dict:
    """Greeks of a listed option. US equity options are American: delta and gamma
    come from the early-exercise lattice; theta, vega and rho from BSM."""
    g = black_scholes_greeks(S, K, T, sig, r, right, q)
    if style == "american" and g["gamma"]:
        am = _quant().american(S, K, T, sig, r, q, right)
        if am["price"] > 0:
            g["delta"], g["gamma"] = am["delta"], am["gamma"]
            g["early_exercise_premium"] = am["early_exercise_premium"]
    return g


def _dte(expiry) -> int:
    try:
        d = expiry.date() if hasattr(expiry, "date") else expiry
        return max(0, (datetime.strptime(str(d), "%Y-%m-%d").date() - datetime.utcnow().date()).days)
    except Exception:
        return 0


def build_risk_metrics(positions: list[dict], nav: float,
                       spot_map: dict[str, float] | None = None) -> dict:
    """Broker-true gross/net exposure, concentration, option book."""
    nav = float(nav or 0)
    gross = 0.0
    net = 0.0
    concentration: dict[str, dict] = {}
    option_book: list[dict] = []
    n_positions = 0

    for p in positions or []:
        symbol = str(p.get("symbol") or "")
        qty = float(p.get("qty") or 0)
        if not symbol or qty == 0:
            continue
        n_positions += 1
        mval = abs(float(p.get("market_value") or 0))
        if mval == 0:
            mval = abs(float(p.get("current_price") or 0) * qty)
        sign = -1.0 if (qty < 0 or str(p.get("side") or "").lower() in ("sell", "short")) else 1.0
        gross += mval
        net += sign * mval

        root = symbol
        detail = {"symbol": symbol, "qty": qty, "mkt_val": round(mval, 2),
                  "side": "Long" if sign > 0 else "Short"}
        if _is_option_symbol(symbol):
            try:
                try:
                    from agent.option_utils import parse_contract_symbol
                except ImportError:  # the agent container has no package named `agent`
                    from option_utils import parse_contract_symbol  # type: ignore
                root, expiry, right, strike = parse_contract_symbol(symbol)
            except Exception:
                root = symbol
                expiry, right, strike = None, None, None
            dte = _dte(expiry) if expiry else 0
            spot = (spot_map or {}).get(root)
            iv = None
            greeks = None
            try:
                try:
                    from agent.options_market import options_provider
                except ImportError:  # the agent container has no package named `agent`
                    from options_market import options_provider  # type: ignore
                snap = options_provider.get_snapshot(symbol) or {}
                iv = snap.get("implied_volatility")
                greeks = snap.get("greeks")
            except Exception:
                pass
            if spot and spot > 0 and (greeks is None or greeks.get("delta") is None):
                T = dte / 365.0 if dte else 1 / 365.0
                bs = option_greeks(spot, strike or 0, T, iv or IV_FALLBACK, RISK_FREE_RATE, str(right or "C"))
                greeks = bs if greeks is None else {**bs, **{k: greeks.get(k) for k in bs if greeks.get(k) is not None}}
                iv = iv or IV_FALLBACK
            detail.update({"underlying": root, "expiry": str(expiry),
                           "right": right, "strike": strike,
                           "iv": iv, "greeks": greeks, "dte": dte,
                           "greeks_source": "engine_local" if (greeks and not (snap or {}).get("greeks")) else "snapshot"})
            option_book.append(detail)
        elif _is_crypto(symbol):
            root = symbol
            detail["cls"] = "crypto"
            detail["spot"] = (spot_map or {}).get(symbol)

        if root not in concentration:
            concentration[root] = {"ticker": root, "mkt_val": 0.0, "pct_nav": 0.0,
                                   "direction": "buy" if sign > 0 else "sell", "pnl": 0.0}
        concentration[root]["mkt_val"] += mval
        concentration[root]["direction"] = "buy" if concentration[root]["mkt_val"] >= 0 or sign > 0 else "sell"

    conc = sorted(concentration.values(), key=lambda x: x["mkt_val"], reverse=True)
    for c in conc:
        c["mkt_val"] = round(c["mkt_val"], 2)
        c["pct_nav"] = round(c["mkt_val"] / nav, 4) if nav else 0.0

    return {
        "gross_exposure": round(gross, 2),
        "net_exposure": round(net, 2),
        "gross_pct_nav": round(gross / nav, 4) if nav else 0.0,
        "net_pct_nav": round(net / nav, 4) if nav else 0.0,
        "n_positions": n_positions,
        "concentration": conc,
        "option_book": option_book,
        "option_notional": round(sum(float(o.get("mkt_val") or 0) for o in option_book), 2),
        "exposure_source": "broker_book",
    }


__all__ = ["build_risk_metrics", "black_scholes_greeks", "option_greeks"]
