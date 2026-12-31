"""Backtest risk: the live pre-trade checks on simulated state.

In the order a live trade meets them:

  1. Drawdown halt (circuit breaker)
  2. Half-Kelly notional from the Rust engine x position cap
  3. Sector cap (RiskAgent)
  4. Incremental covariance VaR of the trade against the book, Rust (RiskAgent)
  5. The Rust pre-trade gateway (`BacktestGate`): the same checks the live gate
     runs (order and position notional, gross, concentration, VaR budget with
     delta-normal and historical simulation, drawdown and daily-loss breakers)

so a backtest is constrained as live trading would be. It is *not* sized as live
trading is: see SIZING. Only
returns available on the simulated day are used (no look-ahead). Quotes are
synthetic at the day's close with zero spread, so spread, staleness and rate
limit checks never bind here; fees and slippage are modelled by the engines.

Caller contract
---------------
  order = size_signal(signal, portfolio_state, prices)

Returns ApprovedOrder with rejection_reason set on failure, None on success.
"""

from __future__ import annotations

import json
import os
import uuid
from dataclasses import dataclass
from datetime import date, datetime, timezone
from typing import Any, Mapping, Optional

import numpy as np
import pandas as pd

try:
    from quant_engine.risk import gateway as G
except ImportError as exc:  # pragma: no cover - environment problem, not a code path
    raise ImportError(
        "backtests size through the Rust quant_engine; build it at QUANT_ENGINE_REF (see CLAUDE.md)"
    ) from exc
try:  # what a trade costs: the platform's one schedule
    from agent.trading import costs
except ImportError:  # the agent container has no package named `agent`
    from trading import costs

# ── Thresholds: .env only (match agent/risk_agent.py) ────────────────────────
KELLY_FRACTION    = float(os.getenv("AGENT_KELLY_FRACTION",      "0.5"))
MAX_POSITION_PCT  = float(os.getenv("AGENT_MAX_POSITION_PCT",     "0.20"))
MAX_SECTOR_PCT    = float(os.getenv("RISK_MAX_SECTOR_PCT",        "0.40"))
VAR_CONFIDENCE    = float(os.getenv("RISK_VAR_CONFIDENCE",        "0.99"))
MAX_VAR_PCT       = float(os.getenv("RISK_MAX_VAR_PCT",           "0.05"))
MAX_DRAWDOWN_HALT = float(os.getenv("AGENT_MAX_DRAWDOWN_HALT",    "0.10"))
VAR_WINDOW        = 60    # RiskAgent: last 60 daily returns for incremental VaR
GATE_HISTORY      = 250   # RiskAgent: last 250 returns go to the gate
FALLBACK_VOL      = 0.03

# A backtest asks what a signal would have done if it were believed, so it maps the
# score to a win probability. Live trading believes nothing until a source's own
# record proves an edge (RiskAgent._edge), and would have sized most of these at 0.
SIZING = "score taken at face value; live trading also requires a proven edge"

def _starter() -> dict[str, str]:
    try:
        from agent.trading.register import STARTER
    except ImportError:
        from trading.register import STARTER
    out = {s.replace("/", "-"): sector for s, (_, _, sector) in STARTER.items()}
    return out | {"BTC": "Crypto", "ETH": "Crypto"}


SECTOR_MAP: dict[str, str] = _starter()   # from the asset register


def is_crypto(ticker: str) -> bool:
    t = str(ticker).upper()
    return t in ("BTC", "ETH") or t.endswith("-USD") or t.endswith("/USD") or t.endswith("USDT")


def instrument(ticker: str) -> "G.Instrument":
    if is_crypto(ticker):
        return G.crypto(ticker)
    return G.equity(ticker, sector=SECTOR_MAP.get(ticker))


def kelly_fraction(score: float, risk_weight: Optional[float] = None) -> float:
    """Half-Kelly fraction for a score taken at face value (see SIZING)."""
    try:
        score = float(score)
    except (TypeError, ValueError):
        return 0.0
    return G.size_position(score, nav=1.0, price=1.0, risk_weight=risk_weight,
                           kelly_multiplier=KELLY_FRACTION, max_position_pct=1.0,
                           min_quantity=0.0).kelly_fraction


def net_kelly(signal: Mapping[str, Any], nav: float, price: float, prices: Mapping[str, pd.Series]):
    """Half-Kelly net of trading costs for a score taken at face value (see SIZING).

    σ_d from the last 60 daily returns up to the simulated day, horizon
    SIGNAL_HORIZON_DAYS, ADV from `signal["adv"]` when the loader has volume
    (otherwise impact at max participation: conservative). Returns (fraction, cost).
    """
    try:
        score = float(signal.get("score", 0.0))
    except (TypeError, ValueError):
        return 0.0, None
    series = prices.get(signal.get("ticker"))
    vol = None
    if series is not None:
        r = pd.Series(series).pct_change().replace([np.inf, -np.inf], np.nan).dropna().tail(60)
        vol = float(r.std(ddof=1)) if len(r) >= 20 else None
    if not (price and price > 0):
        return kelly_fraction(score, signal.get("risk_weight")), None  # the price check rejects it later
    sized, cost = G.size_with_costs(
        score, nav, price, daily_vol=vol, horizon_days=float(os.getenv("SIGNAL_HORIZON_DAYS", "5")),
        position_scale=MAX_POSITION_PCT, adv=signal.get("adv"), risk_weight=signal.get("risk_weight"),
        kelly_multiplier=KELLY_FRACTION, opens_short=signal.get("direction") == "sell",
        cost_params=costs.SCHEDULE[costs.kind(signal.get("ticker"), signal.get("asset_class"))])
    return sized.kelly_fraction, cost


def target_notional(score: float, nav: float, risk_weight: Optional[float] = None) -> float:
    """Backtest position size for a signal: nav x half-Kelly x position cap."""
    return nav * kelly_fraction(score, risk_weight) * MAX_POSITION_PCT


def returns_upto(prices: Mapping[str, pd.Series], window: int) -> dict[str, list[float]]:
    """Last `window` simple returns per name; callers pass prices cut at the simulated day."""
    out = {}
    for t, series in prices.items():
        if series is None:
            continue
        r = pd.Series(series).pct_change().replace([np.inf, -np.inf], np.nan).dropna().tail(window)
        if len(r):
            out[t] = [float(x) for x in r]
    return out


def load_limits() -> "G.RiskLimits":
    """Gateway limits: engine defaults, with the live env thresholds, plus optional
    BACKTEST_RISK_LIMITS (JSON) overrides, e.g. to mirror the live risk_config."""
    d = G.default_limits()
    d.update({"max_drawdown_pct": MAX_DRAWDOWN_HALT, "var_limit_pct": MAX_VAR_PCT,
              "var_confidence": VAR_CONFIDENCE})
    raw = os.getenv("BACKTEST_RISK_LIMITS")
    if raw:
        d.update(json.loads(raw))
    return G.RiskLimits.from_dict(d)


class BacktestGate:
    """The live Rust pre-trade gateway on a simulated book.

    Tracks peak equity and the day's opening equity itself, so the drawdown and
    daily-loss breakers behave as they do live. Rejections are counted by check.
    """

    def __init__(self, limits: Optional["G.RiskLimits"] = None):
        self.limits = limits or load_limits()
        self.peak: Optional[float] = None
        self._day: Optional[date] = None
        self._day_start: Optional[float] = None
        self.rejections: dict[str, int] = {}
        self.checked = 0

    def mark(self, ts: datetime, equity: float) -> None:
        """Record equity at the start of a simulated step (peak, day open)."""
        self.peak = equity if self.peak is None else max(self.peak, equity)
        d = ts.date()
        if d != self._day:
            self._day, self._day_start = d, equity

    def check(self, *, ticker: str, side: str, quantity: float, ts: datetime,
              equity: float, holdings: Mapping[str, float], closes: Mapping[str, float],
              prices: Mapping[str, pd.Series]) -> "G.RiskDecision":
        """Gate one order. `prices` must already be cut at `ts` (no look-ahead)."""
        if self.peak is None:
            self.mark(ts, equity)
        now = ts if ts.tzinfo else ts.replace(tzinfo=timezone.utc)
        names = {t for t, q in holdings.items() if q} | {ticker}
        quotes = {t: G.Quote(bid=float(closes[t]), ask=float(closes[t]), ts=now)
                  for t in names if closes.get(t, 0) and float(closes[t]) > 0}
        snap = G.PortfolioSnapshot(
            equity=float(equity),
            holdings={t: G.Holding(instrument(t), float(q)) for t, q in holdings.items() if q},
            peak_equity=self.peak,
            day_start_equity=self._day_start,
            returns_history=returns_upto({t: prices[t] for t in names if t in prices}, GATE_HISTORY),
            today=now.date(),
        )
        order = G.OrderProposal(instrument(ticker), side, float(quantity), source="backtest")
        decision = G.evaluate(order, snap, quotes, self.limits, now=now)
        self.checked += 1
        if not decision.approved:
            for c in decision.failures:
                self.rejections[c.name] = self.rejections.get(c.name, 0) + 1
        return decision

    def summary(self) -> dict:
        return {"sizing": SIZING, "orders_checked": self.checked, "rejections_by_check": dict(self.rejections),
                "limits": self.limits.to_dict() if hasattr(self.limits, "to_dict") else None}


@dataclass(frozen=True)
class PortfolioState:
    nav: float
    cash: float
    positions: dict[str, dict[str, Any]]
    drawdown_from_peak: float = 0.0


@dataclass(frozen=True)
class ApprovedOrder:
    order_id: str
    cycle_id: str
    ticker: str
    direction: str
    quantity: float
    notional_usd: float
    kelly_fraction: float
    var_contribution: float
    var_contribution_pct: float
    price_estimate: float
    risk_checks: dict[str, bool]
    mode: str = "paper"
    rejection_reason: str | None = None


def size_signal(
    signal: dict[str, Any],
    portfolio: PortfolioState,
    prices: dict[str, pd.Series],
) -> ApprovedOrder:
    """Size a single signal through the full risk stack.

    Returns ApprovedOrder on success (rejection_reason=None) or a structured
    rejection with a non-None rejection_reason:
      circuit_breaker_halt | sector_cap | var_cap | no_price | tiny_qty
    """
    ticker = signal["ticker"]
    cycle_id = signal.get("cycle_id", "")

    # ── 1. Circuit breaker ─────────────────────────────────────────────────
    if portfolio.drawdown_from_peak > MAX_DRAWDOWN_HALT:
        return ApprovedOrder(
            order_id=str(uuid.uuid4()),
            cycle_id=cycle_id,
            ticker=ticker,
            direction=signal.get("direction", "hold"),
            quantity=0.0,
            notional_usd=0.0,
            kelly_fraction=0.0,
            var_contribution=0.0,
            var_contribution_pct=0.0,
            price_estimate=0.0,
            risk_checks={},
            mode="paper",
            rejection_reason="circuit_breaker_halt",
        )

    # ── 2. Half-Kelly net of costs (Rust engine, as RiskAgent) ──────────────
    kelly, _cost = net_kelly(signal, portfolio.nav, _get_price(ticker, prices), prices)
    target = portfolio.nav * kelly * MAX_POSITION_PCT

    # ── 3. Sector cap ─────────────────────────────────────────────────────
    sector = SECTOR_MAP.get(ticker, "other")
    sector_exposure = sum(
        p.get("notional", 0.0)
        for p in portfolio.positions.values()
        if p.get("sector", SECTOR_MAP.get(p.get("ticker", ""), "other")) == sector
    )
    sector_ok = sector_exposure + target <= portfolio.nav * MAX_SECTOR_PCT
    if not sector_ok:
        return _reject(cycle_id, ticker, signal, kelly, target,
                        sector_exposure, 0.0, 0.0, "sector_cap",
                        sector_ok=sector_ok, nav=portfolio.nav)

    # ── 4. Marginal VaR ───────────────────────────────────────────────────
    var_contrib = _marginal_var(ticker, target, portfolio.nav, prices,
                                portfolio.positions, signal.get("direction", "buy"))
    var_ok = var_contrib <= portfolio.nav * MAX_VAR_PCT
    if not var_ok:
        return _reject(cycle_id, ticker, signal, kelly, target,
                        sector_exposure, var_contrib,
                        var_contrib / max(portfolio.nav, 1e-9),
                        "var_cap", var_ok=var_ok, nav=portfolio.nav)

    # ── 5. Price check ────────────────────────────────────────────────────
    price = _get_price(ticker, prices)
    if price <= 0:
        return _reject(cycle_id, ticker, signal, kelly, target,
                        sector_exposure, var_contrib,
                        var_contrib / max(portfolio.nav, 1e-9),
                        "no_price", nav=portfolio.nav)

    # ── 6. Quantity floor ─────────────────────────────────────────────────
    qty = target / price
    if qty < 0.0001:
        return _reject(cycle_id, ticker, signal, kelly, target,
                        sector_exposure, var_contrib,
                        var_contrib / max(portfolio.nav, 1e-9),
                        "tiny_qty", price=price, nav=portfolio.nav)

    # ── 7. Approved ───────────────────────────────────────────────────────
    return ApprovedOrder(
        order_id=str(uuid.uuid4()),
        cycle_id=cycle_id,
        ticker=ticker,
        direction=signal.get("direction", "hold"),
        quantity=round(qty, 6),
        notional_usd=round(target, 2),
        kelly_fraction=round(kelly, 4),
        var_contribution=round(var_contrib, 2),
        var_contribution_pct=round(var_contrib / max(portfolio.nav, 1e-9), 4),
        price_estimate=round(price, 4),
        risk_checks={
            "position_pct_ok": target <= portfolio.nav * MAX_POSITION_PCT,
            "sector_pct_ok":   sector_ok,
            "var_ok":          var_ok,
        },
        mode="paper",
        rejection_reason=None,
    )


def _reject(
    cycle_id: str,
    ticker: str,
    signal: dict[str, Any],
    kelly: float,
    target: float,
    sector_exposure: float,
    var_contrib: float,
    var_pct: float,
    reason: str,
    sector_ok: bool = True,
    var_ok: bool = True,
    price: float = 0.0,
    nav: float = 10000.0,
) -> ApprovedOrder:
    return ApprovedOrder(
        order_id=str(uuid.uuid4()),
        cycle_id=cycle_id,
        ticker=ticker,
        direction=signal.get("direction", "hold"),
        quantity=0.0,
        notional_usd=0.0,
        kelly_fraction=round(kelly, 4),
        var_contribution=round(var_contrib, 2) if var_contrib else 0.0,
        var_contribution_pct=round(var_pct, 4) if var_pct else 0.0,
        price_estimate=round(price, 4) if price else 0.0,
        risk_checks={
            "position_pct_ok": target <= nav * MAX_POSITION_PCT,
            "sector_pct_ok":   sector_ok,
            "var_ok":          var_ok,
        },
        mode="paper",
        rejection_reason=reason,
    )


# ── Helpers (extracted verbatim from agent/risk_agent.py) ───────────────────

def _marginal_var(
    ticker: str,
    notional: float,
    nav: float,
    prices: dict[str, pd.Series],
    positions: Optional[dict[str, dict[str, Any]]] = None,
    direction: str = "buy",
) -> float:
    """Incremental 1-day VaR of the trade against the book (as RiskAgent._marginal_var)."""
    returns = {t: r for t, r in returns_upto(prices, VAR_WINDOW).items() if len(r) >= 20}
    book: dict[str, float] = {}
    for p in (positions or {}).values():
        t = p.get("ticker")
        if not t:
            continue
        sign = 1.0 if p.get("direction", "buy") == "buy" else -1.0
        book[t] = book.get(t, 0.0) + sign * float(p.get("notional") or 0.0)
    trade = {ticker: (1.0 if direction == "buy" else -1.0) * notional}
    inc = G.incremental_var(book, trade, returns, fallback_daily_vol=FALLBACK_VOL,
                            confidence=VAR_CONFIDENCE)
    return max(float(inc), 0.0)


def _get_price(ticker: str, prices: dict[str, pd.Series]) -> float:
    series = prices.get(ticker)
    if series is not None and not series.empty:
        return float(series.iloc[-1])
    return 0.0
