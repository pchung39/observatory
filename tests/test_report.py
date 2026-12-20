import shutil
from pathlib import Path

import pytest
from typer.testing import CliRunner

from observatory.cli import app
from observatory.contracts import load_project
from observatory.report.terminal import build_report, screen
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
        "incumbent": "baseline", "cand-a": "advance", "cand-b": "incomplete"}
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
