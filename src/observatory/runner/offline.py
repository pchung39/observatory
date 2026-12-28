"""A provider that replays scripted answers: no network, no keys, no cost.

Used for the golden example, demos and CI. Timings are scripted offsets from a
real start stamp, so runs are instant and reproducible. Offline timings are not
measurements, and reports must say so.
"""

import json
from collections.abc import Iterator
from pathlib import Path
from time import perf_counter_ns
from typing import Any, Literal

import yaml
from pydantic import BaseModel, ConfigDict, model_validator

from observatory.contracts.trial import ToolCall

from .events import ChatRequest, Event

ErrorKind = Literal["timeout", "rate_limit", "server_error"]
_STATUS: dict[str, int] = {"rate_limit": 429, "server_error": 500}
_MS = 1_000_000


class OfflineResponse(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    text: str | None = None
    tool_calls: list[ToolCall] = []  # with text, which may be empty
    error: ErrorKind | None = None
    finish_reason: str | None = None  # e.g. "length": the answer hit max_tokens
    input_tokens: int | None = None
    output_tokens: int | None = None
    reasoning_tokens: int | None = None  # the part of output_tokens spent thinking
    first_byte_ms: float = 50
    first_reasoning_ms: float | None = None  # None: it did not think, or hid it
    first_content_ms: float = 150
    total_ms: float = 400

    @model_validator(mode="after")
    def _one_outcome(self) -> "OfflineResponse":
        if (self.text is None) == (self.error is None):
            raise ValueError("a response needs exactly one of text or error")
        return self


class OfflineScript(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    version: Literal[1]
    responses: dict[str, OfflineResponse]  # by case id
    # investigations: intervention -> case id -> response; an unscripted case answers as it
    # did unchanged
    variants: dict[str, dict[str, OfflineResponse]] = {}


def load_script(path: Path) -> OfflineScript:
    return OfflineScript.model_validate(yaml.safe_load(path.read_text()))


class OfflineProvider:
    def __init__(self, script: OfflineScript) -> None:
        self._script = script
        self._raw_request: dict[str, Any] = {}
        self._raw_response = ""

    @property
    def raw_request(self) -> dict[str, Any]:
        return self._raw_request

    @property
    def raw_response(self) -> str:
        return self._raw_response

    def stream(self, request: ChatRequest) -> Iterator[Event]:
        self._raw_request = {"model": request.model, "messages": request.messages,
                             "max_tokens": request.max_tokens, **request.extra,
                             **({"tools": request.tools} if request.tools else {})}
        case_id = request.metadata.get("case_id")
        start = perf_counter_ns()

        def at(ms: float) -> int:
            return start + int(ms * _MS)

        yield Event("sent", start)
        variant = self._script.variants.get(request.metadata.get("intervention") or "", {})
        r = variant.get(case_id) or self._script.responses.get(case_id) if case_id else None
        if r is None:
            self._raw_response = ""
            yield Event("error", start,
                        {"message": f"offline: no scripted response for case {case_id}"})
            return
        self._raw_response = json.dumps({"offline": True, "case_id": case_id,
                                         **r.model_dump(exclude_none=True)})
        if r.error == "timeout":
            yield Event("error", at(r.total_ms),
                        {"error": "timeout", "message": "offline script: timeout"})
            return
        yield Event("first_byte", at(r.first_byte_ms))
        if r.error is not None:
            yield Event("error", at(r.total_ms), {"error": r.error, "status": _STATUS[r.error],
                                                  "message": f"offline script: {r.error}"})
            return
        if r.first_reasoning_ms is not None:
            yield Event("first_reasoning", at(r.first_reasoning_ms))
        if r.text or r.tool_calls:  # an empty answer never starts
            yield Event("first_content", at(r.first_content_ms))
        if r.input_tokens is not None or r.output_tokens is not None:
            usage = {"input_tokens": r.input_tokens, "output_tokens": r.output_tokens}
            if r.reasoning_tokens is not None:
                usage["reasoning_tokens"] = r.reasoning_tokens
            yield Event("usage", at(r.total_ms), usage)
        for call in r.tool_calls:
            yield Event("tool_call", at(r.total_ms), {"id": None, **call.model_dump()})
        yield Event("done", at(r.total_ms), {"text": r.text, "finish_reason": r.finish_reason})
