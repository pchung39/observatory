"""Turn a workload's request template and a case into the exact request sent."""

import hashlib
import json
from pathlib import Path

from observatory.contracts import Case, Deployment, Workload

from .events import ChatRequest


def case_inputs(case: Case, repo: Path) -> dict[str, str]:
    values = dict(case.input)
    for name, rel in case.files.items():
        values[name] = (repo / rel).read_text()
    return values


def _sha256(obj: object) -> str:
    return hashlib.sha256(
        json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False,
                   default=str).encode()
    ).hexdigest()


def messages_for(workload: Workload, case: Case, repo: Path,
                 inputs: dict[str, str] | None = None) -> list[dict[str, str]]:
    """The messages for a case; `inputs` replaces its template values (an investigation)."""
    t = workload.request
    messages = []
    values = case_inputs(case, repo) if inputs is None else inputs
    if t.system:
        system = t.system.format_map(values) if t.fill_system else t.system
        messages.append({"role": "system", "content": system})
    messages.append({"role": "user", "content": t.user.format_map(values)})
    if t.prefill:
        messages.append({"role": "assistant", "content": t.prefill})
    return messages


def case_hash(workload: Workload, case: Case, repo: Path) -> str:
    """Fingerprint of what a case sends, independent of the deployment."""
    return _sha256(messages_for(workload, case, repo))


# What every API does anyway. Sending these would only lose hosts that don't list the setting.
TOOL_DEFAULTS = {"tool_choice": "auto", "parallel_tool_calls": True}


def render(workload: Workload, case: Case, deployment: Deployment, repo: Path,
           max_tokens: int = 512, *, inputs: dict[str, str] | None = None,
           params: dict | None = None, intervention: str = "none") -> tuple[ChatRequest, str]:
    """Return the request and the sha256 of its body (model, messages, params).

    An investigation passes its changed `inputs` and extra `params`; `intervention` names the
    change in the metadata, which is never sent."""
    messages = messages_for(workload, case, repo, inputs)
    settings = dict(workload.request.settings)  # the app's; a deployment's own params win
    for name, default in TOOL_DEFAULTS.items():
        if name in settings and settings[name] == default:
            del settings[name]
    if deployment.provider == "anthropic":
        settings.pop("response_format", None)  # an OpenAI-style setting that API refuses
    request = ChatRequest(model=deployment.model, messages=messages, max_tokens=max_tokens,
                          tools=workload.request.tools,
                          extra=settings | deployment.params | (params or {}),
                          metadata={"case_id": case.id}
                          | ({"intervention": intervention} if intervention != "none" else {}))
    body = {"model": request.model, "messages": messages, "max_tokens": request.max_tokens,
            **request.extra, **({"tools": request.tools} if request.tools else {})}
    return request, _sha256(body)
