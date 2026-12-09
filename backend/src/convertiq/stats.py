"""Statistics used to judge an A/B test. Standard library only.

Every function here is checked against scipy in tests/test_stats.py. The language model never
computes a number: it only receives the results of these functions.
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from statistics import NormalDist

_N = NormalDist()

SRM_FAIL_P = 0.001   # the usual alarm level for a traffic-split mismatch
SRM_WARN_P = 0.01


# ----- chi-square survival function (regularized upper incomplete gamma) -----------------------

def _gamma_lower_series(a: float, x: float) -> float:
    term = 1.0 / a
    total = term
    n = a
    for _ in range(1000):
        n += 1.0
        term *= x / n
        total += term
        if abs(term) < abs(total) * 1e-15:
            break
    return total * math.exp(-x + a * math.log(x) - math.lgamma(a))


def _gamma_upper_cf(a: float, x: float) -> float:
    tiny = 1e-300
    b = x + 1.0 - a
    c = 1.0 / tiny
    d = 1.0 / b
    h = d
    for i in range(1, 1000):
        an = -i * (i - a)
        b += 2.0
        d = an * d + b
        d = tiny if abs(d) < tiny else d
        c = b + an / c
        c = tiny if abs(c) < tiny else c
        d = 1.0 / d
        delta = d * c
        h *= delta
        if abs(delta - 1.0) < 1e-15:
            break
    return math.exp(-x + a * math.log(x) - math.lgamma(a)) * h


def chi2_sf(x: float, df: int) -> float:
    """P(Chi2 with df degrees of freedom >= x)."""
    if df <= 0:
        raise ValueError("df must be positive")
    if x <= 0:
        return 1.0
    a, half = df / 2.0, x / 2.0
    if half < a + 1.0:
        return max(0.0, min(1.0, 1.0 - _gamma_lower_series(a, half)))
    return max(0.0, min(1.0, _gamma_upper_cf(a, half)))


# ----- sample ratio mismatch -----------------------------------------------------------------

@dataclass(frozen=True)
class SrmResult:
    chi2: float
    df: int
    p_value: float
    status: str          # ok | warn | fail
    observed: tuple[int, ...]
    expected: tuple[float, ...]


def srm_check(observed: list[int], ratios: list[float]) -> SrmResult:
    """Did the visitors split across variants the way the plan said they would?"""
    if len(observed) != len(ratios) or len(observed) < 2:
        raise ValueError("need one observed count and one ratio per variant, at least two variants")
    if any(r <= 0 for r in ratios) or any(o < 0 for o in observed):
        raise ValueError("ratios must be positive and counts non-negative")
    total = sum(observed)
    if total == 0:
        raise ValueError("no visitors")
    ratio_sum = sum(ratios)
    expected = [total * r / ratio_sum for r in ratios]
    chi2 = sum((o - e) ** 2 / e for o, e in zip(observed, expected))
    p = chi2_sf(chi2, len(observed) - 1)
    status = "fail" if p < SRM_FAIL_P else "warn" if p < SRM_WARN_P else "ok"
    return SrmResult(chi2, len(observed) - 1, p, status, tuple(observed), tuple(expected))


# ----- comparing two conversion rates --------------------------------------------------------

@dataclass(frozen=True)
class RateTest:
    rate_control: float
    rate_variant: float
    abs_diff: float
    rel_lift: float | None
    z: float
    p_value: float
    ci_low: float        # 95% interval for the absolute difference (variant - control)
    ci_high: float


def two_proportion_test(x_control: int, n_control: int, x_variant: int, n_variant: int) -> RateTest:
    if n_control <= 0 or n_variant <= 0:
        raise ValueError("both arms need visitors")
    if not (0 <= x_control <= n_control and 0 <= x_variant <= n_variant):
        raise ValueError("conversions cannot exceed visitors")
    p1, p2 = x_control / n_control, x_variant / n_variant
    pooled = (x_control + x_variant) / (n_control + n_variant)
    se_pooled = math.sqrt(pooled * (1 - pooled) * (1 / n_control + 1 / n_variant))
    diff = p2 - p1
    z = diff / se_pooled if se_pooled > 0 else 0.0
    p_value = 2 * (1 - _N.cdf(abs(z)))
    se = math.sqrt(p1 * (1 - p1) / n_control + p2 * (1 - p2) / n_variant)
    half = _N.inv_cdf(0.975) * se
    return RateTest(p1, p2, diff, (diff / p1) if p1 > 0 else None, z, p_value, diff - half, diff + half)


@dataclass(frozen=True)
class MeanTest:
    mean_control: float
    mean_variant: float
    abs_diff: float
    z: float
    p_value: float
    ci_low: float
    ci_high: float


def mean_test(n_control: int, sum_control: float, sumsq_control: float,
              n_variant: int, sum_variant: float, sumsq_variant: float) -> MeanTest:
    """Welch test with a normal approximation, from sums, for revenue per visitor."""
    if n_control < 2 or n_variant < 2:
        raise ValueError("need at least two visitors per arm")
    m1, m2 = sum_control / n_control, sum_variant / n_variant
    v1 = max(0.0, (sumsq_control - n_control * m1 * m1) / (n_control - 1))
    v2 = max(0.0, (sumsq_variant - n_variant * m2 * m2) / (n_variant - 1))
    se = math.sqrt(v1 / n_control + v2 / n_variant)
    diff = m2 - m1
    z = diff / se if se > 0 else 0.0
    half = _N.inv_cdf(0.975) * se
    return MeanTest(m1, m2, diff, z, 2 * (1 - _N.cdf(abs(z))), diff - half, diff + half)


# ----- sample size and detectable effect -----------------------------------------------------

def sample_size_per_arm(base_rate: float, rel_mde: float, alpha: float = 0.05, power: float = 0.8) -> int:
    """Visitors needed in each arm to detect a relative lift of rel_mde on base_rate."""
    if not (0 < base_rate < 1) or rel_mde <= 0:
        raise ValueError("base_rate must be in (0,1) and rel_mde positive")
    p1 = base_rate
    p2 = min(0.999999, base_rate * (1 + rel_mde))
    p_bar = (p1 + p2) / 2
    z_a = _N.inv_cdf(1 - alpha / 2)
    z_b = _N.inv_cdf(power)
    num = (z_a * math.sqrt(2 * p_bar * (1 - p_bar)) + z_b * math.sqrt(p1 * (1 - p1) + p2 * (1 - p2))) ** 2
    return math.ceil(num / (p2 - p1) ** 2)


def detectable_rel_lift(base_rate: float, n_per_arm: int, alpha: float = 0.05, power: float = 0.8) -> float:
    """Approximate smallest relative lift this many visitors per arm can reliably detect."""
    if not (0 < base_rate < 1) or n_per_arm <= 0:
        raise ValueError("base_rate must be in (0,1) and n_per_arm positive")
    z = _N.inv_cdf(1 - alpha / 2) + _N.inv_cdf(power)
    return z * math.sqrt(2 * base_rate * (1 - base_rate) / n_per_arm) / base_rate


# ----- extra checks -----------------------------------------------------------------------------

def segment_reversal(segments: dict[str, tuple[int, int, int, int]], overall_diff: float) -> list[str]:
    """Segments whose lift has the opposite sign to the overall lift (a Simpson's paradox signal).

    segments maps name -> (x_control, n_control, x_variant, n_variant).
    A segment counts only when its own difference is itself significant at the 5% level.
    """
    flagged = []
    for name, (xc, nc, xv, nv) in segments.items():
        if nc < 30 or nv < 30:
            continue
        t = two_proportion_test(xc, nc, xv, nv)
        if t.p_value < 0.05 and t.abs_diff * overall_diff < 0:
            flagged.append(name)
    return sorted(flagged)
