import shutil
from pathlib import Path

import pytest
import yaml

from observatory.contracts import Deployment, load_project
from observatory.plan import PlanError, build_plan
from observatory.runner.offline import OfflineProvider, load_script
from observatory.runner.run import run_plan
from observatory.runner.store import Store

EXAMPLE = Path(__file__).parent.parent / "examples" / "support-logs"
PAID = {"id": "cand-or", "role": "candidate", "provider": "openai_compat",
        "model": "qwen/qwen3-32b", "base_url": "https://openrouter.ai/api/v1",
        "api_key_env": "OPENROUTER_API_KEY",
        "price": {"input_per_mtok": 0.1, "output_per_mtok": 0.3,
                  "source": "test price", "as_of": "2026-12-20"}}


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    dst = tmp_path / "support-logs"
    shutil.copytree(EXAMPLE, dst, ignore=shutil.ignore_patterns("runs"))
    path = dst / ".observatory" / "deployments.yaml"
    data = yaml.safe_load(path.read_text())
    data["deployments"].append(PAID)
    path.write_text(yaml.safe_dump(data))
    return dst


def scripted(d: Deployment, root: Path):
    """Stand-in for a paid provider: replays cand-a's script, no network."""
    name = d.script or "offline/cand-a.yaml"
    return OfflineProvider(load_script(root / name))


def store(repo: Path) -> Store:
    return Store(repo / ".observatory" / "runs" / "observatory.db")


def test_run_plan_runs_exactly_the_plan(repo: Path) -> None:
    project = load_project(repo / ".observatory")
    plan = build_plan(project, "deployment-lookup", deployment_ids=["incumbent", "cand-or"],
                      budget_usd=1.0, max_output_tokens=64)
    run_id = run_plan(project, plan, run_id="r1", provider_factory=scripted)
    s = store(repo)
    run = s.get_run(run_id)
    assert run.plan_id == plan.id and run.status == "done"
    assert run.deployment_ids == ["incumbent", "cand-or"]
    trials = s.trials(run_id)
    assert len(trials) == 18
    assert {t.case_id for t in trials} == set(plan.case_ids)


def test_a_changed_project_refuses_the_plan(repo: Path) -> None:
    project = load_project(repo / ".observatory")
    plan = build_plan(project, "deployment-lookup", deployment_ids=["incumbent"])
    (repo / "logs" / "payments.log").write_text("edited\n")
    with pytest.raises(PlanError, match="case payments-match changed"):
        run_plan(load_project(repo / ".observatory"), plan, run_id="r1")
