"""Run one workload's confirmed cases on its deployments, sequentially.

Every attempt is recorded, failures included. Raw files are written before the
trial row. Budgets, resume and concurrency arrive in milestone 2.
"""

import json
import secrets
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal

from observatory import __version__
from observatory.contracts import Deployment, Project, Run, Trial
from observatory.plan import Plan, PlanError, build_plan, verify_plan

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
        output_text=end.data.get("text") if ok else None,
        served_model=end.data.get("served_model"),
        served_provider=end.data.get("served_provider"),
        first_byte_ms=t.first_byte_ms,
        first_content_ms=t.first_content_ms,
        total_ms=t.total_ms,
        server_timing=server,
        input_tokens=in_tok,
        output_tokens=out_tok,
        cost_usd=trial_cost(d, in_tok, out_tok),
    )


ProviderFactory = Callable[[Deployment, Path], Adapter]


def _charge(trial: Trial, events: list[Event], reserved: float) -> float:
    """What the ledger counts for a finished call. Never less than could have been billed."""
    if trial.cost_usd is not None:
        return trial.cost_usd
    if trial.status == "error" and not any(e.kind == "first_content" for e in events):
        return 0.0  # refused, rate-limited or failed before any output
    return reserved  # output was produced but usage is unknown: assume the worst


def run_plan(project: Project, plan: Plan, *, run_id: str | None = None,
             provider_factory: ProviderFactory | None = None) -> str:
    """Run exactly what the plan froze. Refuses if anything changed since it was made."""
    problems = verify_plan(project, plan)
    if problems:
        raise PlanError("the project changed since the plan was made:\n  "
                        + "\n  ".join(problems))
    factory = provider_factory or make_provider
    workload = project.workload(plan.workload)
    cases = {c.id: c for c in project.cases[plan.workload].cases}
    deployments = {d.id: d for d in project.deployments}
    all_in_split = [c for c in project.cases[plan.workload].cases
                    if plan.split == "all" or c.split == plan.split]
    run = Run(
        id=run_id or new_run_id(), workload_id=plan.workload, split=plan.split,
        deployment_ids=[d.id for d in plan.deployments], case_ids=list(plan.case_ids),
        skipped_unconfirmed=sum(not c.confirmed for c in all_in_split),
        created_at=datetime.now(UTC).isoformat(timespec="seconds"),
        observatory_version=__version__, plan_id=plan.id, repeats=plan.repeats,
        max_output_tokens=plan.max_output_tokens, budget_usd=plan.budget_usd,
    )
    runs_dir = project.root / "runs"
    store = Store(runs_dir / "observatory.db")
    try:
        store.add_run(run)
        for pd in plan.deployments:
            d = deployments[pd.id]
            try:
                provider: Adapter | None = factory(d, project.root)
                unavailable = None
            except ProviderUnavailable as e:
                provider, unavailable = None, str(e)
            for case_id in plan.case_ids:
                c = cases[case_id]
                request, digest = render(workload, c, d, project.repo,
                                         max_tokens=plan.max_output_tokens)
                raw = runs_dir / run.id / "raw" / d.id
                base = {"run_id": run.id, "case_id": c.id, "deployment_id": d.id,
                        "input_hash": digest}
                if provider is None:
                    req_path = _write(raw / f"{c.id}.request.json", json.dumps(
                        {"model": request.model, "messages": request.messages}, indent=2))
                    resp_path = _write(raw / f"{c.id}.response.txt", "")
                    trial = Trial(**base, status="error", error=unavailable,
                                  reserved_usd=0.0, charged_usd=0.0)
                    trial.raw_request_path = str(Path(req_path).relative_to(project.root))
                    trial.raw_response_path = str(Path(resp_path).relative_to(project.root))
                    store.add_trial(trial)
                    continue
                reserved = estimate(request, d).ceiling_usd or 0.0
                if not store.reserve(Trial(**base, status="sent", reserved_usd=reserved),
                                     plan.budget_usd):
                    run.status = "paused_budget"
                    break
                events = list(provider.stream(request))
                req_path = _write(raw / f"{c.id}.request.json",
                                  json.dumps(provider.raw_request, indent=2))
                resp_path = _write(raw / f"{c.id}.response.txt", provider.raw_response)
                trial = _trial_from_events(base, events, d)
                trial.reserved_usd = reserved
                trial.charged_usd = _charge(trial, events, reserved)
                trial.raw_request_path = str(Path(req_path).relative_to(project.root))
                trial.raw_response_path = str(Path(resp_path).relative_to(project.root))
                store.finish_trial(trial)
            if run.status == "paused_budget":
                break
        if run.status == "running":
            run.status = "done"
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
