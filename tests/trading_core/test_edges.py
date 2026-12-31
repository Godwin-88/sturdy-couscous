"""Links between companies with their dates (plan GDR3; agent/trading/edges.py)."""

import io
import random
import zipfile
from datetime import date, datetime, timedelta, timezone

import pytest

from trading import edges as G

T0 = datetime(2026, 11, 2, 15, tzinfo=timezone.utc)
WEEK = timedelta(days=7)
E = G.Edge


def test_a_fund_of_everything_says_little():
    n = 500
    f = {"SPY": (date(2026, 12, 30), {f"S{i:03d}": 1 / n for i in range(n)})}
    assert all(e.weight < 0.01 for e in G.held_with(f)) and max((e.weight for e in G.held_with(f)), default=0) <= 1 / n / n
    small = {"XLE": (date(2026, 12, 30), {"XOM": 0.6, "CVX": 0.4})}
    [e] = G.held_with({**f, **small})[-1:] if False else [e for e in G.held_with(small)]
    assert (e.a, e.b, e.weight, e.since) == ("CVX", "XOM", 0.2, date(2026, 12, 30))


def test_links_by_movement_are_those_left_without_the_market():
    rng = random.Random(1)
    m = [rng.gauss(0, 0.01) for _ in range(252)]
    group = {g: [rng.gauss(0, 0.01) for _ in range(252)] for g in "AB"}
    r = {f"{g}{i}": [1.2 * x + y + rng.gauss(0, 0.004) for x, y in zip(m, group[g])] for g in "AB" for i in range(4)}
    r["SPYLIKE"] = [2 * x for x in m]
    links = G.moves_with(r, m, nearest=3)
    assert {(e.a[0], e.b[0]) for e in links} == {("A", "A"), ("B", "B")} and len(links) == 12     # 2 groups of 4: 6 pairs each
    assert all(0.7 < e.weight <= 1 for e in links)
    alone = {f"N{i}": [x + rng.gauss(0, 0.01) for x in m] for i in range(8)}      # only the market in common
    assert max(e.weight for e in G.moves_with(alone, m)) < 4 / 252 ** 0.5      # 28 pairs: 4 standard errors, false alarm under 0.2%


def test_names_in_the_same_story_three_times():
    s = [{"tickers": {"AAPL", "TSLA"}}] * 3 + [{"tickers": {"AAPL", "SPY"}}] * 2 + [{"tickers": {f"N{i}" for i in range(11)}}] * 5
    assert G.named_with(s) == [E("AAPL", "TSLA", 3.0)]


def test_a_customer_is_read_only_where_it_is_clear():
    find = lambda s: {n for w, n in (("Apple", "AAPL"), ("Tesla", "TSLA"), ("Broadcom", "AVGO")) if w in s}
    t = ("<p>Sales to our largest customer, Apple Inc., accounted for 23.5% of our total net revenue in fiscal 2026.</p> <p>Apple and Tesla represented 40% of net sales.</p> "
         "<p>Tesla accounted for 12% of revenue and 14% of revenue in the prior year.</p> <p>Broadcom designs chips. Margins were 60% of sales.</p>")
    assert G.supplies(t, "AVGO", find) == {"AAPL": 0.235}


def workbook(rows, day="30-Dec-2026"):
    grid = [["Fund Name:", "x"], ["Holdings:", f"As of {day}"], ["Name", "Ticker", "Weight"], *rows]
    cell = lambda c, r, v: f'<c r="{c}{r}" t="inlineStr"><is><t>{v}</t></is></c>'
    sheet = "".join(f'<row r="{i}">' + "".join(cell("ABC"[j], i, v) for j, v in enumerate(r)) + "</row>" for i, r in enumerate(grid, 1))
    ns = 'xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"'
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w") as z:
        z.writestr("xl/sharedStrings.xml", f"<sst {ns}/>")
        z.writestr("xl/worksheets/sheet1.xml", f"<worksheet {ns}><sheetData>{sheet}</sheetData></worksheet>")
    return b.getvalue()


def test_a_fund_file_is_read_whole_or_not_at_all():
    rows = [[f"n{i}", f"AB{chr(65 + i)}", "9.9"] for i in range(10)] + [["Cash", "-", "1.0"], ["Contra", "2602335D", "3.0E-6"]]
    day, held = G.read_fund(workbook(rows))
    assert day == date(2026, 12, 30) and len(held) == 10 and held["ABA"] == pytest.approx(0.099)
    with pytest.raises(ValueError):
        G.read_fund(workbook(rows[:6]))


# ── dates ────────────────────────────────────────────────────────────────────
def weights(conn, t, **kw):
    return {(e["from_symbol"], e["to_symbol"]): e["weight"] for e in G.at(conn, t, **kw)}


def test_any_past_day_reads_the_same_for_ever(db):
    G.keep(db, "MOVES_WITH", [E("AAPL", "MSFT", 0.5), E("AAPL", "TSLA", 0.3)], "t", T0)
    before = weights(db, T0 + timedelta(days=1))
    r = G.keep(db, "MOVES_WITH", [E("AAPL", "MSFT", 0.8), E("MSFT", "NVDA", 0.4)], "t", T0 + WEEK)
    assert r == {"new": 1, "changed": 1, "ended": 1, "links": 2}
    G.keep(db, "MOVES_WITH", [], "t", T0 + 2 * WEEK)
    assert before == weights(db, T0 + timedelta(days=1)) == {("AAPL", "MSFT"): 0.5, ("AAPL", "TSLA"): 0.3}
    assert weights(db, T0 + WEEK + timedelta(days=1)) == {("AAPL", "MSFT"): 0.8, ("MSFT", "NVDA"): 0.4}
    assert weights(db, T0 + 2 * WEEK) == {}
    # what we now know about that first day: the same links, though they have ended since
    assert weights(db, T0 + 3 * WEEK, on=T0.date()) == before


def test_a_small_change_is_no_change(db):
    G.keep(db, "HELD_WITH", [E("AAPL", "MSFT", 0.5)], "t", T0)
    assert G.keep(db, "HELD_WITH", [E("AAPL", "MSFT", 0.505)], "t", T0 + WEEK, 0.01)["changed"] == 0


def test_an_unknown_start_is_today_and_nothing_is_seen_before_it_was_known(db):
    G.keep(db, "SAME_SECTOR", [E("AAPL", "MSFT", 1.0)], "t", T0)
    [e] = G.at(db, T0)
    assert e["valid_from"] == T0.date() and G.at(db, T0 - timedelta(seconds=1)) == []
    with pytest.raises(G.LookAhead):
        G.known_by([e], T0 - timedelta(days=1))
    assert G.known_by([e], T0) == [e]


def test_a_report_counts_from_the_day_it_was_filed(db):
    filed = T0 - timedelta(days=200)
    G.keep(db, "SUPPLIES", [E("SWKS", "AAPL", 0.6, date(2026, 3, 31), filed)], "annual reports", T0)
    assert len(G.at(db, filed + timedelta(days=1))) == 1 and G.at(db, filed - timedelta(days=1)) == []


def test_a_link_cannot_be_rewritten(db):
    import psycopg2
    G.keep(db, "SAME_SECTOR", [E("AAPL", "MSFT", 1.0)], "t", T0)
    db.commit()
    for q, error in (("UPDATE graph_edges SET weight = 2", psycopg2.errors.RaiseException), ("DELETE FROM graph_edges", psycopg2.errors.InsufficientPrivilege)):
        with db.cursor() as cur, pytest.raises(error):
            cur.execute(q)
        db.rollback()


def test_one_failing_source_does_not_stop_the_others(db, monkeypatch):
    monkeypatch.setattr(G, "_funds", lambda: (_ for _ in ()).throw(RuntimeError("503")))
    monkeypatch.setattr(G, "values", lambda c: {})
    G.refresh(T0)
    with db.cursor() as cur:
        cur.execute("SELECT type, says FROM graph_edge_runs")
        says = dict(cur.fetchall())
    assert says["SAME_SECTOR"].startswith("Failed") and says["NAMED_WITH"].startswith("0 links") and says["SUPPLIES"].startswith("Off")
