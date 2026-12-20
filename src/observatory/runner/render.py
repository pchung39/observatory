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


def render(workload: Workload, case: Case, deployment: Deployment,
           repo: Path) -> tuple[ChatRequest, str]:
    """Return the request and the sha256 of its body (model, messages, params)."""
    t = workload.request
    messages = []
    if t.system:
        messages.append({"role": "system", "content": t.system})
    messages.append({"role": "user", "content": t.user.format_map(case_inputs(case, repo))})
    request = ChatRequest(model=deployment.model, messages=messages, extra=dict(deployment.params),
                          metadata={"case_id": case.id})
    body = {"model": request.model, "messages": messages, "max_tokens": request.max_tokens,
            **request.extra}
    digest = hashlib.sha256(
        json.dumps(body, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()
    ).hexdigest()
    return request, digest
