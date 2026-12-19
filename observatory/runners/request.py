"""Request trials: send each case to each setup, sequentially, and record everything."""

from __future__ import annotations

import random
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from observatory.adapters.base import Adapter, ChatRequest, Event
from observatory.store import Store, now_iso
from observatory.trial import Case, Setup, Trial


@dataclass(frozen=True)
class AttemptInfo:
    setup_id: str
    case_id: str
    repeat: int
    warmup: bool
    status: str
    error: str | None
    text: str | None
    total_ms: float | None
    first_content_ms: float | None
    finish_reason: str | None
    passed: bool | None = None
    grade_reason: str | None = None

    @property
    def answered(self) -> bool:
        """Finished and produced visible content. Reasoning alone does not count."""
        return self.status == "ok" and bool((self.text or "").strip())


def build_messages(case: Case) -> list[dict[str, Any]]:
    msgs: list[dict[str, Any]] = []
    if case.context:
        docs = "\n".join(f"[{d.get('id', '?')}] {d.get('text', '')}" for d in case.context)
        msgs.append({"role": "system",
                     "content": "Answer using only these documents. If they do not contain "
                                "the answer, say so.\n\n" + docs})
    msgs.append({"role": "user", "content": case.prompt})
    return msgs


def _collect(adapter: Adapter, request: ChatRequest) -> list[Event]:
    """Drain the stream. An unexpected exception becomes an error event, never a lost attempt."""
    events: list[Event] = []
    try:
        for e in adapter.stream(request):
            events.append(e)
    except Exception as exc:  # noqa: BLE001 - recording the failure is the point
        if not events:
            events.append(Event("sent", time.perf_counter_ns()))
        events.append(Event("error", time.perf_counter_ns(),
                            {"message": f"{type(exc).__name__}: {exc}"}))
    return events


def run_request_trial(
    trial: Trial,
    store: Store,
    make_adapter: Callable[[Setup], Adapter],
    *,
    git_commit: str | None = None,
    on_attempt: Callable[[AttemptInfo], None] | None = None,
) -> str:
    # Shuffle (setup, case) pairs per repeat (SPEC §8) so drift over time (server
    # warm-up, other load) spreads across setups instead of landing on one.
    seed = trial.settings.seed
    if seed is None:
        seed = random.SystemRandom().randrange(2**31)
    rng = random.Random(seed)
    settings = {**trial.settings.model_dump(), "seed": seed}
    run_id = store.start_run(name=trial.name, kind=trial.kind, bar=trial.bar,
                             setups=trial.setups, git_commit=git_commit,
                             baseline=trial.baseline_id, settings=settings)
    adapters = {s.id: make_adapter(s) for s in trial.setups}

    def attempt(setup: Setup, case: Case, repeat: int, warmup: bool) -> None:
        adapter = adapters[setup.id]
        req = ChatRequest(model=setup.model, messages=build_messages(case),
                          max_tokens=trial.settings.max_tokens, tools=case.tools,
                          extra=setup.params)
        started = now_iso()
        events = _collect(adapter, req)
        attempt_id = store.record_attempt(
            run_id=run_id, setup_id=setup.id, case_id=case.id, repeat=repeat, warmup=warmup,
            events=events, raw_request=adapter.raw_request, raw_response=adapter.raw_response,
            started_at=started, expect=case.expect, price=setup.price,
        )
        if on_attempt:
            row = store.conn.execute(
                "select a.status, a.error, m.text, m.total_ms, m.first_content_ms,"
                " m.finish_reason, g.passed, g.reason"
                " from attempt a join metrics m on m.attempt_id = a.id"
                " left join grade g on g.attempt_id = a.id where a.id = ?",
                (attempt_id,),
            ).fetchone()
            status, error, text, total, first, finish, passed, reason = tuple(row)
            on_attempt(AttemptInfo(setup.id, case.id, repeat, warmup, status, error, text,
                                   total, first, finish,
                                   None if passed is None else bool(passed), reason))

    # Warm-ups: stored as evidence (cold starts stay visible), excluded from results.
    for setup in trial.setups:
        for i in range(1, trial.settings.warmups + 1):
            attempt(setup, trial.cases[0], repeat=i, warmup=True)

    for repeat in range(1, trial.settings.repeats + 1):
        pairs = [(setup, case) for setup in trial.setups for case in trial.cases]
        rng.shuffle(pairs)
        for setup, case in pairs:
            attempt(setup, case, repeat, warmup=False)
    return run_id
