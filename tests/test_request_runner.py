from collections.abc import Iterator
from pathlib import Path
from typing import Any

from observatory.adapters.base import ChatRequest, Event
from observatory.runners.request import build_messages, run_request_trial
from observatory.store import Store
from observatory.trial import Bar, Case, Settings, Setup, Trial


class FakeAdapter:
    """Answers 'ok'; fails with an error event or an exception for chosen prompts."""

    def __init__(self, fail_on: str = "", raise_on: str = "", silent_on: str = "") -> None:
        self.fail_on, self.raise_on, self.silent_on = fail_on, raise_on, silent_on
        self.calls: list[ChatRequest] = []
        self._req: dict[str, Any] = {}

    @property
    def raw_request(self) -> dict[str, Any]:
        return self._req

    @property
    def raw_response(self) -> str:
        return "fake"

    def stream(self, request: ChatRequest) -> Iterator[Event]:
        self.calls.append(request)
        self._req = {"model": request.model}
        prompt = request.messages[-1]["content"]
        yield Event("sent", 1)
        if prompt == self.raise_on:
            raise RuntimeError("adapter bug")
        if prompt == self.fail_on:
            yield Event("error", 2, {"message": "HTTP 500"})
            return
        if prompt == self.silent_on:  # spends the whole budget, never answers
            yield Event("done", 3, {"text": "", "finish_reason": "length"})
            return
        yield Event("first_content", 2)
        yield Event("usage", 3, {"prompt_tokens": 500_000, "completion_tokens": 250_000})
        yield Event("done", 3, {"text": "ok", "finish_reason": "stop"})


def make_trial(warmups: int = 1, repeats: int = 1) -> Trial:
    trial = Trial.model_validate({
        "name": "t", "kind": "request", "cases": "x.jsonl",
        "bar": Bar(parity_margin=0.05, cost_per_task_max=0.5, wall_clock_max=1.5),
        "setups": [Setup(id="a", api="openai", base_url="u", model="m1"),
                   Setup(id="b", api="openai", base_url="u", model="m2")],
        "settings": Settings(warmups=warmups, repeats=repeats),
    })
    trial._cases = [Case(id="c1", prompt="one", expect="x"),
                    Case(id="c2", prompt="two", expect="x")]
    return trial


def attempts(store: Store) -> list[tuple]:
    return [tuple(r) for r in store.conn.execute(
        "select setup_id, case_id, repeat, warmup, status, error from attempt order by id")]


def test_warmups_recorded_but_flagged_then_every_case_runs(tmp_path: Path) -> None:
    store = Store(tmp_path, "t")
    adapters = {"a": FakeAdapter(), "b": FakeAdapter()}
    run_request_trial(make_trial(warmups=1), store, lambda s: adapters[s.id])
    rows = attempts(store)
    warm = [r for r in rows if r[3] == 1]
    real = [r for r in rows if r[3] == 0]
    assert [(r[0], r[1]) for r in warm] == [("a", "c1"), ("b", "c1")]
    assert sorted((r[0], r[1]) for r in real) == [("a", "c1"), ("a", "c2"),
                                                 ("b", "c1"), ("b", "c2")]
    assert adapters["a"].calls[0].model == "m1"


def test_failed_attempts_are_recorded_and_run_continues(tmp_path: Path) -> None:
    store = Store(tmp_path, "t")
    adapters = {"a": FakeAdapter(fail_on="one"), "b": FakeAdapter(raise_on="one")}
    run_request_trial(make_trial(warmups=0), store, lambda s: adapters[s.id])
    rows = {(r[0], r[1]): r for r in attempts(store)}
    assert rows[("a", "c1")][4:] == ("error", "HTTP 500")
    assert rows[("b", "c1")][4] == "error"
    assert "RuntimeError: adapter bug" in rows[("b", "c1")][5]
    assert rows[("a", "c2")][4] == "ok"
    assert rows[("b", "c2")][4] == "ok"


def test_repeats(tmp_path: Path) -> None:
    store = Store(tmp_path, "t")
    run_request_trial(make_trial(warmups=0, repeats=2), store, lambda s: FakeAdapter())
    assert sorted({r[2] for r in attempts(store)}) == [1, 2]
    assert len(attempts(store)) == 8


def test_progress_callback_sees_every_attempt(tmp_path: Path) -> None:
    seen: list[str] = []
    run_request_trial(make_trial(warmups=1), Store(tmp_path, "t"), lambda s: FakeAdapter(),
                      on_attempt=lambda info: seen.append(info.status))
    assert len(seen) == 6


def test_context_goes_into_system_message() -> None:
    case = Case(id="c", prompt="Q?", expect="x",
                context=[{"id": "D2", "text": "Links expire after 24 hours."}])
    msgs = build_messages(case)
    assert msgs[0]["role"] == "system"
    assert "[D2] Links expire after 24 hours." in msgs[0]["content"]
    assert msgs[-1] == {"role": "user", "content": "Q?"}
    assert build_messages(Case(id="c", prompt="Q?", expect="x")) == [
        {"role": "user", "content": "Q?"}]


def test_multiple_warmups_keep_separate_raw_logs(tmp_path: Path) -> None:
    store = Store(tmp_path, "t")
    run_request_trial(make_trial(warmups=2), store, lambda s: FakeAdapter())
    paths = [r[0] for r in store.conn.execute("select raw_path from attempt where warmup = 1")]
    assert len(paths) == 4
    assert len(set(paths)) == 4
