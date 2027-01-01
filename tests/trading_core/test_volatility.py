"""Volatility and the state of the market in the platform (plan step 6): what is stored, when, and what is refused.
The models themselves are tested in the engine (`app/tests/test_volatility_theory.py`)."""

import math
import time
from datetime import date, datetime, timedelta, timezone

import numpy as np
import pandas as pd
import pytest
from db_roles import as_admin
from psycopg2 import errors

from agent.agency import combiner, sessions
from agent.trading import market, regimes, vol

pytestmark = pytest.mark.usefixtures("db")

NOW = datetime(2026, 12, 16, 2, 0, tzinfo=timezone.utc).timestamp()
LAST = date(2026, 12, 15)


def _days(n, last=LAST):
    return [sessions.add(last, -k) for k in range(n - 1, -1, -1)]


def _bars(returns, days, wide=0.6):
    c = 100 * np.exp(np.cumsum(returns))
    o = np.r_[100, c[:-1]]
    spread = np.exp(wide * np.abs(returns) + 0.002)
    return pd.DataFrame({"Open": o, "High": np.maximum(o, c) * spread, "Low": np.minimum(o, c) / spread, "Close": c, "Volume": 1e6}, index=days)


@pytest.fixture
def world(monkeypatch):
    """Eleven and a half years with two wild stretches, the last one of them lately."""
    days = _days(2900)
    rng = np.random.default_rng(11)
    size = np.full(len(days), 0.006)
    size[900:1000] = 0.03
    size[-40:] = 0.03
    common = rng.standard_normal(len(days)) * size
    frames = {"SPY": _bars(common, days)}
    for k, fund in enumerate(sorted(set(market.SECTOR_FUND.values()))):
        frames[fund] = _bars(common + np.random.default_rng(100 + k).standard_normal(len(days)) * 0.006, days)
    frames["HYG"] = _bars(common * 0.3, days)
    asked = []

    def load(symbols, start, end=None, now=None, **_):
        asked.append(list(symbols))
        cut = market.last_session(now) if now else LAST
        return {s: frames[s][[d <= cut for d in frames[s].index]] for s in symbols if s in frames}
    monkeypatch.setattr(vol.prices, "load", load)
    monkeypatch.setattr(regimes, "FIRST_YEAR", 2025)
    monkeypatch.setattr(vol.agenda, "move", lambda *a, **k: None)      # the calendar has its own tests
    vol.forget()
    yield frames, asked
    vol.forget()


# ── the state of the market ──────────────────────────────────────────────────
def test_the_state_is_stored_once_and_a_restart_changes_nothing(world, db):
    n = regimes.refresh(NOW)
    assert n == sum(d.year >= 2025 for d in world[0]["SPY"].index)
    now = regimes.current(NOW)
    assert now["session"] == LAST and now["state"] in ("nervous", "crisis") and math.isclose(sum(now["p"].values()), 1, abs_tol=1e-9)
    with db.cursor() as cur:
        cur.execute("SELECT session, p, known_at FROM regime_states ORDER BY session")
        before = cur.fetchall()
    world[1].clear()
    assert regimes.refresh(NOW + 3600) == 0 and not world[1], "nothing new: nothing read, nothing fitted"
    with db.cursor() as cur:
        cur.execute("SELECT session, p, known_at FROM regime_states ORDER BY session")
        assert cur.fetchall() == before


def test_a_state_uses_no_later_day(world, db):
    """What is stored day by day is what one run over the whole stretch stores."""
    early = datetime(2026, 12, 2, 2, 0, tzinfo=timezone.utc).timestamp()
    regimes.refresh(early)
    regimes.refresh(NOW)
    with db.cursor() as cur:
        cur.execute("SELECT session, p FROM regime_states ORDER BY session")
        steps = dict(cur.fetchall())
        cur.execute("SELECT max(known_at) FROM regime_states WHERE session <= '2026-12-01'")
        assert cur.fetchone()[0] == datetime.fromtimestamp(early, timezone.utc)
    with as_admin(db), db.cursor() as cur:
        cur.execute("TRUNCATE regime_states, regime_models")
    db.commit()
    regimes.refresh(NOW)
    with db.cursor() as cur:
        cur.execute("SELECT session, p FROM regime_states ORDER BY session")
        whole = dict(cur.fetchall())
    assert steps.keys() == whole.keys() and all(np.allclose(steps[d], whole[d], atol=1e-12) for d in steps)


def test_each_year_has_a_model_of_the_years_before(world, db):
    regimes.refresh(NOW)
    with db.cursor() as cur:
        cur.execute("SELECT year, last_day, choice IS NOT NULL FROM regime_models ORDER BY year")
        assert [(y, last.year, chosen) for y, last, chosen in cur.fetchall()] == [(2025, 2024, False), (2026, 2025, True)]


def test_an_old_or_missing_state_is_unknown(world):
    with pytest.raises(regimes.NoRegime):
        regimes.current(NOW)
    regimes.refresh(NOW)
    with pytest.raises(regimes.NoRegime, match="sessions ago"):
        regimes.current(NOW + 5 * 86400)


def test_the_record_cannot_be_changed(world, db):
    regimes.refresh(NOW)
    with pytest.raises(errors.InsufficientPrivilege), db.cursor() as cur:
        cur.execute("UPDATE regime_states SET p = '{1,0,0}'")
    db.rollback()


def test_the_fast_mean_correlation_is_the_mean_of_all_pairs(world):
    frames = world[0]
    funds = sorted(set(market.SECTOR_FUND.values()))
    ret = {k: np.diff(np.log(frames[k]["Close"].to_numpy()), prepend=np.nan) for k in funds}
    c = np.corrcoef([ret[k][480:501] for k in funds])
    want = c[np.triu_indices(len(funds), 1)].mean()
    assert math.tanh(regimes._correlation(ret, funds, 500)) == pytest.approx(want, abs=1e-12)


# ── skill in each state ──────────────────────────────────────────────────────
def test_skill_is_the_mean_over_the_states():
    good, none = {"estimate": 0.3, "n_eff": 400.0}, {"estimate": 0.0, "n_eff": 0.0}
    one = lambda e: combiner.skill_for({"regime": e, "other": none})            # noqa: E731
    both = combiner.skill_for({"regime": none, "other": none, "states": [
        {"name": "LowVolatility", "p": 0.75, "regime": good, "other": none}, {"name": "Crisis", "p": 0.25, "regime": none, "other": none}]})
    assert both["weight"] == pytest.approx(0.75 * one(good)["weight"] + 0.25 * one(none)["weight"]) and both["weight"] > 0
    assert both["states"]["LowVolatility"]["ic_post"] == pytest.approx(one(good)["ic_post"])
    assert combiner.skill_for({"regime": good, "other": none})["weight"] == pytest.approx(one(good)["weight"])


# ── forecast, surface and premium ────────────────────────────────────────────
def test_the_forecast_is_read_once_a_day_and_the_limit_is_never_looser(world):
    f = vol.forecast("SPY", 5, NOW)
    assert 0.03 * 0.5 < f["daily"] < 0.03 * 1.6, "the wild stretch of the last 40 days is seen"
    assert f["daily_risk"] >= f["daily"] and f["vol"] == pytest.approx(f["daily"] * math.sqrt(252))
    world[1].clear()
    assert vol.forecast("SPY", 5, NOW + 60) == f and not world[1]


def test_a_young_name_has_no_forecast(world):
    world[0]["NEW"] = world[0]["SPY"].iloc[-100:]
    with pytest.raises(vol.NoVolatility, match="100 days"):
        vol.forecast("NEW", 21, NOW)


def _price(s, k, t, r, sigma, kind):
    """Black and Scholes (1973), without dividends."""
    n = lambda x: (1 + math.erf(x / math.sqrt(2))) / 2      # noqa: E731
    d1 = (math.log(s / k) + (r + sigma ** 2 / 2) * t) / (sigma * math.sqrt(t))
    call = s * n(d1) - k * math.exp(-r * t) * n(d1 - sigma * math.sqrt(t))
    return call if kind == "call" else call - s + k * math.exp(-r * t)


def _chain(spot=100.0, sigma=0.2, now=NOW):
    out, day = [], vol.pc.today(now)
    for left in (17, 31, 59, 94):
        e, rows = day + timedelta(days=left), []
        t = vol.pc.years(e, now)
        for k in np.arange(70, 130.1, 0.5):
            for kind in ("call", "put"):
                p = _price(spot, float(k), t, 0.04, sigma, kind)
                if p < 0.02:
                    continue
                rows.append({"strike_price": str(k), "contract_type": kind, "bid": p * 0.995, "ask": p * 1.005, "spot": spot, "problem": None,
                             "implied_volatility": sigma, "pricing": {"rate": 0.04}})
        out.append({"expiry": e.isoformat(), "rows": rows})
    return out


def test_a_flat_market_gives_a_flat_surface_and_its_own_index(world):
    s = vol.fit("SPY", _chain(), NOW)
    assert [round(x["implied"], 3) for x in s["levels"].values()] == [0.2] * 4
    assert s["index30"] == pytest.approx(0.2, abs=0.004)     # strikes 0.5 apart


def test_the_expiries_reach_past_the_longest_horizon():
    listed = [(LAST + timedelta(days=d)).isoformat() for d in (2, 8, 15, 29, 43, 78, 169, 351)]
    got = [(date.fromisoformat(e) - LAST).days for e in vol.expiries(listed, LAST)]
    assert got == [8, 15, 29, 43, 78, 169], "63 sessions are 92 days"


def test_no_usable_quotes_no_surface(world):
    bad = _chain()
    for c in bad:
        for r in c["rows"]:
            r["problem"] = "crossed"
    with pytest.raises(vol.NoVolatility, match="passed their tests"):
        vol.fit("SPY", bad, NOW)


def test_one_surface_a_day_in_the_last_half_hour(world, db, monkeypatch):
    calls = []
    monkeypatch.setattr(vol, "chains", lambda u, now: calls.append(u) or _chain(now=now))
    noon, late = (datetime(2026, 12, 15, h, 40, tzinfo=timezone.utc).timestamp() for h in (17, 20))
    assert vol.refresh(["SPY"], noon) == {} and vol.refresh(["SPY"], late + 86400 * 4) == {}, "at noon, and on a Saturday"
    assert vol.refresh(["SPY", "BTC/USD"], late) == {"SPY": "stored"} and vol.refresh(["SPY"], late + 300) == {} and calls == ["SPY"]
    with db.cursor() as cur:
        cur.execute("SELECT underlying, day, (levels->'21'->>'implied')::float8, (levels->'21'->>'forecast')::float8 FROM iv_surface")
        (row,) = cur.fetchall()
    assert row[:2] == ("SPY", LAST) and row[2] == pytest.approx(0.2, abs=1e-3) and row[3] > 0


def _store(db, name, implied):
    with db.cursor() as cur:
        for d, v in zip(_days(len(implied), sessions.add(LAST, -1)), implied):
            cur.execute("""INSERT INTO iv_surface (underlying, day, at, spot, surface, index30, levels, quotes) VALUES (%s,%s,now(),100,'{}',NULL,%s,50)""",
                        (name, d, '{"21": {"implied": %f, "forecast": 0.2}}' % v))
    db.commit()


def test_dear_only_against_its_own_past_and_with_enough_of_it(world, db, monkeypatch):
    monkeypatch.setattr(vol, "surface", lambda u, now: {"levels": {str(h): {"implied": 9.0} for h in vol.HORIZONS}, "index30": None})
    _store(db, "XLF", np.linspace(0.15, 0.25, 249))
    got = vol.premium("XLF", NOW)
    assert got["verdict"]["says"] is None and "249 days" in got["verdict"]["why"] and len(got["rows"]) == 4
    for r in got["rows"]:
        assert r["cone"] and r["past"] > 0 and r["forecast"] > 0
        # The fallback (EWMA, GARCH) has no band, and then the reason is given.
        assert r["band90"][0] < r["forecast"] < r["band90"][1] if r["band90"] else r["why"]
    _store(db, "XLE", np.linspace(0.15, 0.25, 250))
    assert vol.premium("XLE", NOW)["verdict"]["says"] == "dear"
    monkeypatch.setattr(vol, "surface", lambda u, now: {"levels": {str(h): {"implied": 1e-3} for h in vol.HORIZONS}, "index30": None})
    assert vol.premium("XLE", NOW)["verdict"]["says"] == "cheap"


def test_the_rank_needs_sixty_days(world, db):
    _store(db, "XLF", [0.2] * 60)
    assert vol.iv_rank("XLF", NOW) is None
    _store(db, "XLE", [*np.linspace(0.1, 0.2, 80), 0.16])
    assert vol.iv_rank("XLE", NOW) == pytest.approx(48 / 80)


def test_no_verdict_when_the_calendar_is_unknown_or_results_are_ahead(world, db, monkeypatch):
    monkeypatch.setattr(vol, "surface", lambda u, now: {"levels": {str(h): {"implied": 9.0} for h in vol.HORIZONS}, "index30": None})
    _store(db, "XLE", np.linspace(0.15, 0.25, 250))

    def unknown(*a, **k): raise vol.agenda.Unknown("nobody knows")
    monkeypatch.setattr(vol.agenda, "move", unknown)
    assert vol.premium("XLE", NOW)["verdict"] == {"says": None, "why": "nobody knows"}
    monkeypatch.setattr(vol.agenda, "move", lambda *a, **k: {"between": None})
    assert vol.premium("XLE", NOW)["verdict"]["says"] is None
    monkeypatch.setattr(vol.agenda, "move", lambda *a, **k: {"between": 1e-3})       # without the event the rest is cheap
    assert vol.premium("XLE", NOW)["verdict"]["says"] == "cheap"
