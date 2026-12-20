import shutil
from pathlib import Path

import pytest
import yaml
from typer.testing import CliRunner

from observatory.cli import app
from observatory.contracts import load_project
from observatory.plan import PlanError, build_plan, load_plan, verify_plan, write_plan

EXAMPLE = Path(__file__).parent.parent / "examples" / "support-logs"
OPENROUTER = {"id": "cand-or", "role": "candidate", "provider": "openai_compat",
              "model": "qwen/qwen3-32b", "base_url": "https://openrouter.ai/api/v1",
              "api_key_env": "OPENROUTER_API_KEY",
              "price": {"input_per_mtok": 0.1, "output_per_mtok": 0.3,
                        "source": "https://openrouter.ai/qwen/qwen3-32b", "as_of": "2026-12-20"}}


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    dst = tmp_path / "support-logs"
    shutil.copytree(EXAMPLE, dst, ignore=shutil.ignore_patterns("runs"))
    return dst


def add_deployment(repo: Path, d: dict) -> None:
    path = repo / ".observatory" / "deployments.yaml"
    data = yaml.safe_load(path.read_text())
    data["deployments"].append(d)
    path.write_text(yaml.safe_dump(data))


def test_offline_plan_sends_nothing_anywhere(repo: Path) -> None:
    plan = build_plan(load_project(repo / ".observatory"), "deployment-lookup", split="dev")
    assert plan.requests == 27
    assert plan.ceiling_usd == 0 and plan.typical_usd == 0
    assert all(d.destination == "offline: nothing leaves this machine" for d in plan.deployments)


def test_real_deployment_plan_counts_requests_costs_and_destinations(repo: Path) -> None:
    add_deployment(repo, OPENROUTER)
    plan = build_plan(load_project(repo / ".observatory"), "deployment-lookup", split="dev",
                      deployment_ids=["incumbent", "cand-or"], repeats=2, budget_usd=1.0)
    d = next(x for x in plan.deployments if x.id == "cand-or")
    assert d.destination == "openrouter.ai"
    assert d.requests == 9 * 2
    assert d.ceiling_usd > d.typical_usd > 0
    assert plan.files_sent == ["logs/auth.log", "logs/checkout.log", "logs/notifications.log",
                               "logs/payments.log", "logs/platform.log", "logs/search.log"]
    assert set(plan.case_hashes) == {c for c in plan.case_ids}


def test_unpriced_real_deployment_is_refused(repo: Path) -> None:
    add_deployment(repo, {k: v for k, v in OPENROUTER.items() if k != "price"})
    with pytest.raises(PlanError, match="cand-or has no price"):
        build_plan(load_project(repo / ".observatory"), "deployment-lookup")


def test_budget_below_ceiling_warns(repo: Path) -> None:
    add_deployment(repo, OPENROUTER)
    plan = build_plan(load_project(repo / ".observatory"), "deployment-lookup",
                      deployment_ids=["cand-or"], budget_usd=0.000001)
    assert any("may pause" in w for w in plan.warnings)


def test_plan_round_trips_and_verifies(repo: Path) -> None:
    project = load_project(repo / ".observatory")
    plan = build_plan(project, "deployment-lookup")
    path = write_plan(project, plan)
    assert path.parent == project.root / "plans"
    again = load_plan(path)
    assert again == plan
    assert verify_plan(project, again) == []


def test_changed_case_or_deployment_is_detected(repo: Path) -> None:
    project = load_project(repo / ".observatory")
    plan = build_plan(project, "deployment-lookup")
    (repo / "logs" / "checkout.log").write_text("changed\n")
    dpath = repo / ".observatory" / "deployments.yaml"
    data = yaml.safe_load(dpath.read_text())
    data["deployments"][1]["model"] = "open-model-z"
    dpath.write_text(yaml.safe_dump(data))
    problems = verify_plan(load_project(repo / ".observatory"), plan)
    assert "case checkout-lookalike changed since the plan" in problems
    assert "case checkout-staging changed since the plan" in problems
    assert "deployment cand-a changed since the plan" in problems


def test_cli_plan_prints_destinations_and_writes_the_file(repo: Path) -> None:
    add_deployment(repo, OPENROUTER)
    r = CliRunner().invoke(app, ["plan", "--project", str(repo), "--workload",
                                 "deployment-lookup", "--deployment", "incumbent",
                                 "--deployment", "cand-or", "--budget-usd", "1"])
    assert r.exit_code == 0, r.output
    assert "openrouter.ai" in r.output and "18 requests" in r.output
    assert "logs/checkout.log" in r.output
    assert len(list((repo / ".observatory" / "plans").glob("*.yaml"))) == 1


def test_describe_keeps_columns_aligned_for_long_names(repo: Path) -> None:
    from observatory.plan import describe
    add_deployment(repo, {**OPENROUTER, "id": "mistral-small-3.2"})
    project = load_project(repo / ".observatory")
    plan = build_plan(project, "deployment-lookup", split="dev",
                      deployment_ids=["incumbent", "mistral-small-3.2"], budget_usd=1.0)
    rows = [x for x in describe(plan, project).splitlines() if "requests   typical" in x]
    assert len(rows) == 2 and len({r.index(" requests") for r in rows}) == 1


def test_renaming_a_deployment_does_not_invalidate_a_plan(repo: Path) -> None:
    project = load_project(repo / ".observatory")
    plan = build_plan(project, "deployment-lookup")
    dpath = repo / ".observatory" / "deployments.yaml"
    data = yaml.safe_load(dpath.read_text())
    data["deployments"][1]["name"] = "Renamed Model"
    dpath.write_text(yaml.safe_dump(data))
    assert verify_plan(load_project(repo / ".observatory"), plan) == []


def test_describe_shows_model_names(repo: Path) -> None:
    from observatory.plan import describe
    project = load_project(repo / ".observatory")
    text = describe(build_plan(project, "deployment-lookup"), project)
    assert "Frontier Model" in text and "Open Model A" in text
