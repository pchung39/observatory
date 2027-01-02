"""Demo mode: the whole app with made-up drafts, models and answers. No network, no cost."""

import shutil
import subprocess
import time
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

from observatory.contracts import load_project
from observatory.discovery.walk import walk
from observatory.web import demo
from observatory.web import workspace as ws
from observatory.web.assess import assess
from observatory.web.server import app

EXAMPLE = Path(__file__).parents[1] / "examples" / "support-logs"


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    dest = tmp_path / "app"
    shutil.copytree(EXAMPLE, dest, ignore=shutil.ignore_patterns(".observatory"))
    return dest


@pytest.fixture
def offline(monkeypatch: pytest.MonkeyPatch) -> None:
    """Demo mode on, paced to zero, and every way out to the network booby-trapped."""
    def refuse(*a: object, **k: object) -> None:
        raise AssertionError("demo mode touched the network")

    monkeypatch.setenv("OBSERVATORY_DEMO", "1")
    monkeypatch.setattr(demo, "PACE", 0.0)
    monkeypatch.setattr(demo, "THINK_S", 0.0)
    for name in ("get", "post", "request", "stream"):
        monkeypatch.setattr(httpx, name, refuse)
    monkeypatch.setattr(httpx, "Client", refuse)
    monkeypatch.setattr(subprocess, "run", refuse)


def _go_on(repo: Path, rid: str) -> dict:
    """See a run through, approving the models the tryout suggests."""
    for _ in range(600):
        s = ws.run_status(repo, rid)
        if s["waiting"]:
            ws.start_final(repo, rid, s["lineup"]["through"])
        elif s["done"]:
            break
        time.sleep(0.02)
    return ws.run_status(repo, rid)


def test_the_whole_flow_runs_in_demo_mode_without_the_network(repo: Path, offline: None) -> None:
    call = ws.scan(repo)["calls"][0]["id"]
    draft = ws.draft_tests(repo, call)
    assert len(draft["cases"]) == ws.DRAFT_COUNT
    assert any(c["critical"] for c in draft["cases"])
    more = ws.draft_tests(repo, call, 5, [c["id"] for c in draft["cases"]])
    assert len(more["cases"]) == 5
    assert not {c["id"] for c in more["cases"]} & {c["id"] for c in draft["cases"]}
    draft["cases"] += more["cases"]

    frontier = ws.frontier_models()
    assert len(frontier) >= 20 and frontier == sorted(
        frontier, key=lambda m: (m["provider"].lower(), bool(m["ends"]), m["name"].lower()))
    assert any(m["ends"] for m in frontier)  # so the demo shows one on its way out
    current = next(m for m in frontier if m["model"].startswith("anthropic/"))
    ws.save_tests(repo, call, draft, current | {"direct": {"provider": "anthropic",
                                                          "model": "claude-x"}}, 2000)
    assert ws.keys() == {k: True for k in ws.KEY_ENVS}

    picks = ws.candidates(repo, call)["picks"]
    assert len(picks) == 8 and all(p["why"] for p in picks)
    ways = [p["way"] for p in picks]
    assert ways.count("priority") == ways.count("size") == 4
    assert [p["monthly_cost"] for p in picks] == sorted(p["monthly_cost"] for p in picks)
    ws.use_models(repo, [p["deployment"] for p in picks])

    obs = repo / ".observatory-demo"
    assert obs.is_dir() and not (repo / ".observatory").exists()
    p = load_project(obs)
    assert {d.provider for d in p.deployments} == {"offline"}

    assert ws.estimate(repo, call, 1.0)["requests"] == 9 * 3 + 4 * 12
    names = ws.estimate(repo, call, 1.0)["names"]  # who takes part, by the names people know
    assert len(names) == 9 and all(name != id for id, name in names.items())
    rid = ws.start_run(repo, call, 1.0)
    status = _go_on(repo, rid)
    assert status["done"] and status["error"] is None
    assert status["finished"] == status["planned"] and len(status["finalists"]) == 3
    assert len(status["out"]) == 5

    a = assess(load_project(obs), rid)
    kinds = {c["kind"] for row in a["grid"].values() for c in row.values()}
    assert {"pass", "wrong", "cutoff"} <= kinds  # every state shows up in the demo
    current_row = next(m for m in a["models"] if m["current"])
    assert current_row["passed"] * 2 > current_row["total"]  # the baseline mostly passes


def test_the_app_says_when_it_is_in_demo_mode(monkeypatch: pytest.MonkeyPatch) -> None:
    client = TestClient(app)
    monkeypatch.delenv("OBSERVATORY_DEMO", raising=False)
    assert client.get("/api/mode").json() == {"demo": False}
    monkeypatch.setenv("OBSERVATORY_DEMO", "1")
    assert client.get("/api/mode").json() == {"demo": True}


def test_demo_mode_does_not_clone_from_github(offline: None) -> None:
    with pytest.raises(ws.WorkspaceError, match="demo"):
        ws.open_source("https://github.com/org/repo")


def test_demo_outputs_are_not_read_as_part_of_the_project(repo: Path) -> None:
    (repo / ".observatory-demo").mkdir()
    (repo / ".observatory-demo" / "notes.py").write_text("import openai\n")
    assert not any(".observatory-demo" in str(f) for f in walk(repo).files)


def test_demo_picks_say_which_models_were_considered(repo: Path, offline: None) -> None:
    call = ws.scan(repo)["calls"][0]["id"]
    frontier = ws.frontier_models()
    ws.save_tests(repo, call, ws.draft_tests(repo, call), frontier[0], 1000)
    c = ws.candidates(repo, call)["considered"]
    assert c["models"] > c["fit"] > c["picked"] == 8 and c["out"]


def test_what_matters_most_changes_the_demo_picks(repo: Path, offline: None) -> None:
    call = ws.scan(repo)["calls"][0]["id"]
    ws.save_tests(repo, call, ws.draft_tests(repo, call), ws.frontier_models()[0], 1000)
    seen = {}
    for priority in ("cost", "first_word", "full_answer", "quality"):
        c = ws.candidates(repo, call, priority=priority)
        assert c["priority"] == priority and c["speeds"] is None and len(c["picks"]) == 8
        seen[priority] = {p["model"] for p in c["picks"] if p["way"] == "priority"}
        assert len(seen[priority]) == 4
    assert seen["cost"] != seen["first_word"] != seen["quality"]
    hosts = {o: next(p["host"] for p in ws.candidates(repo, call, priority=o)["picks"]
                     if p["name"] == "DeepSeek V4.1 Flash") for o in ("cost", "full_answer")}
    assert hosts["cost"] != hosts["full_answer"]  # the same model, on a faster host


def test_demo_picks_carry_the_settings_a_real_switch_needs(repo: Path, offline: None) -> None:
    call = ws.scan(repo)["calls"][0]["id"]
    ws.save_tests(repo, call, ws.draft_tests(repo, call), ws.frontier_models()[0], 1000)
    dep = ws.candidates(repo, call)["picks"][0]["deployment"]
    assert dep["base_url"].startswith("https://") and dep["api_key_env"] and dep["params"]


def test_a_second_call_with_the_same_test_names_keeps_its_own_answers(
        repo: Path, offline: None) -> None:
    """Test names repeat between calls. Each call's demo answers must be about its own tests."""
    call = ws.scan(repo)["calls"][0]["id"]
    current = ws.frontier_models()[0]
    first = ws.draft_tests(repo, call)
    other = first | {"cases": [c | {"expect": {k: "REF-OTHER" for k in c["expect"]}}
                               for c in first["cases"]]}
    ws.save_tests(repo, call, first, current, 100)
    ws.save_tests(repo, "zz-other", other, current, 100)
    obs = ws.obs_dir(repo)
    demo.write_scripts(obs, call)
    assert "REF-OTHER" not in (obs / "offline" / "current.yaml").read_text()


def test_demo_answers_fit_a_call_that_starts_the_answer_itself(
        repo: Path, offline: None) -> None:
    """When the app writes the opening brace, a real model answers without it. So must the demo."""
    call = ws.scan(repo)["calls"][0]["id"]
    draft = ws.draft_tests(repo, call)
    cases = [c | {"expect": {"answer": f"REF-{i}"}} for i, c in enumerate(draft["cases"])]
    draft |= {"cases": cases, "json_output": True, "request": draft["request"] | {
        "prefill": "{", "parsing": {"code_fence": False, "prepend": "{"}}}
    ws.save_tests(repo, call, draft, ws.frontier_models()[0], 100)
    ws.use_models(repo, [p["deployment"] for p in ws.candidates(repo, call)["picks"]])
    rid = ws.start_run(repo, call, 5)
    _go_on(repo, rid)
    a = assess(load_project(ws.obs_dir(repo)), rid)
    assert next(m for m in a["models"] if m["current"])["passed"] > 5


def test_the_demo_shows_models_that_think_and_one_told_not_to(repo: Path, offline: None) -> None:
    call = ws.scan(repo)["calls"][0]["id"]
    ws.save_tests(repo, call, ws.draft_tests(repo, call), ws.frontier_models()[0], 1000)
    ws.use_models(repo, [p["deployment"] for p in ws.candidates(repo, call)["picks"]])
    rid = ws.start_run(repo, call, 5)
    _go_on(repo, rid)
    models = {m["id"]: m for m in assess(load_project(ws.obs_dir(repo)), rid)["models"]}
    assert [m["thinking"] for m in models.values()] == ["on", "off", "off", "on"]
    assert models["current"]["time"]["thinking_ms"] > 0
    assert models["deepseek-v4-1-flash"]["time"]["thinking_ms"] == 0


def test_a_demo_saved_with_a_model_we_no_longer_list_still_opens(
        repo: Path, offline: None) -> None:
    """The demo's models change between versions; a folder saved by an older one must not break."""
    call = ws.scan(repo)["calls"][0]["id"]
    draft = ws.draft_tests(repo, call)
    current = next(m for m in ws.frontier_models() if m["model"].startswith("anthropic/"))
    ws.save_tests(repo, call, draft, current, 2000)
    pick = ws.candidates(repo, call)["picks"][0]["deployment"]
    ws.use_models(repo, [pick | {"id": "llama-3-1-8b", "host": "DeepInfra",
                                 "model": "meta-llama/llama-3.1-8b-instruct",
                                 "script": "offline/llama-3-1-8b.yaml"}])
    ws.save_tests(repo, call, draft, current, 2000)
    assert (ws.obs_dir(repo) / "offline" / "llama-3-1-8b.yaml").exists()
    assert ws.candidates(repo, call)["picks"]


def test_the_demo_tests_the_other_sizes_of_its_finalists(repo: Path, offline: None) -> None:
    call = ws.scan(repo)["calls"][0]["id"]
    current = {"model": "openai/gpt-4.1", "name": "GPT-4.1", "input_per_mtok": 2.0,
               "output_per_mtok": 8.0, "direct": None}
    ws.save_tests(repo, call, ws.draft_tests(repo, call), current, 1000)
    three = ("openai/gpt-oss-120b", "qwen/qwen3.5-9b", "ibm-granite/granite-4.2-8b")
    picks = [p["deployment"] for p in ws.candidates(repo, call)["picks"] if p["model"] in three]
    ws.use_models(repo, picks, call, "cost")
    rid = ws.start_run(repo, call, 1.0)
    _go_on(repo, rid)
    client = TestClient(app)
    c = client.get(f"/api/run/{rid}/sizes", params={"path": str(repo)}).json()
    assert c["families"] and c["offer"]["sizes"] == sum(
        r["state"] == "ready" for f in c["families"] for r in f["rows"])
    assert client.post(f"/api/run/{rid}/sizes", json={"path": str(repo)}).status_code == 200
    assert _go_on(repo, rid)["error"] is None
    c = client.get(f"/api/run/{rid}/sizes", params={"path": str(repo)}).json()
    assert c["offer"] is None and all(f["title"] for f in c["families"])
    assert client.post(f"/api/run/{rid}/sizes", json={"path": str(repo)}).status_code == 400
