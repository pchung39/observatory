import shutil
from collections.abc import Iterator
from pathlib import Path

import pytest
import yaml

from observatory.catalog.merge import load_patches
from observatory.contracts import Deployment, load_project
from observatory.report.terminal import screen
from observatory.runner.events import ChatRequest, Event
from observatory.runner.run import run_workload
from observatory.selection.probes import probe_cases, probe_results, run_probes

NO_WAIT = lambda seconds: None  # noqa: E731
EXAMPLE = Path(__file__).parent.parent / "examples" / "support-logs"
PINNED = {"id": "pinned", "name": "Pinned Model", "role": "candidate",
          "provider": "openai_compat", "model": "acme/swift-8b", "host": "FastHost",
          "precision": "fp8", "base_url": "https://openrouter.ai/api/v1",
          "api_key_env": "OPENROUTER_API_KEY",
          "params": {"provider": {"order": ["fasthost/fp8"], "allow_fallbacks": False},
                     "reasoning": {"effort": "none"},
                     "response_format": {"type": "json_schema", "json_schema": {
                         "name": "answer", "strict": True, "schema": {
                             "type": "object", "required": ["deployment_id"],
                             "additionalProperties": False,
                             "properties": {"deployment_id": {"type": ["string", "null"]}}}}}},
          "price": {"input_per_mtok": 0.1, "output_per_mtok": 0.3,
                    "source": "https://openrouter.ai/api/v1/models/acme/swift-8b/endpoints",
                    "as_of": "2026-12-20"}}


@pytest.fixture
def project(tmp_path: Path):
    dst = tmp_path / "support-logs"
    shutil.copytree(EXAMPLE, dst, ignore=shutil.ignore_patterns("runs"))
    path = dst / ".observatory" / "deployments.yaml"
    data = yaml.safe_load(path.read_text())
    data["deployments"].append(PINNED)
    path.write_text(yaml.safe_dump(data))
    return load_project(dst / ".observatory")


class Host:
    """A fake OpenRouter endpoint whose behaviour each test sets."""

    raw_request: dict = {}
    raw_response = ""

    def __init__(self, text: str = '{"deployment_id": "dep-1"}', served: str = "FastHost",
                 reasoning: int = 0, status: int | None = None) -> None:
        self.text, self.served, self.reasoning, self.status = text, served, reasoning, status

    def stream(self, request: ChatRequest) -> Iterator[Event]:
        yield Event("sent", 0)
        if self.status:
            yield Event("first_byte", 1, {"status": self.status})
            yield Event("error", 2, {"message": f"HTTP {self.status}: no endpoints found",
                                     "status": self.status})
            return
        yield Event("first_byte", 1)
        yield Event("first_content", 2)
        yield Event("usage", 3, {"input_tokens": 200, "output_tokens": 12,
                                 "reasoning_tokens": self.reasoning, "raw": {}})
        yield Event("done", 4, {"text": self.text, "served_model": "acme/swift-8b",
                                "served_provider": self.served})


def probe(project, host: Host) -> dict:
    run_id = run_probes(project, "deployment-lookup", ["pinned"], budget_usd=0.05,
                        run_id="p1", provider_factory=lambda d, root: host, sleep=NO_WAIT)
    return probe_results(project, run_id)


def test_probes_use_the_shortest_and_longest_confirmed_cases(project) -> None:
    cases = probe_cases(project, "deployment-lookup")
    assert len(cases) == 2 and cases[0] != cases[1]


def test_a_well_behaved_endpoint_passes(project) -> None:
    r = probe(project, Host())["pinned"]
    assert r.ok is True and r.problems == []


@pytest.mark.parametrize(("host", "problem"), [
    (Host(text='```json\n{"deployment_id": "dep-1"}\n```'), "schema-enforced JSON"),
    (Host(text='{"id": 3}'), "schema-enforced JSON"),
    (Host(served="OtherHost"), "served by OtherHost"),
    (Host(reasoning=40), "40 reasoning tokens"),
    (Host(status=404), "refused the pinned settings"),
])
def test_each_failure_is_caught(project, host: Host, problem: str) -> None:
    r = probe(project, host)["pinned"]
    assert r.ok is False and any(problem in p for p in r.problems), r.problems


def test_a_rate_limit_is_not_a_verdict(project) -> None:
    r = probe(project, Host(status=429))["pinned"]
    assert r.ok is None and "could not probe" in r.problems[0]


def test_results_become_measured_facts(project) -> None:
    probe(project, Host(text="not json"))
    measured = [p for p in load_patches(project.root / "catalog")
                if p.source.kind == "measured"]
    assert [(p.target.model, p.target.tag, p.field, p.value) for p in measured] == [
        ("acme/swift-8b", "fasthost/fp8", "structured_outputs", False)]
    assert measured[0].source.run_id == "p1"


def test_a_failed_probe_rules_the_deployment_out(project) -> None:
    probe(project, Host(served="OtherHost"))
    run_workload(project, "deployment-lookup", deployment_ids=["incumbent", "pinned"],
                 run_id="r", budget_usd=1.0, provider_factory=lambda d, root: (
                     Host() if d.id == "pinned" else _offline(d, root)))
    rows = screen(project, "r")
    assert rows["pinned"].status == "rule_out"


def _offline(d: Deployment, root: Path):
    from observatory.runner.run import make_provider
    return make_provider(d, root)


def test_probe_runs_save_raw_files(project) -> None:
    probe(project, Host())
    raw = project.root / "runs" / "p1" / "raw" / "pinned"
    assert len(list(raw.glob("*.request.json"))) == 2


def test_probes_never_touch_the_holdout(project) -> None:
    split = {c.id: c.split for c in project.cases["deployment-lookup"].cases}
    assert {split[c] for c in probe_cases(project, "deployment-lookup")} == {"dev"}
