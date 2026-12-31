"""Direction of credit evidence (plan DR4): alpha counts evidence for default."""

import pytest
from scipy.stats import beta

from creditgraph.services.bayesian import update_with_evidence


def pd_after(kind, n, prior=0.10):
    return update_with_evidence(prior, [{"type": kind, "strength": 1.0}] * n)


def test_liabilities_raise_and_collateral_lowers_the_probability():
    """Regression: the two were swapped, so debt made a borrower look safer."""
    assert pd_after("liability", 10)["outputs"]["posterior_pd"] == pytest.approx(0.40)
    assert pd_after("collateral", 10)["outputs"]["posterior_pd"] == pytest.approx(2 / 30, abs=1e-6)
    for worse, better in (("liability", "collateral"), ("exposure", "attestation")):
        up = [pd_after(worse, n)["outputs"]["posterior_pd"] for n in range(1, 8)]
        down = [pd_after(better, n)["outputs"]["posterior_pd"] for n in range(1, 8)]
        assert up == sorted(up) and down == sorted(down, reverse=True)


def test_prior_and_interval_are_reported_exactly():
    r = pd_after("liability", 10)
    assert (r["parameters"]["prior_alpha"], r["parameters"]["prior_beta"]) == (2.0, 18.0)
    ci = r["outputs"]["confidence_interval_95"]
    assert beta.cdf(ci["lower"], 12, 18) == pytest.approx(0.025, abs=1e-4)
    assert beta.cdf(ci["upper"], 12, 18) == pytest.approx(0.975, abs=1e-4)


@pytest.mark.parametrize("prior,item", [(0.0, ("liability", 1)), (1.0, ("liability", 1)), (0.1, ("liability", 1.5)),
                                        (0.1, ("liability", float("nan"))), (0.1, ("rumour", 0.5))])
def test_bad_input_is_an_error_not_a_guess(prior, item):
    with pytest.raises(ValueError):
        update_with_evidence(prior, [{"type": item[0], "strength": item[1]}])
