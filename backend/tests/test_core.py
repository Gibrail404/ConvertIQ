import math
import pytest
from scipy import stats as sp

from convertiq import referee, stats
from convertiq.assign import bucket
from convertiq.safefetch import FetchError, check_url


def test_chi2_matches_scipy():
    for x, df in [(0.5, 1), (3.84, 1), (10.0, 3), (25.0, 4)]:
        assert math.isclose(stats.chi2_sf(x, df), sp.chi2.sf(x, df), rel_tol=1e-6)


def test_two_proportion_matches_scipy():
    t = stats.two_proportion_test(250, 5000, 310, 5000)
    z, p = sp.norm.ppf(0.975), None
    pooled = 560 / 10000
    se = math.sqrt(pooled * (1 - pooled) * (2 / 5000))
    assert math.isclose(t.p_value, 2 * sp.norm.sf(abs(0.012 / se)), rel_tol=1e-6)


def test_assignment_is_stable_and_balanced():
    assert bucket("ex1", "v1") == bucket("ex1", "v1")
    ones = sum(bucket("ex1", f"v{i}") for i in range(20000))
    assert abs(ones / 20000 - 0.5) < 0.02


def test_referee_decisions():
    assert referee.judge(20000, 1000, 20000, 1200, rel_mde=0.15).decision == "ship"
    assert referee.judge(20000, 1200, 20000, 1000, rel_mde=0.15).decision == "stop"
    assert referee.judge(20000, 1000, 20000, 1005, rel_mde=0.15).decision == "no_effect"
    assert referee.judge(5000, 250, 4000, 200).decision == "invalid_rerun"        # sample ratio mismatch
    assert referee.judge(100, 5, 100, 9).decision == "keep_running"                # not enough data, no early stop


def test_guard_rejects_an_invented_number():
    v = referee.judge(5000, 250, 5000, 330)
    assert referee.guard(v.text, v.facts)[0]
    assert not referee.guard(v.text + " That is a 87.3 percent improvement.", v.facts)[0]


def test_guard_mutation_check():
    """If the guard were broken (accepting everything) this test would catch it: an invented number must be flagged."""
    v = referee.judge(5000, 250, 5000, 330)
    ok, bad = referee.guard("Revenue will rise by 42.7 percent.", v.facts)
    assert (not ok) and "42.7" in bad


@pytest.mark.parametrize("url", ["ftp://example.com", "http://127.0.0.1:5000", "http://localhost", "http://169.254.169.254/latest", "http://[::1]/", "http://user:pw@example.com"])
def test_ssrf_blocked(url, monkeypatch):
    monkeypatch.setenv("CONVERTIQ_ALLOW_PRIVATE_FETCH", "")
    with pytest.raises(FetchError):
        check_url(url)
