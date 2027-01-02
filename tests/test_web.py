"""The local app's backend, on the offline example: scan, save tests, run, assess."""

import shutil
import sqlite3
import time
from pathlib import Path

import pytest
import yaml
from fastapi.testclient import TestClient

from observatory.contracts import load_project
from observatory.web import server
from observatory.web import workspace as ws
from observatory.web.assess import assess
from observatory.web.server import app

EXAMPLE = Path(__file__).parents[1] / "examples" / "support-logs"


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    dest = tmp_path / "app"
    shutil.copytree(EXAMPLE, dest, ignore=shutil.ignore_patterns("runs"))
    return dest


def _run(repo: Path) -> str:
    rid = ws.start_run(repo, "deployment-lookup", 1.0)
    for _ in range(200):
        if ws.run_status(repo, rid)["done"]:
            break
        time.sleep(0.05)
    status = ws.run_status(repo, rid)
    assert status["error"] is None and status["finished"] == status["planned"]
    return rid


def test_scan_finds_the_call_and_its_harness_without_running_it(repo: Path) -> None:
    s = ws.scan(repo)
    assert [c["workload"]["entry"] for c in s["calls"]] == ["lookup"]
    call = s["calls"][0]
    assert call["harness"]["fallback"]["status"] == "observed"
    assert call["snippet"]["focus"] == call["workload"]["call"]["line"]
    assert call["id"] == "lookup" and call["agent"] is None


def test_a_folder_that_does_not_exist_is_refused() -> None:
    with pytest.raises(ws.WorkspaceError):
        ws.open_source("/no/such/folder")


def test_the_draft_preview_shows_what_would_be_sent(repo: Path) -> None:
    p = ws.draft_preview(repo, "lookup")
    assert p["destination"] == "openrouter.ai" and p["files"] == ["app/lookup.py"]
    assert "app/lookup.py" in p["messages"][1]["content"]


def test_approved_tests_are_saved_as_a_valid_project(repo: Path) -> None:
    draft = {"summary": "finds a deployment id", "system": "", "user": "{question}",
             "inputs": ["question"], "json_output": True, "critical": ["wrong_id"],
             "cases": [{"id": "one", "tags": ["match"], "input": {"question": "q"},
                        "expect": {"deployment_id": "dep-1"}, "critical": True}]}
    current = {"model": "org/frontier", "name": "Frontier", "input_per_mtok": 3.0,
               "output_per_mtok": 15.0}
    ws.save_tests(repo, "lookup", draft, current, 500)
    p = load_project(repo / ".observatory")
    case = p.cases["lookup"].cases[0]
    assert case.confirmed and case.critical
    assert [c.type for c in case.expect] == ["json_object", "field_equals"]
    deps = yaml.safe_load((repo / ".observatory" / "deployments.yaml").read_text())["deployments"]
    assert deps[0]["id"] == "current" and deps[0]["role"] == "incumbent"


def test_saving_tests_again_keeps_the_limits_set_by_hand(repo: Path) -> None:
    draft = {"summary": "finds a deployment id", "system": "", "user": "{question}",
             "inputs": ["question"], "json_output": True, "critical": [],
             "cases": [{"id": "one", "tags": ["match"], "input": {"question": "q"},
                        "expect": {"deployment_id": "dep-1"}, "critical": True}]}
    current = {"model": "org/frontier", "name": "Frontier", "input_per_mtok": 3.0,
               "output_per_mtok": 15.0}
    ws.save_tests(repo, "lookup", draft, current, 500)
    ws.save_tests(repo, "other", draft, current, 500)
    path = repo / ".observatory" / "workloads.yaml"
    data = yaml.safe_load(path.read_text())
    mine = next(w for w in data["workloads"] if w["id"] == "lookup")
    mine["constraints"] = {"exclude_providers": ["Shady"], "min_uptime": 99.9}
    mine["required"]["min_context"] = 64_000
    mine["acceptance"] = {"min_quality": 0.9, "max_loss": 0.0, "max_critical_rate": 0.1,
                          "goal": "cost"}
    path.write_text(yaml.safe_dump(data, sort_keys=False))
    kept = load_project(repo / ".observatory").workload("lookup")

    ws.save_tests(repo, "lookup", draft | {"summary": "new words", "json_output": False},
                  current, 900)
    ws.save_tests(repo, "other", draft, current, 500)
    p = load_project(repo / ".observatory")
    w = p.workload("lookup")
    assert (w.constraints, w.acceptance) == (kept.constraints, kept.acceptance)
    assert w.constraints.exclude_providers == ["Shady"] and w.acceptance.min_quality == 0.9
    assert w.required.min_context == 64_000
    # what the page does set is still replaced, and another call never inherits these limits
    assert w.description == "new words" and not w.required.json_output
    assert w.traffic.calls_per_day == 900
    assert p.workload("other").constraints.exclude_providers == []
    assert p.workload("other").required.min_context is None


def test_a_text_answer_check_is_saved_in_the_graders_own_shape(repo: Path) -> None:
    draft = {"summary": "writes a report", "system": "", "user": "{question}",
             "inputs": ["question"], "json_output": False, "critical": [],
             "cases": [{"id": "one", "tags": ["common"], "input": {"question": "q"},
                        "expect": {"contains": "heater"}, "critical": False}]}
    current = {"model": "org/frontier", "name": "Frontier", "input_per_mtok": 3.0,
               "output_per_mtok": 15.0}
    ws.save_tests(repo, "lookup", draft, current, 500)
    check = load_project(repo / ".observatory").cases["lookup"].cases[0].expect[0]
    assert check.type == "contains" and check.value == "heater"


def test_assessment_names_a_verdict_per_model_and_keeps_failures(repo: Path) -> None:
    rid = _run(repo)
    a = assess(load_project(repo / ".observatory"), rid)
    current = [m for m in a["models"] if m["current"]]
    assert len(current) == 1
    for m in a["models"]:
        if not m["current"]:
            assert m["verdict"] in {"replace", "close", "not_yet"} and m["why"]
            assert "parts" not in m and "movable" not in m
    kinds = {c["kind"] for row in a["grid"].values() for c in row.values()}
    assert "error" in kinds  # failed calls are shown, not dropped
    assert "caveat" not in a
    assert (repo / ".observatory" / "runs" / rid / "raw").is_dir()


def test_the_api_serves_the_scan_and_the_assessment(repo: Path) -> None:
    client = TestClient(app)
    r = client.post("/api/open", json={"source": str(repo)})
    assert r.status_code == 200 and len(r.json()["calls"]) == 1
    rid = _run(repo)
    r = client.get(f"/api/assessment/{rid}", params={"path": str(repo)})
    assert r.status_code == 200 and r.json()["headline"]
    assert client.post("/api/open", json={"source": "/nope"}).status_code == 400


def test_the_current_model_list_is_text_models_sorted_by_provider(
        monkeypatch: pytest.MonkeyPatch) -> None:
    def model(id: str, name: str, out: list[str]) -> dict:
        return {"id": id, "name": name, "pricing": {"prompt": "0.000002", "completion": "0.00001"},
                "architecture": {"output_modalities": out}}

    data = [model("z/b", "Zed: Beta", ["text"]), model("g/img", "Google: Image", ["image"]),
            model("a/a", "Acme: Alpha", ["text"]), model("z/a", "Zed: Alpha", ["text"]),
            model("x/plain", "plain-name", ["text"])]

    class Reply:
        def raise_for_status(self) -> None: ...
        def json(self) -> dict: return {"data": data}

    monkeypatch.setattr(ws.httpx, "get", lambda *a, **k: Reply())
    got = ws.frontier_models()
    assert [m["model"] for m in got] == ["a/a", "x/plain", "z/a", "z/b"]
    assert [m["provider"] for m in got] == ["Acme", "x", "Zed", "Zed"]
    assert got[2]["name"] == "Alpha" and got[2]["input_per_mtok"] == pytest.approx(2.0)


def test_an_answer_cut_off_by_the_token_limit_is_marked_cut_off_not_wrong(repo: Path) -> None:
    script = repo / ".observatory" / "offline" / "cand-a.yaml"
    s = yaml.safe_load(script.read_text())
    s["responses"]["payments-match"] = {"text": '{"deployment_', "finish_reason": "length"}
    script.write_text(yaml.safe_dump(s))
    a = assess(load_project(repo / ".observatory"), _run(repo))
    cell = a["grid"]["cand-a"]["payments-match"]
    assert cell["kind"] == "cutoff" and "ran out of room" in cell["detail"]
    assert next(m for m in a["models"] if m["id"] == "cand-a")["cutoff"] == 1


def test_a_current_model_failing_its_own_tests_is_flagged(repo: Path) -> None:
    script = repo / ".observatory" / "offline" / "incumbent.yaml"
    s = yaml.safe_load(script.read_text())
    for r in s["responses"].values():
        r["text"] = "I cannot help with that."
    script.write_text(yaml.safe_dump(s))
    a = assess(load_project(repo / ".observatory"), _run(repo))
    assert a["health"] and "your current model" in a["health"].lower()


def test_runs_from_the_app_leave_room_for_models_that_think_first(repo: Path) -> None:
    plan = ws.estimate(repo, "deployment-lookup", None)["plan"]
    assert plan["max_output_tokens"] == ws.OUTPUT_CAP >= 4096


def test_answers_are_graded_before_every_model_has_started(repo: Path) -> None:
    rid = _run(repo)
    full = ws.run_status(repo, rid)["cells"]
    db = sqlite3.connect(repo / ".observatory" / "runs" / "observatory.db")
    for unstarted in ("cand-b", "cand-a"):  # as the page sees it midway through a run
        db.execute("DELETE FROM trial WHERE run_id = ? AND deployment_id = ?", (rid, unstarted))
        db.commit()
        partial = ws.run_status(repo, rid)["cells"]
        assert partial and partial == {d: full[d] for d in partial}
        assert unstarted not in partial
    first = next(iter(full["incumbent"]))
    db.execute("DELETE FROM trial WHERE run_id = ? AND case_id != ?", (rid, first))
    db.commit()
    db.close()
    assert ws.run_status(repo, rid)["cells"] == {"incumbent": {first: full["incumbent"][first]}}


def test_run_status_grades_answers_as_they_arrive(repo: Path) -> None:
    rid = _run(repo)
    s = ws.run_status(repo, rid)
    kinds = {k for row in s["cells"].values() for k in row.values()}
    assert kinds <= {"pass", "wrong", "format", "error", "cutoff"} and "pass" in kinds
    stats = s["stats"]["cand-a"]
    assert stats["answered"] > 0 and stats["passed"] <= stats["answered"]
    assert stats["median_ms"] is not None and s["latest"]


def test_the_current_model_can_be_called_directly_like_the_app_does(repo: Path) -> None:
    draft = {"summary": "s", "system": "", "user": "{question}", "inputs": ["question"],
             "json_output": True, "critical": [],
             "cases": [{"id": "one", "tags": [], "input": {"question": "q"},
                        "expect": {"deployment_id": "dep-1"}, "critical": False}]}
    current = {"model": "anthropic/claude-sonnet-5", "name": "Claude Sonnet 5",
               "input_per_mtok": 3.0, "output_per_mtok": 15.0,
               "direct": {"provider": "anthropic", "model": "claude-sonnet-5"}}
    ws.save_tests(repo, "lookup", draft, current, 500)
    inc = load_project(repo / ".observatory").incumbent
    assert inc.provider == "anthropic" and inc.model == "claude-sonnet-5"
    assert inc.base_url == "https://api.anthropic.com" and inc.api_key_env == "ANTHROPIC_API_KEY"


def test_which_keys_are_set_is_reported_without_their_values(
        monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-secret")
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    keys = ws.keys()
    assert keys["ANTHROPIC_API_KEY"] is True and keys["OPENAI_API_KEY"] is False
    assert "sk-secret" not in str(keys)


def test_drafting_asks_for_ten_tests_by_default_and_more_avoid_repeats(repo: Path) -> None:
    first = ws.draft_preview(repo, "lookup")["messages"][1]["content"]
    assert "10 tests" in first
    more = ws.draft_request(repo, "lookup", count=5, avoid=["payments-match"])
    text = more["messages"][1]["content"]
    assert "5 tests" in text and "payments-match" in text


def test_the_api_reports_keys_as_yes_or_no(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("OPENAI_API_KEY", "sk-hidden")
    r = TestClient(app).get("/api/keys")
    assert r.status_code == 200 and r.json()["OPENAI_API_KEY"] is True
    assert "sk-hidden" not in r.text


def test_the_assessment_headline_is_short_and_reasons_are_a_list(repo: Path) -> None:
    a = assess(load_project(repo / ".observatory"), _run(repo))
    assert len(a["headline"]) <= 70 and "(" not in a["headline"]
    assert a["subline"] and len(a["subline"]) <= 140
    for m in a["models"]:
        if not m["current"]:
            assert m["reasons"] and all(r[0].isupper() for r in m["reasons"])
            assert not any("(s)" in r or "1 tests" in r for r in m["reasons"])


def test_the_models_considered_are_summarised_with_plain_reasons() -> None:
    from observatory.selection.eligibility import Exclusion
    out = [Exclusion("a/one", None, "t", "context", "too small"),
           Exclusion("a/one", None, "t2", "price", "no price"),
           Exclusion("b/two", None, "t", "context", "too small"),
           Exclusion("c/three", None, "t", "structured_outputs", "no json")]
    c = ws.considered(out, fit=["d/four", "e/five", "f/six", "g/seven", "h/eight"],
                      picked=["d/four", "e/five", "f/six"],
                      names={"a/one": "One", "b/two": "Two", "c/three": "Three",
                             "d/four": "Four", "e/five": "Five", "f/six": "Six",
                             "g/seven": "Seven", "h/eight": "Eight"},
                      tested={"h/eight": "missed the critical test one"})
    assert (c["models"], c["fit"], c["picked"]) == (8, 5, 3)
    assert c["out"][0] == {"rule": "context", "label": "too small for your inputs",
                           "count": 2, "examples": ["One", "Two"]}
    assert c["runners_up"] == ["Seven"]
    assert c["tested"] == [{"name": "Eight", "why": "missed the critical test one"}]


def test_every_lab_with_its_own_api_can_be_called_directly(repo: Path) -> None:
    draft = {"summary": "s", "system": "", "user": "{question}", "inputs": ["question"],
             "json_output": True, "critical": [], "sources": ["app/lookup.py:12"],
             "cases": [{"id": "one", "tags": [], "input": {"question": "q"},
                        "expect": {"deployment_id": "dep-1"}, "critical": False}]}
    current = {"model": "google/gemini-3-pro", "name": "Gemini 3 Pro",
               "input_per_mtok": 2.0, "output_per_mtok": 12.0,
               "direct": {"provider": "google", "model": "gemini-3-pro"}}
    ws.save_tests(repo, "lookup", draft, current, 500)
    inc = load_project(repo / ".observatory").incumbent
    assert inc.provider == "openai_compat" and inc.model == "gemini-3-pro"
    assert inc.base_url == "https://generativelanguage.googleapis.com/v1beta/openai"
    assert inc.api_key_env == "GEMINI_API_KEY"
    labs = {lab["id"]: lab for lab in ws.labs()}
    assert {"anthropic", "openai", "google", "deepseek", "mistralai", "x-ai"} <= set(labs)
    assert set(ws.keys()) >= {lab["key_env"] for lab in labs.values()}


def test_the_assessment_says_how_to_switch_to_the_best_model(repo: Path) -> None:
    offline = repo / ".observatory" / "offline"
    answers = yaml.safe_load((offline / "incumbent.yaml").read_text())["responses"]
    script = offline / "cand-a.yaml"
    script.write_text(yaml.safe_dump(yaml.safe_load(script.read_text()) | {"responses": answers}))
    p = load_project(repo / ".observatory")
    a = assess(p, _run(repo))
    best = next(d for d in p.deployments if d.id == a["best"])
    s = a["switch"]
    assert s["model"] == best.model and s["key_env"] == best.api_key_env
    assert s["base_url"] == best.base_url
    # no address to call offline, so there is no code to paste
    assert (s["code"] is None) == (best.base_url is None)
    assert a["next"]["action"] == "copy" and best.display_name in a["next"]["title"]


def test_a_model_that_is_not_ready_comes_with_no_switch_settings(repo: Path) -> None:
    a = assess(load_project(repo / ".observatory"), _run(repo))
    assert all(m["verdict"] == "not_yet" for m in a["models"] if not m["current"])
    assert a["switch"] is None and a["headline"].startswith("Keep ")
    assert a["next"]["action"] != "copy"


def test_a_critical_test_every_model_fails_rules_nobody_out(repo: Path) -> None:
    """Otherwise an open model has to beat the one in use, and nobody is ever told to switch."""
    obs = repo / ".observatory"
    tests = next(p for p in (obs / "cases").glob("*.yaml") if "payments-match" in p.read_text())
    doc = yaml.safe_load(tests.read_text())
    case = next(c for c in doc["cases"] if c["id"] == "payments-match")
    case["critical"] = True
    case["expect"] = [{"type": "contains", "value": "no model ever says this"}]
    tests.write_text(yaml.safe_dump(doc))
    a = assess(load_project(obs), _run(repo))
    wrong = [m for m in a["models"] if a["grid"][m["id"]]["payments-match"]["kind"] != "error"]
    assert next(m for m in wrong if m["current"]) and len(wrong) > 1
    for m in wrong:
        if not m["current"]:
            assert "payments-match" in m["shared"] and "payments-match" not in m["critical"]


def test_the_assessment_says_how_many_calls_the_monthly_cost_is_for(repo: Path) -> None:
    a = assess(load_project(repo / ".observatory"), _run(repo))
    per_month = a["calls_per_month"]
    assert per_month is None or per_month > 0
    for m in a["models"]:
        if m["monthly_cost"] is not None:
            assert m["monthly_cost"] == pytest.approx(m["cost_per_call"] * per_month)


def test_the_page_is_never_shown_from_an_old_build() -> None:
    if not (server.DIST / "index.html").exists():
        pytest.skip("the frontend is not built")
    client = TestClient(app, base_url="http://127.0.0.1:8765")
    for path in ("/", "/any/page"):
        assert client.get(path).headers["cache-control"] == "no-cache"


def test_suggestions_use_the_same_answer_limit_as_the_run(
        repo: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    asked = {}

    class Stop(Exception):
        pass

    def profile(project: object, workload_id: str, output_cap: int) -> None:
        asked["cap"] = output_cap
        raise Stop

    monkeypatch.setattr(ws, "load_snapshot", lambda path: object())
    monkeypatch.setattr(ws, "selection_profile", profile)
    with pytest.raises(Stop):
        ws.candidates(repo, "deployment-lookup")
    plan = ws.estimate(repo, "deployment-lookup", 1.0)["plan"]
    assert asked["cap"] == plan["max_output_tokens"]


# --- what matters most --------------------------------------------------------------------------

def _catalog(repo: Path, speeds: bool) -> None:
    from test_picks import AT, ENDPOINTS, MODELS

    from observatory.catalog.sync import write_snapshot
    from observatory.contracts.catalog import Catalog
    hosts = [e | ({"latency_ms": 300, "throughput_tps": 90} if speeds else {}) for e in ENDPOINTS]
    write_snapshot(Catalog.model_validate({"version": 1, "fetched_at": AT, "models": MODELS,
                                           "endpoints": hosts}),
                   repo / ".observatory" / "catalog" / "snapshot.json")


def test_the_priority_is_kept_with_the_call(repo: Path) -> None:
    _catalog(repo, speeds=True)
    assert ws.candidates(repo, "deployment-lookup")["priority"] == "cost"
    c = ws.candidates(repo, "deployment-lookup", priority="first_word")
    assert c["priority"] == "first_word" and c["speeds"] is None
    assert ws.candidates(repo, "deployment-lookup")["priority"] == "cost"  # looking changes nothing
    ws.use_models(repo, [p["deployment"] for p in c["picks"]], "deployment-lookup",
                  "first_word")
    saved = load_project(repo / ".observatory").workload("deployment-lookup")
    assert saved.priority == "first_word"
    assert ws.candidates(repo, "deployment-lookup")["priority"] == "first_word"


def test_calls_a_day_can_change_without_touching_anything_else(repo: Path) -> None:
    _catalog(repo, speeds=True)
    path = repo / ".observatory" / "workloads.yaml"
    before = yaml.safe_load(path.read_text())
    client = TestClient(app)
    body = {"path": str(repo), "workload": "deployment-lookup", "calls_per_day": 250}
    assert client.post("/api/models/traffic", json=body).status_code == 200
    one = ws.candidates(repo, "deployment-lookup")
    assert one["calls_per_day"] == 250
    client.post("/api/models/traffic", json=body | {"calls_per_day": 500})
    two = ws.candidates(repo, "deployment-lookup")
    assert [p["model"] for p in two["picks"]] == [p["model"] for p in one["picks"]]
    for a, b in zip(one["picks"], two["picks"], strict=True):
        assert b["monthly_cost"] == pytest.approx(2 * a["monthly_cost"])

    after = yaml.safe_load(path.read_text())
    for data in (before, after):
        for w in data["workloads"]:
            if w["id"] == "deployment-lookup":
                w.pop("traffic", None)
    assert after == before


@pytest.mark.parametrize("calls", [0, -5])
def test_calls_a_day_must_be_at_least_one(repo: Path, calls: int) -> None:
    path = repo / ".observatory" / "workloads.yaml"
    before = path.read_text()
    r = TestClient(app).post("/api/models/traffic", json={
        "path": str(repo), "workload": "deployment-lookup", "calls_per_day": calls})
    assert r.status_code == 400 and path.read_text() == before


def test_missing_speeds_are_explained(repo: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _catalog(repo, speeds=False)
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    assert "OPENROUTER_API_KEY" in ws.candidates(repo, "deployment-lookup")["speeds"]
    monkeypatch.setenv("OPENROUTER_API_KEY", "made-up")
    assert "Refresh" in ws.candidates(repo, "deployment-lookup")["speeds"]


def test_the_app_can_find_a_waiting_run_and_start_its_final(
        repo: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    client, asked = TestClient(app), []
    monkeypatch.setattr(ws, "open_run", lambda root, w: {"run_id": "r1", "waiting": w == "x"})
    monkeypatch.setattr(ws, "start_final", lambda root, *a: asked.append(a))
    got = client.get("/api/run", params={"path": str(repo), "workload": "x"})
    assert got.json() == {"run_id": "r1", "waiting": True}
    body = {"path": str(repo), "models": ["a", "b"], "limit_usd": 2.5}
    assert client.post("/api/run/r1/final", json=body).json() == {"run_id": "r1"}
    assert asked == [("r1", ["a", "b"], 2.5)]
