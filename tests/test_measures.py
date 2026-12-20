import shutil
from pathlib import Path

import pytest

from observatory.contracts import load_project
from observatory.decisions.measures import measure
from observatory.runner.run import run_workload

EXAMPLE = Path(__file__).parent.parent / "examples" / "support-logs"


@pytest.fixture(scope="module")
def m(tmp_path_factory):
    dst = tmp_path_factory.mktemp("m") / "support-logs"
    shutil.copytree(EXAMPLE, dst, ignore=shutil.ignore_patterns("runs"))
    project = load_project(dst / ".observatory")
    run_workload(project, "deployment-lookup", split="holdout", run_id="h")
    return measure(project, "h")


def req(m, dep: str, name: str):
    return next(r for r in m.finalists[dep].requirements if r.name == name)


def test_a_perfect_score_on_8_cases_is_not_proof(m) -> None:
    q = req(m, "cand-b", "quality")
    assert (q.value, q.state) == (1.0, "uncertain")
    assert q.interval is not None and abs(q.interval[0] - 0.6756) < 1e-3
    assert q.needed == 73


def test_the_loss_interval_is_wide_and_uncertain(m) -> None:
    loss = req(m, "cand-b", "loss")
    assert abs(loss.value - 1 / 8) < 1e-9 and loss.state == "uncertain"
    lo, hi = loss.interval
    assert lo < -0.02 < hi


def test_no_critical_failures_still_has_a_bound(m) -> None:
    c = req(m, "cand-b", "critical")
    assert c.value == 0 and c.state == "uncertain" and c.needed == 59
    assert abs(c.interval[1] - (1 - 0.05 ** (1 / 8))) < 1e-9


def test_a_critical_failure_fails(m) -> None:
    c = req(m, "cand-a", "critical")
    assert c.value == 2 and c.state == "fails"
    assert "billing-lookalike" in c.detail


def test_cost_per_successful_task_counts_every_attempt(m) -> None:
    b, cur = m.finalists["cand-b"], m.current
    assert b.cost_per_success is not None and cur.cost_per_success is not None
    assert b.cost_per_success < cur.cost_per_success
    goal = req(m, "cand-b", "goal")
    assert goal.state == "meets" and goal.value > 0.2


def test_latency_uses_client_p95(m) -> None:
    lat = req(m, "cand-b", "latency")
    assert lat.state == "meets" and lat.value is not None and lat.limit == 3000


def test_the_current_model_is_measured_too(m) -> None:
    assert m.current.passed == 7 and m.current.graded == 8


@pytest.fixture(scope="module")
def routed(tmp_path_factory):
    import yaml
    dst = tmp_path_factory.mktemp("r") / "support-logs"
    shutil.copytree(EXAMPLE, dst, ignore=shutil.ignore_patterns("runs"))
    path = dst / ".observatory" / "workloads.yaml"
    data = yaml.safe_load(path.read_text())
    data["workloads"][0]["hybrid"] = [
        {"name": "a-for-easy", "send_to": "cand-a",
         "when": {"service": ["inventory", "reports", "router"]}},
        {"name": "b-for-billing", "send_to": "cand-b", "when": {"service": ["billing"]}}]
    path.write_text(yaml.safe_dump(data))
    project = load_project(dst / ".observatory")
    run_workload(project, "deployment-lookup", split="holdout", run_id="h",
                 deployment_ids=["incumbent", "cand-a"])
    return measure(project, "h")


def test_a_hybrid_takes_each_case_from_the_side_its_rule_picks(routed) -> None:
    h = routed.hybrids["a-for-easy"]
    assert (h.passed, h.graded) == (7, 8)  # edge-ambiguous has no service: current model
    assert h.requirement("critical").value == 0  # cand-a's critical misses stay routed away
    assert h.paired.fixed == 0 and h.paired.broken == 0


def test_a_hybrid_costs_less_than_the_current_model(routed) -> None:
    h, cur = routed.hybrids["a-for-easy"], routed.current
    assert h.cost_per_success < cur.cost_per_success


def test_a_route_to_a_deployment_outside_the_run_is_skipped(routed) -> None:
    assert "b-for-billing" not in routed.hybrids
    assert "cand-b" in routed.skipped_routes["b-for-billing"]


def test_uncertain_requirements_lean_by_their_observed_value(m) -> None:
    assert req(m, "cand-b", "quality").lean == "meets"   # 8/8 against 95%
    assert req(m, "cand-b", "critical").lean == "meets"  # none seen
    assert req(m, "cand-a", "loss").lean == "fails"      # -12.5 points against -2
