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


def _all_pass_needed() -> int | None:
    from observatory.decisions.stats import cases_needed_loss
    return cases_needed_loss(both_pass=8, broken=0, fixed=0, both_fail=0,
                             groups={f"g{i}": [0] for i in range(8)}, max_loss=0.02)


def test_the_paired_lower_bound_first_clears_two_points_at_189_pairs() -> None:
    from observatory.decisions.stats import paired_interval
    assert paired_interval(both_pass=188, broken=0, fixed=0, both_fail=0)[0] < -0.02
    assert paired_interval(both_pass=189, broken=0, fixed=0, both_fail=0)[0] >= -0.02


def test_sizing_agrees_with_the_verification_interval_for_all_pass_pairs() -> None:
    assert _all_pass_needed() == 189


def test_a_loss_already_beyond_the_limit_cannot_be_sized() -> None:
    from observatory.decisions.stats import cases_needed_loss
    assert cases_needed_loss(both_pass=7, broken=1, fixed=0, both_fail=0,
                             groups={"a": [-1, 0], "b": [0, 0], "c": [0, 0], "d": [0, 0]},
                             max_loss=0.02) is None


def test_sparse_disagreement_needs_more_than_none() -> None:
    from observatory.decisions.stats import cases_needed_loss
    one_fixed = cases_needed_loss(both_pass=7, broken=0, fixed=1, both_fail=0,
                                  groups={f"g{i}": [1 if i == 0 else 0] for i in range(8)},
                                  max_loss=0.02)
    assert one_fixed is not None and one_fixed >= 8


def test_clustered_disagreement_needs_at_least_as_many_cases_as_independent() -> None:
    from observatory.decisions.stats import cases_needed_loss
    counts = dict(both_pass=12, broken=2, fixed=2, both_fail=0, max_loss=0.10)
    spread = cases_needed_loss(**counts, groups={f"g{i}": [d] for i, d in
                                                 enumerate([1, 1, -1, -1] + [0] * 12)})
    clustered = cases_needed_loss(**counts, groups={"a": [1, 1], "b": [-1, -1],
                                                    **{f"g{i}": [0, 0] for i in range(6)}})
    assert spread is not None and clustered is not None and clustered > spread


def test_at_the_projected_size_the_real_verification_interval_clears() -> None:
    import math

    from observatory.decisions.stats import cases_needed_loss, grouped_bootstrap
    groups = {"a": [1, 1], "b": [-1, 0], **{f"g{i}": [0, 0] for i in range(6)}}
    n = cases_needed_loss(both_pass=13, broken=1, fixed=2, both_fail=0, groups=groups,
                          max_loss=0.10)
    assert n is not None
    k = math.ceil(n / 16)
    copies = {f"{g}#{i}": v for i in range(k) for g, v in groups.items()}
    assert grouped_bootstrap(copies, seed=1, reps=4000)[0] >= -0.10 - 0.005


def test_sizing_stops_at_a_limit_and_says_unresolved() -> None:
    from observatory.decisions.stats import cases_needed_loss
    assert cases_needed_loss(both_pass=6, broken=1, fixed=1, both_fail=0,
                             groups={f"g{i}": [d] for i, d in enumerate([1, -1] + [0] * 6)},
                             max_loss=0.0001, limit=500) is None
