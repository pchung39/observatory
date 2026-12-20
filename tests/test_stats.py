import pytest

from observatory.decisions.stats import (
    cases_needed_quality,
    cases_needed_zero,
    grouped_bootstrap,
    paired_interval,
    upper_bound,
    wilson,
)


def close(a: float, b: float, tol: float = 5e-4) -> bool:
    return abs(a - b) < tol


def test_wilson_reference_values() -> None:
    lo, hi = wilson(5, 10)
    assert close(lo, 0.2366) and close(hi, 0.7634)
    lo, hi = wilson(8, 8)
    assert close(lo, 0.6756) and hi == 1.0
    assert wilson(0, 10)[0] == 0.0 and close(wilson(0, 10)[1], 0.2775)


def test_exact_upper_bound_with_none_seen() -> None:
    assert close(upper_bound(0, 8), 1 - 0.05 ** (1 / 8))  # 0.312: 8 clean cases prove little
    assert close(upper_bound(0, 59), 0.0495)
    assert cases_needed_zero(0.05) == 59


def test_exact_upper_bound_with_some_seen() -> None:
    from math import comb
    p = upper_bound(1, 20)
    cdf = sum(comb(20, i) * p**i * (1 - p) ** (20 - i) for i in range(2))
    assert close(cdf, 0.05, 1e-6) and close(p, 0.2161)


def test_paired_interval_is_honest_with_no_disagreements() -> None:
    lo, hi = paired_interval(both_pass=8, broken=0, fixed=0, both_fail=0)
    assert lo < -0.25 and hi > 0.25  # 8 agreeing cases cannot bound a difference
    assert lo <= 0 <= hi


def test_paired_interval_contains_the_estimate_and_narrows_with_more_cases() -> None:
    small = paired_interval(both_pass=40, broken=2, fixed=6, both_fail=2)
    big = paired_interval(both_pass=400, broken=20, fixed=60, both_fail=20)
    est = (6 - 2) / 50
    assert small[0] < est < small[1] and big[0] < est < big[1]
    assert big[1] - big[0] < small[1] - small[0]
    assert -1 <= small[0] and small[1] <= 1


def test_paired_interval_is_antisymmetric() -> None:
    a = paired_interval(both_pass=30, broken=3, fixed=9, both_fail=8)
    b = paired_interval(both_pass=30, broken=9, fixed=3, both_fail=8)
    assert close(a[0], -b[1], 1e-9) and close(a[1], -b[0], 1e-9)


def test_grouped_bootstrap_is_seeded_and_resamples_groups() -> None:
    diffs = {"g1": [1, 1, 1], "g2": [0, 0], "g3": [-1, 0], "g4": [0], "g5": [1, 0]}
    assert grouped_bootstrap(diffs, seed=7) == grouped_bootstrap(diffs, seed=7)
    lo, hi = grouped_bootstrap(diffs, seed=7)
    assert lo < 4 / 11 < hi
    # one group carrying all the gains: resampling groups keeps the interval wide
    assert lo <= 0


def test_grouped_bootstrap_needs_groups() -> None:
    with pytest.raises(ValueError):
        grouped_bootstrap({}, seed=1)


def test_cases_needed_for_quality() -> None:
    assert cases_needed_quality(1.0, 0.95) == 73  # all pass: Wilson lower bound ≥ 95%
    assert cases_needed_quality(0.9, 0.95) is None  # cannot be shown at that rate
