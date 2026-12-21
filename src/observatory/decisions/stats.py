"""Small-sample statistics for the recommendation, stdlib only.

- wilson: an interval for a pass rate that stays inside [0, 1] and is honest at 0 or n.
- upper_bound: the exact one-sided (Clopper-Pearson) bound on a failure rate. With none
  seen in n cases it is 1 - (1 - conf)^(1/n): 8 clean cases still allow 31%.
- paired_interval: Newcombe's method 10 for the difference of paired proportions
  (candidate minus current model). Built from Wilson intervals, it stays wide when the two
  agree on every case, where a bootstrap would collapse to zero width.
- grouped_bootstrap: the same difference, resampling groups of related cases together.
- cases_needed_*: how many cases would settle a requirement if the observed rates held.
"""

import math
import random
from statistics import NormalDist

BOOTSTRAP_REPS = 10_000


def _z(conf: float, two_sided: bool = True) -> float:
    return NormalDist().inv_cdf(1 - (1 - conf) / (2 if two_sided else 1))


def wilson(k: int, n: int, conf: float = 0.95) -> tuple[float, float]:
    if n == 0:
        return 0.0, 1.0
    z, p = _z(conf), k / n
    centre = (p + z * z / (2 * n)) / (1 + z * z / n)
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / (1 + z * z / n)
    lo = 0.0 if k == 0 else max(0.0, centre - half)
    hi = 1.0 if k == n else min(1.0, centre + half)
    return lo, hi


def _binom_cdf(k: int, n: int, p: float) -> float:
    return sum(math.comb(n, i) * p**i * (1 - p) ** (n - i) for i in range(k + 1))


def upper_bound(k: int, n: int, conf: float = 0.95) -> float:
    """The largest failure rate still consistent with k failures in n cases."""
    if n == 0 or k >= n:
        return 1.0
    if k == 0:
        return 1 - (1 - conf) ** (1 / n)
    lo, hi = k / n, 1.0
    for _ in range(100):
        mid = (lo + hi) / 2
        if _binom_cdf(k, n, mid) > 1 - conf:
            lo = mid
        else:
            hi = mid
    return (lo + hi) / 2


def paired_interval(*, both_pass: int, broken: int, fixed: int, both_fail: int,
                    conf: float = 0.95) -> tuple[float, float]:
    """Candidate pass rate minus the current model's, on the same cases (Newcombe 1998)."""
    a, b, c, d = both_pass, broken, fixed, both_fail
    n = a + b + c + d
    if n == 0:
        return -1.0, 1.0
    p1, p2 = (a + c) / n, (a + b) / n
    l1, u1 = wilson(a + c, n, conf)
    l2, u2 = wilson(a + b, n, conf)
    margins = (a + b) * (c + d) * (a + c) * (b + d)
    num = a * d - b * c
    if num > 0:
        num = max(num - n / 2, 0)
    phi = num / math.sqrt(margins) if margins else 0.0
    theta = p1 - p2
    lo = theta - math.sqrt(max(0.0, (p1 - l1) ** 2 - 2 * phi * (p1 - l1) * (u2 - p2)
                               + (u2 - p2) ** 2))
    hi = theta + math.sqrt(max(0.0, (u1 - p1) ** 2 - 2 * phi * (u1 - p1) * (p2 - l2)
                               + (p2 - l2) ** 2))
    return max(-1.0, lo), min(1.0, hi)


def grouped_bootstrap(diffs: dict[str, list[int]], *, seed: int, conf: float = 0.95,
                      reps: int = BOOTSTRAP_REPS) -> tuple[float, float]:
    """Percentile interval for the mean per-case difference (+1 fixed, -1 broken, 0
    unchanged), resampling whole groups so related cases move together."""
    groups = [g for g in diffs.values() if g]
    if not groups:
        raise ValueError("no groups to resample")
    rng = random.Random(seed)
    stats = []
    for _ in range(reps):
        picked = rng.choices(groups, k=len(groups))
        total, count = sum(sum(g) for g in picked), sum(len(g) for g in picked)
        stats.append(total / count)
    stats.sort()
    tail = (1 - conf) / 2
    return stats[int(tail * reps)], stats[min(reps - 1, int((1 - tail) * reps))]


def cases_needed_zero(max_rate: float, conf: float = 0.95) -> int:
    """Clean cases needed for the exact bound to fall to max_rate."""
    return math.ceil(math.log(1 - conf) / math.log(1 - max_rate))


def cases_needed_quality(rate: float, minimum: float, conf: float = 0.95,
                         limit: int = 100_000) -> int | None:
    """Cases needed for the Wilson lower bound to reach minimum, if the rate held."""
    if rate <= minimum:
        return None
    for n in range(1, limit):
        if wilson(round(rate * n), n, conf)[0] >= minimum:
            return n
    return None


def cases_needed_loss(*, both_pass: int, broken: int, fixed: int, both_fail: int,
                      groups: dict[str, list[int]], max_loss: float, conf: float = 0.95,
                      limit: int = 20_000) -> int | None:
    """Comparable cases needed for the loss interval to clear -max_loss, if the observed
    pattern held. None when it cannot clear (the observed loss is already at or beyond the
    limit) or would need more than `limit` cases: unresolved, not a promise.

    It projects the verification method itself, the wider of two intervals:
    - the paired (Newcombe) interval, on the observed proportions scaled to n cases;
    - the grouped bootstrap, through its large-sample form: copying the observed groups k
      times divides the cluster-robust variance of the mean difference by k. Related cases
      that disagree together therefore need more cases than independent ones.
    """
    n0 = both_pass + broken + fixed + both_fail
    if n0 == 0:
        return None
    est = (fixed - broken) / n0
    room = est + max_loss
    if room <= 0:
        return None

    def paired_clears(n: int) -> bool:
        a, b, c = (round(x * n / n0) for x in (both_pass, broken, fixed))
        return paired_interval(both_pass=a, broken=b, fixed=c, both_fail=max(n - a - b - c, 0),
                               conf=conf)[0] >= -max_loss

    paired_n = next((n for n in range(n0, limit + 1) if paired_clears(n)), None)
    if paired_n is None:
        return None
    used = [g for g in groups.values() if g]
    total = sum(len(g) for g in used)
    resid = sum((sum(g) - est * len(g)) ** 2 for g in used)
    if resid == 0:
        return paired_n
    if len(used) < 2:
        return None  # one group: its spread cannot be estimated
    variance = resid / total**2 * len(used) / (len(used) - 1)
    grouped_n = math.ceil(total * _z(conf) ** 2 * variance / room**2)
    needed = max(paired_n, grouped_n)
    return needed if needed <= limit else None
