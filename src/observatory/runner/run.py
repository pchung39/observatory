"""Run a frozen plan sequentially, within its budget, resumably.

Each call is first recorded as "sent" with its cost ceiling reserved, then
settled with its result. On resume, the latest attempt of each (case,
deployment, repetition) decides what happens:
- ok, or a provider error: finished, skipped
- still "sent": uncertain (the process died mid-call; it may have been billed).
  Skipped unless retry_uncertain, which closes it as billed and sends again.
- interrupted or unavailable: sent again as a new attempt
Every attempt keeps its own raw files and row. Nothing is dropped.
"""

import json
import secrets
import time
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal

from observatory import __version__
from observatory.contracts import Deployment, Project, Run, ToolCall, Trial
from observatory.plan import (
    Plan,
    PlanDeployment,
    PlanError,
    build_plan,
    load_plan,
    verify_plan,
    write_plan,
)

from .anthropic_compat import AnthropicCompatAdapter
from .cost import trial_cost
from .estimate import estimate
from .events import Adapter, Event, MissingKey
from .offline import OfflineProvider, load_script
from .openai_compat import OpenAICompatAdapter
from .render import render
from .store import Store
from .timing import from_events


class ProviderUnavailable(Exception):
    pass


def make_provider(d: Deployment, root: Path) -> Adapter:
    if d.provider == "offline":
        path = root / (d.script or "")
        try:
            return OfflineProvider(load_script(path))
        except (OSError, ValueError) as e:
            raise ProviderUnavailable(f"cannot load offline script {d.script}: {e}") from e
    try:
        if d.provider == "openai_compat":
            return OpenAICompatAdapter(base_url=d.base_url or "", api_key_env=d.api_key_env)
        return AnthropicCompatAdapter(base_url=d.base_url or "", api_key_env=d.api_key_env)
    except MissingKey as e:
        raise ProviderUnavailable(f"{d.id}: {e}") from e


def new_run_id() -> str:
    return datetime.now(UTC).strftime("r-%Y%m%d-%H%M%S-") + secrets.token_hex(2)


def _write(path: Path, text: str) -> str:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    return str(path)


def _trial_from_events(base: dict, events: list[Event], d: Deployment) -> Trial:
    end = events[-1]
    usage = next((e.data for e in events if e.kind == "usage"), {})
    server = next((e.data for e in events if e.kind == "server_timing"), None)
    t = from_events(events)
    ok = end.kind == "done"
    in_tok, out_tok = usage.get("input_tokens"), usage.get("output_tokens")
    return Trial(
        **base,
        status="ok" if ok else "error",
        error=None if ok else str(end.data.get("message", "unknown error")),
        error_kind=None if ok else classify(events),
        http_status=_status(events),
        output_text=end.data.get("text") if ok else None,
        tool_calls=[ToolCall(name=e.data.get("name") or "", arguments=e.data.get("arguments") or "")
                    for e in events if e.kind == "tool_call"] if ok else None,
        finish_reason=end.data.get("finish_reason") if ok else None,
        served_model=end.data.get("served_model"),
        served_provider=end.data.get("served_provider"),
        first_byte_ms=t.first_byte_ms,
        first_reasoning_ms=t.first_reasoning_ms,
        first_content_ms=t.first_content_ms,
        total_ms=t.total_ms,
        server_timing=server,
        input_tokens=in_tok,
        output_tokens=out_tok,
        reasoning_tokens=usage.get("reasoning_tokens"),
        cost_usd=trial_cost(d, in_tok, out_tok),
    )


def _charge(trial: Trial, events: list[Event], reserved: float) -> float:
    """What the ledger counts for a finished call. Never less than could have been billed."""
    if trial.cost_usd is not None:
        return trial.cost_usd
    if trial.status == "error" and not any(
            e.kind in ("first_reasoning", "first_content") for e in events):
        return 0.0  # refused, rate-limited or failed before any output
    return reserved  # output was produced but usage is unknown: assume the worst


ProviderFactory = Callable[[Deployment, Path], Adapter]
Key = tuple[str, str, str, int]
RESEND = {"interrupted", "unavailable"}  # we stopped it, or it never left: send again
RETRYABLE = {"rate_limit", "server_error", "connection", "timeout"}  # worth another try
MAX_ATTEMPTS = 3
BACKOFF_S = (1, 4)  # wait before attempts 2 and 3; offline deployments never wait


def _status(events: list[Event]) -> int | None:
    for e in reversed(events):
        status = e.data.get("status")
        if isinstance(status, int):
            return status
    return None


def classify(events: list[Event]) -> str:
    """Why a call failed, from its events. Decides whether a retry makes sense."""
    end = events[-1].data
    if end.get("error") == "timeout":
        return "timeout"
    status = _status(events)
    if status == 429 or end.get("error") == "rate_limit":
        return "rate_limit"
    if status is not None and status >= 500:
        return "server_error"
    if status is not None and status >= 400:
        return "client_error"
    if any(e.kind == "first_content" for e in events):
        return "stream_error"  # output started: a retry could be billed twice
    if not any(e.kind == "first_byte" for e in events):
        return "connection"
    return "stream_error"


def latest_attempts(trials: list[Trial]) -> dict[Key, Trial]:
    latest: dict[Key, Trial] = {}
    for t in trials:
        if t.key not in latest or t.attempt > latest[t.key].attempt:
            latest[t.key] = t
    return latest


def _next_attempt(prev: Trial | None, retry_uncertain: bool) -> int | None:
    """The attempt number to send next for a key, or None to leave it alone."""
    if prev is None:
        return 1
    if prev.status == "sent":
        return prev.attempt + 1 if retry_uncertain else None
    if prev.status == "error" and prev.error_kind in RESEND:
        return prev.attempt + 1
    if prev.status == "error" and prev.error_kind in RETRYABLE and prev.attempt < MAX_ATTEMPTS:
        return prev.attempt + 1
    return None


def arms(plan: Plan | None, case_ids: list[str], deployment_id: str) -> list[tuple[str, list[str]]]:
    """What a run sends to one deployment: every case, unchanged."""
    return [("none", case_ids)]


def remaining(project: Project, run_id: str, retry_uncertain: bool = False) -> dict[str, int]:
    """Requests a resume would send, per deployment."""
    store = Store(project.root / "runs" / "observatory.db")
    try:
        run = store.get_run(run_id)
        latest = latest_attempts(store.trials(run_id))
    finally:
        store.close()
    path = project.root / "plans" / f"{run.plan_id}.yaml" if run.plan_id else None
    plan = load_plan(path) if path and path.exists() else None
    out: dict[str, int] = {}
    for d in run.deployment_ids:
        out[d] = sum(_next_attempt(latest.get((c, d, iv, r)), retry_uncertain) is not None
                     for r in range(run.repeats) for iv, ids in arms(plan, run.case_ids, d)
                     for c in ids)
    return out


def _paths(raw: Path, case_id: str, rep: int, attempt: int,
           intervention: str = "none") -> tuple[Path, Path]:
    tag = "" if intervention == "none" else "." + intervention.replace(":", "-")
    stem = f"{case_id}{tag}.r{rep}.a{attempt}"
    return raw / f"{stem}.request.json", raw / f"{stem}.response.txt"


def _execute(project: Project, plan: Plan, run: Run, store: Store,
             factory: ProviderFactory, retry_uncertain: bool,
             sleep: Callable[[float], None], wait: bool = False) -> None:
    """Every model takes every test. With a tryout, they all take those tests first, and only the
    finalists and the current model take the rest. With `wait`, a person picks the finalists: the
    run stops after the tryout until `go_on`."""
    unknown: list[bool] = []  # a stage that left calls with no known result

    def send(takers: list[PlanDeployment], case_ids: list[str]) -> bool:
        left = _send(project, plan, takers, case_ids, run, store, factory, retry_uncertain, sleep)
        unknown.append(bool(left))
        run.status = "paused_budget" if left is None else "uncertain" if any(unknown) else "done"
        return left is not None

    if not send(plan.deployments, plan.tryout or plan.case_ids) or not plan.tryout:
        return
    if run.finalists is None and wait:
        run.status = "waiting"
        return
    if run.finalists is None:
        from observatory.report.terminal import tryout_of  # it imports this module
        run.finalists = tryout_of(project, run.id).finalists
        store.update_run(run)
    on = {*run.finalists, *(d.id for d in plan.deployments if d.current)}
    if run.finalists:
        send([d for d in plan.deployments if d.id in on], plan.case_ids)


def _send(project: Project, plan: Plan, takers: list[PlanDeployment], case_ids: list[str],
          run: Run, store: Store, factory: ProviderFactory, retry_uncertain: bool,
          sleep: Callable[[float], None]) -> int | None:
    """Send what is not finished yet. Returns how many calls have no known result, or None when
    the budget stopped it."""
    workload = project.workload(plan.workload)
    cases = {c.id: c for c in project.cases[plan.workload].cases}
    deployments = {d.id: d for d in project.deployments}
    latest = latest_attempts(store.trials(run.id))
    uncertain_left = 0

    def rel(path: Path) -> str:
        return str(path.relative_to(project.root))

    for pd in takers:
        d = deployments[pd.id]
        provider: Adapter | None = None
        unavailable: str | None = None
        raw = project.root / "runs" / run.id / "raw" / d.id
        todo = [(iv, cid) for iv, ids in arms(plan, case_ids, d.id) for cid in ids]
        for rep in range(plan.repeats):
            for iv, case_id in todo:
                c = cases[case_id]
                prev = latest.get((c.id, d.id, iv, rep))
                attempt = _next_attempt(prev, retry_uncertain)
                if attempt is None:
                    uncertain_left += prev is not None and prev.status == "sent"
                    continue
                if prev is not None and prev.status == "sent":
                    store.finish_trial(prev.model_copy(update={
                        "status": "error", "error_kind": "uncertain",
                        "error": "sent, but no result was recorded; it may have been billed",
                        "charged_usd": prev.reserved_usd}))
                if provider is None and unavailable is None:
                    try:
                        provider = factory(d, project.root)
                    except ProviderUnavailable as e:
                        unavailable = str(e)
                while True:
                    request, digest = render(
                        workload, c, d, project.repo, max_tokens=plan.max_output_tokens,
                        intervention=iv)
                    base = {"run_id": run.id, "case_id": c.id, "deployment_id": d.id,
                            "intervention": iv, "repetition": rep, "attempt": attempt,
                            "input_hash": digest}
                    req_path, resp_path = _paths(raw, c.id, rep, attempt, iv)
                    if provider is None:
                        _write(req_path, json.dumps({"model": request.model,
                                                     "messages": request.messages}, indent=2))
                        _write(resp_path, "")
                        store.add_trial(Trial(**base, status="error", error=unavailable,
                                              error_kind="unavailable", reserved_usd=0.0,
                                              charged_usd=0.0, raw_request_path=rel(req_path),
                                              raw_response_path=rel(resp_path)))
                        break
                    reserved = estimate(request, d).ceiling_usd or 0.0
                    if not store.reserve(Trial(**base, status="sent", reserved_usd=reserved),
                                         plan.budget_usd):
                        return None
                    try:
                        events = list(provider.stream(request))
                    except KeyboardInterrupt:
                        _write(req_path, json.dumps(provider.raw_request, indent=2))
                        _write(resp_path, provider.raw_response)
                        store.finish_trial(Trial(
                            **base, status="error", error="interrupted by the user",
                            error_kind="interrupted", reserved_usd=reserved, charged_usd=reserved,
                            raw_request_path=rel(req_path), raw_response_path=rel(resp_path)))
                        run.status = "interrupted"
                        store.update_run(run)
                        raise
                    _write(req_path, json.dumps(provider.raw_request, indent=2))
                    _write(resp_path, provider.raw_response)
                    trial = _trial_from_events(base, events, d)
                    trial.reserved_usd = reserved
                    trial.charged_usd = _charge(trial, events, reserved)
                    trial.raw_request_path = rel(req_path)
                    trial.raw_response_path = rel(resp_path)
                    store.finish_trial(trial)
                    if (trial.error_kind in RETRYABLE and attempt < MAX_ATTEMPTS):
                        if d.provider != "offline":
                            sleep(BACKOFF_S[attempt - 1])
                        attempt += 1
                        continue
                    break
    return uncertain_left


def run_plan(project: Project, plan: Plan, *, run_id: str | None = None,
             provider_factory: ProviderFactory | None = None,
             sleep: Callable[[float], None] = time.sleep, wait: bool = False) -> str:
    """Run exactly what the plan froze. Refuses if anything changed since it was made."""
    problems = verify_plan(project, plan)
    if problems:
        raise PlanError("the project changed since the plan was made:\n  "
                        + "\n  ".join(problems))
    if not (project.root / "plans" / f"{plan.id}.yaml").exists():
        write_plan(project, plan)
    planned = {d.id for d in plan.deployments}
    all_in_split = [c for c in project.cases[plan.workload].cases
                    if plan.split == "all" or c.split == plan.split]
    run = Run(
        id=run_id or new_run_id(), workload_id=plan.workload, split=plan.split,
        deployment_ids=[d.id for d in plan.deployments], case_ids=list(plan.case_ids),
        deployments=[d for d in project.deployments if d.id in planned],
        workload=project.workload(plan.workload), case_hashes=plan.case_hashes,
        cases=[c for c in project.cases[plan.workload].cases if c.id in plan.case_ids],
        skipped_unconfirmed=sum(not c.confirmed for c in all_in_split),
        created_at=datetime.now(UTC).isoformat(timespec="seconds"),
        observatory_version=__version__, plan_id=plan.id, repeats=plan.repeats,
        max_output_tokens=plan.max_output_tokens, budget_usd=plan.budget_usd, kind=plan.kind,
        tryout=plan.tryout,
    )
    store = Store(project.root / "runs" / "observatory.db")
    try:
        store.add_run(run)
        _execute(project, plan, run, store, provider_factory or make_provider, False, sleep,
                 wait)
        store.update_run(run)
    finally:
        store.close()
    return run.id


def go_on(project: Project, run_id: str, finalists: list[str], budget_usd: float | None) -> None:
    """Set who takes the tests after the tryout, best first, and the most the whole run may cost.
    Resuming the run then sends them. With nobody, the run is over."""
    store = Store(project.root / "runs" / "observatory.db")
    try:
        run = store.get_run(run_id)
        run.finalists, run.budget_usd = finalists, budget_usd
        run.status = "running" if finalists else "done"
        store.update_run(run)
    finally:
        store.close()


def resume_run(project: Project, run_id: str, *, retry_uncertain: bool = False,
               provider_factory: ProviderFactory | None = None,
               sleep: Callable[[float], None] = time.sleep) -> str:
    """Continue a run from its plan without repeating finished calls."""
    store = Store(project.root / "runs" / "observatory.db")
    try:
        run = store.get_run(run_id)
        if run.plan_id is None:
            raise PlanError(f"run {run_id} has no plan to resume from")
        plan = load_plan(project.root / "plans" / f"{run.plan_id}.yaml")
        problems = verify_plan(project, plan)
        if problems:
            raise PlanError("the project changed since the plan was made:\n  "
                            + "\n  ".join(problems))
        plan = plan.model_copy(update={"budget_usd": run.budget_usd})  # it may have been raised
        run.status = "running"
        store.update_run(run)
        _execute(project, plan, run, store, provider_factory or make_provider, retry_uncertain,
                 sleep)
        store.update_run(run)
    finally:
        store.close()
    return run.id


def run_workload(project: Project, workload_id: str, *,
                 split: Literal["dev", "holdout", "all"] = "dev",
                 deployment_ids: list[str] | None = None, run_id: str | None = None,
                 budget_usd: float | None = None,
                 provider_factory: ProviderFactory | None = None) -> str:
    """Plan and run in one step (no approval: callers that send data must ask first)."""
    plan = build_plan(project, workload_id, split=split, deployment_ids=deployment_ids,
                      budget_usd=budget_usd)
    return run_plan(project, plan, run_id=run_id, provider_factory=provider_factory)
