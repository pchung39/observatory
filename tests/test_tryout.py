"""The tryout: with more than three open models, each first takes the three most telling tests, and
only the best three take the rest."""

from observatory.contracts import Case, Trial
from observatory.grading import Grade
from observatory.report.terminal import CaseResult
from observatory.selection.tryout import Decision, decide, telling


def _case(cid: str, tag: str = "common", critical: bool = False) -> Case:
    return Case.model_validate({
        "id": cid, "group": cid, "split": "dev", "origin": "written", "critical": critical,
        "tags": [tag], "input": {"q": cid}, "confirmed": True,
        "expect": [{"type": "contains", "value": f"right-{cid}"}]})


# --- which tests --------------------------------------------------------------------------------

def test_critical_tests_come_first_then_different_situations() -> None:
    cases = [_case("a"), _case("b"), _case("c", "edge"), _case("d", "trick", critical=True),
             _case("e", "edge")]
    assert telling(cases) == ["d", "a", "c"]


def test_many_critical_tests_are_spread_over_situations_too() -> None:
    cases = [_case("a", "x", True), _case("b", "x", True), _case("c", "y", True),
             _case("d", "z", True)]
    assert telling(cases) == ["a", "c", "d"]


# --- who goes through ---------------------------------------------------------------------------

CASES = [_case("t1", critical=True), _case("t2"), _case("t3")]


def _took(dep: str, marks: str, cost: float = 0.01) -> dict[str, CaseResult]:
    """One mark a test: + right, x wrong, - no answer."""
    out = {}
    for c, mark in zip(CASES, marks, strict=True):
        outcome = {"+": "pass", "x": "fail", "-": "error"}[mark]
        t = Trial(run_id="r", case_id=c.id, deployment_id=dep, attempt=1, input_hash="h",
                  status="error" if mark == "-" else "ok", cost_usd=cost)
        g = Grade(case_id=c.id, deployment_id=dep, outcome=outcome, detail="",
                  category="wrong_value" if mark == "x" else None)
        out[c.id] = CaseResult(g, t, int(mark == "+"), int(mark != "-"), 1)
    return out


def _decide(current: str = "+++", **marks: tuple[str, float]) -> Decision:
    results = {"current": _took("current", current)} | {
        d: _took(d, m, cost) for d, (m, cost) in marks.items()}
    return decide(CASES, set(), results, "current")


def test_most_right_goes_through_and_ties_go_to_the_cheaper_model() -> None:
    d = _decide(dear=("+++", 0.09), cheap=("+++", 0.01), mid=("+++", 0.05), ok=("++x", 0.001),
                last=("+xx", 0.001))
    assert d.finalists == ["cheap", "mid", "dear"]
    assert d.out["ok"].why == "Got 2 of 3 right; the finalists got more"
    assert set(d.out) == {"ok", "last"}


def test_a_tie_lost_on_price_says_so() -> None:
    d = _decide(a=("+++", 1), b=("+++", 2), c=("+++", 3), e=("+++", 4))
    assert d.out["e"].why == "Got 3 of 3 right, but costs more than the finalists"


def test_a_critical_miss_puts_a_model_out_whatever_its_score() -> None:
    d = _decide(a=("x++", 0.01), b=("+xx", 0.01))
    assert d.finalists == ["b"]
    assert d.out["a"].test == "t1" and "critical test" in d.out["a"].why


def test_a_critical_test_your_own_model_misses_puts_nobody_out() -> None:
    assert _decide("x++", a=("x++", 0.01)).finalists == ["a"]


def test_no_answer_is_never_counted_as_a_wrong_answer() -> None:
    d = _decide(silent=("-++", 0.01), wrong=("+x+", 0.001), dead=("---", 0.001))
    assert d.finalists == ["silent", "wrong"]
    assert d.out["dead"].why == "Its host didn't answer"


def test_a_model_with_nothing_right_never_goes_through() -> None:
    d = _decide("x++", a=("xxx", 0.01))
    assert d.finalists == [] and d.out["a"].why == "Got none of the 3 tests right"
