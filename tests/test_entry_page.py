"""The first page: example projects to try, and the projects opened before."""

import json
import shutil
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from observatory.web import workspace as ws
from observatory.web.server import app

REPO = Path(__file__).parents[1]


@pytest.fixture
def client() -> TestClient:
    return TestClient(app)


def _files(root: Path) -> dict[str, bytes]:
    return {str(p.relative_to(root)): p.read_bytes() for p in root.rglob("*") if p.is_file()}


# examples -------------------------------------------------------------------------------------

def test_the_first_page_offers_the_examples_in_this_repo(client: TestClient) -> None:
    examples = client.get("/api/start").json()["examples"]
    assert [e["name"] for e in examples] == ["receipts", "support-logs"]
    assert all(e["source"] for e in examples)


def test_each_example_says_what_it_does_in_a_few_words(client: TestClient) -> None:
    about = [e["about"] for e in client.get("/api/start").json()["examples"]]
    assert about == ["Reads receipts for expenses", "Finds an ID in support logs"]


def test_an_example_opens_as_a_copy_so_the_repo_stays_as_it_is(
        client: TestClient, observatory_home: Path) -> None:
    before = _files(REPO / "examples" / "support-logs")
    r = client.post("/api/open", json={"source": "example:support-logs"})
    assert r.status_code == 200 and [c["id"] for c in r.json()["calls"]] == ["lookup"]
    root = Path(r.json()["root"])
    assert root == observatory_home / "examples" / "support-logs"
    assert r.json()["project"] is None  # the repo's own saved tests are not carried over
    (root / "mine.txt").write_text("kept")
    client.post("/api/open", json={"source": "example:support-logs"})
    assert (root / "mine.txt").read_text() == "kept"  # opened again, not copied again
    assert _files(REPO / "examples" / "support-logs") == before


@pytest.mark.parametrize("name", ["nope", "../src", ""])
def test_an_example_that_does_not_exist_is_refused(client: TestClient, name: str) -> None:
    assert client.post("/api/open", json={"source": f"example:{name}"}).status_code == 400


def test_without_the_examples_folder_none_are_offered(
        client: TestClient, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setattr(ws, "EXAMPLES", tmp_path / "gone")
    assert client.get("/api/start").json()["examples"] == []


# recent projects ------------------------------------------------------------------------------

@pytest.fixture
def repo(tmp_path: Path) -> Path:
    dest = tmp_path / "app"
    shutil.copytree(REPO / "examples" / "support-logs", dest,
                    ignore=shutil.ignore_patterns("runs"))
    return dest


def _recent(client: TestClient) -> list[dict]:
    return client.get("/api/start").json()["recent"]


def _open(client: TestClient, root: Path) -> None:
    assert client.post("/api/open", json={"source": str(root)}).status_code == 200


def test_an_opened_project_is_remembered_newest_first_and_once(
        client: TestClient, repo: Path, tmp_path: Path) -> None:
    assert _recent(client) == []
    other = tmp_path / "other"
    other.mkdir()
    for root in (repo, other, repo):
        _open(client, root)
    assert [(r["name"], r["path"]) for r in _recent(client)] == [
        ("app", str(repo)), ("other", str(other))]
    assert _recent(client)[1]["stage"] == "calls" and _recent(client)[1]["calls"] == 0


def test_a_project_that_could_not_be_opened_is_not_remembered(client: TestClient) -> None:
    client.post("/api/open", json={"source": "/nope"})
    assert _recent(client) == []


def test_a_deleted_project_is_left_out(client: TestClient, repo: Path) -> None:
    _open(client, repo)
    shutil.rmtree(repo)
    assert _recent(client) == []


@pytest.mark.parametrize("text", ["not json", "{}", '[{"path": 3}]', "[1]"])
def test_a_damaged_list_never_stops_the_app(client: TestClient, repo: Path,
                                            observatory_home: Path, text: str) -> None:
    observatory_home.mkdir(parents=True)
    (observatory_home / "recent.json").write_text(text)
    assert _recent(client) == []
    _open(client, repo)
    assert [r["name"] for r in _recent(client)] == ["app"]


def test_a_list_that_cannot_be_saved_does_not_stop_a_project_from_opening(
        client: TestClient, repo: Path, observatory_home: Path) -> None:
    observatory_home.parent.mkdir(exist_ok=True)
    observatory_home.write_text("a file where the folder should be")
    _open(client, repo)


def test_a_home_path_is_shortened_and_a_repo_shows_its_link(
        client: TestClient, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    (tmp_path / "code" / "mine").mkdir(parents=True)
    _open(client, tmp_path / "code" / "mine")
    clone = ws.HOME / "repos" / "notes"
    clone.mkdir(parents=True)
    client.post("/api/open", json={"source": "https://github.com/acme/notes.git"})
    _open(client, clone)  # opened again from the list, by its folder
    assert [r["shown"] for r in _recent(client)] == ["github.com/acme/notes", "~/code/mine"]


def test_the_demo_keeps_its_own_list(client: TestClient, repo: Path,
                                     monkeypatch: pytest.MonkeyPatch) -> None:
    _open(client, repo)
    monkeypatch.setenv("OBSERVATORY_DEMO", "1")
    assert _recent(client) == []


def test_only_the_latest_projects_are_kept(client: TestClient, tmp_path: Path,
                                           observatory_home: Path) -> None:
    for i in range(12):
        (tmp_path / f"p{i}").mkdir()
        _open(client, tmp_path / f"p{i}")
    assert [r["name"] for r in _recent(client)] == ["p11", "p10", "p9", "p8", "p7"]
    assert len(json.loads((observatory_home / "recent.json").read_text())) == 10


def test_each_project_says_where_you_left_off(client: TestClient, repo: Path,
                                              monkeypatch: pytest.MonkeyPatch) -> None:
    _open(client, repo)
    assert _recent(client)[0]["stage"] == "tests"
    rid = ws.start_run(repo, "deployment-lookup", 1.0)
    for _ in range(200):
        if ws.run_status(repo, rid)["done"]:
            break
        time.sleep(0.05)
    got = _recent(client)[0]
    assert (got["stage"], got["run_id"], got["workload"]) == ("results", rid, "deployment-lookup")

    monkeypatch.setitem(ws._RUNNING, rid, {"planned": 1, "error": None, "done": False})
    assert _recent(client)[0]["stage"] == "running"
    monkeypatch.setitem(ws._RUNNING, rid, {"planned": 1, "error": None, "done": True})
    store = ws.Store(repo / ".observatory" / "runs" / "observatory.db")
    run = store.get_run(rid)
    for status, stage in {"waiting": "choose", "interrupted": "stopped", "running": "stopped",
                          "paused_budget": "stopped"}.items():
        run.status = status
        store.update_run(run)
        assert _recent(client)[0]["stage"] == stage
    store.close()


# links ----------------------------------------------------------------------------------------

@pytest.mark.parametrize("link", [
    "https://github.com/acme/notes", "github.com/acme/notes", "www.github.com/acme/notes.git",
    "http://github.com/acme/notes/", "git@github.com:acme/notes.git"])
def test_a_github_link_opens_however_it_is_written(client: TestClient, link: str) -> None:
    (ws.HOME / "repos" / "notes").mkdir(parents=True)  # cloned before, so no network
    assert client.post("/api/open", json={"source": link}).status_code == 200
    assert _recent(client)[0]["shown"] == "github.com/acme/notes"


@pytest.mark.parametrize("link", ["https://example.com/acme/notes", "https://github.com/acme",
                                  "github.com/acme", "git@gitlab.com:acme/notes.git"])
def test_any_other_link_gets_a_plain_answer(client: TestClient, link: str) -> None:
    r = client.post("/api/open", json={"source": link})
    assert r.status_code == 400 and "github.com/org/repo" in r.json()["detail"]
