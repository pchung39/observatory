import shutil
from pathlib import Path

import pytest
import yaml
from typer.testing import CliRunner

from observatory.cli import app
from observatory.contracts import load_project
from observatory.decisions.verify import Finalist, build_verify_plan
from observatory.plan import PlanError
from observatory.runner.run import run_plan, run_workload
from observatory.runner.store import Store

EXAMPLE = Path(__file__).parent.parent / "examples" / "support-logs"
cli = CliRunner()


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    dst = tmp_path / "support-logs"
    shutil.copytree(EXAMPLE, dst, ignore=shutil.ignore_patterns("runs"))
    run_workload(load_project(dst / ".observatory"), "deployment-lookup", run_id="s")
    return dst


def project(repo: Path):
    return load_project(repo / ".observatory")


def edit(repo: Path, file: str, fn) -> None:
    path = repo / ".observatory" / file
    data = yaml.safe_load(path.read_text())
    fn(data)
    path.write_text(yaml.safe_dump(data))


def test_a_verify_plan_runs_the_finalist_and_current_model_on_the_holdout(repo: Path) -> None:
    plan = build_verify_plan(project(repo), "s", [Finalist(deployment_id="cand-b")],
                             budget_usd=None)
    assert plan.kind == "verify" and plan.split == "holdout"
    assert [d.id for d in plan.deployments] == ["incumbent", "cand-b"]
    assert plan.screen_run == "s" and plan.finalists[0].deployment_id == "cand-b"
    assert plan.acceptance is not None and plan.acceptance["min_quality"] == 0.95
    assert plan.holdout_spent == []
    assert len(plan.case_ids) == 8


def test_verify_needs_acceptance_criteria(repo: Path) -> None:
    edit(repo, "workloads.yaml", lambda d: d["workloads"][0].pop("acceptance"))
    with pytest.raises(PlanError, match="acceptance"):
        build_verify_plan(project(repo), "s", [Finalist(deployment_id="cand-b")],
                          budget_usd=None)


def test_a_finalist_must_come_from_the_screen(repo: Path) -> None:
    run_workload(project(repo), "deployment-lookup", deployment_ids=["incumbent", "cand-a"],
                 run_id="s2")
    with pytest.raises(PlanError, match="cand-b was not in screen run s2"):
        build_verify_plan(project(repo), "s2", [Finalist(deployment_id="cand-b")],
                          budget_usd=None)


def test_variants_wait_for_investigations(repo: Path) -> None:
    with pytest.raises(PlanError, match="investigation"):
        build_verify_plan(project(repo), "s", [Finalist(deployment_id="cand-b", variant="v1")],
                          budget_usd=None)


def _verified(repo: Path) -> None:
    p = project(repo)
    run_plan(p, build_verify_plan(p, "s", [Finalist(deployment_id="cand-b")], budget_usd=None),
             run_id="v1")


def test_a_finalist_changed_after_a_holdout_run_spends_the_holdout(repo: Path) -> None:
    _verified(repo)
    edit(repo, "deployments.yaml",
         lambda d: d["deployments"][2].update(params={"temperature": 0}))
    plan = build_verify_plan(project(repo), "s", [Finalist(deployment_id="cand-b")],
                             budget_usd=None)
    assert any("cand-b changed since holdout run v1" in s for s in plan.holdout_spent)


def test_moving_the_bar_after_a_holdout_run_spends_the_holdout(repo: Path) -> None:
    _verified(repo)
    edit(repo, "workloads.yaml",
         lambda d: d["workloads"][0]["acceptance"].update(min_quality=0.8))
    plan = build_verify_plan(project(repo), "s", [Finalist(deployment_id="cand-b")],
                             budget_usd=None)
    assert any("acceptance criteria changed" in s for s in plan.holdout_spent)


def test_an_unchanged_rerun_does_not_spend_it(repo: Path) -> None:
    _verified(repo)
    plan = build_verify_plan(project(repo), "s", [Finalist(deployment_id="cand-b")],
                             budget_usd=None)
    assert plan.holdout_spent == []


def test_cli_verify_runs_and_records_a_verify_run(repo: Path) -> None:
    r = cli.invoke(app, ["verify", "--run", "s", "--finalist", "cand-b", "--project",
                         str(repo), "--view", "plain"])
    assert r.exit_code == 0, r.output
    s = Store(repo / ".observatory" / "runs" / "observatory.db")
    try:
        kinds = [run.kind for run in s.list_runs()]
    finally:
        s.close()
    assert "verify" in kinds


def test_a_holdout_screen_warns_that_it_spends_those_groups(repo: Path) -> None:
    from observatory.plan import build_plan
    plan = build_plan(project(repo), "deployment-lookup", split="holdout")
    assert any("holdout" in w and "verify" in w for w in plan.warnings)


def test_groups_seen_before_are_left_out_of_verification(repo: Path) -> None:
    run_workload(project(repo), "deployment-lookup", split="holdout",
                 deployment_ids=["incumbent"], run_id="peek")
    with pytest.raises(PlanError, match="no unseen holdout groups"):
        build_verify_plan(project(repo), "s", [Finalist(deployment_id="cand-b")],
                          budget_usd=None)


def test_one_exposed_case_removes_its_whole_group(repo: Path) -> None:
    from observatory.plan import build_plan
    p = project(repo)
    peek = build_plan(p, "deployment-lookup", split="holdout", case_ids=["reports-alias"],
                      kind="probe")
    run_plan(p, peek, run_id="peek")
    plan = build_verify_plan(project(repo), "s", [Finalist(deployment_id="cand-b")],
                             budget_usd=None)
    assert "reports-alias" not in plan.case_ids and len(plan.case_ids) == 7
    assert plan.exposed == {"reports": "reports-alias in probe run peek"}
    assert any("left out" in w and "reports" in w for w in plan.warnings)
    assert plan.holdout_spent == []


def test_a_verify_run_after_exposure_is_contaminated(repo: Path) -> None:
    from observatory.decisions.verify import contamination
    from observatory.plan import build_plan
    p = project(repo)
    plan = build_verify_plan(p, "s", [Finalist(deployment_id="cand-b")], budget_usd=None)
    peek = build_plan(p, "deployment-lookup", split="holdout", case_ids=["edge-match"],
                      kind="probe")
    run_plan(p, peek, run_id="peek")
    run_plan(project(repo), plan, run_id="v")
    found = contamination(project(repo), "v")
    assert found == ["group edge was seen before this run: edge-match in probe run peek"]
