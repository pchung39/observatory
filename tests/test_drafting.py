"""How tests get written: drafted by Mistral 5 Nano, or started blank. Never the live network."""

import json
import shutil
from pathlib import Path

import httpx
import pytest

from observatory.web import workspace as ws

EXAMPLE = Path(__file__).parents[1] / "examples" / "support-logs"
CASE = {"id": "one", "tags": ["common-path"], "why": "w", "input": {"question": "q"},
        "expect": {"deployment_id": "dep-1"}, "critical": False}
DRAFT = {"summary": "s", "system": "", "user": "{question}", "inputs": ["question"],
         "json_output": True, "critical": [], "cases": [CASE]}


@pytest.fixture
def repo(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setenv("OPENROUTER_API_KEY", "sk-test")
    dest = tmp_path / "app"
    shutil.copytree(EXAMPLE, dest, ignore=shutil.ignore_patterns(".observatory"))
    return dest


def _reply(monkeypatch: pytest.MonkeyPatch, content: str | None, finish: str = "stop",
           status: int = 200, body: dict | None = None) -> list[dict]:
    """Answer the next drafting call with this, and keep what was sent."""
    sent: list[dict] = []
    answer = body if body is not None else {
        "choices": [{"message": {"content": content}, "finish_reason": finish}]}

    def post(url: str, **kw: object) -> httpx.Response:
        sent.append(kw["json"])  # type: ignore[arg-type]
        return httpx.Response(status, json=answer)

    monkeypatch.setattr(ws.httpx, "post", post)
    return sent


# --- drafting with the model -------------------------------------------------------------------

def test_mistral_5_nano_drafts_with_room_to_think_on_hosts_that_keep_no_data(
        repo: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    sent = _reply(monkeypatch, json.dumps(DRAFT))
    assert ws.draft_tests(repo, "lookup")["cases"][0]["id"] == "one"
    body = sent[0]
    assert body["model"] == "mistralai/mistral-5-nano"
    assert body["max_tokens"] == 32_000  # it always thinks first, inside the same limit
    assert body["provider"] == {"require_parameters": True, "data_collection": "deny"}
    assert body["response_format"] == {"type": "json_object"}


def test_the_preview_is_exactly_what_gets_sent(
        repo: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    sent = _reply(monkeypatch, json.dumps(DRAFT))
    preview = ws.draft_preview(repo, "lookup")
    ws.draft_tests(repo, "lookup")
    assert preview["settings"] | {"messages": preview["messages"]} == sent[0]
    assert "sk-test" not in json.dumps(preview)


@pytest.mark.parametrize(("content", "finish", "says"), [
    ("", "length", "ran out of room"),
    ('{"cases": [{"id": "on', "length", "ran out of room"),
    (None, "stop", "empty"),
    ("Sorry, I can't do that.", "stop", "not valid JSON"),
    ('{"cases": [}', "stop", "not valid JSON"),
    ('{"summary": "s", "cases": []}', "stop", "no tests"),
])
def test_a_bad_draft_says_what_went_wrong(repo: Path, monkeypatch: pytest.MonkeyPatch,
                                          content: str | None, finish: str, says: str) -> None:
    _reply(monkeypatch, content, finish)
    with pytest.raises(ws.WorkspaceError, match=says):
        ws.draft_tests(repo, "lookup")


def test_a_refused_or_broken_call_is_an_error_a_person_can_read(
        repo: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _reply(monkeypatch, None, status=404, body={"error": {"message": "No endpoints found"}})
    with pytest.raises(ws.WorkspaceError, match="404.*No endpoints found"):
        ws.draft_tests(repo, "lookup")
    _reply(monkeypatch, None, body={"error": {"message": "Upstream failed"}})  # sent with a 200
    with pytest.raises(ws.WorkspaceError, match="Upstream failed"):
        ws.draft_tests(repo, "lookup")

    def slow(*a: object, **k: object) -> None:
        raise httpx.ReadTimeout("too slow")

    monkeypatch.setattr(ws.httpx, "post", slow)
    with pytest.raises(ws.WorkspaceError, match="did not answer"):
        ws.draft_tests(repo, "lookup")


def test_an_unfinished_test_is_kept_for_the_user_to_fix(
        repo: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    bare = {"input": {"question": "q"}}
    _reply(monkeypatch, json.dumps({"user": "{question}", "cases": [CASE, CASE, bare]}))
    got = ws.draft_tests(repo, "lookup")
    assert [c["id"] for c in got["cases"]] == ["one", "one-2", "test-3"]
    assert got["cases"][2] | {"input": None} == {
        "id": "test-3", "tags": [], "why": "", "critical": False, "expect": {}, "input": None}
