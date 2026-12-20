import shutil
from pathlib import Path

import pytest
import yaml
from pydantic import ValidationError

from observatory.contracts import Acceptance, ContractError, Route, load_project

EXAMPLE = Path(__file__).parent.parent / "examples" / "support-logs"
GOOD = {"min_quality": 0.95, "max_loss": 0.02, "max_critical_rate": 0.05,
        "max_p95_ms": 3000, "goal": "cost", "min_improvement": 0.2}


def test_acceptance_validates_its_ranges() -> None:
    a = Acceptance.model_validate(GOOD)
    assert a.goal == "cost" and a.confidence == 0.95
    for field, bad in (("min_quality", 1.5), ("max_loss", -0.1), ("max_critical_rate", 2),
                       ("goal", "vibes"), ("min_improvement", -1), ("max_p95_ms", 0)):
        with pytest.raises(ValidationError):
            Acceptance.model_validate({**GOOD, field: bad})


def test_a_route_needs_a_condition() -> None:
    with pytest.raises(ValidationError):
        Route.model_validate({"name": "r", "send_to": "cand-b", "when": {}})


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    dst = tmp_path / "support-logs"
    shutil.copytree(EXAMPLE, dst, ignore=shutil.ignore_patterns("runs"))
    return dst


def edit_workload(repo: Path, **fields: object) -> None:
    path = repo / ".observatory" / "workloads.yaml"
    data = yaml.safe_load(path.read_text())
    data["workloads"][0].update(fields)
    path.write_text(yaml.safe_dump(data))


def test_the_example_declares_the_specs_acceptance_criteria(repo: Path) -> None:
    w = load_project(repo / ".observatory").workload("deployment-lookup")
    assert w.acceptance is not None
    assert (w.acceptance.min_quality, w.acceptance.max_loss, w.acceptance.max_p95_ms) == (
        0.95, 0.02, 3000)


def test_a_route_must_send_to_a_known_candidate(repo: Path) -> None:
    edit_workload(repo, hybrid=[{"name": "r", "send_to": "nope", "when": {"service": ["x"]}}])
    with pytest.raises(ContractError, match="nope"):
        load_project(repo / ".observatory")


def test_a_route_may_only_use_request_inputs(repo: Path) -> None:
    edit_workload(repo, hybrid=[{"name": "r", "send_to": "cand-b",
                                 "when": {"tags": ["lookalike"]}}])
    with pytest.raises(ContractError, match="request input"):
        load_project(repo / ".observatory")


def test_a_valid_route_loads(repo: Path) -> None:
    edit_workload(repo, hybrid=[{"name": "r", "send_to": "cand-b",
                                 "when": {"service": ["payments"]}}])
    w = load_project(repo / ".observatory").workload("deployment-lookup")
    assert w.hybrid[0].send_to == "cand-b"
