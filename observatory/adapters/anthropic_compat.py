"""Anthropic-compatible Messages API over SSE (api.anthropic.com, Ollama, Fireworks, ...).

Raw httpx rather than the anthropic SDK, on purpose: the SDK retries failures
silently (a hidden retry looks like one slow success) and hides the raw bytes
and the first-byte moment. Observatory needs all three visible.
"""

from __future__ import annotations

import json
import os
import time
from collections.abc import Callable, Iterator
from typing import Any

import httpx

from observatory.adapters.base import ChatRequest, Event

ANTHROPIC_VERSION = "2023-06-01"

# Anthropic stop_reason -> the shared finish_reason vocabulary (OpenAI-style).
_FINISH = {"end_turn": "stop", "stop_sequence": "stop", "max_tokens": "length",
           "tool_use": "tool_calls", "refusal": "refusal", "pause_turn": "pause"}


def _convert_tool(tool: dict[str, Any]) -> dict[str, Any]:
    """Accept OpenAI-style {type: function, function: {...}} or Anthropic-style tools."""
    fn = tool.get("function")
    if tool.get("type") == "function" and isinstance(fn, dict):
        out: dict[str, Any] = {"name": fn["name"],
                               "input_schema": fn.get("parameters") or {"type": "object"}}
        if fn.get("description"):
            out["description"] = fn["description"]
        return out
    return tool


class AnthropicCompatAdapter:
    def __init__(
        self,
        base_url: str,
        api_key_env: str | None = None,
        timeout_s: float = 120.0,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self.url = base_url.rstrip("/") + "/v1/messages"
        self._headers = {"content-type": "application/json",
                         "anthropic-version": ANTHROPIC_VERSION}
        if api_key_env:
            key = os.environ.get(api_key_env)
            if key:
                self._headers["x-api-key"] = key
        self._client = httpx.Client(timeout=timeout_s, transport=transport)
        self._raw_request: dict[str, Any] = {}
        self._raw_chunks: list[str] = []

    @property
    def raw_request(self) -> dict[str, Any]:
        return self._raw_request

    @property
    def raw_response(self) -> str:
        return "".join(self._raw_chunks)

    def _body(self, req: ChatRequest) -> dict[str, Any]:
        system = [m["content"] for m in req.messages if m["role"] == "system"]
        body: dict[str, Any] = {
            **req.extra,
            "model": req.model,
            "max_tokens": req.max_tokens,
            "messages": [m for m in req.messages if m["role"] != "system"],
            "stream": True,
        }
        if system:
            body["system"] = "\n\n".join(system)
        if req.tools:
            body["tools"] = [_convert_tool(t) for t in req.tools]
        return body

    def stream(self, request: ChatRequest) -> Iterator[Event]:
        body = self._body(request)
        self._raw_request = body  # headers (and so the key) are never logged
        self._raw_chunks = []
        now = time.perf_counter_ns

        yield Event("sent", now())
        try:
            with self._client.stream("POST", self.url, json=body, headers=self._headers) as resp:
                yield Event("first_byte", now(), {"status": resp.status_code})
                if resp.status_code >= 400:
                    text = resp.read().decode(errors="replace")
                    self._raw_chunks.append(text)
                    yield Event("error", now(),
                                {"message": f"HTTP {resp.status_code}: {text[:500]}"})
                    return
                yield from self._parse(resp, now)
        except httpx.HTTPError as e:
            yield Event("error", now(), {"message": f"{type(e).__name__}: {e}"})

    def _parse(self, resp: httpx.Response, now: Callable[[], int]) -> Iterator[Event]:
        text: list[str] = []
        reasoning: list[str] = []
        blocks: dict[int, dict[str, Any]] = {}
        usage: dict[str, Any] = {}
        stop_reason: str | None = None
        got_content = False

        for line in resp.iter_lines():
            self._raw_chunks.append(line + "\n")
            if not line.startswith("data:"):
                continue
            try:
                ev = json.loads(line[len("data:"):].strip())
            except json.JSONDecodeError as e:
                yield Event("error", now(), {"message": f"bad JSON chunk: {e.msg}"})
                return
            kind = ev.get("type")

            if kind == "message_start":
                usage.update(ev.get("message", {}).get("usage") or {})
            elif kind == "content_block_start":
                cb = ev.get("content_block") or {}
                blocks[ev.get("index", 0)] = {"type": cb.get("type"), "id": cb.get("id"),
                                              "name": cb.get("name"), "arguments": ""}
                if cb.get("type") == "tool_use" and not got_content:
                    got_content = True
                    yield Event("first_content", now())
            elif kind == "content_block_delta":
                d = ev.get("delta") or {}
                dt = d.get("type")
                if dt == "text_delta":
                    piece = d.get("text") or ""
                    if piece and not got_content:
                        got_content = True
                        yield Event("first_content", now())
                    text.append(piece)
                elif dt == "thinking_delta":
                    reasoning.append(d.get("thinking") or "")
                elif dt == "input_json_delta":
                    blocks.setdefault(ev.get("index", 0), {"type": "tool_use", "id": None,
                                                           "name": None, "arguments": ""})
                    blocks[ev.get("index", 0)]["arguments"] += d.get("partial_json") or ""
            elif kind == "content_block_stop":
                b = blocks.get(ev.get("index", 0))
                if b and b["type"] == "tool_use":
                    yield Event("tool_call", now(), {"id": b["id"], "name": b["name"],
                                                     "arguments": b["arguments"]})
            elif kind == "message_delta":
                stop_reason = (ev.get("delta") or {}).get("stop_reason") or stop_reason
                usage.update(ev.get("usage") or {})
                yield Event("usage", now(), _normalize_usage(usage))
            elif kind == "message_stop":
                yield Event("done", now(), {
                    "text": "".join(text), "reasoning": "".join(reasoning),
                    "finish_reason": _FINISH.get(stop_reason or "", stop_reason),
                    "stop_reason": stop_reason,
                })
                return
            elif kind == "error":
                err = ev.get("error") or {}
                yield Event("error", now(), {"message": f"{err.get('type')}: "
                                                        f"{err.get('message')}"})
                return

        yield Event("error", now(), {"message": "stream ended without message_stop"})


def _normalize_usage(u: dict[str, Any]) -> dict[str, Any]:
    """Add the shared prompt/completion keys; keep Anthropic's own fields for cost later.

    Anthropic's input_tokens excludes cached tokens, so prompt_tokens adds them back.
    """
    prompt = sum(int(u.get(k) or 0) for k in
                 ("input_tokens", "cache_read_input_tokens", "cache_creation_input_tokens"))
    return {**u, "prompt_tokens": prompt, "completion_tokens": int(u.get("output_tokens") or 0)}
