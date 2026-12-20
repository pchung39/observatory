import itertools

import pytest

from observatory.decisions.paired import compare
from observatory.grading import Grade

OUTCOMES = ["pass", "fail", "error"]


def g(case_id: str, dep: str, outcome: str, category: str | None = None) -> Grade:
    if outcome == "fail" and category is None:
        category = "wrong_value"
    if outcome == "error":
        category = "infrastructure_failure"
    return Grade(case_id=case_id, deployment_id=dep, outcome=outcome, category=category,
                 detail="")


def test_each_case_gets_one_label() -> None:
    inc = [g("a", "i", "pass"), g("b", "i", "fail"), g("c", "i", "pass"),
           g("d", "i", "fail"), g("e", "i", "pass")]
    cand = [g("a", "c", "pass"), g("b", "c", "pass"), g("c", "c", "fail", "wrong_environment"),
            g("d", "c", "fail"), g("e", "c", "error")]
    p = compare(inc, cand)
    assert {c.case_id: c.change for c in p.cases} == {
        "a": "both_pass", "b": "fixed", "c": "broken", "d": "both_fail", "e": "incomplete"}
    assert (p.fixed, p.broken, p.net) == (1, 1, 0)
    assert p.comparable == 4 and p.incomplete == 1


@pytest.mark.parametrize("combo", list(itertools.product(OUTCOMES, OUTCOMES, repeat=3)))
def test_fixed_minus_broken_equals_the_change_in_correct_answers(combo: tuple) -> None:
    pairs = list(zip(combo[0::2], combo[1::2], strict=True))
    inc = [g(f"c{i}", "i", a) for i, (a, _) in enumerate(pairs)]
    cand = [g(f"c{i}", "c", b) for i, (_, b) in enumerate(pairs)]
    p = compare(inc, cand)
    both_ok = [(a, b) for a, b in pairs if "error" not in (a, b)]
    delta = sum(b == "pass" for _, b in both_ok) - sum(a == "pass" for a, _ in both_ok)
    assert p.fixed - p.broken == delta


def test_failure_categories_are_counted() -> None:
    inc = [g("a", "i", "pass"), g("b", "i", "pass"), g("c", "i", "pass")]
    cand = [g("a", "c", "fail", "wrong_environment"), g("b", "c", "fail", "wrong_environment"),
            g("c", "c", "fail", "bad_format")]
    assert compare(inc, cand).candidate_categories == {"wrong_environment": 2, "bad_format": 1}


def test_critical_failures_are_flagged() -> None:
    inc = [g("a", "i", "pass"), g("b", "i", "pass")]
    cand = [g("a", "c", "fail", "wrong_environment"), g("b", "c", "fail", "bad_format")]
    p = compare(inc, cand, critical_cases={"b"}, critical_errors={"wrong_environment"})
    assert sorted(p.critical_failures) == ["a", "b"]


def test_cases_must_match() -> None:
    with pytest.raises(ValueError, match="same cases"):
        compare([g("a", "i", "pass")], [g("b", "c", "pass")])
