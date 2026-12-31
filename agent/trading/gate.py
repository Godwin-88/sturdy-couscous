"""The single pre-trade gate: ledger state + quotes → Rust gateway → stored decision.

Every order, from any agent, route or person, is checked here before it can
reach a broker. The portfolio snapshot comes from the Postgres ledger, the
limits and kill switch from `risk_config` / `trading_controls`, price history,
volume and open interest from `market`, the checks from the Rust engine. The full engine request is stored with the decision in
`risk_decisions`, so any decision can be replayed bit-for-bit.

Fail closed: if the controls or ledger cannot be read, the order is rejected.
"""

from __future__ import annotations

import time
from datetime import date, datetime, timezone
from typing import Any, Dict, Mapping, Optional, Sequence

from loguru import logger

from . import controls, market, oms
from .db import dict_cursor, jsonb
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
        cur.execute("SELECT nav FROM portfolio_state ORDER BY id DESC LIMIT 1")
        row = cur.fetchone()
        nav = float(row["nav"]) if row else 0.0
        cur.execute("SELECT MAX(nav) AS peak FROM portfolio_state")
        peak = cur.fetchone()["peak"]
        cur.execute(
            "SELECT nav FROM portfolio_state WHERE updated_at < date_trunc('day', NOW() AT TIME ZONE 'UTC') "
            "AT TIME ZONE 'UTC' ORDER BY id DESC LIMIT 1"
        )
        r2 = cur.fetchone()
        if r2 is None:
            cur.execute(
                "SELECT nav FROM portfolio_state WHERE updated_at >= date_trunc('day', NOW() AT TIME ZONE 'UTC') "
                "AT TIME ZONE 'UTC' ORDER BY id ASC LIMIT 1"
            )
            r2 = cur.fetchone()
    ks = controls.get_kill_switch(conn)
    return gateway.PortfolioSnapshot(
        equity=nav,
        holdings=holdings,
        peak_equity=float(peak) if peak is not None else None,
        day_start_equity=float(r2["nav"]) if r2 else None,
        recent_order_times=oms.recent_order_times(conn),
        kill_switch=ks.on,
        kill_switch_reason=ks.reason,
        today=datetime.fromtimestamp(now or time.time(), tz=timezone.utc).date(),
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
) -> "gateway.RiskDecision":
    """Run the gateway on one order, or a package (`order` + `legs`, e.g. a spread,
    charged as one book change), and store the decision. Never raises for a bad order."""
    now = now if now is not None else time.time()
    # Savepoints keep the caller's transaction (e.g. the new order row) usable after an error.
    with conn.cursor() as cur:
        cur.execute("SAVEPOINT gate_check")
    try:
        snap = snapshot(conn, now, sectors)
        limits = controls.load_limits(conn)
    except Exception as exc:
        logger.error(f"gate: cannot read controls/ledger, rejecting: {exc}")
        with conn.cursor() as cur:
            cur.execute("ROLLBACK TO SAVEPOINT gate_check")
        return _rejected("controls_unavailable", str(exc))
    # The gate looks up history, volume and open interest itself: no caller can leave a risk out.
    snap.returns_history, context = market.context([order, *legs], snap.holdings, now, limits)
    request = gateway.build_request(order, snap, quotes, limits, now, legs=list(legs), context=context)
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
    return {
        "decision_id": decision_id,
        "identical": again == row["decision"],
        "recorded_engine_version": row["engine_version"],
        "engine_version": engine_version(),
        "recorded": row["decision"],
        "replayed": again,
    }
