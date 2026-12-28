"""Grade one trial against its case.

Rules:
- A failed attempt is not graded: outcome "error", category infrastructure_failure.
- Every tool call must name one of the app's tools and fit its inputs, whatever the test asks.
  No tool is ever run.
- Checks run in order. After the first failure the rest are "not_run".
- A format failure (json_object, json_schema) is bad_format.
- A wrong value takes the category of a matching known_wrong entry, else wrong_value.
- Reasoning (<think>...</think>) is removed before grading and flagged.
- JSON is parsed the way the app does it: a Markdown code fence is a format failure unless
  the app removes it, and text the app puts back in front is put back here too.
- When strict parsing fails, the last JSON object inside the text is kept as `embedded`.
  It never changes the outcome; it only tells the report what the model meant.
"""

import json
import re
from dataclasses import dataclass, field
from typing import Any, Literal

from jsonschema import Draft202012Validator

from observatory.contracts import (
    Case,
    Check,
    Contains,
    ExactText,
    FieldEquals,
    FieldIn,
    JsonObject,
    JsonSchemaCheck,
    MaxOutputTokens,
    NoToolCall,
    Parsing,
    Regex,
    ToolCall,
    ToolCallCheck,
    Trial,
)
from observatory.contracts.tools import tool_inputs

GRADER_VERSION = "4"
CALLS = -1  # the index of the check every test gets when the app gives the model tools

_THINK_BLOCK = re.compile(r"<think>.*?</think>", re.DOTALL | re.IGNORECASE)
_STRAY_CLOSE = re.compile(r"^.*?</think>", re.DOTALL | re.IGNORECASE)
_FENCE = re.compile(r"\A```(?:json)?\s*\n?(.*?)\s*```\Z", re.DOTALL | re.IGNORECASE)
_MISSING = object()

Status = Literal["pass", "fail", "not_run", "unknown"]


@dataclass(frozen=True)
class CheckResult:
    index: int
    type: str
    status: Status
    detail: str = ""


@dataclass(frozen=True)
class Grade:
    case_id: str
    deployment_id: str
    outcome: Literal["pass", "fail", "error"]
    category: str | None  # None when passed
    detail: str
    checks: list[CheckResult] = field(default_factory=list)
    answer: Any = None  # the parsed JSON answer, when there is one
    embedded: Any = None  # a JSON object found inside a badly formatted answer
    reasoning_stripped: bool = False
    grader_version: str = GRADER_VERSION


def strip_reasoning(text: str) -> tuple[str, bool]:
    """Remove <think> blocks and anything before a stray </think>. Return (answer, stripped)."""
    cleaned = _THINK_BLOCK.sub("", text)
    if "</think>" in cleaned.lower():
        cleaned = _STRAY_CLOSE.sub("", cleaned, count=1)
    return cleaned.strip(), cleaned != text


def _parse(text: str) -> Any:
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        return _MISSING


def _field(answer: Any, path: str) -> Any:
    for part in path.split("."):
        if not isinstance(answer, dict) or part not in answer:
            return _MISSING
        answer = answer[part]
    return answer


def _arguments(call: ToolCall) -> Any:
    """What a call passes. Some models leave it empty for a tool that takes nothing."""
    return _parse(call.arguments) if call.arguments.strip() else {}


def _misuse(calls: list[ToolCall], tools: list[dict]) -> str | None:
    """The first call the app itself could not have run."""
    inputs = tool_inputs(tools)
    for c in calls:
        if c.name not in inputs:
            return f"called {c.name or 'a tool with no name'}, which is not one of your tools"
        args = _arguments(c)
        if args is _MISSING:
            return f"the arguments for {c.name} are not valid JSON"
        errors = sorted(Draft202012Validator(inputs[c.name]).iter_errors(args),
                        key=lambda e: [str(p) for p in e.path])
        if errors:
            return f"the arguments do not fit {c.name}: {errors[0].message}"
    return None


def _same(got: Any, want: Any) -> bool:
    """Equal, but never true for 1, which Python would allow."""
    return got == want and isinstance(got, bool) == isinstance(want, bool)


def _called(check: ToolCallCheck, calls: list[ToolCall], text: str) -> str | None:
    """Why no call is the one the test asks for, or None when one is."""
    mine = [_arguments(c) for c in calls if c.name == check.name]
    if not mine:
        if calls:
            return f"called {_names(calls)}, not {check.name}"
        if check.name in text:
            return f"wrote about {check.name} but did not call it"
        return f"did not call {check.name}"
    first = None
    for args in mine:
        args = args if isinstance(args, dict) else {}
        wrong = [k for k, v in check.arguments.items() if k not in args or not _same(args[k], v)]
        if not wrong:
            return None
        k = wrong[0]
        got = json.dumps(args[k], ensure_ascii=False) if k in args else "missing"
        want = json.dumps(check.arguments[k], ensure_ascii=False)
        first = first or f"called {check.name}, but {k} was {got}, expected {want}"
    return first


def _names(calls: list[ToolCall]) -> str:
    return ", ".join(dict.fromkeys(c.name for c in calls))


def _run_check(check: Check, text: str, answer: Any, trial: Trial) -> tuple[Status, str]:
    match check:
        case JsonObject():
            ok = isinstance(answer, dict)
            return ("pass", "") if ok else ("fail", "the answer is not a JSON object")
        case JsonSchemaCheck():
            if answer is _MISSING:
                return "fail", "the answer is not JSON"
            errors = sorted(Draft202012Validator(check.json_schema).iter_errors(answer),
                            key=lambda e: list(e.path))
            return ("pass", "") if not errors else ("fail", errors[0].message)
        case FieldEquals():
            got = _field(answer, check.field)
            if got is _MISSING:
                return "fail", f"no field {check.field}"
            ok = got == check.value
            return ("pass", "") if ok else ("fail", f"{check.field} = {got!r}, "
                                                    f"expected {check.value!r}")
        case FieldIn():
            got = _field(answer, check.field)
            if got is _MISSING:
                return "fail", f"no field {check.field}"
            ok = got in check.values
            return ("pass", "") if ok else ("fail", f"{check.field} = {got!r}, "
                                                    f"expected one of {check.values!r}")
        case ExactText():
            ok = text == check.value
            return ("pass", "") if ok else ("fail", f"expected exactly {check.value!r}")
        case Contains():
            ok = check.value in text
            return ("pass", "") if ok else ("fail", f"does not contain {check.value!r}")
        case Regex():
            ok = re.search(check.pattern, text) is not None
            return ("pass", "") if ok else ("fail", f"does not match /{check.pattern}/")
        case MaxOutputTokens():
            if trial.output_tokens is None:
                return "unknown", "output tokens were not reported"
            ok = trial.output_tokens <= check.max
            return ("pass", "") if ok else ("fail", f"{trial.output_tokens} output tokens > "
                                                    f"{check.max}")
        case ToolCallCheck() | NoToolCall() if trial.tool_calls is None:
            return "unknown", "the model's tool calls were not recorded"
        case ToolCallCheck():
            why = _called(check, trial.tool_calls, text)
            return ("fail", why) if why else ("pass", "")
        case NoToolCall():
            made = [c for c in trial.tool_calls if check.name in (None, c.name)]
            if not made and trial.finish_reason == "length":
                return "fail", "ran out of room before finishing its answer"
            if not made:
                return "pass", ""
            return "fail", f"called {_names(made)}" + (
                ", which it must not" if check.name else " instead of answering")
    raise TypeError(f"unhandled check {check!r}")


def _expected_values(case: Case) -> list[Any]:
    return [c.value for c in case.expect if isinstance(c, FieldEquals) and c.value is not None]


def embedded_object(text: str) -> dict | None:
    """The last JSON object that can be decoded from inside the text, if any."""
    decoder = json.JSONDecoder()
    found = None
    for i, ch in enumerate(text):
        if ch != "{":
            continue
        try:
            value, _ = decoder.raw_decode(text, i)
        except json.JSONDecodeError:
            continue
        if isinstance(value, dict):
            found = value
    return found


def _embedded_matches(case: Case, embedded: dict | None) -> bool:
    checks = [c for c in case.expect if isinstance(c, FieldEquals)]
    return embedded is not None and bool(checks) and all(
        _field(embedded, c.field) is not _MISSING and _field(embedded, c.field) == c.value
        for c in checks)


def _category(case: Case, check: Check, status: Status, text: str, answer: Any,
              embedded: dict | None) -> tuple[str, str]:
    """Return (category, extra detail) for the first failing check."""
    if status == "unknown":
        return "unmeasured", ""
    if isinstance(check, (ToolCallCheck, NoToolCall)):
        return "wrong_tool_call", ""
    if isinstance(check, (JsonObject, JsonSchemaCheck)):
        if embedded is not None:
            hit = _embedded_matches(case, embedded)
        else:
            hit = any(isinstance(v, str) and v in text for v in _expected_values(case))
        extra = "; the expected value appears in the text" if hit else ""
        return "bad_format", extra
    for kw in case.known_wrong:
        if _field(answer, kw.field) is not _MISSING and _field(answer, kw.field) == kw.value:
            return kw.category, ""
    return "wrong_value", ""


def as_app_reads(text: str, parsing: Parsing) -> str:
    """The answer after what the app does to it before parsing."""
    if parsing.code_fence and (m := _FENCE.match(text.strip())):
        text = m.group(1)
    return parsing.prepend + text


def grade(case: Case, trial: Trial, parsing: Parsing = Parsing(),  # noqa: B008
          tools: list[dict] | None = None) -> Grade:
    base = {"case_id": case.id, "deployment_id": trial.deployment_id}
    if trial.status == "error" or trial.output_text is None:
        return Grade(**base, outcome="error", category="infrastructure_failure",
                     detail=trial.error or "no answer text")
    text, stripped = strip_reasoning(trial.output_text)
    text = as_app_reads(text, parsing)
    answer = _parse(text)
    misuse = None
    if tools and trial.tool_calls is not None:
        misuse = _misuse(trial.tool_calls, tools)
        if not trial.tool_calls and not text.strip():
            misuse = "sent back no text and called no tool"
    if misuse:
        return Grade(**base, outcome="fail", category="bad_tool_call", detail=misuse,
                     reasoning_stripped=stripped,
                     checks=[CheckResult(CALLS, "tool_inputs", "fail", misuse),
                             *(CheckResult(i, c.type, "not_run")
                               for i, c in enumerate(case.expect))])
    results: list[CheckResult] = []
    failed: tuple[Check, Status, str] | None = None
    for i, check in enumerate(case.expect):
        if failed is not None:
            results.append(CheckResult(i, check.type, "not_run"))
            continue
        status, detail = _run_check(check, text, answer, trial)
        results.append(CheckResult(i, check.type, status, detail))
        if status != "pass":
            failed = (check, status, detail)
    parsed = None if answer is _MISSING else answer
    if failed is None:
        return Grade(**base, outcome="pass", category=None, detail="all checks passed",
                     checks=results, answer=parsed, reasoning_stripped=stripped)
    check, status, detail = failed
    embedded = embedded_object(text) if answer is _MISSING else None
    category, extra = _category(case, check, status, text, answer, embedded)
    return Grade(**base, outcome="fail", category=category, detail=detail + extra,
                 checks=results, answer=parsed, embedded=embedded, reasoning_stripped=stripped)
