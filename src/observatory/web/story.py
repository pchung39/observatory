"""One AI call in five short lines: what goes in, the prompt, the model, the check, who uses it.

The scan's facts are exact but long. This says the common ones in plain words. A fact it does not
recognise keeps the scan's own sentence, so nothing is guessed and nothing is lost.
"""

import re
from pathlib import PurePosixPath

NAME = re.compile(r"[\w./:-]+")
RAISES = ("nothing catches it", "propagates to the caller")


def _sentence(value: str) -> str:
    return value[:1].upper() + value[1:] if re.match(r"[a-z]+[ :;,]", value) else value


def _and(names: list[str]) -> str:
    return " and ".join([", ".join(names[:-1]), names[-1]]) if len(names) > 1 else "".join(names)


def _short(names: list[str]) -> str:
    """Two names at most: "ticket and facts", or "ticket and 3 more"."""
    return _and(names if len(names) < 3 else [names[0], f"{len(names) - 1} more"])


def _said(fact: dict) -> str:
    """The scan's own sentence, without the places it cites: the page shows those apart."""
    value = fact["value"]
    if fact["status"] == "unknown" and fact.get("note") and value in ("None", "unknown"):
        value = fact["note"]
    for cite in fact["cite"]:
        value = value.replace(f" ({cite})", "")
    return _sentence(value)


def _step(label: str, fact: dict, lead: str, rest: str = "", state: str = "seen",
          full: str | None = None) -> dict:
    return {"label": label, "lead": lead, "rest": rest, "state": state, "full": full,
            "cite": fact["cite"][0] if fact["cite"] else None}


def _filled(prompt: str) -> list[str]:
    """The names a prompt's user message is built from."""
    found = re.search(r"user: (built from )?([^;]+)", prompt)
    if not found or not found[1] and found[2] in ("text", "unknown"):
        return []  # "text" alone means the scan could not tell; "built from text" is a name
    return [n for n in found[2].split(", ") if re.fullmatch(r"\w+", n)]


def _callers(harness: dict | None) -> list[str]:
    """Who calls it, by name. Code outside any function is named by its file."""
    return list(dict.fromkeys(c["function"] or PurePosixPath(c["path"]).name
                              for c in (harness or {}).get("callers", [])))


def kind(call: dict, harness: dict | None, request: dict, tools: bool) -> str:
    """What comes back: tool calls, data the app reads, or text."""
    if tools:
        return "tools"
    bad = (harness or {}).get("on_bad_output") or {"value": ""}
    data = (request.get("json_output") or "parsed as JSON" in call["downstream"]["value"]
            or call["validation"]["value"].startswith("validated with")
            or bad["value"].startswith("the SDK parses"))
    return "data" if data else "text"


def _input(call: dict, harness: dict | None, request: dict) -> dict:
    names = request.get("inputs") or _filled(call["prompt"]["value"])
    upstream = (harness or {}).get("upstream") or call["inputs"]
    callers = _callers(harness)
    if not names and not call["inputs"]["value"].startswith("none"):
        return _step("Input", upstream, _said(call["inputs"]))
    if not names:
        return _step("Input", upstream, "No inputs")
    where = (f" from {_short(callers)}" if callers else " from outside this repo"
             if "outside this repo" in upstream["value"] else "")
    return _step("Input", upstream, _short(names), where, full=", ".join(names))


def _prompt(call: dict, request: dict) -> dict:
    fact, names = call["prompt"], _filled(call["prompt"]["value"])
    if re.search(r"system: fixed text", fact["value"]):
        parts = names if len(names) < 3 else [names[0], f"{len(names) - 1} more"]
        if request.get("prefill"):
            parts = [*parts, "the first words of the answer"]
        rest = f" plus {_and(parts)}" if parts else ""
        return _step("Prompt", fact, "Fixed instructions", rest,
                     full=", ".join(names) or None)
    if "user: " in fact["value"] and "system: " not in fact["value"]:
        return _step("Prompt", fact, "One message", " with no system prompt")
    return _step("Prompt", fact, _said(fact))


def _model(call: dict) -> dict:
    fact = call["model"]
    known = NAME.fullmatch(fact["value"]) and fact["value"] not in ("None", "unknown")
    return _step("Model", fact, fact["value"] if known else "Chosen while it runs",
                 ", the part you could swap", "model",
                 None if known and fact["status"] == "observed" else fact.get("note"))


def _if_bad(value: str) -> str:
    """What the app does with an answer that fails the check."""
    if any(r in value for r in RAISES):
        return ", or it raises an error"
    caught = re.search(r"(?:(?P<who>[\w<>.]+) catches it|caught at \S+): on .+?, "
                       r"(?P<acts>(?:calls|logs|re-raises|re-throws|raises|returns|continues)\b.*)",
                       value)
    if caught:
        return f". If not, {caught['who'] or 'it'} {caught['acts']}"
    return ""


def _check(call: dict, harness: dict | None) -> dict:
    bad = (harness or {}).get("on_bad_output") or {"value": "", "cite": [], "status": "unknown"}
    checked, value = call["validation"], bad["value"]
    if checked["value"].startswith("validated with"):
        return _step("Answer check", checked, "Must fit its fields", _if_bad(value))
    if value.startswith("the SDK parses"):
        return _step("Answer check", bad, "Must fit its fields", _if_bad(value))
    if "JSON" in value or "parsed as JSON" in call["downstream"]["value"]:
        fields = re.search(r"lacks ([^;]+?)(?:;|$)", value)
        lead = f"Must be JSON with {_and(fields[1].split(', '))}" if fields else "Must be JSON"
        return _step("Answer check", bad if bad["cite"] else checked, lead, _if_bad(value))
    if value.startswith("used as is"):
        return _step("Answer check", bad, "None found",
                     ", so a bad answer is likely passed on", "unsure")
    fact = bad if value else checked
    return _step("Answer check", fact, _said(fact), state="unsure")


def _used(call: dict, harness: dict | None, returns: str) -> dict:
    fact, callers = call["downstream"], _callers(harness)
    back = "returned to the caller" in fact["value"]
    if "written out as it arrives" in fact["value"]:
        return _step("Used by", fact, "Printed as it arrives", ", then returned" if back else "")
    if back:
        gets = "get" if len(callers) > 1 else "gets"
        what = "data" if returns == "data" else "answer"
        return _step("Used by", fact, _short(callers) or "The caller", f" {gets} the {what} back",
                     full=", ".join(callers) or None)
    return _step("Used by", fact, _said(fact), state="unsure")


def steps(call: dict, harness: dict | None, request: dict, returns: str) -> list[dict]:
    return [_input(call, harness, request), _prompt(call, request), _model(call),
            _check(call, harness), _used(call, harness, returns)]
