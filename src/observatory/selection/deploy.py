"""Turn a pick into a deployment pinned to one host and precision.

OpenRouter request settings (docs: provider routing, structured outputs, reasoning tokens):
- provider.order with the endpoint tag and allow_fallbacks false: only that endpoint.
- provider.quantizations: only that precision.
- provider.require_parameters: only endpoints that honour every parameter sent.
- response_format json_schema (strict) for schema-enforced JSON.
- reasoning.effort "none" turns optional reasoning off.
"""

import copy
import re
from typing import Any

import yaml

from observatory.contracts import Deployment, Price
from observatory.selection.picks import Pick
from observatory.selection.profile import Profile

OPENROUTER_BASE = "https://openrouter.ai/api/v1"
OPENROUTER_KEY_ENV = "OPENROUTER_API_KEY"


def slug(*parts: str) -> str:
    text = "-".join(parts).lower()
    return re.sub(r"[^a-z0-9]+", "-", text).strip("-")


def _strict(schema: dict[str, Any]) -> dict[str, Any]:
    """A copy that strict structured-output modes accept: closed objects."""
    out = copy.deepcopy(schema)

    def close(node: Any) -> None:
        if isinstance(node, dict):
            if node.get("type") == "object" and "additionalProperties" not in node:
                node["additionalProperties"] = False
            for value in node.values():
                close(value)
        elif isinstance(node, list):
            for value in node:
                close(value)

    close(out)
    return out


def schema_format(schema: dict[str, Any]) -> dict[str, Any]:
    return {"type": "json_schema", "json_schema": {
        "name": "answer", "strict": True, "schema": _strict(schema)}}


def current_model_params(schema: dict[str, Any]) -> dict[str, Any]:
    """The candidates' JSON setting for the current model, so the comparison is like for
    like. require_parameters keeps OpenRouter on hosts that honour it."""
    return {"provider": {"require_parameters": True}, "response_format": schema_format(schema)}


CURRENT_NOTE = ["Schema-enforced JSON, the same as the candidates, so the comparison is like",
                "for like. Your app does not send this yet: add it there if you keep this model."]


def add_params(text: str, dep_id: str, params: dict[str, Any]) -> str | None:
    """Add a params block to one deployment in deployments.yaml text, keeping everything
    else. None when the deployment is not found or already has params (no hand merging)."""
    lines = text.splitlines()
    start = next((i for i, line in enumerate(lines)
                  if re.fullmatch(rf"\s*- id: ['\"]?{re.escape(dep_id)}['\"]?\s*", line)), None)
    if start is None:
        return None
    indent = " " * (len(lines[start]) - len(lines[start].lstrip()) + 2)
    end = start + 1
    while end < len(lines) and (lines[end].startswith(indent) or not lines[end].strip()):
        if lines[end].startswith(indent + "params:"):
            return None
        end += 1
    while end > start + 1 and not lines[end - 1].strip():
        end -= 1
    body = yaml.safe_dump({"params": params}, sort_keys=False, width=100).splitlines()
    block = [indent + "# " + n for n in CURRENT_NOTE] + [indent + b for b in body]
    return "\n".join(lines[:end] + block + lines[end:]) + "\n"


def deployment_for(pick: Pick, prof: Profile, *, schema: dict[str, Any] | None) -> Deployment:
    m, e = pick.candidate.model, pick.candidate.endpoint
    provider: dict[str, Any] = {"order": [e.tag], "allow_fallbacks": False}
    if e.precision and e.precision != "unknown":
        provider["quantizations"] = [e.precision]
    params: dict[str, Any] = {"provider": provider}
    if "schema-enforced JSON" in pick.settings and schema is not None:
        params["response_format"] = schema_format(schema)
    if "reasoning off" in pick.settings:
        params["reasoning"] = {"effort": "none"}
    provider["require_parameters"] = True
    assert e.input_per_mtok is not None and e.output_per_mtok is not None
    return Deployment(
        id=slug(m.name, e.provider), name=m.name, role="candidate", provider="openai_compat",
        model=m.id + (f":{e.variant}" if e.variant else ""), host=e.provider,
        precision=e.precision, context=e.context, base_url=OPENROUTER_BASE,
        api_key_env=OPENROUTER_KEY_ENV, params=params, public_score=pick.score,
        price=Price(input_per_mtok=e.input_per_mtok, output_per_mtok=e.output_per_mtok,
                    source=e.source.url or "openrouter", as_of=e.source.at.date()),
    )
