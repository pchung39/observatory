import json
from pathlib import Path

import pytest
import yaml
from pydantic import ValidationError

from observatory.runner.events import ChatRequest
from observatory.runner.offline import OfflineProvider, OfflineScript, load_script
from observatory.runner.timing import from_events

SCRIPT = {
    "version": 1,
    "responses": {
        "ok-case": {"text": '{"deployment_id": "dep-1"}', "input_tokens": 300,
                    "output_tokens": 12, "first_byte_ms": 40, "first_content_ms": 120,
                    "total_ms": 300},
        "slow-case": {"error": "timeout", "total_ms": 30000},
        "busy-case": {"error": "rate_limit", "first_byte_ms": 25, "total_ms": 25},
    },
}


def request(case_id: str) -> ChatRequest:
    return ChatRequest(model="open-model-a",
                       messages=[{"role": "user", "content": "q"}],
                       metadata={"case_id": case_id})


def provider() -> OfflineProvider:
    return OfflineProvider(OfflineScript.model_validate(SCRIPT))


def kinds(events) -> list[str]:
    return [e.kind for e in events]


def test_scripted_answer_streams_like_a_real_provider() -> None:
    p = provider()
    events = list(p.stream(request("ok-case")))
    assert kinds(events) == ["sent", "first_byte", "first_content", "usage", "done"]
    assert events[-1].data["text"] == '{"deployment_id": "dep-1"}'  # full text on done
    usage = next(e for e in events if e.kind == "usage").data
    assert usage == {"input_tokens": 300, "output_tokens": 12}


def test_timings_follow_the_script() -> None:
    t = from_events(provider().stream(request("ok-case")))
    assert (t.first_byte_ms, t.first_content_ms, t.total_ms) == (40, 120, 300)


def _play(**response: object) -> list:
    script = {"version": 1, "responses": {"c": response}}
    return list(OfflineProvider(OfflineScript.model_validate(script)).stream(request("c")))


def test_a_script_can_think_before_it_answers() -> None:
    events = _play(text="yes", first_reasoning_ms=80, first_content_ms=200, output_tokens=50,
                   reasoning_tokens=40)
    assert kinds(events) == ["sent", "first_byte", "first_reasoning", "first_content", "usage",
                             "done"]
    assert from_events(events).first_reasoning_ms == 80
    assert events[-2].data["reasoning_tokens"] == 40


def test_an_empty_scripted_answer_never_starts() -> None:
    events = _play(text="", first_reasoning_ms=80, finish_reason="length")
    assert "first_content" not in kinds(events)


def test_timeout_is_an_error_event_with_no_content() -> None:
    events = list(provider().stream(request("slow-case")))
    assert kinds(events) == ["sent", "error"]
    assert events[-1].data["error"] == "timeout"
    t = from_events(events)
    assert t.first_content_ms is None and t.total_ms is None


def test_rate_limit_has_a_status_code() -> None:
    events = list(provider().stream(request("busy-case")))
    assert kinds(events) == ["sent", "first_byte", "error"]
    assert events[-1].data == {"error": "rate_limit", "status": 429,
                               "message": "offline script: rate_limit"}


def test_unscripted_case_is_an_error_not_a_crash() -> None:
    events = list(provider().stream(request("nope")))
    assert kinds(events) == ["sent", "error"]
    assert "no scripted response for case nope" in events[-1].data["message"]


def test_raw_request_and_response_are_kept() -> None:
    p = provider()
    list(p.stream(request("ok-case")))
    assert p.raw_request["model"] == "open-model-a"
    assert "metadata" not in p.raw_request  # metadata never goes on the wire
    assert json.loads(p.raw_response)["text"] == '{"deployment_id": "dep-1"}'


def test_a_response_is_text_or_error_not_both() -> None:
    bad = {"version": 1, "responses": {"x": {"text": "a", "error": "timeout"}}}
    with pytest.raises(ValidationError, match="exactly one of text or error"):
        OfflineScript.model_validate(bad)


def test_load_script_from_file(tmp_path: Path) -> None:
    path = tmp_path / "s.yaml"
    path.write_text(yaml.safe_dump(SCRIPT))
    assert set(load_script(path).responses) == {"ok-case", "slow-case", "busy-case"}
