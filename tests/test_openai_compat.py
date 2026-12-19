import json
from collections.abc import Callable

import httpx

from observatory.adapters.base import ChatRequest, Event
from observatory.adapters.openai_compat import OpenAICompatAdapter

REQ = ChatRequest(model="m", messages=[{"role": "user", "content": "hi"}], max_tokens=16)


def sse(*chunks: dict | str) -> bytes:
    lines = []
    for c in chunks:
        payload = c if isinstance(c, str) else json.dumps(c)
        lines.append(f"data: {payload}\n\n")
    return "".join(lines).encode()


def delta(**d: object) -> dict:
    return {"choices": [{"index": 0, "delta": d, "finish_reason": None}]}


def finish(reason: str = "stop") -> dict:
    return {"choices": [{"index": 0, "delta": {}, "finish_reason": reason}]}


def usage(p: int, c: int) -> dict:
    return {"choices": [], "usage": {"prompt_tokens": p, "completion_tokens": c}}


def adapter(handler: Callable[[httpx.Request], httpx.Response]) -> OpenAICompatAdapter:
    return OpenAICompatAdapter(base_url="http://x/v1", transport=httpx.MockTransport(handler))


def kinds(events: list[Event]) -> list[str]:
    return [e.kind for e in events]


def test_happy_path_event_order_and_text() -> None:
    body = sse(delta(role="assistant", content=""), delta(content="Hel"), delta(content="lo"),
               finish(), usage(5, 2), "[DONE]")
    a = adapter(lambda r: httpx.Response(200, content=body))
    events = list(a.stream(REQ))
    assert kinds(events) == ["sent", "first_byte", "first_content", "usage", "done"]
    assert events[-1].data["text"] == "Hello"
    assert events[-1].data["finish_reason"] == "stop"
    assert events[3].data == {"prompt_tokens": 5, "completion_tokens": 2}
    stamps = [e.t_ns for e in events]
    assert stamps == sorted(stamps)


def test_request_body_and_raw_logs() -> None:
    seen: dict = {}

    def handler(r: httpx.Request) -> httpx.Response:
        seen["body"] = json.loads(r.content)
        seen["path"] = r.url.path
        return httpx.Response(200, content=sse(delta(content="x"), finish(), "[DONE]"))

    a = adapter(handler)
    list(a.stream(REQ))
    assert seen["path"] == "/v1/chat/completions"
    assert seen["body"]["stream"] is True
    assert seen["body"]["stream_options"] == {"include_usage": True}
    assert a.raw_request == seen["body"]
    assert "data: [DONE]" in a.raw_response


def test_reasoning_is_not_first_content() -> None:
    body = sse(delta(reasoning="hmm"), delta(content="Answer"), finish(), "[DONE]")
    events = list(adapter(lambda r: httpx.Response(200, content=body)).stream(REQ))
    fc = [e for e in events if e.kind == "first_content"]
    assert len(fc) == 1
    assert events[-1].data["reasoning"] == "hmm"
    assert events[-1].data["text"] == "Answer"


def test_tool_call_deltas_are_assembled() -> None:
    tc1 = {"index": 0, "id": "call_1", "type": "function",
           "function": {"name": "get_weather", "arguments": '{"ci'}}
    tc2 = {"index": 0, "function": {"arguments": 'ty": "Oslo"}'}}
    body = sse(delta(tool_calls=[tc1]), delta(tool_calls=[tc2]), finish("tool_calls"), "[DONE]")
    events = list(adapter(lambda r: httpx.Response(200, content=body)).stream(REQ))
    assert kinds(events) == ["sent", "first_byte", "first_content", "tool_call", "done"]
    call = events[3].data
    assert call["name"] == "get_weather"
    assert call["arguments"] == '{"city": "Oslo"}'


def test_server_timings_kept_separate() -> None:
    body = sse(delta(content="x"), {**finish(), "timings": {"prompt_ms": 12.5}}, "[DONE]")
    events = list(adapter(lambda r: httpx.Response(200, content=body)).stream(REQ))
    st = [e for e in events if e.kind == "server_timing"]
    assert st[0].data == {"prompt_ms": 12.5}


def test_http_error_becomes_error_event() -> None:
    a = adapter(lambda r: httpx.Response(404, json={"error": "model not found"}))
    events = list(a.stream(REQ))
    assert kinds(events) == ["sent", "first_byte", "error"]
    assert "404" in events[-1].data["message"]
    assert "model not found" in a.raw_response


def test_connection_error_becomes_error_event() -> None:
    def handler(r: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused")

    events = list(adapter(handler).stream(REQ))
    assert kinds(events) == ["sent", "error"]
    assert "ConnectError" in events[-1].data["message"]


def test_truncated_stream_is_an_error() -> None:
    body = sse(delta(content="half"))
    events = list(adapter(lambda r: httpx.Response(200, content=body)).stream(REQ))
    assert events[-1].kind == "error"
    assert "ended" in events[-1].data["message"]


def test_bad_json_chunk_is_an_error() -> None:
    body = b"data: {not json\n\n"
    events = list(adapter(lambda r: httpx.Response(200, content=body)).stream(REQ))
    assert events[-1].kind == "error"


def test_extra_params_merged_into_body() -> None:
    seen: dict = {}

    def handler(r: httpx.Request) -> httpx.Response:
        seen.update(json.loads(r.content))
        return httpx.Response(200, content=sse(delta(content="x"), finish(), "[DONE]"))

    req = ChatRequest(model="m", messages=[{"role": "user", "content": "hi"}],
                      extra={"reasoning_effort": "low"})
    list(adapter(handler).stream(req))
    assert seen["reasoning_effort"] == "low"
    assert seen["stream"] is True
