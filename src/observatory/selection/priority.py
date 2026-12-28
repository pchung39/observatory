"""What matters most to the user, once the answers are right.

Two kinds of numbers, never mixed:
- before a run, a host's published price and speed: they only decide who gets to try
- after a run, what we measured on the user's own tests: it decides ties and the winner
"""

import statistics
from collections.abc import Iterable

from observatory.contracts import Trial
from observatory.contracts.workload import Priority
from observatory.selection.eligibility import Candidate
from observatory.selection.profile import Profile

SPEED = ("first_word", "full_answer")


def expected(c: Candidate, prof: Profile, priority: Priority) -> float | None:
    """What a typical call should take on this host: ms for a speed, else dollars. Lower is
    better; None when its host publishes no speed."""
    e = c.endpoint
    if priority == "first_word":
        return e.latency_ms
    if priority == "full_answer":
        if e.latency_ms is None or not e.throughput_tps:
            return None
        return e.latency_ms + prof.typical_output / e.throughput_tps * 1000
    return c.call_cost


def fact(value: float | None, priority: Priority) -> str | None:
    """That number as shown. The public score speaks for quality."""
    if value is None or priority == "quality":
        return None
    if priority == "cost":
        per_1000 = value * 1000
        return f"${per_1000:.{2 if per_1000 >= 0.1 else 3}f} per 1,000 calls"
    s = value / 1000
    return f"{s:.{2 if s < 1 else 1}f} s " + (
        "to first word" if priority == "first_word" else "for a full answer")


def measured(trials: Iterable[Trial], priority: Priority) -> float | None:
    """The same, from finished calls of our own. The median, so one slow call decides nothing."""
    done = [t for t in trials if t.status == "ok"]
    if priority in SPEED:
        times = [t.first_content_ms if priority == "first_word" else t.total_ms for t in done]
        known = [t for t in times if t is not None]
        return statistics.median(known) if known else None
    costs = [t.cost_usd for t in done if t.cost_usd is not None]
    return statistics.fmean(costs) if costs else None
