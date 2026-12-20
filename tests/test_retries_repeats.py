import shutil
from collections.abc import Iterator
from pathlib import Path

import pytest
import yaml

from observatory.contracts import load_project
from observatory.plan import build_plan
from observatory.report.terminal import build_report, screen
from observatory.runner.events import ChatRequest, Event
from observatory.runner.run import classify, resume_run, run_plan
from observatory.runner.store import Store

EXAMPLE = Path(__file__).parent.parent / "examples" / "support-logs"
PAID = {"id": "paid", "role": "candidate", "provider": "openai_compat", "model": "x/y",
        "base_url": "https://openrouter.ai/api/v1", "api_key_env": "OPENROUTER_API_KEY",
        "price": {"input_per_mtok": 1.0, "output_per_mtok": 3.0,
                  "source": "test", "as_of": "2026-12-20"}}
GOOD = {"payments-match": "dep-p9x210", "payments-alias": "dep-p9x210",
        "checkout-lookalike": "dep-7f3a21", "checkout-staging": "dep-7f3a27",
        "notifications-lookalike": "dep-n0t4e8", "auth-alias": "dep-a0b1c8",
        "search-missing": None, "platform-ambiguous": None, "platform-match": "dep-wkr302"}


@pytest.fixture
def project(tmp_path: Path):
    dst = tmp_path / "support-logs"
    shutil.copytree(EXAMPLE, dst, ignore=shutil.ignore_patterns("runs"))
    path = dst / ".observatory" / "deployments.yaml"
    data = yaml.safe_load(path.read_text())
    data["deployments"].append(PAID)
    path.write_text(yaml.safe_dump(data))
    return load_project(dst / ".observatory")


def answer(case_id: str) -> str:
    v = GOOD[case_id]
    return '{"deployment_id": null}' if v is None else f'{{"deployment_id": "{v}"}}'


class Scripted:
    """Per call number, either an HTTP status error, a broken stream, or a right answer."""

    raw_request: dict = {}
    raw_response = ""

    def __init__(self, plan: dict[int, object] | None = None,
                 flaky: dict[str, list[bool]] | None = None) -> None:
        self.plan = plan or {}
        self.flaky = flaky or {}
        self.calls = 0
        self.seen: dict[str, int] = {}

    def stream(self, request: ChatRequest) -> Iterator[Event]:
        self.calls += 1
        case_id = request.metadata["case_id"]
        n = self.seen.get(case_id, 0)
        self.seen[case_id] = n + 1
        what = self.plan.get(self.calls)
        yield Event("sent", 0)
        if what == "refused":
            yield Event("error", 1, {"message": "ConnectError: refused"})
            return
        if isinstance(what, int):
            yield Event("first_byte", 1, {"status": what})
            yield Event("error", 2, {"message": f"HTTP {what}: nope"})
            return
        yield Event("first_byte", 1, {"status": 200})
        yield Event("first_content", 2)
        if what == "broken":
            yield Event("error", 3, {"message": "stream ended without [DONE]"})
            return
        right = self.flaky.get(case_id, [True])[n % len(self.flaky.get(case_id, [True]))]
        text = answer(case_id) if right else '{"deployment_id": "dep-wrong"}'
        yield Event("usage", 3, {"input_tokens": 100, "output_tokens": 10})
        yield Event("done", 4, {"text": text})


def go(project, provider, repeats: int = 1, sleeps: list | None = None) -> list:
    plan = build_plan(project, "deployment-lookup", deployment_ids=["paid"], budget_usd=1.0,
                      max_output_tokens=64, repeats=repeats)
    run_plan(project, plan, run_id="r", provider_factory=lambda d, r: provider,
             sleep=(sleeps.append if sleeps is not None else lambda s: None))
    return Store(project.root / "runs" / "observatory.db").trials("r")


@pytest.mark.parametrize(("events", "kind"), [
    ([Event("sent", 0), Event("first_byte", 1, {"status": 429}), Event("error", 2, {})],
     "rate_limit"),
    ([Event("sent", 0), Event("first_byte", 1, {"status": 503}), Event("error", 2, {})],
     "server_error"),
    ([Event("sent", 0), Event("first_byte", 1, {"status": 400}), Event("error", 2, {})],
     "client_error"),
    ([Event("sent", 0), Event("error", 1, {"message": "ConnectError"})], "connection"),
    ([Event("sent", 0), Event("error", 1, {"error": "timeout"})], "timeout"),
    ([Event("sent", 0), Event("first_byte", 1, {"status": 200}), Event("first_content", 2),
      Event("error", 3, {})], "stream_error"),
    ([Event("sent", 0), Event("error", 1, {"error": "rate_limit", "status": 429})],
     "rate_limit"),
])
def test_errors_are_classified(events: list, kind: str) -> None:
    assert classify(events) == kind


def test_rate_limits_are_retried_with_backoff(project) -> None:
    sleeps: list = []
    trials = go(project, Scripted({1: 429, 2: 429}), sleeps=sleeps)
    first = sorted((t for t in trials if t.case_id == "payments-match"), key=lambda t: t.attempt)
    assert [(t.attempt, t.status, t.error_kind) for t in first] == [
        (1, "error", "rate_limit"), (2, "error", "rate_limit"), (3, "ok", None)]
    assert sleeps == [1, 4]
    assert len(trials) == 11


def test_attempts_stop_at_three(project) -> None:
    trials = go(project, Scripted({1: 503, 2: 503, 3: 503}))
    first = [t for t in trials if t.case_id == "payments-match"]
    assert len(first) == 3 and all(t.status == "error" for t in first)


def test_bad_requests_and_broken_streams_are_not_retried(project) -> None:
    trials = go(project, Scripted({1: 400, 2: "broken"}))
    by_case = {}
    for t in trials:
        by_case.setdefault(t.case_id, []).append(t)
    assert [t.error_kind for t in by_case["payments-match"]] == ["client_error"]
    assert [t.error_kind for t in by_case["payments-alias"]] == ["stream_error"]


def test_resume_retries_only_what_has_attempts_left(project) -> None:
    go(project, Scripted({1: "refused", 2: "refused", 3: "refused"}))
    again = Scripted()
    resume_run(project, "r", provider_factory=lambda d, r: again, sleep=lambda s: None)
    assert again.calls == 0  # payments-match used its three attempts; the rest finished


def test_offline_deployments_do_not_wait(project) -> None:
    sleeps: list = []
    plan = build_plan(project, "deployment-lookup", deployment_ids=["cand-b"])
    run_plan(project, plan, run_id="r", sleep=sleeps.append)
    assert sleeps == []
    trials = Store(project.root / "runs" / "observatory.db").trials("r")
    assert len([t for t in trials if t.case_id == "platform-match"]) == 3


def test_a_case_passes_only_if_it_passed_every_time(project) -> None:
    go(project, Scripted(flaky={"checkout-lookalike": [True, False, True]}), repeats=3)
    s = screen(project, "r")
    assert s["paid"].status == "retest"
    assert s["paid"].passed == 8
    text = build_report(project, "r")
    assert "checkout-lookalike: answered 'dep-wrong', expected 'dep-7f3a21' (passed 2/3)" in text
    assert "Unstable: paid: checkout-lookalike" in text


def test_steady_repeats_investigate(project) -> None:
    go(project, Scripted(), repeats=2)
    s = screen(project, "r")
    assert s["paid"].status == "investigate" and s["paid"].passed == 9


def test_report_counts_attempts_on_errors(project) -> None:
    go(project, Scripted({1: 503, 2: 503, 3: 503}))
    assert "payments-match: HTTP 503: nope (3 attempts)" in build_report(project, "r")
