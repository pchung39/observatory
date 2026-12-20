import json
import stat
from pathlib import Path

import pytest

from observatory.capture import (
    CapturedSession,
    CapturedTurn,
    CaptureStore,
    PathTouch,
    capture_root,
    sanitize_headers,
)


@pytest.fixture
def home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    h = tmp_path / "obs-home"
    monkeypatch.setenv("OBSERVATORY_HOME", str(h))
    return h


def mode(p: Path) -> int:
    return stat.S_IMODE(p.stat().st_mode)


def make_session(sid: str = "s1", n_turns: int = 2) -> tuple[CapturedSession, list[CapturedTurn]]:
    session = CapturedSession(
        session_id=sid,
        source="import:claude-code",
        importer_version="1",
        started_at="2026-12-18T10:00:00Z",
        ended_at="2026-12-18T10:05:00Z",
        cwd="/work/repo",
        git_branch="main",
        repo_state="approximate",
        repo_commit="abc123",
        repo_diff_path=None,
        first_prompt="add an export endpoint",
    )
    turns = [
        CapturedTurn(
            turn_id=f"{sid}-t{i}",
            session_id=sid,
            index=i,
            started_at=f"2026-12-18T10:0{i}:00Z",
            model="claude-opus-5-5",
            action={"type": "tool_call", "name": "Read", "arguments": {"file_path": "api/x.py"}},
            usage={"input_tokens": 100 + i, "output_tokens": 20},
            paths_touched=[PathTouch(path="api/x.py", op="read")],
            replayable=False,
            is_sidechain=False,
        )
        for i in range(n_turns)
    ]
    return session, turns


def test_root_follows_observatory_home(home: Path) -> None:
    assert capture_root() == home / "captures"


def test_store_creates_owner_only_dir_and_db(home: Path) -> None:
    store = CaptureStore()
    assert mode(store.root) == 0o700
    assert mode(store.db_path) == 0o600


def test_session_and_turns_round_trip(home: Path) -> None:
    store = CaptureStore()
    session, turns = make_session()
    store.save_session(session, turns)

    got = store.get_session("s1")
    assert got == session
    got_turns = store.turns("s1")
    assert got_turns == turns
    assert [t.index for t in got_turns] == [0, 1]
    assert got_turns[0].paths_touched == [PathTouch(path="api/x.py", op="read")]


def test_saving_again_replaces_not_duplicates(home: Path) -> None:
    store = CaptureStore()
    session, turns = make_session(n_turns=3)
    store.save_session(session, turns)
    session2, turns2 = make_session(n_turns=2)
    store.save_session(session2, turns2)

    assert len(store.list_sessions()) == 1
    assert len(store.turns("s1")) == 2


def test_list_sessions_since(home: Path) -> None:
    store = CaptureStore()
    old, old_turns = make_session("old")
    old.started_at = "2026-11-01T00:00:00Z"
    new, new_turns = make_session("new")
    store.save_session(old, old_turns)
    store.save_session(new, new_turns)

    ids = [s.session_id for s in store.list_sessions(since="2026-12-01T00:00:00Z")]
    assert ids == ["new"]


def test_missing_session_is_none(home: Path) -> None:
    assert CaptureStore().get_session("nope") is None


def test_blob_is_exact_and_owner_only(home: Path) -> None:
    store = CaptureStore()
    body = b'{"model":"claude-opus-5-5","messages":[]}'
    p = store.write_blob("s1/t0.request.json", body)
    assert p.read_bytes() == body
    assert mode(p) == 0o600
    assert p.is_relative_to(store.root)


def test_blob_path_cannot_escape_store(home: Path) -> None:
    store = CaptureStore()
    with pytest.raises(ValueError):
        store.write_blob("../outside.json", b"x")


def test_sanitize_headers_drops_secrets() -> None:
    headers = {
        "Authorization": "Bearer sk-ant-oat-SECRET1",
        "x-api-key": "sk-ant-api-SECRET2",
        "Cookie": "session=SECRET3",
        "Proxy-Authorization": "Basic SECRET4",
        "anthropic-version": "2023-06-01",
        "anthropic-beta": "tools-2024",
        "content-type": "application/json",
    }
    clean = sanitize_headers(headers)
    assert clean == {
        "anthropic-version": "2023-06-01",
        "anthropic-beta": "tools-2024",
        "content-type": "application/json",
    }


def test_no_secret_reaches_disk(home: Path) -> None:
    store = CaptureStore()
    session, turns = make_session()
    store.save_session(session, turns)
    store.write_blob(
        "s1/t0.headers.json",
        json.dumps(sanitize_headers({"x-api-key": "sk-ant-api-SECRET2", "a": "b"})).encode(),
    )
    for f in store.root.rglob("*"):
        if f.is_file():
            assert b"SECRET" not in f.read_bytes(), f
