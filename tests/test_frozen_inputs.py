"""A reprinted decision uses the inputs its run was made with (M5.1)."""

import json
import shutil
from pathlib import Path

import pytest
import yaml

from observatory.contracts import load_project
from observatory.decisions.verify import Finalist, build_verify_plan
from observatory.report.recommendation import build_view, recommendation_text
from observatory.runner.run import run_plan, run_workload

EXAMPLE = Path(__file__).parent.parent / "examples" / "support-logs"


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    dst = tmp_path / "support-logs"
    shutil.copytree(EXAMPLE, dst, ignore=shutil.ignore_patterns("runs"))
    p = load_project(dst / ".observatory")
    run_workload(p, "deployment-lookup", run_id="s")
    plan = build_verify_plan(p, "s", [Finalist(deployment_id="cand-b")], budget_usd=None)
    run_plan(p, plan, run_id="v")
    return dst


def project(repo: Path):
    return load_project(repo / ".observatory")


def edit(repo: Path, file: str, fn) -> None:
    path = repo / ".observatory" / file
    data = yaml.safe_load(path.read_text())
    fn(data)
    path.write_text(yaml.safe_dump(data, sort_keys=False))


def relax(data: dict) -> None:
    data["workloads"][0]["acceptance"].update(
        min_quality=0.5, max_loss=0.5, max_critical_rate=0.5)


def test_every_run_saves_the_inputs_it_used(repo: Path) -> None:
    saved = json.loads((repo / ".observatory/runs/v/inputs.json").read_text())
    assert saved["workload"]["acceptance"]["min_quality"] == 0.95
    assert saved["grader_version"] and saved["cases"]["cases"]
    assert {d["id"] for d in saved["deployments"]} >= {"incumbent", "cand-b"}


def test_loosening_the_bar_does_not_change_an_earlier_decision(repo: Path) -> None:
    before = build_view(project(repo), "v").rec.disposition
    edit(repo, "workloads.yaml", relax)
    view = build_view(project(repo), "v")
    assert before == "insufficient_evidence" == view.rec.disposition
    assert any("acceptance criteria changed" in n for n in view.notes)
    assert any("--revised" in n for n in view.notes)


def test_a_revised_analysis_is_labelled_as_one(repo: Path) -> None:
    edit(repo, "workloads.yaml", relax)
    view = build_view(project(repo), "v", revised=True)
    assert view.revised and view.rec.disposition == "pilot_open_weights"
    text = recommendation_text(project(repo), "v", revised=True)
    assert "REVISED ANALYSIS" in text and "not the decision this run made" in text


def test_relabelling_a_case_does_not_regrade_an_earlier_run(repo: Path) -> None:
    def flip(data: dict) -> None:
        case = next(c for c in data["cases"] if c["id"] == "billing-alias")
        case["expect"][-1]["value"] = "dep-nope"
    before = build_view(project(repo), "v").measures.finalists["cand-b"].passed
    edit(repo, "cases/deployment-lookup.yaml", flip)
    view = build_view(project(repo), "v")
    assert view.measures.finalists["cand-b"].passed == before
    assert any("billing-alias" in n for n in view.notes)


def test_a_run_without_saved_inputs_says_so(repo: Path) -> None:
    (repo / ".observatory/runs/v/inputs.json").unlink()
    view = build_view(project(repo), "v")
    assert any("predates saved inputs" in n for n in view.notes)


def test_an_untouched_project_reports_no_changes(repo: Path) -> None:
    assert build_view(project(repo), "v").notes == []


def test_the_same_evidence_gives_the_same_interval_in_any_run(repo: Path) -> None:
    p = project(repo)
    again = build_verify_plan(p, "s", [Finalist(deployment_id="cand-b")], budget_usd=None)
    run_plan(p, again, run_id="v-again")
    first = build_view(project(repo), "v").measures.finalists["cand-b"].requirement("loss")
    second = build_view(project(repo), "v-again").measures.finalists["cand-b"]
    assert first.interval == second.requirement("loss").interval
