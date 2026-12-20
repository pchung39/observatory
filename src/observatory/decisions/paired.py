"""Paired comparison: a candidate against the incumbent on the same cases.

Cases where either side errored are "incomplete": listed, not counted, so an
outage never reads as a quality result. On the comparable cases,
fixed − broken equals the change in correct answers.
"""

from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass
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
    critical = [c.case_id for c in cases if c.candidate.outcome == "fail" and (
        c.case_id in critical_cases or c.candidate.category in critical_errors)]
    inc_id = next(iter(inc.values())).deployment_id if inc else ""
    cand_id = next(iter(cand.values())).deployment_id if cand else ""
    return Paired(inc_id, cand_id, cases, critical)
