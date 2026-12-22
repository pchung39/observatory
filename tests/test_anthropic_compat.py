import json
from collections.abc import Callable

import httpx
import pytest

from observatory.runner.anthropic_compat import AnthropicCompatAdapter
from observatory.runner.events import ChatRequest, Event, MissingKey

REQ = ChatRequest(
    model="m",
    messages=[{"role": "system", "content": "Be brief."}, {"role": "user", "content": "hi"}],
    max_tokens=16,
)


def sse(*events: dict) -> bytes:
    return "".join(f"event: {e['type']}\ndata: {json.dumps(e)}\n\n" for e in events).encode()


def start(input_tokens: int = 7) -> dict:
    return {"type": "message_start", "message": {"id": "msg_1", "model": "m", "content": [],
                                                 "usage": {"input_tokens": input_tokens,
                                                           "output_tokens": 0}}}


def block(i: int, kind: str, **extra: object) -> dict:
    return {"type": "content_block_start", "index": i, "content_block": {"type": kind, **extra}}


def delta(i: int, kind: str, **d: object) -> dict:
    return {"type": "content_block_delta", "index": i, "delta": {"type": kind, **d}}


def stop(i: int) -> dict:
    return {"type": "content_block_stop", "index": i}


def message_delta(stop_reason: str = "end_turn", **usage: int) -> dict:
    return {"type": "message_delta", "delta": {"stop_reason": stop_reason},
            "usage": {"output_tokens": 5, **usage}}


END = {"type": "message_stop"}


def adapter(handler: Callable[[httpx.Request], httpx.Response],
            **kw: object) -> AnthropicCompatAdapter:
    return AnthropicCompatAdapter(base_url="http://x", transport=httpx.MockTransport(handler),
                                  **kw)  # type: ignore[arg-type]


def ok(body: bytes) -> Callable[[httpx.Request], httpx.Response]:
    return lambda r: httpx.Response(200, content=body)


def kinds(events: list[Event]) -> list[str]:
    return [e.kind for e in events]


def test_happy_path_with_thinking_first() -> None:
    body = sse(start(), block(0, "thinking", thinking=""),
               delta(0, "thinking_delta", thinking=""),
               delta(0, "thinking_delta", thinking="h"),
               delta(0, "thinking_delta", thinking="m"), stop(0),
               block(1, "text", text=""), delta(1, "text_delta", text="Hel"),
               delta(1, "text_delta", text="lo"), stop(1), message_delta(), END)
    events = list(adapter(ok(body)).stream(REQ))
    assert kinds(events) == ["sent", "first_byte", "first_reasoning", "first_content", "usage",
                             "done"]
    done = events[-1].data
    assert done["text"] == "Hello"
    assert done["reasoning"] == "hm"
    assert done["finish_reason"] == "stop"
    assert done["stop_reason"] == "end_turn"


def test_usage_merges_start_and_delta_and_counts_cache() -> None:
    body = sse(start(input_tokens=7), block(0, "text", text=""), delta(0, "text_delta", text="x"),
               stop(0), message_delta(input_tokens=1, cache_read_input_tokens=24), END)
    events = list(adapter(ok(body)).stream(REQ))
    usage = next(e for e in events if e.kind == "usage").data
    assert usage["input_tokens"] == 25  # uncached 1 + cache read 24
    assert usage["output_tokens"] == 5
    assert usage["raw"]["cache_read_input_tokens"] == 24


def test_request_shape_system_and_headers(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("TEST_KEY", "sk-test")
    seen: dict = {}

    def handler(r: httpx.Request) -> httpx.Response:
        seen["body"] = json.loads(r.content)
        seen["path"] = r.url.path
        seen["headers"] = r.headers
        return httpx.Response(200, content=sse(start(), message_delta(), END))

    a = adapter(handler, api_key_env="TEST_KEY")
    list(a.stream(ChatRequest(model="m", messages=REQ.messages, extra={"output_config": {}})))
    assert seen["path"] == "/v1/messages"
    assert seen["body"]["system"] == "Be brief."
    assert seen["body"]["messages"] == [{"role": "user", "content": "hi"}]
    assert seen["body"]["stream"] is True
    assert seen["body"]["output_config"] == {}
    assert seen["headers"]["x-api-key"] == "sk-test"
    assert seen["headers"]["anthropic-version"]
    assert "sk-test" not in json.dumps(a.raw_request)  # keys never reach raw logs


def test_openai_style_tools_are_converted() -> None:
    seen: dict = {}

    def handler(r: httpx.Request) -> httpx.Response:
        seen.update(json.loads(r.content))
        return httpx.Response(200, content=sse(start(), message_delta(), END))

    tool = {"type": "function", "function": {"name": "get_weather", "description": "d",
                                             "parameters": {"type": "object"}}}
    list(adapter(handler).stream(ChatRequest(model="m", messages=REQ.messages, tools=[tool])))
    assert seen["tools"] == [{"name": "get_weather", "description": "d",
                              "input_schema": {"type": "object"}}]


def test_tool_use_assembled() -> None:
    body = sse(start(), block(0, "tool_use", id="tu_1", name="get_weather", input={}),
               delta(0, "input_json_delta", partial_json='{"city": '),
               delta(0, "input_json_delta", partial_json='"Oslo"}'), stop(0),
               message_delta("tool_use"), END)
    events = list(adapter(ok(body)).stream(REQ))
    assert kinds(events) == ["sent", "first_byte", "first_content", "tool_call", "usage", "done"]
    call = events[3].data
    assert (call["id"], call["name"], call["arguments"]) == ("tu_1", "get_weather",
                                                             '{"city": "Oslo"}')
    assert events[-1].data["finish_reason"] == "tool_calls"


def test_max_tokens_maps_to_length() -> None:
    body = sse(start(), block(0, "thinking", thinking=""), stop(0),
               message_delta("max_tokens"), END)
    events = list(adapter(ok(body)).stream(REQ))
    assert events[-1].data["finish_reason"] == "length"
    assert "first_content" not in kinds(events)


def test_stream_error_event() -> None:
    err = {"type": "error", "error": {"type": "overloaded_error", "message": "Overloaded"}}
    events = list(adapter(ok(sse(start(), err))).stream(REQ))
    assert events[-1].kind == "error"
    assert "overloaded_error" in events[-1].data["message"]


def test_http_error() -> None:
    a = adapter(lambda r: httpx.Response(401, json={"error": {"type": "authentication_error"}}))
    events = list(a.stream(REQ))
    assert kinds(events) == ["sent", "first_byte", "error"]
    assert "401" in events[-1].data["message"]


def test_truncated_stream_is_an_error() -> None:
    body = sse(start(), block(0, "text", text=""), delta(0, "text_delta", text="half"))
    events = list(adapter(ok(body)).stream(REQ))
    assert events[-1].kind == "error"
    assert "message_stop" in events[-1].data["message"]


def test_connection_error() -> None:
    def handler(r: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused")

    events = list(adapter(handler).stream(REQ))
    assert kinds(events) == ["sent", "error"]


def test_served_model_is_recorded() -> None:
    body = sse(start(), block(0, "text", text=""), delta(0, "text_delta", text="hi"), stop(0),
               message_delta(), END)
    events = list(adapter(ok(body)).stream(REQ))
    assert events[-1].data["served_model"] == "m"


def test_missing_key_fails_loudly(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("NO_SUCH_KEY", raising=False)
    with pytest.raises(MissingKey, match="NO_SUCH_KEY"):
        AnthropicCompatAdapter(base_url="http://x", api_key_env="NO_SUCH_KEY")


def test_thinking_whose_text_is_hidden_is_still_counted() -> None:
    body = sse(start(), block(0, "thinking", thinking=""), delta(0, "thinking_delta", thinking=""),
               stop(0), block(1, "text", text=""), delta(1, "text_delta", text="Hi"), stop(1),
               message_delta(output_tokens_details={"thinking_tokens": 163}), END)
    events = list(adapter(ok(body)).stream(REQ))
    assert "first_reasoning" not in kinds(events)
    assert next(e for e in events if e.kind == "usage").data["reasoning_tokens"] == 163


def test_thinking_tokens_are_unknown_when_not_reported() -> None:
    body = sse(start(), block(0, "text", text=""), delta(0, "text_delta", text="Hi"), stop(0),
               message_delta(), END)
    events = list(adapter(ok(body)).stream(REQ))
    assert next(e for e in events if e.kind == "usage").data["reasoning_tokens"] is None
