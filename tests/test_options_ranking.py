"""The order of option ideas: what each is worth after costs, for each dollar that it can lose (plan BR8)."""
from agent.option_signal import _dedupe_cards, _hedge_requirement, _rank


def card(edge, max_loss, worth_it=True, **more):
    return {"strategy": "x", "expiration": "2027-01-15", "contract_type": "call", "max_loss": max_loss, "worth_it": worth_it, "value": {"edge": edge}, **more}


def test_what_is_worth_its_price_comes_first_and_the_risk_counts():
    small, large, dear, unknown = card(20, 400), card(40, 4000), card(-5, 100, False), card(None, 100, False)
    assert sorted([unknown, dear, large, small], key=_rank) == [small, large, dear, unknown]


def test_of_two_copies_the_better_one_stays():
    assert _dedupe_cards([card(5, 400), card(20, 400), card(None, 400, False)]) == [card(20, 400)]


def test_hedge_requirement_flags_short_gamma_in_stress():
    h = _hedge_requirement("short_straddle", [], "HighVolatility")
    assert h["hedge_req"] is True
    assert "hedge" in h["hedge_reason"].lower()
    # Hedge vehicles themselves are not flagged for re-hedging.
    h2 = _hedge_requirement("put_spread_hedge", [], "Crisis")
    assert h2["hedge_req"] is False


def test_hedge_requirement_calm_regime():
    h = _hedge_requirement("cash_secured_put", [], "Neutral")
    assert h["hedge_req"] is False
