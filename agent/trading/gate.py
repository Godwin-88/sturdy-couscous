"""The single pre-trade gate: ledger state + quotes → Rust gateway → stored decision.

Every order, from any agent, route or person, is checked here before it can
reach a broker. The portfolio snapshot comes from the Postgres ledger, the
limits and kill switch from `risk_config` / `trading_controls`, price history,
volume and open interest from `market`, the checks from the Rust engine. The full engine request is stored with the decision in
`risk_decisions`, so any decision can be replayed bit-for-bit.

One decision at a time (plan PGR2): the gate's lock is held from reading the book until the
caller's transaction ends, and orders on their way count in every limit, so two orders at
once cannot pass a limit that has room for one. The same quotes value the book (`marks`).

Fail closed: if the controls or ledger cannot be read, the order is rejected.
"""

from __future__ import annotations

from datetime import date, datetime, timezone
from typing import Any, Dict, Mapping, Optional, Sequence

from common import clock

from loguru import logger

from . import comparison, controls, market, marks, oms, scores
from .db import GATE, ORDER_SECONDS, Busy, dict_cursor, jsonb, limit_statements, lock
from .quant import engine_version, gateway

Quote = gateway.Quote
OrderProposal = gateway.OrderProposal


def instrument_for(symbol: str, asset_class: str = "equity", sector: Optional[str] = None) -> "gateway.Instrument":
    """Instrument from a ledger/broker symbol. Options are parsed from the OCC symbol."""
    if asset_class == "event" or str(symbol).startswith("EC:"):
        return gateway.event_contract(symbol)
    if asset_class == "option" or (asset_class not in ("equity", "crypto") and _looks_like_option(symbol)):
        try:
            from ._compat import agent_module

            root, expiry, right, strike = agent_module("option_utils").parse_contract_symbol(symbol)
            exp = expiry.date() if hasattr(expiry, "date") else date.fromisoformat(str(expiry)[:10])
            r = "put" if str(right).upper().startswith("P") else "call"
            return gateway.option(symbol, root, float(strike), exp, r, sector=sector)
        except Exception as exc:  # unparseable option: the gateway rejects it (no option spec)
            logger.warning(f"cannot parse option symbol {symbol}: {exc}")
            return gateway.Instrument(symbol=symbol, asset_class="option", sector=sector)
    if asset_class == "crypto":
        return gateway.crypto(symbol)
    return gateway.equity(symbol, sector=sector)


def _looks_like_option(symbol: str) -> bool:
    s = str(symbol or "").upper()
    return len(s) > 12 and any(c.isdigit() for c in s)


def _ledger_asset_class(raw: Optional[str], symbol: str) -> str:
    raw = (raw or "").lower()
    if raw == "event" or str(symbol).startswith("EC:"):
        return "event"
    if "option" in raw:
        return "option"
    if "crypto" in raw or "/" in symbol or symbol.upper().endswith("-USD"):
        return "crypto"
    return "equity"


def open_orders(conn, sectors: Optional[Mapping[str, str]] = None) -> list:
    """Orders on their way, for the gateway. An option resting on its price ladder counts at the
    far end; the legs of a package carry its net price, so they count at their own quotes."""
    out = []
    for r in oms.on_the_way(conn):
        payload = r["payload"] or {}
        pkg, prices = payload.get("package"), payload.get("ladder") or []
        limit = None if pkg else (prices[-1] if prices else r["limit_price"])
        sector = (sectors or {}).get(r["symbol"]) or payload.get("sector")
        out.append(gateway.OpenOrder(r["client_order_id"], instrument_for(r["symbol"], r["asset_class"], sector),
                                     r["side"], float(r["left_qty"]), float(limit) if limit else None, pkg))
    return out


def snapshot(conn, now: Optional[float] = None, sectors: Optional[Mapping[str, str]] = None) -> "gateway.PortfolioSnapshot":
    """Portfolio snapshot for the gateway, read from the ledger in this transaction."""
    sectors = sectors or {}
    holdings = []
    with dict_cursor(conn) as cur:
        cur.execute(
            "SELECT ticker, direction, quantity, asset_class FROM positions WHERE status = 'open' ORDER BY ticker"
        )
        for r in cur.fetchall():
            sym = r["ticker"]
            ac = _ledger_asset_class(r["asset_class"], sym)
            q = float(r["quantity"]) * (1 if r["direction"] == "buy" else -1)
            holdings.append(gateway.Holding(instrument_for(sym, ac, sectors.get(sym)), q))
    now = now or clock.now()
    series = marks.equity_series(conn, now)
    ks = controls.get_kill_switch(conn)
    return gateway.PortfolioSnapshot(
        equity=series["last"] or 0.0,
        holdings=holdings,
        peak_equity=series["peak"],
        day_start_equity=series["day_start"],
        recent_order_times=oms.recent_order_times(conn),
        kill_switch=ks.on,
        kill_switch_reason=ks.reason,
        today=datetime.fromtimestamp(now, tz=timezone.utc).date(),
        open_orders=open_orders(conn, sectors),
    )


def _store(conn, coid: Optional[str], request: Dict[str, Any], decision: "gateway.RiskDecision") -> int:
    with conn.cursor() as cur:
        cur.execute(
            """INSERT INTO risk_decisions (client_order_id, approved, reason, engine_version, request, decision)
               VALUES (%s,%s,%s,%s,%s,%s) RETURNING id""",
            (coid, decision.approved, decision.reason, engine_version(), jsonb(request), jsonb(decision.to_dict())),
        )
        return int(cur.fetchone()[0])


def _rejected(name: str, detail: str) -> "gateway.RiskDecision":
    check = gateway.CheckResult(name, False, detail)
    return gateway.RiskDecision(False, f"{name}: {detail}", [check], None, None, False)


def check(
    conn,
    order: "gateway.OrderProposal",
    quotes: Mapping[str, "gateway.Quote"],
    *,
    client_order_id: Optional[str] = None,
    sectors: Optional[Mapping[str, str]] = None,
    now: Optional[float] = None,
    legs: Sequence["gateway.OrderProposal"] = (),
    loaded: bool = False,
    venue: Optional[str] = None,
) -> "gateway.RiskDecision":
    """Run the gateway on one order, or a package (`order` + `legs`, e.g. a spread,
    charged as one book change), and store the decision. Never raises for a bad order.

    The gate's lock is held until the caller's transaction ends: commit soon after. `loaded`
    says that `market.context` was called before, so nothing is downloaded while others wait.
    `venue` names the real broker the order goes to: without a recent good comparison of its
    holdings with the ledger, new risk is refused and exits pass (plan OER1)."""
    now = now if now is not None else clock.now()
    # Savepoints keep the caller's transaction (e.g. the new order row) usable after an error.
    with conn.cursor() as cur:
        cur.execute("SAVEPOINT gate_check")
    try:
        lock(conn, GATE)
        limit_statements(conn, ORDER_SECONDS)
        valuation = marks.value(conn, quotes, now)
        snap = snapshot(conn, now, sectors)
        compared = comparison.last(conn, venue, now) if venue else None
        snap.value_unknown = comparison.book_unknown(valuation["unknown"], compared)
        limits = controls.load_limits(conn)
        charge = scores.charge(conn)
    except Busy as exc:
        with conn.cursor() as cur:
            cur.execute("ROLLBACK TO SAVEPOINT gate_check")
        return _rejected("busy", str(exc))
    except Exception as exc:
        logger.error(f"gate: cannot read controls/ledger, rejecting: {exc}")
        with conn.cursor() as cur:
            cur.execute("ROLLBACK TO SAVEPOINT gate_check")
        return _rejected("controls_unavailable", str(exc))
    # The gate looks up history, volume and open interest itself: no caller can leave a risk out.
    snap.returns_history, context = market.context(
        [order, *legs], [*snap.holdings, *snap.open_orders], now, limits, fetch=not loaded)
    context["charge"] = charge
    request = gateway.build_request(order, snap, quotes, limits, now, legs=list(legs), context=context)
    request["valuation"] = valuation["request"]
    if compared:
        request["comparison"] = compared
    decision = gateway.evaluate_request(request)
    try:
        _store(conn, client_order_id, request, decision)
    except Exception as exc:  # a decision we cannot record must not trade
        logger.error(f"gate: cannot store decision, rejecting: {exc}")
        with conn.cursor() as cur:
            cur.execute("ROLLBACK TO SAVEPOINT gate_check")
        return _rejected("audit_unavailable", str(exc))
    return decision


def replay(conn, decision_id: int) -> Dict[str, Any]:
    """Re-evaluate a stored request; `identical` is True when the engine agrees bit-for-bit."""
    with dict_cursor(conn) as cur:
        cur.execute("SELECT request, decision, engine_version FROM risk_decisions WHERE id = %s", (decision_id,))
        row = cur.fetchone()
    if row is None:
        raise KeyError(decision_id)
    again = gateway.evaluate_request(row["request"]).to_dict()
    same_value = True
    if "valuation" in row["request"]:
        v, p = gateway.value_book(row["request"]["valuation"]), row["request"]["portfolio"]
        same_value = abs(v["equity"] - p["equity"]) < 0.01 and (
            comparison.book_unknown(v["unknown"], row["request"].get("comparison")) == p.get("value_unknown"))
    return {
        "decision_id": decision_id,
        "identical": again == row["decision"] and same_value,
        "recorded_engine_version": row["engine_version"],
        "engine_version": engine_version(),
        "recorded": row["decision"],
        "replayed": again,
    }


# What the figures of a check are in; a check that is not here is shown with its own words only.
UNITS = {**dict.fromkeys(("gross_exposure", "concentration", "var_budget", "drawdown_breaker", "daily_loss_breaker", "scenario", "correlation_stress",
                          "vega_by_maturity", "option_loss", "event_stake", "event_window_stake"), "share"),
         **dict.fromkeys(("order_notional", "position_notional", "dollar_delta", "vega", "dollar_gamma"), "USD"),
         "quote_fresh": "s", "spread": "bp", "exit_days": "sessions", "order_rate": "orders"}


def deciding(conn, client_order_id: str) -> Optional[Dict[str, Any]]:
    """The check that decided the last time: the first that refused, or when all passed the one closest to its limit."""
    with conn.cursor() as cur:
        cur.execute("SELECT decision -> 'checks' FROM risk_decisions WHERE client_order_id = %s ORDER BY id DESC LIMIT 1", (client_order_id,))
        row = cur.fetchone()
    checks = (row and row[0]) or []
    near = lambda c: c["value"] / c["limit"] if c.get("value") is not None and c.get("limit") else -1.0               # noqa: E731
    c = next((c for c in checks if not c["passed"]), None) or max(checks, key=near, default=None)
    if c is None or (c["passed"] and near(c) < 0):
        return None
    return {**{k: c.get(k) for k in ("name", "passed", "value", "limit", "detail")}, "unit": UNITS.get(c["name"])}
