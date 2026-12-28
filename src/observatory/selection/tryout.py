"""The tryout: every open model takes the few most telling tests, and only the best go on.

Used by the run, the live page and the assessment alike, so they can never disagree about who went
out or why. Fixed rules over graded answers:
- out: missed a critical test the current model got right, or got nothing right
- through: the most tests right, then the fewest wrong, then what the user said matters most, as
  measured on these same tests (for better answers: the public score), then the cheapest
An answer that never came is not a wrong answer.
"""

import math
import statistics
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from observatory.contracts import Case, Trial
from observatory.contracts.workload import Priority

if TYPE_CHECKING:
    from observatory.report.terminal import CaseResult

TESTS = 3  # tests in the tryout
FINALISTS = 3  # at most this many go on to the rest


@dataclass(frozen=True)
class Out:
    why: str  # one short line, as shown
    test: str | None = None  # the critical test it missed


@dataclass(frozen=True)
class Decision:
    finalists: list[str]  # best first
    out: dict[str, Out] = field(default_factory=dict)


def telling(cases: Sequence[Case]) -> list[str]:
    """The tests that say the most in the fewest calls: critical ones first, each from a situation
    not covered yet where there is one, else in the order they were written."""
    left, picked, seen = list(cases), [], set()
    while left and len(picked) < TESTS:
        c = max(left, key=lambda c: (c.critical, not seen & set(c.tags)))  # ties: the first
        left.remove(c)
        picked.append(c.id)
        seen |= set(c.tags)
    return picked


def measured(trials: Iterable[Trial], priority: Priority) -> float | None:
    """How a model did on what matters most, over its finished calls: ms for a speed, else dollars.
    Lower is better. A speed is the median, so one slow call decides nothing."""
    done = [t for t in trials if t.status == "ok"]
    if priority in ("first_word", "full_answer"):
        times = [t.first_content_ms if priority == "first_word" else t.total_ms for t in done]
        known = [t for t in times if t is not None]
        return statistics.median(known) if known else None
    costs = [t.cost_usd for t in done if t.cost_usd is not None]
    return statistics.fmean(costs) if costs else None


def decide(cases: Sequence[Case], critical_errors: set[str],
           results: Mapping[str, Mapping[str, "CaseResult"]], current: str,
           priority: Priority = "cost", scores: Mapping[str, float] | None = None) -> Decision:
    """Who goes on, from each model's results on the tryout tests."""
    scores = scores or {}
    n = len(cases)
    mine = results.get(current, {})
    out: dict[str, Out] = {}
    ranked: list[tuple[int, int, float, float, str]] = []
    for dep, row in results.items():
        if dep == current:
            continue
        marks = {c.id: row[c.id].grade for c in cases if c.id in row}
        right = sum(g.outcome == "pass" for g in marks.values())
        wrong = [c for c in cases if c.id in marks and marks[c.id].outcome == "fail"]
        missed = next((c.id for c in wrong
                       if (c.critical or marks[c.id].category in critical_errors)
                       and c.id in mine and mine[c.id].grade.outcome == "pass"), None)
        costs = [row[i].trial.cost_usd for i in marks if row[i].trial.cost_usd is not None]
        if missed:
            out[dep] = Out("Missed a critical test your model got right", missed)
        elif not right:
            out[dep] = Out(f"Got none of the {n} tests right" if wrong
                           else "Its host didn't answer")
        else:
            cost = statistics.fmean(costs) if costs else 0.0
            matters = (cost if priority == "cost" else -scores.get(dep, -math.inf)
                       if priority == "quality" else
                       measured((row[i].trial for i in marks), priority))
            ranked.append((-right, len(wrong), math.inf if matters is None else matters, cost,
                           dep))
    ranked.sort()
    finalists = [dep for *_, dep in ranked[:FINALISTS]]
    for r, w, m, _, dep in ranked[FINALISTS:]:
        last_r, last_w, last_m, *_ = ranked[FINALISTS - 1]
        why = ("; the finalists got more" if r > last_r else
               "; the finalists got fewer wrong" if w > last_w else
               ", but costs more than the finalists" if priority == "cost" or m == last_m else
               ", but its first word came later" if priority == "first_word" else
               ", but took longer to answer" if priority == "full_answer" else
               ", but has a lower public score" if dep in scores else
               ", but has no public score")
        out[dep] = Out(f"Got {-r} of {n} right{why}")
    return Decision(finalists, out)
