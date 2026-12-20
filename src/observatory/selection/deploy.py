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


def deployment_for(pick: Pick, prof: Profile, *, schema: dict[str, Any] | None) -> Deployment:
    m, e = pick.candidate.model, pick.candidate.endpoint
    provider: dict[str, Any] = {"order": [e.tag], "allow_fallbacks": False}
    if e.precision and e.precision != "unknown":
        provider["quantizations"] = [e.precision]
    params: dict[str, Any] = {"provider": provider}
    if "schema-enforced JSON" in pick.settings and schema is not None:
        params["response_format"] = {"type": "json_schema", "json_schema": {
            "name": "answer", "strict": True, "schema": _strict(schema)}}
    if "reasoning off" in pick.settings:
        params["reasoning"] = {"effort": "none"}
    provider["require_parameters"] = True
    assert e.input_per_mtok is not None and e.output_per_mtok is not None
    return Deployment(
        id=slug(m.name, e.provider), name=m.name, role="candidate", provider="openai_compat",
        model=m.id + (f":{e.variant}" if e.variant else ""), host=e.provider,
        precision=e.precision, context=e.context, base_url=OPENROUTER_BASE,
        api_key_env=OPENROUTER_KEY_ENV, params=params,
        price=Price(input_per_mtok=e.input_per_mtok, output_per_mtok=e.output_per_mtok,
                    source=e.source.url or "openrouter", as_of=e.source.at.date()),
    )
