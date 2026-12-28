"""The tools an app gives its model, in one shape whichever API the app uses.

The shape is OpenAI's chat one: {"type": "function", "function": {name, description,
parameters}}. A provider's adapter turns it back into its own. Anything a host runs itself, such
as web search, is refused: no other host has it, so a comparison would not be fair.
"""

import json
import re
from typing import Any

from jsonschema import Draft202012Validator, SchemaError

NO_INPUTS = {"type": "object", "properties": {}}
IGNORED = {"cache_control"}  # changes the bill, never the answer


class UnknownTool(ValueError):
    pass


def shared_tool(raw: Any) -> dict[str, Any]:
    """One tool, from OpenAI's chat or responses format, or Anthropic's."""
    if not isinstance(raw, dict):
        raise UnknownTool("a tool that is not a plain definition")
    kind = raw.get("type", "custom")
    if kind == "function" and isinstance(raw.get("function"), dict):
        fn, schema, rest = raw["function"], "parameters", set(raw) - {"type", "function"}
    elif kind == "function":
        fn, schema, rest = raw, "parameters", set()
    elif kind == "custom" and "input_schema" in raw:
        fn, schema, rest = raw, "input_schema", set()
    else:
        raise UnknownTool(f"`{raw.get('name') or kind}`, which the host runs itself")
    rest |= set(fn) - {"type", "name", "description", "strict", schema}
    if rest - IGNORED or not isinstance(fn.get("name"), str):
        raise UnknownTool(f"the tool `{fn.get('name', '?')}`: {', '.join(sorted(rest)) or 'name'}")
    out: dict[str, Any] = {"name": fn["name"]}
    if fn.get("description"):
        out["description"] = fn["description"]
    out["parameters"] = fn.get(schema) or NO_INPUTS
    try:
        Draft202012Validator.check_schema(out["parameters"])
    except SchemaError as e:
        raise UnknownTool(f"the tool `{fn['name']}`: its inputs are not a valid schema") from e
    if re.search(r'"\$ref": "(?!#)', json.dumps(out["parameters"])):
        raise UnknownTool(f"the tool `{fn['name']}`: its inputs are described in another file")
    if fn.get("strict") is not None:
        out["strict"] = fn["strict"]
    return {"type": "function", "function": out}


def shared_choice(raw: Any) -> dict[str, Any]:
    """The app's tool_choice as the settings every OpenAI-style host takes."""
    if raw is None:
        return {}
    if isinstance(raw, str):
        return {"tool_choice": raw}
    kind = raw.get("type") if isinstance(raw, dict) else None
    name = raw.get("name") or (raw.get("function") or {}).get("name") if kind else None
    known = {"auto": "auto", "none": "none", "any": "required"}
    if kind in known:
        out: dict[str, Any] = {"tool_choice": known[kind]}
    elif kind in ("tool", "function") and name:
        out = {"tool_choice": {"type": "function", "function": {"name": name}}}
    else:
        raise UnknownTool("the setting tool_choice")
    if raw.get("disable_parallel_tool_use"):
        out["parallel_tool_calls"] = False
    return out


def tool_inputs(tools: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    """Each tool's name, and the schema of what it takes."""
    return {t["function"]["name"]: t["function"].get("parameters") or NO_INPUTS for t in tools}
