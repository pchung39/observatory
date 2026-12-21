import shutil
from pathlib import Path

import pytest

from observatory.contracts import load_project
from observatory.runner.run import run_workload
from observatory.selection.profile import profile

EXAMPLE = Path(__file__).parent.parent / "examples" / "support-logs"


@pytest.fixture
def project(tmp_path: Path):
    dst = tmp_path / "support-logs"
    shutil.copytree(EXAMPLE, dst, ignore=shutil.ignore_patterns("runs"))
    return load_project(dst / ".observatory")


def test_profile_before_any_run_comes_from_cases_and_config(project) -> None:
    p = profile(project, "deployment-lookup")
    assert (p.confirmed_cases, p.dev_cases, p.holdout_cases) == (17, 9, 8)
    assert 0 < p.input_tokens_p95 <= p.input_tokens_max
    assert p.needs_json and p.needs_schema and not p.needs_tools
    assert p.output_cap == 512  # no run yet: the default cap
    assert p.context_needed >= int(p.input_tokens_max * 1.25) + p.output_cap
    assert p.calls_per_day == 4000
    assert p.critical_errors == ["wrong_environment"]
    assert p.incumbent_cost_source == "estimated" and p.incumbent_cost_per_call > 0
    assert p.findings == []


def test_profile_learns_from_runs(project) -> None:
    run_workload(project, "deployment-lookup", split="dev", run_id="r1")
    p = profile(project, "deployment-lookup")
    assert p.incumbent_cost_source == "measured"
    assert p.incumbent_cost_per_call == pytest.approx(0.0008, rel=0.05)
    assert p.monthly_cost == pytest.approx(p.incumbent_cost_per_call * 4000 * 30)
    by_model = {f.model: f for f in p.findings}
    assert set(by_model) == {"open-model-a", "open-model-b"}  # candidates only
    assert by_model["open-model-a"].categories == {"wrong_environment": 3}
    assert by_model["open-model-a"].run_id == "r1"
    assert by_model["open-model-b"].categories == {"bad_format": 2}
    assert by_model["open-model-b"].errors == 2
    assert p.failure_modes == {"wrong_environment": 3, "bad_format": 2}
    assert p.screened_models == {"open-model-a", "open-model-b"}


def test_latest_run_per_model_wins(project) -> None:
    run_workload(project, "deployment-lookup", split="dev", run_id="r1")
    run_workload(project, "deployment-lookup", split="dev", run_id="r2")
    p = profile(project, "deployment-lookup")
    assert {f.run_id for f in p.findings} == {"r2"}


def test_findings_carry_the_current_models_score_in_the_same_run(tmp_path) -> None:
    import shutil
    from pathlib import Path

    from observatory.contracts import load_project
    from observatory.runner.run import run_workload
    from observatory.selection.profile import profile
    src = Path(__file__).parent.parent / "examples" / "support-logs"
    repo = tmp_path / "s"
    shutil.copytree(src, repo, ignore=shutil.ignore_patterns("runs"))
    p = load_project(repo / ".observatory")
    run_workload(p, "deployment-lookup", run_id="r")
    found = {f.deployment_id: f for f in profile(p, "deployment-lookup").findings}
    assert found["cand-a"].current_passed == 9


def test_findings_ignore_screens_run_on_the_holdout(tmp_path) -> None:
    import shutil
    from pathlib import Path

    from observatory.contracts import load_project
    from observatory.runner.run import run_workload
    from observatory.selection.profile import profile
    src = Path(__file__).parent.parent / "examples" / "support-logs"
    repo = tmp_path / "s"
    shutil.copytree(src, repo, ignore=shutil.ignore_patterns("runs"))
    p = load_project(repo / ".observatory")
    run_workload(p, "deployment-lookup", run_id="dev-run")
    run_workload(p, "deployment-lookup", split="holdout", run_id="holdout-run")
    assert {f.run_id for f in profile(p, "deployment-lookup").findings} == {"dev-run"}
