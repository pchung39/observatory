import shutil
from pathlib import Path

import pytest
from typer.testing import CliRunner

from observatory.cli import app
from observatory.contracts import CaseFile, Trial, load_project
from observatory.grading import grade
from observatory.report.terminal import (
    CaseResult,
    ScreenRow,
    _fail_line,
    _screen_lines,
    build_report,
    screen,
)
from observatory.runner.run import run_workload

EXAMPLE = Path(__file__).parent.parent / "examples" / "support-logs"


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    dst = tmp_path / "support-logs"
    shutil.copytree(EXAMPLE, dst, ignore=shutil.ignore_patterns("runs"))
    return dst


@pytest.fixture
def report(repo: Path) -> str:
    project = load_project(repo / ".observatory")
    run_workload(project, "deployment-lookup", split="dev", run_id="r-golden")
    return build_report(project, "r-golden")


def test_screen_statuses(repo: Path) -> None:
    project = load_project(repo / ".observatory")
    run_workload(project, "deployment-lookup", split="dev", run_id="r")
    s = screen(project, "r")
    assert {d: r.status for d, r in s.items()} == {
        "incumbent": "baseline", "cand-a": "investigate", "cand-b": "incomplete"}
    assert s["cand-a"].passed == 6 and s["cand-a"].graded == 9
    assert s["cand-b"].errors == 2


def test_report_says_it_is_offline_and_dev_only(report: str) -> None:
    assert "offline" in report.lower() and "scripted, not measured" in report
    assert "dev split" in report
    assert "not to decide" in report


def test_report_shows_the_paired_result(report: str) -> None:
    assert "cand-a vs incumbent: fixed 0 · broken 3 · net -3 · 9 comparable" in report
    assert "critical: checkout-lookalike, notifications-lookalike, search-missing" in report


def test_report_explains_the_wrong_environment_failures(report: str) -> None:
    assert "wrong_environment ×3" in report
    assert "checkout-lookalike: answered 'dep-7f3a27', expected 'dep-7f3a21'" in report


def test_report_proposes_the_distractor_test_for_cand_a(report: str) -> None:
    section = report.split("Next tests")[1]
    line = next(x for x in section.splitlines() if x.strip().startswith("cand-a"))
    assert "distractor" in line


def test_report_proposes_schema_mode_for_cand_b(report: str) -> None:
    section = report.split("Next tests")[1]
    assert "schema_mode" in section
    assert "right value in the wrong format" in report


def test_errors_are_shown_not_graded(report: str) -> None:
    assert "infrastructure_failure ×2 (not graded)" in report
    assert "platform-match: offline script: timeout" in report


def test_cli_run_prints_the_report_and_report_reprints_it(repo: Path) -> None:
    runner = CliRunner()
    r = runner.invoke(app, ["run", "--project", str(repo), "--workload", "deployment-lookup",
                            "--run-id", "r-cli"])
    assert r.exit_code == 0, r.output
    assert "cand-a vs incumbent" in r.output
    again = runner.invoke(app, ["report", "r-cli", "--project", str(repo)])
    assert again.exit_code == 0 and again.output == r.output


def test_cli_reports_a_bad_project_clearly(tmp_path: Path) -> None:
    r = CliRunner().invoke(app, ["run", "--project", str(tmp_path), "--workload", "x"])
    assert r.exit_code == 2
    assert "missing file" in r.output


def test_a_run_without_the_incumbent_says_so(repo: Path) -> None:
    project = load_project(repo / ".observatory")
    run_workload(project, "deployment-lookup", split="dev", deployment_ids=["cand-a"],
                 run_id="r-solo")
    text = build_report(project, "r-solo")
    assert "The incumbent (incumbent) was not in this run: nothing to pair with." in text


# --- lines and columns found wrong in the first live run ---

NULL_LOOKUP = CaseFile.model_validate({"version": 1, "workload": "w", "cases": [{
    "id": "c", "group": "g", "split": "dev", "origin": "fixture", "input": {"q": "x"},
    "confirmed": True, "expect": [
        {"type": "json_object"},
        {"type": "field_equals", "field": "deployment_id", "value": None}]}]}).cases[0]


def _result(text: str) -> tuple:
    t = Trial(run_id="r", case_id="c", deployment_id="d", status="ok", output_text=text)
    return CaseResult(grade=grade(NULL_LOOKUP, t), trial=t, passes=0, graded=1, reps=1)


def test_fail_line_says_right_value_for_a_fenced_null() -> None:
    line = _fail_line(NULL_LOOKUP, _result('```json\n{"deployment_id": null}\n```'))
    assert line.startswith("c: right value in the wrong format:")


def test_fail_line_shows_the_wrong_value_inside_a_bad_format() -> None:
    line = _fail_line(NULL_LOOKUP, _result('```json\n{"deployment_id": "dep-api771"}\n```'))
    assert line == "c: wrong format, and answered 'dep-api771', expected null"


def _row(dep: str, passed: int, cost: float | None, status: str = "investigate") -> ScreenRow:
    return ScreenRow(deployment_id=dep, status=status, cases=9, passed=passed, graded=9,
                     errors=0, p50_first_content_ms=269, p50_total_ms=580,
                     cost_per_case=cost, cost_per_pass=cost * 9 / passed if passed and cost
                     else None)


def test_cost_per_pass_is_a_dash_when_nothing_passed() -> None:
    lines = _screen_lines([_row("m", passed=0, cost=0.00002)])
    assert lines[1].split()[-1] == "—"


def test_cost_is_unpriced_only_when_there_is_no_price() -> None:
    lines = _screen_lines([_row("m", passed=3, cost=None)])
    assert lines[1].split()[-2:] == ["unpriced", "unpriced"]


def test_long_deployment_ids_keep_the_columns_aligned() -> None:
    lines = _screen_lines([_row("sonnet", 8, 0.001, "baseline"),
                           _row("mistral-small-3.2", 0, 0.00002)])
    starts = {line.index(s) for line, s in zip(lines[1:], ["baseline", "investigate"],
                                               strict=True)}
    assert len(starts) == 1 and lines[0].index("status") == starts.pop()
