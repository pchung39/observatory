"""Opening saved tests again: they come back as approved, and nothing is lost by saving them."""

import shutil
from pathlib import Path

import pytest
import yaml
from fastapi.testclient import TestClient

from observatory.contracts import load_project
from observatory.web import workspace as ws
from observatory.web.server import app

EXAMPLE = Path(__file__).parents[1] / "examples" / "support-logs"
FRONTIER = {"model": "anthropic/claude-sonnet-4.5", "name": "Claude Sonnet 4.5",
            "input_per_mtok": 3.0, "output_per_mtok": 15.0}
DIRECT = {"provider": "anthropic", "model": "claude-sonnet-4-5"}


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    dest = tmp_path / "app"
    shutil.copytree(EXAMPLE, dest, ignore=shutil.ignore_patterns("runs"))
    return dest


def _draft(repo: Path, **more: object) -> dict:
    """What the page sends for the example's one call: its own prompt, and two tests."""
    draft = ws.blank_tests(repo, "lookup")
    del draft["origin"]
    given = {"question": "Which one broke?"}
    return draft | {"summary": "finds a deployment", "json_output": True, "system": "Be brief.",
                    "user": "Logs: {question}", "inputs": ["question"], "cases": [
        {"id": "one", "tags": ["common-path"], "input": given, "critical": True,
         "expect": {"deployment_id": "dep-1"}, "why": "The usual case.", "drafted_by": "org/w"},
        {"id": "two", "tags": [], "input": given, "critical": False,
         "expect": {"count": 2, "ok": True}}]} | more


def _files(repo: Path) -> dict[str, str]:
    obs = repo / ".observatory"
    return {str(f.relative_to(obs)): f.read_text() for f in
            [obs / "workloads.yaml", obs / "deployments.yaml", obs / "cases" / "lookup.yaml"]}


def _open(repo: Path, call: str = "lookup") -> dict:
    r = TestClient(app).get("/api/tests/saved", params={"path": str(repo), "call": call})
    assert r.status_code == 200, r.text
    return r.json()


@pytest.mark.parametrize("direct", [DIRECT, None])
def test_saved_tests_open_as_they_were_and_save_to_the_same_files(
        repo: Path, direct: dict | None) -> None:
    ws.save_tests(repo, "lookup", _draft(repo), FRONTIER | {"direct": direct}, 250)
    before = _files(repo)
    got = _open(repo)
    assert got["calls_per_day"] == 250 and got["problem"] is None and not got["prompt_changed"]
    assert got["current"] == {"name": "Claude Sonnet 4.5", "direct": direct, "model":
                              DIRECT["model"] if direct else FRONTIER["model"]}
    one, two = got["draft"]["cases"]
    assert one["why"] == "The usual case." and one["critical"] and one["expect"] == {
        "deployment_id": "dep-1"}
    assert two["expect"] == {"count": 2, "ok": True}

    sources = load_project(repo / ".observatory").workload("lookup").sources
    ws.save_tests(repo, "lookup", got["draft"] | {"sources": sources},
                  FRONTIER | {"direct": direct}, got["calls_per_day"])
    assert _files(repo) == before


def test_a_text_answer_comes_back_as_text(repo: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    real = ws._call(repo, "lookup")
    real["request"]["json_output"] = False
    monkeypatch.setattr(ws, "_call", lambda root, call_id: real)
    draft = _draft(repo, json_output=False)
    draft["cases"] = [draft["cases"][0] | {"expect": {"contains": "heater"}}]
    ws.save_tests(repo, "lookup", draft, FRONTIER, 5)
    assert _open(repo)["draft"]["cases"][0]["expect"] == {"contains": "heater"}


def test_tests_the_user_wrote_stay_theirs(repo: Path) -> None:
    ws.save_tests(repo, "lookup", _draft(repo, origin="own"), FRONTIER, 5)
    assert _open(repo)["draft"]["origin"] == "own"
    ws.save_tests(repo, "lookup", _draft(repo), FRONTIER, 5)
    assert _open(repo)["draft"].get("origin") is None


def test_a_call_without_saved_tests_has_nothing_to_open(repo: Path) -> None:
    got = _open(repo)
    assert got["draft"] is None and got["problem"] is None


def test_a_prompt_that_changed_in_the_code_is_used_and_said(
        repo: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    real = ws._call(repo, "lookup")
    real["request"] |= {"copied": True, "system": "Be brief.", "user": "Logs: {question}",
                        "inputs": ["question"]}
    monkeypatch.setattr(ws, "_call", lambda root, call_id: real)
    ws.save_tests(repo, "lookup", _draft(repo), FRONTIER, 5)
    assert not ws.saved_tests(repo, "lookup")["prompt_changed"]
    real["request"]["user"] = "New words: {question}"
    got = ws.saved_tests(repo, "lookup")
    assert got["prompt_changed"] and got["draft"]["user"] == "New words: {question}"
    assert got["draft"]["cases"][0]["input"] == {"question": "Which one broke?"}


def test_a_choice_about_reading_the_answer_is_kept(repo: Path) -> None:
    draft = _draft(repo)
    draft["request"]["parsing"] = {"code_fence": True, "prepend": ""}
    ws.save_tests(repo, "lookup", draft, FRONTIER, 5)
    got = _open(repo)
    assert got["draft"]["request"]["parsing"]["code_fence"] and not got["prompt_changed"]


@pytest.mark.parametrize("by_hand", [
    {"expect": [{"type": "regex", "pattern": "dep-.*"}]},
    {"split": "holdout"},
    {"known_wrong": [{"field": "deployment_id", "value": "x", "category": "staging"}]},
])
def test_what_the_page_cannot_show_is_left_alone(repo: Path, by_hand: dict) -> None:
    ws.save_tests(repo, "lookup", _draft(repo), FRONTIER, 5)
    path = repo / ".observatory" / "cases" / "lookup.yaml"
    data = yaml.safe_load(path.read_text())
    data["cases"][1] |= by_hand
    path.write_text(yaml.safe_dump(data, sort_keys=False))
    before = _files(repo)
    got = _open(repo)
    assert got["draft"] is None and "two" in got["problem"]
    assert "cases/lookup.yaml" in got["problem"] and _files(repo) == before


def _tools() -> list[dict]:
    return [{"type": "function", "function": {"name": n, "parameters": {
        "type": "object", "properties": {"id": {"type": "string"}}}}} for n in ("find", "drop")]


@pytest.mark.parametrize("calls", [
    {"must": {"name": "find", "arguments": {"id": "7"}}, "never": ["drop"], "none": False},
    {"must": None, "never": ["drop"], "none": False},
    {"must": None, "never": [], "none": True},
])
def test_tool_answers_come_back(repo: Path, calls: dict, monkeypatch: pytest.MonkeyPatch) -> None:
    real = ws._call(repo, "lookup")
    real["request"]["tools"] = _tools()
    monkeypatch.setattr(ws, "_call", lambda root, call_id: real)
    draft = _draft(repo)
    draft["cases"] = [draft["cases"][0] | {"expect": {}, "calls": calls}]
    ws.save_tests(repo, "lookup", draft, FRONTIER, 5)
    got = ws.saved_tests(repo, "lookup")
    assert got["problem"] is None and got["draft"]["cases"][0]["calls"] == calls
