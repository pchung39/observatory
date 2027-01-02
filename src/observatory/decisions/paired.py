"""Paired comparison: a candidate against the incumbent on the same cases.

Cases where either side errored are "incomplete": listed, not counted, so an
outage never reads as a quality result. On the comparable cases,
fixed − broken equals the change in correct answers.

A critical test rules a candidate out, unless the incumbent gets it wrong too: then switching
loses nothing, so it is listed as shared.
"""

from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass, field
from typing import Literal

from observatory.grading import Grade

Change = Literal["both_pass", "fixed", "broken", "both_fail", "incomplete"]


@dataclass(frozen=True)
class PairedCase:
    case_id: str
    incumbent: Grade
    candidate: Grade
    change: Change


@dataclass(frozen=True)
class Paired:
    incumbent_id: str
    candidate_id: str
    cases: list[PairedCase]
    critical_failures: list[str]  # case ids
    shared_critical: list[str] = field(default_factory=list)  # critical, and both get it wrong

    def _count(self, change: Change) -> int:
        return sum(c.change == change for c in self.cases)

    @property
    def fixed(self) -> int:
        return self._count("fixed")

    @property
    def broken(self) -> int:
        return self._count("broken")

    @property
    def both_pass(self) -> int:
        return self._count("both_pass")

    @property
    def both_fail(self) -> int:
        return self._count("both_fail")

    @property
    def incomplete(self) -> int:
        return self._count("incomplete")

    @property
    def comparable(self) -> int:
        return len(self.cases) - self.incomplete

    @property
    def net(self) -> int:
        return self.fixed - self.broken

    @property
    def candidate_categories(self) -> dict[str, int]:
        return dict(Counter(c.candidate.category for c in self.cases
                            if c.candidate.outcome == "fail" and c.candidate.category))


def _label(inc: Grade, cand: Grade) -> Change:
    if "error" in (inc.outcome, cand.outcome):
        return "incomplete"
    match (inc.outcome == "pass", cand.outcome == "pass"):
        case (True, True):
            return "both_pass"
        case (False, True):
            return "fixed"
        case (True, False):
            return "broken"
    return "both_fail"


def _shared(c: PairedCase, critical_errors: set[str]) -> bool:
    """Whether the incumbent is as wrong on a critical miss. An incumbent that never answered is
    not, and a mistake that must never happen is shared only if both make the same one."""
    if c.incumbent.outcome != "fail":
        return False
    return (c.candidate.category not in critical_errors
            or c.incumbent.category == c.candidate.category)


def compare(incumbent: Iterable[Grade], candidate: Iterable[Grade], *,
            critical_cases: set[str] | None = None,
            critical_errors: set[str] | None = None) -> Paired:
    inc = {g.case_id: g for g in incumbent}
    cand = {g.case_id: g for g in candidate}
    if set(inc) != set(cand):
        raise ValueError("a paired comparison needs the same cases on both sides")
    critical_cases = critical_cases or set()
    critical_errors = critical_errors or set()
    cases = [PairedCase(cid, inc[cid], cand[cid], _label(inc[cid], cand[cid])) for cid in inc]
    missed = [c for c in cases if c.candidate.outcome == "fail" and (
        c.case_id in critical_cases or c.candidate.category in critical_errors)]
    shared = [c.case_id for c in missed if _shared(c, critical_errors)]
    critical = [c.case_id for c in missed if c.case_id not in shared]
    inc_id = next(iter(inc.values())).deployment_id if inc else ""
    cand_id = next(iter(cand.values())).deployment_id if cand else ""
    return Paired(inc_id, cand_id, cases, critical, shared)
