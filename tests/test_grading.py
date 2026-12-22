import shutil
from pathlib import Path

import pytest

from observatory.contracts import CaseFile, Trial, load_project
from observatory.grading import GRADER_VERSION, grade
from observatory.runner.run import run_workload
from observatory.runner.store import Store

EXAMPLE = Path(__file__).parent.parent / "examples" / "support-logs"
FORMAT = [{"type": "json_object"},
          {"type": "json_schema", "schema": {"type": "object", "required": ["deployment_id"]}}]


def make_case(expect: list[dict], **extra: object):
    c = {"id": "c", "group": "g", "split": "dev", "origin": "fixture", "input": {"q": "x"},
         "expect": expect, "confirmed": True, **extra}
    return CaseFile.model_validate({"version": 1, "workload": "w", "cases": [c]}).cases[0]


def ok(text: str, **extra: object) -> Trial:
    return Trial(run_id="r", case_id="c", deployment_id="d", status="ok", output_text=text,
                 **extra)


LOOKUP = make_case(
    [*FORMAT, {"type": "field_equals", "field": "deployment_id", "value": "dep-prod1"}],
    known_wrong=[
        {"field": "deployment_id", "value": "dep-prod7", "category": "wrong_environment"},
        {"field": "deployment_id", "value": None, "category": "missing_id"},
    ],
)


def test_right_answer_passes_every_check() -> None:
    g = grade(LOOKUP, ok('{"deployment_id": "dep-prod1"}'))
    assert g.outcome == "pass" and g.category is None
    assert [r.status for r in g.checks] == ["pass", "pass", "pass"]
    assert g.grader_version == GRADER_VERSION


def test_known_wrong_value_gets_its_category() -> None:
    g = grade(LOOKUP, ok('{"deployment_id": "dep-prod7"}'))
    assert (g.outcome, g.category) == ("fail", "wrong_environment")
    assert g.answer == {"deployment_id": "dep-prod7"}


def test_known_wrong_null_gets_its_category() -> None:
    assert grade(LOOKUP, ok('{"deployment_id": null}')).category == "missing_id"


def test_unknown_wrong_value_is_wrong_value() -> None:
    assert grade(LOOKUP, ok('{"deployment_id": "dep-zzz"}')).category == "wrong_value"


def test_prose_is_bad_format_and_later_checks_do_not_run() -> None:
    g = grade(LOOKUP, ok("The production deployment is dep-prod1."))
    assert (g.outcome, g.category) == ("fail", "bad_format")
    assert [r.status for r in g.checks] == ["fail", "not_run", "not_run"]
    assert "expected value appears in the text" in g.detail


def test_code_fence_is_bad_format() -> None:
    g = grade(LOOKUP, ok('```json\n{"deployment_id": "dep-prod1"}\n```'))
    assert g.category == "bad_format"


def test_schema_violation_is_bad_format() -> None:
    g = grade(LOOKUP, ok('{"id": "dep-prod1"}'))
    assert g.category == "bad_format"
    assert [r.status for r in g.checks] == ["pass", "fail", "not_run"]


def test_failed_attempt_is_infrastructure_not_a_wrong_answer() -> None:
    t = Trial(run_id="r", case_id="c", deployment_id="d", status="error", error="timeout")
    g = grade(LOOKUP, t)
    assert (g.outcome, g.category) == ("error", "infrastructure_failure")
    assert g.checks == []


def test_reasoning_is_stripped_and_flagged() -> None:
    g = grade(LOOKUP, ok('<think>prod or staging?</think>{"deployment_id": "dep-prod1"}'))
    assert g.outcome == "pass" and g.reasoning_stripped


@pytest.mark.parametrize(("check", "text", "status"), [
    ({"type": "field_in", "field": "q", "values": ["a", "b"]}, '{"q": "b"}', "pass"),
    ({"type": "field_in", "field": "q", "values": ["a", "b"]}, '{"q": "c"}', "fail"),
    ({"type": "field_equals", "field": "a.b", "value": 2}, '{"a": {"b": 2}}', "pass"),
    ({"type": "field_equals", "field": "a.b", "value": 2}, '{"a": {}}', "fail"),
    ({"type": "exact_text", "value": "refunds"}, "refunds\n", "pass"),
    ({"type": "exact_text", "value": "refunds"}, "Refunds", "fail"),
    ({"type": "contains", "value": "dep-1"}, "it is dep-1.", "pass"),
    ({"type": "regex", "pattern": r"^dep-\w+$"}, "dep-abc", "pass"),
    ({"type": "regex", "pattern": r"^dep-\w+$"}, "id: dep-abc", "fail"),
])
def test_check_types(check: dict, text: str, status: str) -> None:
    assert grade(make_case([check]), ok(text)).checks[0].status == status


def test_max_output_tokens() -> None:
    c = make_case([{"type": "max_output_tokens", "max": 10}])
    assert grade(c, ok("x", output_tokens=8)).outcome == "pass"
    assert grade(c, ok("x", output_tokens=11)).outcome == "fail"
    unknown = grade(c, ok("x"))
    assert unknown.outcome == "fail" and unknown.category == "unmeasured"


def test_golden_example_grades_tell_the_intended_story(tmp_path: Path) -> None:
    repo = tmp_path / "support-logs"
    shutil.copytree(EXAMPLE, repo, ignore=shutil.ignore_patterns("runs"))
    project = load_project(repo / ".observatory")
    run_id = run_workload(project, "deployment-lookup", split="dev", run_id="r")
    cases = {c.id: c for c in project.cases["deployment-lookup"].cases}
    grades = {(t.deployment_id, t.case_id): grade(cases[t.case_id], t)
              for t in Store(project.root / "runs" / "observatory.db").trials(run_id)}
    assert all(g.outcome == "pass" for (d, _), g in grades.items() if d == "incumbent")
    assert grades[("cand-a", "checkout-lookalike")].category == "wrong_environment"
    assert grades[("cand-a", "search-missing")].category == "wrong_environment"
    assert grades[("cand-b", "payments-alias")].category == "bad_format"
    assert grades[("cand-b", "platform-match")].category == "infrastructure_failure"


# --- answers inside a bad format: diagnostic only, the outcome stays a fail ---

NULL_LOOKUP = make_case(
    [*FORMAT, {"type": "field_equals", "field": "deployment_id", "value": None}])


def test_fenced_null_answer_is_found_and_noted() -> None:
    g = grade(NULL_LOOKUP, ok('```json\n{"deployment_id": null}\n```'))
    assert (g.outcome, g.category) == ("fail", "bad_format")
    assert g.embedded == {"deployment_id": None}
    assert "expected value appears in the text" in g.detail


def test_prose_before_json_is_found_and_noted() -> None:
    text = 'Two services match, so it is ambiguous.\n\n{"deployment_id": null}'
    g = grade(NULL_LOOKUP, ok(text))
    assert g.category == "bad_format" and g.embedded == {"deployment_id": None}
    assert "expected value appears in the text" in g.detail


def test_fenced_wrong_value_is_found_but_not_noted_as_right() -> None:
    g = grade(NULL_LOOKUP, ok('```json\n{"deployment_id": "dep-api771"}\n```'))
    assert g.embedded == {"deployment_id": "dep-api771"}
    assert "expected value appears" not in g.detail


def test_prose_without_json_has_nothing_embedded() -> None:
    g = grade(NULL_LOOKUP, ok("No deployment matches; null."))
    assert g.embedded is None
    assert "expected value appears" not in g.detail


def test_a_strict_pass_has_nothing_embedded() -> None:
    g = grade(NULL_LOOKUP, ok('{"deployment_id": null}'))
    assert g.outcome == "pass" and g.embedded is None


def test_grader_version_is_3() -> None:
    assert GRADER_VERSION == "3"
