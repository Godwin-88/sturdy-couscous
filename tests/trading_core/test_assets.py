"""Plan AR2: one asset register, universes with dated members, and the gate that asks it."""

import asyncio
import time
from datetime import date, datetime, timezone

import numpy as np
import pandas as pd
import pytest
from db_roles import as_admin

from agent.trading import market as gate_market, prices, register

NOW = datetime(2026, 6, 26, 21, 0, tzinfo=timezone.utc).timestamp()
DAY = 86400.0
OLD_LISTS = ["SPY", "QQQ", "XLF", "XLE", "GLD", "TLT", "BTC-USD", "ETH-USD",                  # risk_agent, backtest
             "IWM", "DIA", "XLK", "XLV", "IEF", "HYG", "LQD", "SLV", "USO", "UNG"]          # analytics, market


@pytest.fixture
def reg(db, monkeypatch):
    """The register with a supplier that can be changed: symbol → profile."""
    with as_admin(db), db.cursor() as cur:
        cur.execute("TRUNCATE assets; DELETE FROM universe_members WHERE changed_by <> 'start'; UPDATE universe_members SET to_date = NULL; DELETE FROM universes WHERE name <> 'Agent'")
    db.commit()
    register._answers.clear()

    class Source:
        asked, down = [], False
        known = {s: {"symbol": s, "name": n, "class": k, "exchange": "X", "currency": "USD", "sector": sec} for s, (n, k, sec) in register.STARTER.items()}

        def __call__(self, symbol):
            self.asked.append(symbol)
            if self.down:
                raise ConnectionError("no route")
            return self.known.get(symbol)
    s = Source()
    s.asked, s.known = [], dict(s.known)
    monkeypatch.setattr(register, "_profile", s)
    monkeypatch.setattr(register, "_broker_list", lambda: None)

    def load(symbols, start, end=None, now=None, **kw):
        out = {}
        for x in symbols:
            days = prices.expected(x, start, date(2026, 6, 25))
            c = 100 * np.exp(np.cumsum(np.random.default_rng(len(x)).normal(0, 0.01, len(days))))
            out[x] = pd.DataFrame({"Open": c, "High": c, "Low": c, "Close": c, "Volume": 1e6}, index=days)
            out[x].attrs = {"source": "test", "held": {}, "missing": []}
        return out
    monkeypatch.setattr(prices, "load", load)
    return s


def stock(symbol, **kw):
    return {"symbol": symbol, "name": f"{symbol} Inc.", "class": "stock", "exchange": "NMS", "currency": "USD", "sector": "Technology", **kw}


def test_every_symbol_of_the_old_lists_is_found(reg, db):
    assert register.problems(OLD_LISTS, NOW) == {}
    found = {r["symbol"] for r in register.search(db, 500)}
    assert {prices.canonical(s) for s in OLD_LISTS} <= found
    assert register.search(db, symbol="btc-usd")[0]["calendar"] == "every_day" and register.search(db, symbol="GLD")[0]["sector"] == "Commodities"


def test_a_name_nobody_knows_takes_no_new_risk(reg):
    assert "no source knows it" in register.problems(["ZZZZQ"], NOW)["ZZZZQ"]


def test_a_name_in_another_currency_takes_no_new_risk(reg):
    reg.known["ABC"] = stock("ABC", currency="JPY")
    assert register.problems(["ABC"], NOW) == {"ABC": "quoted in JPY, not in dollars"}


def test_a_record_over_three_days_old_takes_no_new_risk(reg):
    assert register.problems(["SPY"], NOW) == {}
    reg.down = True
    assert register.problems(["SPY"], NOW + 2.9 * DAY) == {}
    assert register.problems(["SPY"], NOW + 3.1 * DAY) == {"SPY": "its asset record is 3 days old"}
    assert "did not answer" in register.problems(["QQQ"], NOW)["QQQ"]


def test_without_the_database_nothing_is_known(reg, monkeypatch):
    def down(*a, **k):
        raise ConnectionError("gone")
    monkeypatch.setattr(register, "connect", down)
    assert register.problems(["SPY"], NOW) == {"SPY": "asset register unavailable"}


def test_the_broker_list_marks_what_can_no_longer_be_traded(reg, db, monkeypatch):
    def listed(*symbols):
        return lambda: [stock(s, tradable=True, shortable=True, fractionable=False, sector=None) for s in symbols]
    monkeypatch.setattr(register, "_broker_list", listed("SPY", "AAPL", "XYZ"))
    register.refresh_all(NOW)
    row = register.search(db, symbol="SPY")[0]
    assert row["tradable"] and row["class"] == "fund" and row["sector"] == "Broad market" and row["dollar_volume"] > 0
    monkeypatch.setattr(register, "_broker_list", listed("SPY", "AAPL"))
    register.refresh_all(NOW + DAY)
    assert register.problems(["XYZ"], NOW + DAY) == {"XYZ": "the broker does not trade it"}
    monkeypatch.setattr(register, "_broker_list", listed("SPY"))
    db.rollback()
    with as_admin(db), db.cursor() as cur:
        cur.execute("INSERT INTO assets (symbol, name, class, currency, tradable, calendar, source, updated_at) SELECT 'T' || chr(65 + i), 'x', 'stock', 'USD', TRUE, 'nyse', 'alpaca', NOW() FROM generate_series(0, 9) i")
    db.commit()
    register.refresh_all(NOW + 2 * DAY)
    db.rollback()
    assert register.search(db, symbol="TA")[0]["tradable"], "half a list is not believed"


def test_members_carry_dates(reg, db):
    d = [date(2027, 1, 4), date(2027, 2, 1), date(2027, 3, 1)]
    assert register.set_member(db, "Agent", "AAPL", True, "owner", d[0]) and not register.set_member(db, "Agent", "AAPL", True, "owner", d[1])
    assert register.set_member(db, "Agent", "AAPL", False, "owner", d[1])
    assert "AAPL" in register.members(db, "Agent", d[0]) and "AAPL" in register.members(db, "Agent", date(2027, 1, 31))
    assert "AAPL" not in register.members(db, "Agent", d[1]) and "AAPL" not in register.members(db, "Agent")
    register.set_member(db, "Agent", "AAPL", True, "owner", d[2])
    assert "AAPL" in register.members(db, "Agent") and "AAPL" not in register.members(db, "Agent", date(2027, 2, 15))
    assert register.members(db, "Agent", date(2026, 12, 15)) == ["GLD", "QQQ", "SPY", "XLE", "XLF"]


def test_a_saved_filter_keeps_its_members(reg, db):
    for s in ("AAPL", "MSFT"):
        reg.known[s] = stock(s)
    register.ensure(["AAPL", "MSFT", "SPY"], NOW)
    with db.cursor() as cur:
        uid = register.create(db, "Technology stocks", {"class": "stock", "sector": "Technology"})
        register._follow(cur, uid, {"class": "stock", "sector": "Technology"}, date(2027, 1, 4))
        assert register.members(db, "Technology stocks") == ["AAPL", "MSFT"]
        cur.execute("UPDATE assets SET sector = 'Energy' WHERE symbol = 'MSFT'")
        register._follow(cur, uid, {"class": "stock", "sector": "Technology"}, date(2027, 2, 1))
    assert register.members(db, "Technology stocks") == ["AAPL"] and register.members(db, "Technology stocks", date(2027, 1, 20)) == ["AAPL", "MSFT"]
    with pytest.raises(ValueError, match="follows a filter"):
        register.set_member(db, "Technology stocks", "SPY", True, "owner", date(2027, 2, 1))
    with pytest.raises(ValueError, match="unknown filter"):
        register.create(db, "x", {"symbol; DROP": 1})


def test_a_new_member_is_priced_and_sized_without_a_code_change(reg, db, monkeypatch):
    """The gap O18: sizing had prices for 8 names and refused every other with 'no price'."""
    pytest.importorskip("alpaca")
    import risk_agent
    from alpaca_data import provider
    reg.known["AAPL"] = stock("AAPL")
    a = risk_agent.RiskAgent()
    asked = []

    def many(names, days, today=False):
        asked.append(list(names))
        days_ = pd.bdate_range(end="2026-06-25", periods=90)
        return pd.DataFrame({n: 100 * np.exp(np.cumsum(np.random.default_rng(i).normal(0, 0.01, 90))) for i, n in enumerate(names)}, index=days_)
    monkeypatch.setattr(provider, "get_close_series_many", many)
    monkeypatch.setattr(a, "_adv", lambda t: 5e7)
    monkeypatch.setattr(a, "_marginal_var", lambda *x, **k: 0.0)
    skipped = []
    monkeypatch.setattr(a, "_write_shadow", lambda cid, sig, d, nav: skipped.append(d.get("reason")))
    sig = {"schema_version": 1, "cycle_id": "c", "timestamp": "t", "venue": "alpaca", "venue_symbol": "AAPL", "asset_class": "equity", "ticker": "AAPL", "direction": "buy", "strategy": "m", "score": 0.8, "regime": "Neutral", "evidence": {"n": 400.0, "z_bar": 0.2}}
    assert asyncio.run(a.run([sig], "c1")) == [] and skipped == ["not_in_universe"]
    register.ensure(["AAPL"], NOW)
    register.set_member(db, "Agent", "AAPL", True, "owner", date(2026, 12, 31))
    db.commit()
    orders = asyncio.run(a.run([sig], "c2"))
    assert len(orders) == 1, skipped
    [order] = orders
    assert order["ticker"] == "AAPL" and order["quantity"] > 0 and "AAPL" in asked[-1]
    assert register.sectors(["AAPL", "BTC-USD"]) == {"AAPL": "Technology", "BTC-USD": "Crypto"}


def test_the_gate_asks_the_register(reg, db, monkeypatch):
    """From the order to the stored decision: a name nobody knows is refused with the reason, an exit from it is not."""
    from agent.trading import controls, gate
    from agent.trading.quant import gateway
    monkeypatch.setattr(gate_market, "register", register)
    quotes = {s: gateway.Quote(100.0, 100.01, ts=NOW) for s in ("SPY", "ZZZZQ")}

    def ask(symbol, side, now=NOW):
        o = gateway.OrderProposal(gateway.equity(symbol), side, 10)
        gate_market.context([o], [], now, controls.load_limits(db))      # what quotes_for does, before the lock
        return gate.check(db, o, quotes, now=now, loaded=True)
    d = ask("ZZZZQ", "buy")
    assert not d.approved and "no source knows it" in d.reason
    known = ask("SPY", "buy")
    assert known.approved, known.reason
    with db.cursor() as cur:
        cur.execute("SELECT request -> 'context' -> 'no_history' FROM risk_decisions ORDER BY id LIMIT 1")
        assert "no source knows it" in cur.fetchone()[0]["ZZZZQ"]
        cur.execute("INSERT INTO positions (ticker, venue, asset_class, direction, quantity, avg_entry_price, current_price, status) VALUES ('ZZZZQ', 'alpaca', 'equity', 'buy', 10, 100, 100, 'open')")
    out = ask("ZZZZQ", "sell")
    assert out.approved, out.reason


def test_universes_over_the_api(reg, db, monkeypatch):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from routes import assets as routes
    monkeypatch.setattr(time, "time", lambda t=time.time(): t)
    monkeypatch.setenv("TRADING_ADMIN_KEYS", "k")
    app = FastAPI()
    app.include_router(routes.router)
    c, key = TestClient(app), {"X-Admin-Key": "k"}
    reg.known["AAPL"] = stock("AAPL")
    assert c.get("/assets/AAPL").json()["name"] == "AAPL Inc." and c.get("/assets/ZZZZQ").status_code == 404 and c.get("/assets/ES=F").status_code == 404
    assert c.get("/assets/BTC/USD").json()["class"] == "crypto"
    assert [a["symbol"] for a in c.get("/assets", params={"q": "aapl"}).json()["assets"]] == ["AAPL"]
    assert c.get("/assets", params={"q": "%"}).json()["assets"] == []
    body = {"symbol": "AAPL", "member": True}
    assert c.put("/universes/Agent/members", json=body).status_code in (401, 403)
    assert c.put("/universes/Agent/members", json=body, headers=key).json() == {"changed": True}
    assert "AAPL" in c.get("/universes").json()[0]["members"] and c.get("/universes").json()[0]["agent"]
    assert c.put("/universes/Agent/members", json={"symbol": "ZZZZQ", "member": True}, headers=key).status_code == 422
    assert c.put("/universes/None/members", json=body, headers=key).status_code == 404
    assert c.post("/universes", json={"name": "Mine"}, headers=key).status_code == 200 and c.post("/universes", json={"name": "Mine"}, headers=key).status_code == 409


@pytest.mark.parametrize("kind,sector,category,want", [("stock", "Financial Services", None, "Financials"), ("fund", None, "Equity Energy", "Energy"),
    ("fund", None, "Commodities Focused", "Commodities"), ("fund", None, "Long Government", "Bonds"), ("fund", None, "Large Blend", "Broad market"),
    ("fund", None, None, None), ("stock", None, None, None), ("crypto", None, None, "Crypto")])
def test_one_vocabulary_of_sectors(kind, sector, category, want):
    assert register.sector_of(kind, sector, category) == want


def test_there_is_one_list():
    import re
    from pathlib import Path
    root = Path(__file__).resolve().parents[2]
    for p in ("agent/risk_agent.py", "agent/orchestrator.py", "backtest/universe.py", "backtest/risk_sim.py", "api/routes/analytics.py"):
        assert not re.search(r"KG_SIGNAL_TICKERS|^(SECTOR_MAP|_GICS_SECTORS|AVAILABLE_TICKERS)[^\n]*[\[{]$", (root / p).read_text(), re.M), p


def test_an_exchange_the_library_does_not_know_does_not_lose_the_list(monkeypatch):
    """2026-12-31: 28 names on the new Texas exchange (TXSE) made alpaca-py refuse all 14,529."""
    from types import SimpleNamespace as N

    def row(symbol, exchange="NYSE", cls="us_equity", **kw):
        return {"class": cls, "exchange": exchange, "symbol": symbol, "name": f"{symbol} Inc", "tradable": True, "shortable": False, "fractionable": True, **kw}
    rows = [row("AAPL"), row("NEWT", "TXSE"), row("OLDQ", "OTC", tradable=False), row("BTC/USD", "CRYPTO", "crypto"), row("X", cls="us_option"), {"class": "us_equity"}]
    api = N(get=lambda path, q: rows if (path, q) == ("/assets", {"status": "active"}) else None)
    monkeypatch.setattr(register, "agent_module", lambda name: N(alpaca=N(is_configured=lambda: True, client=api)))
    got = {r["symbol"]: r for r in register._broker_list()}
    assert set(got) == {"AAPL", "NEWT", "OLDQ", "BTC/USD"}
    assert got["NEWT"]["exchange"] == "TXSE" and got["NEWT"]["tradable"] and not got["OLDQ"]["tradable"] and got["BTC/USD"]["class"] == "crypto"
