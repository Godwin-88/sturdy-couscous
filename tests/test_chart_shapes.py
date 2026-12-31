"""Chart shapes against hand-worked examples and conservation rules (nothing created, nothing lost)."""
import math
import random

import pytest

from common import chart_shapes as cs


def closes(*xs):
    return [{"t": f"2026-01-{i + 1:02d}", "o": x, "h": x, "l": x, "c": x, "v": 1.0} for i, x in enumerate(xs)]


def walk(n=300, seed=1, p=100.0):
    rnd, out = random.Random(seed), []
    for i in range(n):
        o, c = p, p * math.exp(rnd.gauss(0, 0.01))
        out.append({"t": f"{i:05d}", "o": o, "h": max(o, c) * 1.002, "l": min(o, c) * 0.998, "c": c, "v": rnd.uniform(1, 9)})
        p = c
    return out


def test_atr_by_hand():
    bars = [{"t": "", "o": 9, "h": 10, "l": 8, "c": 9, "v": 1}, {"t": "", "o": 12, "h": 13, "l": 12, "c": 12, "v": 1},
            {"t": "", "o": 12, "h": 12, "l": 11, "c": 11, "v": 1}]
    assert cs.true_ranges(bars) == [2, 4, 1]            # the gap up counts: 13 - 9
    assert cs.atr(bars, 2) == pytest.approx((3 * 1 + 1) / 2)
    with pytest.raises(cs.NotEnough):
        cs.atr(bars, 14)


def test_nice_step():
    assert [cs.nice_step(x) for x in (0.9, 1, 1.1, 2.1, 3, 6, 23)] == [1, 1, 2, 2.5, 5, 10, 25]
    with pytest.raises(cs.NotEnough):
        cs.nice_step(0)


def test_renko_needs_two_boxes_to_turn():
    b = cs.renko(closes(100, 103, 102, 101), 1)
    assert [(x["lo"], x["hi"], x["up"]) for x in b] == [(100, 101, True), (101, 102, True), (102, 103, True), (101, 102, False)]
    assert cs.renko(closes(100, 100.9), 1) == []


def test_renko_bricks_join_and_do_not_drift():
    b = cs.renko(walk(), 0.2)
    assert len(b) > 300
    for a, z in zip(b, b[1:]):
        assert z["hi"] - z["lo"] == pytest.approx(0.2)
        if a["up"] == z["up"]:
            assert (z["lo"] == a["hi"]) if z["up"] else (z["hi"] == a["lo"])


def test_renko_refuses_a_size_that_would_draw_thousands():
    with pytest.raises(cs.NotEnough, match="larger"):
        cs.renko(walk(), 0.0001)


def test_point_and_figure_by_hand():
    # up to 105, 103 is only two boxes back, 102 is three: a column of O from 104 to 102; then up from 103
    c = cs.point_and_figure(closes(100, 105, 103, 102, 104, 106), 1, 3)
    assert [(x["up"], x["lo"], x["hi"]) for x in c] == [(True, 101, 105), (False, 102, 104), (True, 103, 106)]


def test_point_and_figure_columns_alternate_and_are_long_enough():
    c = cs.point_and_figure(walk(600), 0.5, 3)
    assert len(c) > 4
    for a, b in zip(c, c[1:]):
        assert a["up"] != b["up"] and b["hi"] - b["lo"] + 1 >= 3


def test_joined_bars_keep_volume_and_extremes():
    src = walk()
    for out in (cs.range_bars(src, 3.0), cs.accumulate(src, lambda c: False)):
        assert sum(b["v"] for b in out) == pytest.approx(sum(b["v"] for b in src))
        assert max(b["h"] for b in out) == max(b["h"] for b in src) and min(b["l"] for b in out) == min(b["l"] for b in src)
        assert out[0]["o"] == src[0]["o"] and out[-1]["c"] == src[-1]["c"]
    r = cs.range_bars(src, 3.0)
    assert all(b["h"] - b["l"] >= 3 - 1e-6 for b in r if not b.get("open"))


def test_tick_bars():
    tr = [{"t": str(i), "p": p, "q": 1, "side": "buy"} for i, p in enumerate([5, 7, 4, 6, 9])]
    b = cs.tick_bars(tr, 2)
    assert [(x["o"], x["h"], x["l"], x["c"]) for x in b] == [(5, 7, 5, 7), (4, 6, 4, 6), (9, 9, 9, 9)]
    assert b[-1]["open"] and "open" not in b[0]


def test_value_area_by_hand():
    # total 20, 70% is 14: 8, then 5 above, then 3 below = 16
    assert cs.value_area([1, 3, 8, 5, 2, 1]) == {"poc": 2, "lo": 1, "hi": 3}
    assert cs.value_area([5]) == {"poc": 0, "lo": 0, "hi": 0}
    with pytest.raises(cs.NotEnough):
        cs.value_area([0, 0])


def test_volume_profile_loses_no_volume():
    src = walk()
    p = cs.volume_profile(src)
    assert sum(r["v"] for r in p["rows"]) == pytest.approx(sum(b["v"] for b in src))
    assert all(0 <= r["up"] <= r["v"] + 1e-9 for r in p["rows"])
    inside = sum(r["v"] for r in p["rows"][p["lo"]:p["hi"] + 1])
    assert inside >= 0.7 * sum(b["v"] for b in src) - 1e-6
    flat = [{**b, "h": b["c"], "l": b["c"], "o": b["c"]} for b in src]
    assert sum(r["v"] for r in cs.volume_profile(flat)["rows"]) == pytest.approx(sum(b["v"] for b in src))
    with pytest.raises(cs.NotEnough, match="volume"):
        cs.volume_profile([{**b, "v": 0} for b in src])


def test_market_profile_letters():
    p = cs.market_profile(walk(78), 6)
    s = "".join(r["s"] for r in p["rows"])
    assert set(s) == set(cs.LETTERS[:13])                 # 78 five-minute bars are 13 half hours
    assert all(list(r["s"]) == sorted(set(r["s"])) for r in p["rows"])   # a letter once per row
    assert p["ib_low"] <= p["ib_high"]


def test_footprint_keeps_every_trade():
    rnd = random.Random(3)
    tr = [{"t": str(i), "p": 100 + rnd.gauss(0, 1), "q": rnd.random(), "side": rnd.choice(["buy", "sell"])} for i in range(400)]
    f = cs.footprint(tr)
    cells = [c for col in f["cols"] for c in col["cells"]]
    for side in ("buy", "sell"):
        assert sum(c[side] for c in cells) == pytest.approx(sum(x["q"] for x in tr if x["side"] == side))
    assert all(0 <= c["r"] < f["rows"] for c in cells)


def test_align_fills_nothing_in():
    a = cs.align({"A": closes(1, 2, 3), "B": closes(1, 2, 3)[1:]})
    assert a["t"] == ["2026-01-02", "2026-01-03"]
    with pytest.raises(cs.NotEnough):
        cs.align({"A": closes(1, 2), "B": [{**b, "t": "x" + b["t"]} for b in closes(1, 2)]})


def test_correlation_known_cases():
    a = [b["c"] for b in walk(200)]
    m = cs.correlations({"A": a, "same": [2 * x for x in a], "inverse": [1 / x for x in a], "flat": [5.0] * 200})
    assert m[0][1] == pytest.approx(1) and m[0][2] == pytest.approx(-1) and m[0][3] is None
    with pytest.raises(cs.NotEnough):
        cs.correlations({"A": a[:10], "B": a[:10]})


def test_risk_return_known_case():
    grow = [100 * 1.001 ** i for i in range(253)]
    r = cs.risk_return(grow, 252)
    assert r["vol"] == pytest.approx(0, abs=1e-9) and r["ret"] == pytest.approx(1.001 ** 252 - 1)


def test_rotation_of_an_unchanging_ratio_is_the_centre():
    assert all(p == {"x": 100, "y": 100} for p in cs.rotation([7.0] * 60))
    r = cs.rotation([100 * math.exp(0.002 * i * i / 60) for i in range(60)])
    assert len(r) == 8 and r[-1]["x"] > 100               # gaining on the benchmark is to the right


def test_breadth_counts():
    b = cs.breadth({"A": closes(1, 2, 3), "B": closes(1, 2, 1), "C": closes(1, 1, 1)})
    assert (b["adv"], b["dec"], b["line"]) == ([2, 1], [0, 1], [2, 2])


def test_monthly_returns_multiply_to_the_whole():
    bars = [{"t": f"2026-{m:02d}-{d:02d}", "c": 100 + m * d} for m in (1, 2, 3) for d in (5, 25)]
    r = cs.monthly_returns(bars)
    assert [(x["y"], x["m"]) for x in r] == [(2026, 2), (2026, 3)]
    assert (1 + r[0]["r"]) * (1 + r[1]["r"]) == pytest.approx(bars[-1]["c"] / bars[1]["c"])


def test_drawdown():
    assert cs.drawdown([100, 80, 120, 60]) == pytest.approx([0, -0.2, 0, -0.5])


def test_scaled_lines_all_move_the_same():
    for k in (0.3, 1, 5):
        xs = [100 * math.exp(k * math.log(b["c"] / 100)) for b in walk(250)]
        assert cs.risk_return(cs.scaled(xs, 252), 252)["vol"] == pytest.approx(0.10)
    with pytest.raises(cs.NotEnough):
        cs.scaled([5.0] * 100, 252)


def test_money_put_in_is_not_growth():
    # 100 -> 110 (+10%), 90 put in -> 200, then 200 -> 220 (+10%)
    assert cs.account_growth([100, 110, 200, 220], [0, 0, 90, 0]) == pytest.approx([100, 110, 110, 121])


def test_moving_volatility_last_window_is_the_plain_figure():
    xs = [b["c"] for b in walk(60)]
    v = cs.moving_volatility(xs, 252)
    assert len(v) == 60 and v[:20] == [None] * 20
    assert v[-1] / 100 == pytest.approx(cs.risk_return(xs[-21:], 252)["vol"])


def test_align_takes_the_last_value_of_a_week():
    days = [{"t": d, "c": i} for i, d in enumerate(["2026-01-05", "2026-01-09", "2026-01-12"])]
    weeks = [{"t": "2026-01-05", "c": 50}, {"t": "2026-01-12", "c": 60}]
    a = cs.align({"w": weeks, "d": days}, key=lambda t: "a" if t < "2026-01-10" else "b")
    assert a["c"]["d"] == [1, 2] and a["t"] == ["2026-01-05", "2026-01-12"]


def test_only_the_stale_quote_is_dropped_from_a_smile():
    smile = [(k, 12 + 0.02 * (k - 100) ** 2) for k in range(80, 121)]
    assert cs.in_line(smile) == smile
    bad = [(k, v + 5 if k == 95 else v) for k, v in smile]
    assert cs.in_line(bad) == [p for p in bad if p[0] != 95]
    assert cs.in_line(smile[:4]) == smile[:4]
