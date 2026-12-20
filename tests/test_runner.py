import json
import shutil
from pathlib import Path

import pytest
import yaml

from observatory.contracts import Deployment, Price, load_project
from observatory.runner.cost import trial_cost
from observatory.runner.render import render
from observatory.runner.run import run_workload
from observatory.runner.store import Store

EXAMPLE = Path(__file__).parent.parent / "examples" / "support-logs"


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    dst = tmp_path / "support-logs"
    shutil.copytree(EXAMPLE, dst, ignore=shutil.ignore_patterns("runs"))
    return dst


@pytest.fixture
def project(repo: Path):
    return load_project(repo / ".observatory")


def case(project, case_id: str):
    return next(c for c in project.cases["deployment-lookup"].cases if c.id == case_id)


def test_render_fills_the_template_from_input_and_files(project) -> None:
    w = project.workload("deployment-lookup")
    req, h = render(w, case(project, "checkout-lookalike"), project.deployments[0], project.repo)
    system, user = req.messages
    assert system["role"] == "system" and "deployment logs" in system["content"]
    assert user["content"].startswith("Logs:\n2026-12-18T07:55:20Z")
    assert user["content"].endswith("Question: What is the production deployment ID for checkout?")
    assert req.metadata == {"case_id": "checkout-lookalike"}
    assert len(h) == 64


def test_input_hash_is_stable_and_tracks_the_input(project) -> None:
    w = project.workload("deployment-lookup")
    d = project.deployments[0]
    a = render(w, case(project, "checkout-lookalike"), d, project.repo)[1]
    assert a == render(w, case(project, "checkout-lookalike"), d, project.repo)[1]
    assert a != render(w, case(project, "checkout-staging"), d, project.repo)[1]


def test_run_records_every_trial_with_raw_files(project) -> None:
    run_id = run_workload(project, "deployment-lookup", split="dev", run_id="r-test")
    store = Store(project.root / "runs" / "observatory.db")
    trials = store.trials(run_id)
    assert len({t.key for t in trials}) == 9 * 3
    assert len(trials) == 9 * 3 + 4  # cand-b's timeout and rate limit, retried twice each
    for t in trials:
        assert (project.root / t.raw_request_path).is_file(), t.key
        assert (project.root / t.raw_response_path).is_file(), t.key
        assert t.input_hash
    run = store.get_run(run_id)
    assert run.split == "dev" and run.deployment_ids == ["incumbent", "cand-a", "cand-b"]


def test_failed_attempts_are_kept_with_their_error(project) -> None:
    run_id = run_workload(project, "deployment-lookup", split="dev", run_id="r-test")
    trials = Store(project.root / "runs" / "observatory.db").trials(run_id)
    errors = {(t.deployment_id, t.case_id): t for t in trials if t.status == "error"}
    assert set(errors) == {("cand-b", "platform-match"), ("cand-b", "notifications-lookalike")}
    timeout = errors[("cand-b", "platform-match")]
    assert "timeout" in timeout.error
    assert timeout.first_content_ms is None and timeout.output_text is None


def test_ok_trials_keep_text_timings_tokens_and_cost(project) -> None:
    run_id = run_workload(project, "deployment-lookup", split="dev", run_id="r-test")
    trials = Store(project.root / "runs" / "observatory.db").trials(run_id)
    t = next(t for t in trials if t.deployment_id == "cand-a" and t.case_id == "checkout-lookalike")
    assert t.status == "ok"
    assert json.loads(t.output_text) == {"deployment_id": "dep-7f3a27"}
    assert t.first_content_ms is not None and t.total_ms >= t.first_content_ms
    assert t.input_tokens and t.output_tokens
    assert t.cost_usd is not None and t.cost_usd > 0


def test_only_confirmed_cases_run(repo: Path) -> None:
    path = repo / ".observatory" / "cases" / "deployment-lookup.yaml"
    data = yaml.safe_load(path.read_text())
    data["cases"][0]["confirmed"] = False
    path.write_text(yaml.safe_dump(data))
    project = load_project(repo / ".observatory")
    run_id = run_workload(project, "deployment-lookup", split="dev", run_id="r-test")
    store = Store(project.root / "runs" / "observatory.db")
    assert "payments-match" not in {t.case_id for t in store.trials(run_id)}
    assert store.get_run(run_id).skipped_unconfirmed == 1


def test_a_provider_that_cannot_be_built_records_errors(repo: Path) -> None:
    path = repo / ".observatory" / "deployments.yaml"
    data = yaml.safe_load(path.read_text())
    data["deployments"][2]["script"] = "offline/missing.yaml"
    path.write_text(yaml.safe_dump(data))
    project = load_project(repo / ".observatory")
    run_id = run_workload(project, "deployment-lookup", split="dev", run_id="r-test")
    trials = [t for t in Store(project.root / "runs" / "observatory.db").trials(run_id)
              if t.deployment_id == "cand-b"]
    assert len(trials) == 9
    assert all(t.status == "error" and "missing.yaml" in t.error for t in trials)


def test_run_ids_cannot_be_reused(project) -> None:
    run_workload(project, "deployment-lookup", split="dev", run_id="r-test")
    with pytest.raises(ValueError, match="r-test"):
        run_workload(project, "deployment-lookup", split="dev", run_id="r-test")


def test_cost_is_none_when_unpriced_or_tokens_missing() -> None:
    priced = Deployment(id="d", role="candidate", provider="offline", model="m", script="s",
                        price=Price(input_per_mtok=1.0, output_per_mtok=4.0, source="x",
                                    as_of="2026-12-20"))
    unpriced = Deployment(id="d", role="candidate", provider="offline", model="m", script="s")
    assert trial_cost(priced, 1_000_000, 500_000) == pytest.approx(3.0)
    assert trial_cost(priced, None, 10) is None
    assert trial_cost(unpriced, 10, 10) is None


def test_a_missing_api_key_records_errors_for_that_deployment(
        repo: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    path = repo / ".observatory" / "deployments.yaml"
    data = yaml.safe_load(path.read_text())
    data["deployments"][2] = {"id": "cand-b", "role": "candidate", "provider": "openai_compat",
                              "model": "x/y", "base_url": "https://openrouter.ai/api/v1",
                              "api_key_env": "OPENROUTER_API_KEY",
                              "price": {"input_per_mtok": 0.1, "output_per_mtok": 0.3,
                                        "source": "test", "as_of": "2026-12-20"}}
    path.write_text(yaml.safe_dump(data))
    project = load_project(repo / ".observatory")
    run_id = run_workload(project, "deployment-lookup", split="dev", run_id="r-test",
                          budget_usd=1.0)
    trials = [t for t in Store(project.root / "runs" / "observatory.db").trials(run_id)
              if t.deployment_id == "cand-b"]
    assert len(trials) == 9
    assert all(t.status == "error" and "OPENROUTER_API_KEY is not set" in t.error
               for t in trials)


def test_served_model_is_kept_on_the_trial() -> None:
    from observatory.runner.events import Event
    from observatory.runner.run import _trial_from_events

    d = Deployment(id="d", role="candidate", provider="offline", model="m", script="s")
    events = [Event("sent", 0), Event("first_content", 10),
              Event("done", 20, {"text": "x", "served_model": "qwen/qwen3",
                                 "served_provider": "Together"})]
    t = _trial_from_events({"run_id": "r", "case_id": "c", "deployment_id": "d"}, events, d)
    assert (t.served_model, t.served_provider) == ("qwen/qwen3", "Together")
