"""OpenAI-compatible chat completions over SSE (Ollama /v1, vLLM, Fireworks, ...).

Uses httpx directly, not the openai SDK, so we can stamp first_byte and keep
the exact response bytes for the raw log.
"""

from __future__ import annotations

import json
import time
from collections.abc import Iterator
from typing import Any

import httpx

from .events import ChatRequest, Event, read_key

# Non-standard fields some servers attach with server-side timings.
_SERVER_TIMING_KEYS = ("timings", "x_groq", "metrics")


class OpenAICompatAdapter:
    def __init__(
        self,
        base_url: str,
        api_key_env: str | None = None,
        timeout_s: float = 120.0,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self.url = base_url.rstrip("/") + "/chat/completions"
        self._headers = {"Content-Type": "application/json"}
        key = read_key(api_key_env)
        if key:
            self._headers["Authorization"] = f"Bearer {key}"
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
        body: dict[str, Any] = {
            **req.extra,
            "model": req.model,
            "messages": req.messages,
            "max_tokens": req.max_tokens,
            "stream": True,
            "stream_options": {"include_usage": True},
        }
        if req.tools:
            body["tools"] = req.tools
        return body

    def stream(self, request: ChatRequest) -> Iterator[Event]:
        body = self._body(request)
        self._raw_request = body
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

    def _parse(self, resp: httpx.Response, now: Any) -> Iterator[Event]:
        text: list[str] = []
        reasoning: list[str] = []
        tool_calls: dict[int, dict[str, Any]] = {}
        finish_reason: str | None = None
        served: dict[str, str | None] = {"served_model": None, "served_provider": None}
        got_content = got_reasoning = False

        for line in resp.iter_lines():
            self._raw_chunks.append(line + "\n")
            if not line.startswith("data:"):
                continue
            payload = line[len("data:"):].strip()
            if payload == "[DONE]":
                for i in sorted(tool_calls):
                    yield Event("tool_call", now(), tool_calls[i])
                yield Event("done", now(), {"text": "".join(text),
                                            "reasoning": "".join(reasoning),
                                            "finish_reason": finish_reason, **served})
                return
            try:
                chunk = json.loads(payload)
            except json.JSONDecodeError as e:
                yield Event("error", now(), {"message": f"bad JSON chunk: {e.msg}"})
                return

            for key, field in (("model", "served_model"), ("provider", "served_provider")):
                if isinstance(chunk.get(key), str) and served[field] is None:
                    served[field] = chunk[key]
            if chunk.get("usage"):
                yield Event("usage", now(), _normalize_usage(chunk["usage"]))
            for key in _SERVER_TIMING_KEYS:
                if isinstance(chunk.get(key), dict):
                    yield Event("server_timing", now(), dict(chunk[key]))

            for choice in chunk.get("choices") or []:
                d = choice.get("delta") or {}
                r = _thinking_text(d)
                if r and not got_reasoning:
                    got_reasoning = True
                    yield Event("first_reasoning", now())
                piece = d.get("content") or ""
                calls = d.get("tool_calls") or []
                if (piece or calls) and not got_content:
                    got_content = True
                    yield Event("first_content", now())
                text.append(piece)
                reasoning.append(r)
                for c in calls:
                    slot = tool_calls.setdefault(c.get("index", 0),
                                                 {"id": None, "name": "", "arguments": ""})
                    slot["id"] = c.get("id") or slot["id"]
                    fn = c.get("function") or {}
                    slot["name"] += fn.get("name") or ""
                    slot["arguments"] += fn.get("arguments") or ""
                if choice.get("finish_reason"):
                    finish_reason = choice["finish_reason"]

        yield Event("error", now(), {"message": "stream ended without [DONE]"})


def _thinking_text(delta: dict[str, Any]) -> str:
    """The thinking text in one chunk, wherever the host puts it. Encrypted thinking has none."""
    plain = delta.get("reasoning") or delta.get("reasoning_content")
    if isinstance(plain, str) and plain:
        return plain
    details = delta.get("reasoning_details")
    return "".join(str(x.get("text") or x.get("summary") or "")
                   for x in (details if isinstance(details, list) else [])
                   if isinstance(x, dict) and x.get("type") != "reasoning.encrypted")


def _normalize_usage(u: dict[str, Any]) -> dict[str, Any]:
    """Shared keys for cost; the provider's own fields (e.g. OpenRouter's cost) stay in raw."""
    def n(key: str) -> int | None:
        v = u.get(key)
        return int(v) if isinstance(v, (int, float)) else None

    details = u.get("completion_tokens_details") or {}
    reasoning = details.get("reasoning_tokens")
    return {"input_tokens": n("prompt_tokens"), "output_tokens": n("completion_tokens"),
            "reasoning_tokens": int(reasoning) if isinstance(reasoning, (int, float)) else None,
            "raw": dict(u)}
