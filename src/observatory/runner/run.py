"""Run one workload's confirmed cases on its deployments, sequentially.

Every attempt is recorded, failures included. Raw files are written before the
trial row. Budgets, resume and concurrency arrive in milestone 2.
"""

import json
import secrets
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal

from observatory import __version__
from observatory.contracts import Case, Deployment, Project, Run, Trial

from .anthropic_compat import AnthropicCompatAdapter
from .cost import trial_cost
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


def run_workload(project: Project, workload_id: str, *,
                 split: Literal["dev", "holdout", "all"] = "dev",
                 deployment_ids: list[str] | None = None, run_id: str | None = None) -> str:
    workload = project.workload(workload_id)
    all_cases = project.cases[workload_id].cases
    in_split = [c for c in all_cases if split == "all" or c.split == split]
    cases: list[Case] = [c for c in in_split if c.confirmed]
    deployments = [d for d in project.deployments
                   if deployment_ids is None or d.id in deployment_ids]
    run_id = run_id or new_run_id()
    runs_dir = project.root / "runs"
    store = Store(runs_dir / "observatory.db")
    try:
        store.add_run(Run(
            id=run_id, workload_id=workload_id, split=split,
            deployment_ids=[d.id for d in deployments], case_ids=[c.id for c in cases],
            skipped_unconfirmed=len(in_split) - len(cases),
            created_at=datetime.now(UTC).isoformat(timespec="seconds"),
            observatory_version=__version__,
        ))
        for d in deployments:
            try:
                provider: Adapter | None = make_provider(d, project.root)
                unavailable = None
            except ProviderUnavailable as e:
                provider, unavailable = None, str(e)
            for c in cases:
                request, digest = render(workload, c, d, project.repo)
                raw = runs_dir / run_id / "raw" / d.id
                base = {"run_id": run_id, "case_id": c.id, "deployment_id": d.id,
                        "input_hash": digest}
                if provider is None:
                    req_path = _write(raw / f"{c.id}.request.json", json.dumps(
                        {"model": request.model, "messages": request.messages}, indent=2))
                    resp_path = _write(raw / f"{c.id}.response.txt", "")
                    trial = Trial(**base, status="error", error=unavailable)
                else:
                    events = list(provider.stream(request))
                    req_path = _write(raw / f"{c.id}.request.json",
                                      json.dumps(provider.raw_request, indent=2))
                    resp_path = _write(raw / f"{c.id}.response.txt", provider.raw_response)
                    trial = _trial_from_events(base, events, d)
                trial.raw_request_path = str(Path(req_path).relative_to(project.root))
                trial.raw_response_path = str(Path(resp_path).relative_to(project.root))
                store.add_trial(trial)
    finally:
        store.close()
    return run_id
