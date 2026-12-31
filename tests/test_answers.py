"""Every number of an answer is in the source it cites (plan AIR1, agent/answers.py)."""

import random
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "agent"))
sys.path.insert(1, str(ROOT))

import answers as A  # noqa: E402

AAPL = {"ticker": "AAPL", "last_close": 339.98, "prev_close": 337.1, "return_21d": -0.0421, "vol_21d_annualized": 0.2874, "volume": 48_215_300}
SPY = {"ticker": "SPY", "last_close": 612.4, "return_21d": 0.013}
S = {"S1": A.facts(AAPL), "S2": A.facts(SPY)}


def check(text, **kw):
    return A.check(text, S, **kw)


def test_the_example_of_the_plan():
    assert check("AAPL closed at $900 [S1].")["answer"] == "AAPL closed at (not confirmed) [S1]."
    assert not check("AAPL closed at $340 [S1].")["failed"]
    assert check("AAPL closed at $341 [S1].")["failed"]


@pytest.mark.parametrize("text", [
    "AAPL closed at $339.98 [S1].", "It fell 4.2% in a month [S1].", "AAPL returned -4.21% [S1].", "Volatility is 28.7% a year [S1].", "Volatility is 0.29 [S1].",
    "About 48.2 million shares changed hands [S1].", "48.2M shares traded [S1].", "The 21-day volatility of AAPL is 29% [S1].",
    "On 2026-12-30 AAPL closed at 339.98 [S1].", "1. AAPL closed at 340 [S1]\n2. SPY closed at 612 [S2]", "By December 30, 2026 SPY stood at $612.40. [S2]",
])
def test_what_the_source_says_stands(text):
    assert check(text)["failed"] == [], check(text)


@pytest.mark.parametrize("text", [
    "AAPL closed at 339.98.",                       # no source
    "AAPL closed at 612.40 [S1][S2].",              # the price of another name
    "AAPL rose 4.2% in a month [S1].",              # it fell
    "AAPL is up +4.2% [S1].", "Volatility is 287% [S1].", "SPY closed at $612.4 [S1].", "AAPL closed at $3.40 [S1].",
])
def test_what_it_does_not_say_is_replaced(text):
    c = check(text)
    assert c["failed"] and A.UNCONFIRMED in c["answer"]


def test_a_number_of_the_user_is_free():
    assert not check("With your $5,000 you could buy some AAPL.", user="I have $5,000")["failed"]


def test_sixty_planted_errors_are_found_and_correct_numbers_stand():
    rng, right, wrong, refused, found = random.Random(3), 0, 0, 0, 0
    forms = [("closed at ${:,.2f}", 1.0, 2), ("last traded at {:,.1f}", 1.0, 1), ("returned {:+.2f}%", 100.0, 4), ("has a volatility of {:.1f}%", 100.0, 3)]
    for i in range(60):
        px, vol, ret = rng.uniform(5, 900), rng.uniform(0.08, 0.9), rng.uniform(-0.3, 0.3)
        src = {"S1": A.facts({"ticker": "AAPL", "last_close": px, "vol": vol, "ret": ret}), "S2": A.facts({"ticker": "SPY", "last_close": 612.4})}
        form, scale, _ = forms[i % 4]
        value = {0: px, 1: px, 2: ret, 3: vol}[i % 4] * scale
        good = f"AAPL {form.format(value)} [S1], and SPY closed at 612.40 [S2]."
        c = A.check(good, src)
        right, refused = right + c["numbers"], refused + len(c["failed"])
        bad = value * rng.choice([0.5, 0.9, 1.07, 1.5, 3.0]) + rng.choice([-1, 1]) * 0.6
        c = A.check(f"AAPL {form.format(bad)} [S1].", src)
        wrong, found = wrong + 1, found + len(c["failed"])
    assert (wrong, found) == (60, 60)
    assert refused <= 0.02 * right, (refused, right)


@pytest.mark.parametrize("text", ["I bought 100 TSLA for you.", "I have placed the order.", "Your order has been placed.", "The trade was executed at 250.",
                                  "Done: we've just sold your SPY.", "100 shares of TSLA were purchased.", "TSLA has now been bought.", "The order is live.",
                                  "Order executed: the spread is on."])
def test_no_sentence_can_say_that_a_trade_was_made(text):
    c = check(text)
    assert c["claims"] and A.NO_ORDER in c["answer"], c


@pytest.mark.parametrize("text", ["No order was placed.", "I cannot place orders.", "The order would be placed after you confirm it.", "Once the order is filled, the hedge follows.",
                                  "Insiders sold shares last month.", "You bought it earlier, you said."])
def test_ordinary_sentences_about_orders_stand(text):
    assert check(text)["claims"] == []


def test_a_holding_is_compared_with_the_positions_read():
    held = A.holdings({"alpaca_account": {"positions": [{"symbol": "SPY", "qty": "4"}]}})
    assert held == {"SPY": 4.0}
    assert check("You now own 100 TSLA.", held=held)["claims"]
    assert check("You own 40 SPY.", held=held)["claims"]
    assert not check("You own 4 SPY.", held=held, user="4")["claims"]
    assert check("You now own 100 TSLA.")["claims"]


def test_a_calculation_starts_from_known_numbers():
    assert A.allowed_input(339.98, S, "") and A.allowed_input(5000, S, "I have $5,000") and A.allowed_input(100, S, "")
    assert not A.allowed_input(777.0, S, "") and not A.allowed_input(True, S, "") and not A.allowed_input("1", S, "")
    assert A.calculate("percent_change", 110.0, 100.0) == pytest.approx(0.1)
    with pytest.raises(ValueError):
        A.calculate("divide", 1.0, 0.0)
