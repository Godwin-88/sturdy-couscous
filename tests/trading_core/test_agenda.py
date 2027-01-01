"""Scheduled events and the move expected of them (plan HR11, SR5). No date is guessed; unknown is not "nothing"."""

import math
from datetime import date, datetime, timedelta, timezone

import pandas as pd
import pytest

from agent.agency import sessions
from agent.trading import agenda
from agent.trading.agenda import Event

pytestmark = pytest.mark.usefixtures("db")
NOW = datetime(2026, 12, 15, 17, 0, tzinfo=timezone.utc).timestamp()
DAY = date(2026, 12, 15)
D = timedelta(days=1)


def _asset(db, symbol, kind):
    with db.cursor() as cur:
        cur.execute("""INSERT INTO assets (symbol, name, class, currency, calendar, source, updated_at) VALUES (%s,%s,%s,'USD','nyse','test',now())
                       ON CONFLICT (symbol) DO UPDATE SET class = EXCLUDED.class""", (symbol, symbol, kind))
    db.commit()


def _save(db, name, events, kind="results", source="yahoo", now=NOW):
    n = agenda.save(db, name, kind, source, events, now)
    db.commit()
    return n


FED = """<h4><a id="1">2026 FOMC Meetings</a></h4>""" + "".join(
    f'<div class="fomc-meeting--shaded fomc-meeting__month col-xs-5"><strong>{m}</strong></div>\n <div class="fomc-meeting__date col-xs-4">{d}</div><p>x</p>'
    for m, d in [("January", "27-28"), ("March", "17-18*"), ("Apr/May", "30-1"), ("June", "16-17*"), ("July", "28-29"), ("August", "22 (notation vote)"),
                 ("September", "15-16*"), ("October", "27-28"), ("December", "8-9*")]) + """<h4><a id="2">2027 FOMC Meetings</a></h4>
<div class="fomc-meeting__month"><strong>January</strong></div><div class="fomc-meeting__date">26-27</div>"""


def test_the_fed_page_gives_the_last_day_of_each_meeting():
    got = [e.day for e in agenda.read_fed(FED)]
    assert got == [date(2026, 1, 28), date(2026, 3, 18), date(2026, 5, 1), date(2026, 6, 17), date(2026, 7, 29), date(2026, 9, 16), date(2026, 10, 28),
                   date(2026, 12, 9), date(2027, 1, 27)]
    with pytest.raises(ValueError, match="page has changed"):
        agenda.read_fed("<html>maintenance</html>")


class _Answer:
    def __init__(self, days, code=200): self.status_code, self._days = code, days
    def json(self): return {"release_dates": [{"release_id": 1, "date": d} for d in self._days]}


def test_the_release_dates_of_fred():
    asked = []

    def get(url, params):
        asked.append(params["release_id"])
        return _Answer(["2026-12-10", "2027-01-13"])
    got = agenda.fred("k", NOW, get)
    assert asked == [10, 50, 46] and len(got) == 6 and got[1] == Event("Consumer prices (CPI)", date(2027, 1, 13), "before")
    with pytest.raises(ValueError, match="no coming date"):
        agenda.fred("k", NOW, lambda url, params: _Answer(["2026-12-10"]))
    with pytest.raises(ConnectionError) as e:
        agenda.fred("secret-key", NOW, lambda url, params: _Answer([], 400))
    assert "secret-key" not in str(e.value)


def test_unknown_is_not_nothing_planned(db):
    _asset(db, "AAA", "stock"), _asset(db, "FND", "fund")
    until = DAY + 30 * D
    with pytest.raises(agenda.Unknown, match="could not be read"):
        agenda.coming("AAA", until, NOW)
    with pytest.raises(agenda.Unknown, match="not in the asset list"):
        agenda.coming("ZZZ", until, NOW)
    assert agenda.coming("FND", until, NOW) == []
    _save(db, "AAA", [Event("Results", DAY - 85 * D, "after"), Event("Results", DAY + 9 * D, "after", True)])
    (e,) = agenda.coming("AAA", until, NOW)
    assert e["day"] == DAY + 9 * D and e["estimated"] and agenda.coming("AAA", DAY + 8 * D, NOW) == []
    with pytest.raises(agenda.Unknown, match="for a week"):
        agenda.coming("AAA", until, NOW + 8 * 86400)


def test_a_quarter_without_a_next_date_is_unknown(db):
    _asset(db, "AAA", "stock")
    _save(db, "AAA", [Event("Results", DAY - 60 * D, "after")])
    assert agenda.coming("AAA", DAY + 10 * D, NOW) == []
    with pytest.raises(agenda.Unknown, match="no date yet"):
        agenda.coming("AAA", DAY + 30 * D, NOW)


def test_a_moved_date_is_closed_and_the_past_stays(db):
    past, was, now = Event("Results", DAY - 80 * D, "after"), Event("Results", DAY + 9 * D, "after", True), Event("Results", DAY + 12 * D, "before", True)
    assert _save(db, "AAA", [past, was]) == 2 and _save(db, "AAA", [past, was], now=NOW + 1) == 0
    assert _save(db, "AAA", [now], now=NOW + 2) == 1
    with db.cursor() as cur:
        cur.execute("SELECT day, dropped_at IS NULL FROM calendar_events ORDER BY day")
        assert cur.fetchall() == [(past.day, True), (was.day, False), (now.day, True)]


def test_one_source_that_fails_leaves_the_other_known(db, monkeypatch):
    def down(): raise OSError("no network")
    monkeypatch.delenv("FRED_API_KEY", raising=False)
    fed = [Event("Fed decision", DAY + k * D, "during") for k in (1, 43)]
    monkeypatch.setattr(agenda, "SOURCES", {"fed": lambda: fed, "fred": agenda._fred})
    assert agenda.reports(DAY + 9 * D, NOW)[0] == [] and len(agenda.reports(DAY + 9 * D, NOW)[1]) == 2
    assert agenda.refresh([], NOW) == {"fed": "2 new", "fred": "not set up"}
    got, unknown = agenda.reports(DAY + 9 * D, NOW)
    assert [e["title"] for e in got] == ["Fed decision"] and len(unknown) == 1 and "FRED key" in unknown[0]
    monkeypatch.setattr(agenda, "SOURCES", {"fed": down, "fred": lambda: [Event("Jobs report", DAY + k * D, "before") for k in (3, 30)]})
    assert agenda.refresh([], NOW + 60) == {"fred": "2 new"}, "the one read a minute ago is not asked again"
    got, unknown = agenda.reports(DAY + 9 * D, NOW + 60)
    assert [e["title"] for e in got] == ["Fed decision", "Jobs report"] and unknown == []
    assert agenda.reports(DAY + 35 * D, NOW + 60)[1], "jobs dates do not reach that far"


def _priced(db, monkeypatch, at="after", n=8, jump=0.05):
    """A name that moves by `jump` on results and by nothing else, with `n` past results a quarter apart."""
    _asset(db, "AAA", "stock")
    days = [sessions.add(DAY, -k) for k in range(700, 0, -1)]
    past = [days[-60 * k] for k in range(n, 0, -1)]
    level, close = 100.0, {}
    for i, d in enumerate(days):
        hit = (days[i - 1] in past) if at == "after" else (d in past)
        level *= 1 + jump if hit else 1.0
        close[d] = level
    frame = pd.DataFrame({"Close": pd.Series(close)})
    monkeypatch.setattr(agenda.prices, "load", lambda names, start, now=None, **_: {names[0]: frame[[d >= start for d in frame.index]]})
    _save(db, "AAA", [*(Event("Results", d, at) for d in past), Event("Results", DAY + 10 * D, "after", True)])


@pytest.mark.parametrize("at", ["after", "before"])
def test_the_past_move_is_measured_over_the_right_night(db, monkeypatch, at):
    _priced(db, monkeypatch, at)
    got = agenda.past_moves("AAA", NOW)
    assert len(got) == 8 and all(m["move"] == pytest.approx(0.05) for m in got)


def _surface(near=0.45, far=0.35):
    """Sinclair's example: 45% at 18 days and 35% at 46 days."""
    from agent.trading.quant import vol
    ends = [(DAY + 18 * D, 18 / 365, near), (DAY + 46 * D, 46 / 365, far)]
    fitted = vol.surface([{"tau": t, "forward": 100.0, "points": [(float(k), v) for k in range(80, 125, 5)]} for _, t, v in ends])
    return {"surface": fitted, "expiries": [{"expiry": e.isoformat(), "tau": t} for e, t, _ in ends]}


def test_the_expected_move_of_sinclairs_example(db, monkeypatch):
    _priced(db, monkeypatch)
    m = agenda.move("AAA", _surface(), DAY + 30 * D, NOW)
    assert m["implied_move"] == pytest.approx(0.064, abs=0.001) and m["between"] == pytest.approx(0.267, abs=0.001)
    assert m["implied_move"] == pytest.approx(0.0805 * math.sqrt(2 / math.pi), abs=0.001) and m["past"]["n"] == 8


def test_volatility_is_sold_over_results_only_when_it_pays(db, monkeypatch):
    until = DAY + 18 * D
    assert "not in the asset list" in agenda.sells_event("QQZZ", until, _surface, 0.0, NOW)
    _priced(db, monkeypatch)                      # past 5.0%, expected 6.4%
    assert agenda.sells_event("AAA", until, _surface, 0.01, NOW) is None
    assert "past results moved it 5.0%" in agenda.sells_event("AAA", until, _surface, 0.02, NOW)
    assert "no event is priced" in agenda.sells_event("AAA", until, lambda: _surface(0.35, 0.35), 0.0, NOW)
    assert agenda.sells_event("AAA", DAY + 5 * D, lambda: 1 / 0, 0.0, NOW) is None, "it expires before the results; the surface is not even asked"


def test_seven_past_results_are_shown_and_not_scored(db, monkeypatch):
    _priced(db, monkeypatch, n=7)
    assert agenda.move("AAA", _surface(), DAY + 30 * D, NOW)["past"]["n"] == 7
    assert "only 7 past moves" in agenda.sells_event("AAA", DAY + 18 * D, _surface, 0.0, NOW)


def test_an_unknown_calendar_makes_positions_smaller(monkeypatch):
    from agent import macro_calendar as mc
    monkeypatch.setattr(mc, "get_db", lambda write=False: None)
    monkeypatch.setattr(mc.register, "agent_names", lambda: [])
    monkeypatch.setattr(mc.agenda, "refresh", lambda names, now: {})
    monkeypatch.setattr(mc.agenda, "reports", lambda until, now: ([], ["nobody knows"]))
    out = mc.MacroCalendarAgent()._run(7, NOW)
    assert out["pre_event_signals"] == {mc.UNKNOWN: -0.15} and out["upcoming"] == [] and out["why"]


def test_the_cut_before_a_report_holds_in_every_cycle():
    """It was thrown away after the cycle that read the calendar, so eleven of twelve cycles traded in full size."""
    import asyncio

    from agent import macro_calendar as mc
    from orchestrator import Orchestrator

    o = Orchestrator.__new__(Orchestrator)
    shown = []

    class Broken:
        async def run(self, lookahead_days): raise OSError("no network")

    async def cache(result): shown.append(result)
    o.macro_agent, o._cache_macro = Broken(), cache
    got = asyncio.run(o._read_macro())
    assert got["pre_event_signals"] == {mc.UNKNOWN: -0.15} and shown == [got]
    import inspect
    body = inspect.getsource(Orchestrator._cycle)
    assert "macro_result = self._macro" in body
