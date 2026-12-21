"""The local app's backend, on the offline example: scan, save tests, run, assess."""

import shutil
import time
from pathlib import Path

import pytest
import yaml
from fastapi.testclient import TestClient

from observatory.contracts import load_project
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


def test_assessment_names_a_verdict_per_model_and_keeps_failures(repo: Path) -> None:
    rid = _run(repo)
    a = assess(load_project(repo / ".observatory"), rid)
    current = [m for m in a["models"] if m["current"]]
    assert len(current) == 1
    for m in a["models"]:
        if not m["current"]:
            assert m["verdict"] in {"replace", "partial", "not_yet"} and m["why"]
    kinds = {c["kind"] for row in a["grid"].values() for c in row.values()}
    assert "error" in kinds  # failed calls are shown, not dropped
    assert a["caveat"]  # nine tests: say plainly it cannot rule problems out
    assert (repo / ".observatory" / "runs" / rid / "raw").is_dir()


def test_the_api_serves_the_scan_and_the_assessment(repo: Path) -> None:
    client = TestClient(app)
    r = client.post("/api/open", json={"source": str(repo)})
    assert r.status_code == 200 and len(r.json()["calls"]) == 1
    rid = _run(repo)
    r = client.get(f"/api/assessment/{rid}", params={"path": str(repo)})
    assert r.status_code == 200 and r.json()["headline"]
    assert client.post("/api/open", json={"source": "/nope"}).status_code == 400
