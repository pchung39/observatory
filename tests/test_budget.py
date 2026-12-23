import shutil
from collections.abc import Iterator
from pathlib import Path

import pytest
import yaml

from observatory.contracts import Deployment, load_project
from observatory.plan import build_plan
from observatory.report.terminal import build_report
from observatory.runner.events import ChatRequest, Event
from observatory.runner.offline import OfflineProvider, load_script
from observatory.runner.run import run_plan
from observatory.runner.store import Store

NO_WAIT = lambda seconds: None  # noqa: E731  retries in tests do not sleep
EXAMPLE = Path(__file__).parent.parent / "examples" / "support-logs"
PAID = {"id": "paid", "role": "candidate", "provider": "openai_compat", "model": "x/y",
        "base_url": "https://openrouter.ai/api/v1", "api_key_env": "OPENROUTER_API_KEY",
        "price": {"input_per_mtok": 100.0, "output_per_mtok": 300.0,
                  "source": "test", "as_of": "2026-12-20"}}


@pytest.fixture
def project(tmp_path: Path):
    dst = tmp_path / "support-logs"
    shutil.copytree(EXAMPLE, dst, ignore=shutil.ignore_patterns("runs"))
    path = dst / ".observatory" / "deployments.yaml"
    data = yaml.safe_load(path.read_text())
    data["deployments"].append(PAID)
    path.write_text(yaml.safe_dump(data))
    return load_project(dst / ".observatory")


def scripted(d: Deployment, root: Path):
    return OfflineProvider(load_script(root / "offline" / "cand-a.yaml"))


class CutOff:
    """Streams some content, then fails without reporting usage."""

    raw_request: dict = {}
    raw_response = ""

    def stream(self, request: ChatRequest) -> Iterator[Event]:
        yield Event("sent", 0)
        yield Event("first_byte", 1)
        yield Event("first_content", 2)
        yield Event("error", 3, {"message": "connection reset mid-stream"})


class Refused:
    raw_request: dict = {}
    raw_response = ""

    def stream(self, request: ChatRequest) -> Iterator[Event]:
        yield Event("sent", 0)
        yield Event("error", 1, {"message": "ConnectError: refused"})


def trials(project, run_id):
    s = Store(project.root / "runs" / "observatory.db")
    return s, s.trials(run_id)


def test_a_budget_below_one_call_sends_nothing(project) -> None:
    plan = build_plan(project, "deployment-lookup", deployment_ids=["paid"], budget_usd=1e-9,
                      max_output_tokens=64)
    run_id = run_plan(project, plan, run_id="r", provider_factory=scripted, sleep=NO_WAIT)
    s, ts = trials(project, run_id)
    assert ts == []
    assert s.get_run(run_id).status == "paused_budget"


def test_spend_never_exceeds_the_budget(project) -> None:
    plan = build_plan(project, "deployment-lookup", deployment_ids=["paid"], budget_usd=1.0,
                      max_output_tokens=64)
    per_call = plan.deployments[0].ceiling_usd / plan.deployments[0].requests
    budget = per_call * 1.5
    plan = build_plan(project, "deployment-lookup", deployment_ids=["paid"],
                      budget_usd=budget, max_output_tokens=64)
    run_id = run_plan(project, plan, run_id="r", provider_factory=scripted, sleep=NO_WAIT)
    s, ts = trials(project, run_id)
    assert 1 <= len(ts) < 9  # settled costs are below the ceilings, so more than one fits
    assert all(t.status == "ok" for t in ts)
    assert s.spent(run_id) <= budget
    assert s.get_run(run_id).status == "paused_budget"


def test_completed_calls_are_charged_their_reported_cost(project) -> None:
    plan = build_plan(project, "deployment-lookup", deployment_ids=["paid"], budget_usd=10.0,
                      max_output_tokens=64)
    run_id = run_plan(project, plan, run_id="r", provider_factory=scripted, sleep=NO_WAIT)
    s, ts = trials(project, run_id)
    assert s.get_run(run_id).status == "done"
    for t in ts:
        assert t.charged_usd == pytest.approx(t.cost_usd)
        assert t.reserved_usd >= t.charged_usd
    assert s.spent(run_id) == pytest.approx(sum(t.cost_usd for t in ts))


def test_a_cut_off_stream_is_charged_its_full_reservation(project) -> None:
    plan = build_plan(project, "deployment-lookup", deployment_ids=["paid"], budget_usd=10.0,
                      max_output_tokens=64)
    run_id = run_plan(project, plan, run_id="r", provider_factory=lambda d, r: CutOff(),
                      sleep=NO_WAIT)
    _, ts = trials(project, run_id)
    assert all(t.status == "error" and t.charged_usd == t.reserved_usd > 0 for t in ts)


class CutOffThinking(CutOff):
    def stream(self, request: ChatRequest) -> Iterator[Event]:
        yield Event("sent", 0)
        yield Event("first_byte", 1)
        yield Event("first_reasoning", 2)
        yield Event("error", 3, {"message": "connection reset mid-stream"})


def test_a_stream_cut_off_while_thinking_may_have_been_billed(project) -> None:
    plan = build_plan(project, "deployment-lookup", deployment_ids=["paid"], budget_usd=10.0,
                      max_output_tokens=64)
    run_id = run_plan(project, plan, run_id="r", provider_factory=lambda d, r: CutOffThinking(),
                      sleep=NO_WAIT)
    _, ts = trials(project, run_id)
    assert all(t.status == "error" and t.charged_usd == t.reserved_usd > 0 for t in ts)


def test_a_refused_connection_costs_nothing(project) -> None:
    plan = build_plan(project, "deployment-lookup", deployment_ids=["paid"], budget_usd=10.0,
                      max_output_tokens=64)
    run_id = run_plan(project, plan, run_id="r", provider_factory=lambda d, r: Refused(),
                      sleep=NO_WAIT)
    _, ts = trials(project, run_id)
    assert all(t.status == "error" and t.charged_usd == 0 for t in ts)


def test_report_says_the_run_paused(project) -> None:
    plan = build_plan(project, "deployment-lookup", deployment_ids=["paid"], budget_usd=1e-9,
                      max_output_tokens=64)
    run_plan(project, plan, run_id="r", provider_factory=scripted, sleep=NO_WAIT)
    text = build_report(project, "r")
    assert "Paused: the budget ($0.0000) could not cover the next call" in text
    assert "0 of 9 requests sent" in text
