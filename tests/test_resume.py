import shutil
from collections.abc import Iterator
from pathlib import Path

import pytest
import yaml
from typer.testing import CliRunner

import observatory.runner.run as run_module
from observatory.cli import app
from observatory.contracts import Deployment, load_project
from observatory.plan import PlanError, build_plan
from observatory.report.terminal import build_report
from observatory.runner.events import ChatRequest, Event
from observatory.runner.offline import OfflineProvider, load_script
from observatory.runner.run import resume_run, run_plan
from observatory.runner.store import Store

EXAMPLE = Path(__file__).parent.parent / "examples" / "support-logs"
PAID = {"id": "paid", "role": "candidate", "provider": "openai_compat", "model": "x/y",
        "base_url": "https://openrouter.ai/api/v1", "api_key_env": "OPENROUTER_API_KEY",
        "price": {"input_per_mtok": 1.0, "output_per_mtok": 3.0,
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


class Counting:
    """Replays cand-a's script, counts calls, and can fail on one call number."""

    def __init__(self, root: Path, fail_on: int | None = None,
                 exc: type[BaseException] = RuntimeError) -> None:
        self.inner = OfflineProvider(load_script(root / "offline" / "cand-a.yaml"))
        self.calls = 0
        self.fail_on, self.exc = fail_on, exc

    @property
    def raw_request(self) -> dict:
        return self.inner.raw_request

    @property
    def raw_response(self) -> str:
        return self.inner.raw_response

    def stream(self, request: ChatRequest) -> Iterator[Event]:
        self.calls += 1
        if self.calls == self.fail_on:
            raise self.exc("simulated")
        yield from self.inner.stream(request)


def plan_for(project):
    return build_plan(project, "deployment-lookup", deployment_ids=["paid"], budget_usd=1.0,
                      max_output_tokens=64)


def store(project) -> Store:
    return Store(project.root / "runs" / "observatory.db")


def crash_on_third_call(project) -> Counting:
    p = Counting(project.root, fail_on=3)
    with pytest.raises(RuntimeError):
        run_plan(project, plan_for(project), run_id="r", provider_factory=lambda d, r: p)
    return p


def test_a_crash_leaves_one_uncertain_call(project) -> None:
    crash_on_third_call(project)
    statuses = [t.status for t in store(project).trials("r")]
    assert statuses == ["ok", "ok", "sent"]


def test_resume_skips_finished_and_uncertain_calls(project) -> None:
    crash_on_third_call(project)
    p = Counting(project.root)
    resume_run(project, "r", provider_factory=lambda d, r: p)
    assert p.calls == 6  # 9 cases − 2 finished − 1 uncertain
    s = store(project)
    assert s.get_run("r").status == "uncertain"
    assert "1 call was sent but has no recorded result" in build_report(project, "r")


def test_retry_uncertain_closes_it_as_billed_and_sends_a_new_attempt(project) -> None:
    crash_on_third_call(project)
    p = Counting(project.root)
    resume_run(project, "r", provider_factory=lambda d, r: p, retry_uncertain=True)
    assert p.calls == 7
    trials = [t for t in store(project).trials("r") if t.case_id == "checkout-lookalike"]
    first, second = sorted(trials, key=lambda t: t.attempt)
    assert first.status == "error" and first.error_kind == "uncertain"
    assert first.charged_usd == first.reserved_usd > 0
    assert second.attempt == 2 and second.status == "ok"
    assert store(project).get_run("r").status == "done"


def test_interrupt_stops_cleanly_and_resume_sends_it_again(project) -> None:
    p = Counting(project.root, fail_on=4, exc=KeyboardInterrupt)
    with pytest.raises(KeyboardInterrupt):
        run_plan(project, plan_for(project), run_id="r", provider_factory=lambda d, r: p)
    s = store(project)
    assert s.get_run("r").status == "interrupted"
    cut = [t for t in s.trials("r") if t.status == "error"]
    assert len(cut) == 1 and cut[0].error_kind == "interrupted"
    p2 = Counting(project.root)
    resume_run(project, "r", provider_factory=lambda d, r: p2)
    assert p2.calls == 6  # the interrupted call plus the 5 never sent
    s = store(project)
    assert s.get_run("r").status == "done"
    latest = {t.case_id: t for t in sorted(s.trials("r"), key=lambda t: t.attempt)}
    assert all(t.status == "ok" for t in latest.values())


def test_retries_keep_their_own_raw_files(project) -> None:
    p = Counting(project.root, fail_on=1, exc=KeyboardInterrupt)
    with pytest.raises(KeyboardInterrupt):
        run_plan(project, plan_for(project), run_id="r", provider_factory=lambda d, r: p)
    resume_run(project, "r", provider_factory=lambda d, r: Counting(project.root))
    paths = {t.raw_request_path for t in store(project).trials("r")}
    assert "runs/r/raw/paid/payments-match.r0.a1.request.json" in paths
    assert "runs/r/raw/paid/payments-match.r0.a2.request.json" in paths


def test_resuming_a_finished_run_sends_nothing(project) -> None:
    run_plan(project, plan_for(project), run_id="r",
             provider_factory=lambda d, r: Counting(project.root))
    p = Counting(project.root)
    resume_run(project, "r", provider_factory=lambda d, r: p)
    assert p.calls == 0


def test_resume_refuses_if_the_project_changed(project) -> None:
    crash_on_third_call(project)
    (project.repo / "logs" / "auth.log").write_text("edited\n")
    with pytest.raises(PlanError, match="case auth-alias changed"):
        resume_run(load_project(project.root), "r",
                   provider_factory=lambda d, r: Counting(project.root))


def test_run_workload_saves_its_plan(project) -> None:
    run_plan(project, plan_for(project), run_id="r",
             provider_factory=lambda d, r: Counting(project.root))
    plan_id = store(project).get_run("r").plan_id
    assert (project.root / "plans" / f"{plan_id}.yaml").is_file()


def test_cli_interrupt_prints_how_to_resume(project, monkeypatch: pytest.MonkeyPatch) -> None:
    def factory(d: Deployment, root: Path) -> Counting:
        return Counting(root, fail_on=2, exc=KeyboardInterrupt)

    monkeypatch.setattr(run_module, "make_provider", factory)
    r = CliRunner().invoke(app, ["run", "--project", str(project.repo), "--workload",
                                 "deployment-lookup", "--deployment", "paid",
                                 "--budget-usd", "1", "--yes", "--run-id", "r"])
    assert r.exit_code == 130
    assert "observatory resume r" in r.output


def test_cli_resume_asks_then_reports(project, monkeypatch: pytest.MonkeyPatch) -> None:
    crash_on_third_call(project)
    monkeypatch.setattr(run_module, "make_provider", lambda d, r: Counting(r))
    r = CliRunner().invoke(app, ["resume", "r", "--project", str(project.repo),
                                 "--retry-uncertain"], input="y\n")
    assert r.exit_code == 0, r.output
    assert "Resume r: send up to 7 requests to openrouter.ai" in r.output
    assert "Screen" in r.output
