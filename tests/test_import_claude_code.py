"""Claude Code importer tests. Fixtures are synthetic, shaped like real transcripts."""

import json
import os
import subprocess
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from typer.testing import CliRunner

from observatory.capture import CaptureStore, PathTouch
from observatory.cli import app
from observatory.importers.claude_code import (
    IMPORTER_VERSION,
    bash_paths,
    import_claude_code,
    parse_since,
)

SID = "11111111-2222-3333-4444-555555555555"
CWD = "/work/repo"


def ts(minutes: int, base: datetime | None = None) -> str:
    base = base or datetime(2026, 12, 18, 10, 0, tzinfo=UTC)
    return (base + timedelta(minutes=minutes)).strftime("%Y-%m-%dT%H:%M:%S.000Z")


def user(text_or_blocks, t: int, **extra) -> dict:
    return {
        "type": "user",
        "sessionId": SID,
        "cwd": CWD,
        "gitBranch": "main",
        "isSidechain": False,
        "timestamp": ts(t),
        "uuid": f"u{t}",
        "message": {"role": "user", "content": text_or_blocks},
        **extra,
    }


def assistant(req: str, blocks: list, t: int, model: str = "claude-opus-5-5", **extra) -> dict:
    return {
        "type": "assistant",
        "sessionId": SID,
        "cwd": CWD,
        "gitBranch": "main",
        "isSidechain": False,
        "timestamp": ts(t),
        "requestId": req,
        "uuid": f"a{req}{t}",
        "message": {
            "id": f"msg_{req}",
            "model": model,
            "role": "assistant",
            "content": blocks,
            "stop_reason": extra.pop("stop_reason", None),
            "usage": {
                "input_tokens": 10,
                "cache_read_input_tokens": 1000,
                "cache_creation_input_tokens": 200,
                "output_tokens": 50,
            },
        },
        **extra,
    }


def tool_use(name: str, **inp) -> dict:
    return {"type": "tool_use", "id": f"tu_{name}", "name": name, "input": inp}


def write_jsonl(path: Path, entries: list) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(e if isinstance(e, str) else json.dumps(e) for e in entries) + "\n")
    return path


def basic_session(projects: Path) -> Path:
    entries = [
        {"type": "mode", "sessionId": SID, "mode": "default"},
        user("<local-command-caveat>ignore me</local-command-caveat>", 0),
        user("meta text", 0, isMeta=True),
        user("add an export endpoint", 1),
        # one API call split across three entries sharing a requestId
        assistant("r1", [{"type": "thinking", "thinking": "..."}], 2),
        assistant("r1", [{"type": "text", "text": "Reading."}], 2),
        assistant(
            "r1", [tool_use("Read", file_path=f"{CWD}/api/routes.py")], 2, stop_reason="tool_use"
        ),
        user([{"type": "tool_result", "tool_use_id": "tu_Read", "content": "..."}], 3),
        assistant(
            "r2",
            [
                tool_use("Edit", file_path=f"{CWD}/api/routes.py", old_string="a", new_string="b"),
                tool_use("Bash", command="pytest -q tests/test_api.py && cat ../other/x.txt"),
            ],
            4,
            stop_reason="tool_use",
        ),
        assistant("r3", [{"type": "text", "text": "Done."}], 6, stop_reason="end_turn"),
        assistant("r4", [{"type": "text", "text": "API error"}], 7, model="<synthetic>"),
    ]
    return write_jsonl(projects / "-work-repo" / f"{SID}.jsonl", entries)


@pytest.fixture
def store(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> CaptureStore:
    monkeypatch.setenv("OBSERVATORY_HOME", str(tmp_path / "home"))
    return CaptureStore()


def no_git(cwd: str | None, branch: str | None, at: str | None) -> tuple[str, str | None]:
    return ("unknown", None)


def run_import(projects: Path, store: CaptureStore, **kw):
    kw.setdefault("repo_resolver", no_git)
    return import_claude_code(store, projects_dir=projects, **kw)


def test_one_turn_per_request_id_with_usage_counted_once(tmp_path, store) -> None:
    basic_session(tmp_path / "projects")
    report = run_import(tmp_path / "projects", store)

    turns = store.turns(SID)
    assert [t.turn_id for t in turns] == [f"{SID}:r1", f"{SID}:r2", f"{SID}:r3"]
    assert [t.index for t in turns] == [0, 1, 2]
    assert turns[0].usage == {
        "input_tokens": 10,
        "cache_read_input_tokens": 1000,
        "cache_creation_input_tokens": 200,
        "output_tokens": 50,
    }
    assert report.sessions == 1
    assert report.turns == 3


def test_actions_are_parsed(tmp_path, store) -> None:
    basic_session(tmp_path / "projects")
    run_import(tmp_path / "projects", store)
    t0, t1, t2 = store.turns(SID)

    assert t0.action == {
        "type": "tool_call",
        "calls": [{"name": "Read", "arguments": {"file_path": f"{CWD}/api/routes.py"}}],
        "stop_reason": "tool_use",
    }
    assert [c["name"] for c in t1.action["calls"]] == ["Edit", "Bash"]
    assert t2.action == {"type": "text", "calls": [], "stop_reason": "end_turn"}


def test_paths_touched(tmp_path, store) -> None:
    basic_session(tmp_path / "projects")
    run_import(tmp_path / "projects", store)
    t0, t1, t2 = store.turns(SID)

    assert t0.paths_touched == [PathTouch(f"{CWD}/api/routes.py", "read")]
    assert t1.paths_touched == [
        PathTouch(f"{CWD}/api/routes.py", "edit"),
        PathTouch(f"{CWD}/tests/test_api.py", "bash"),
        PathTouch("/work/other/x.txt", "bash"),
    ]
    assert t2.paths_touched == []


def test_session_fields(tmp_path, store) -> None:
    basic_session(tmp_path / "projects")
    run_import(tmp_path / "projects", store)
    s = store.get_session(SID)

    assert s is not None
    assert s.source == "import:claude-code"
    assert s.importer_version == IMPORTER_VERSION
    assert s.first_prompt == "add an export endpoint"
    assert s.cwd == CWD
    assert s.git_branch == "main"
    assert s.started_at == ts(0)
    assert s.ended_at == ts(7)
    assert s.repo_state == "unknown"
    assert all(not t.replayable for t in store.turns(SID))


def test_synthetic_entries_skipped_and_counted(tmp_path, store) -> None:
    basic_session(tmp_path / "projects")
    report = run_import(tmp_path / "projects", store)
    assert report.synthetic_skipped == 1
    assert all(t.model != "<synthetic>" for t in store.turns(SID))


def test_subagent_turns_join_parent_session_as_sidechain(tmp_path, store) -> None:
    projects = tmp_path / "projects"
    basic_session(projects)
    side = [
        user("look for tests", 2, isSidechain=True, agentId="agentA"),
        assistant("s1", [tool_use("Grep", pattern="def test", path=f"{CWD}/tests")], 3,
                  isSidechain=True, agentId="agentA"),
        assistant("s2", [{"type": "text", "text": "found"}], 4, isSidechain=True, agentId="agentA"),
    ]
    write_jsonl(projects / "-work-repo" / SID / "subagents" / "agent-agentA.jsonl", side)
    report = run_import(projects, store)

    turns = store.turns(SID)
    side_turns = [t for t in turns if t.is_sidechain]
    assert [t.index for t in side_turns] == [0, 1]
    assert side_turns[0].paths_touched == [PathTouch(f"{CWD}/tests", "search")]
    assert len([t for t in turns if not t.is_sidechain]) == 3
    assert report.sessions == 1
    assert report.sidechain_turns == 2
    assert store.get_session(SID).first_prompt == "add an export endpoint"


def test_bad_line_reported_with_line_number(tmp_path, store) -> None:
    projects = tmp_path / "projects"
    f = basic_session(projects)
    lines = f.read_text().splitlines()
    lines.insert(2, "{not json")
    f.write_text("\n".join(lines) + "\n")
    report = run_import(projects, store)

    assert len(report.bad_lines) == 1
    assert report.bad_lines[0].line == 3
    assert report.bad_lines[0].file.endswith(f"{SID}.jsonl")
    assert len(store.turns(SID)) == 3


def test_unknown_entry_types_counted_not_guessed(tmp_path, store) -> None:
    projects = tmp_path / "projects"
    f = basic_session(projects)
    with f.open("a") as fh:
        fh.write(json.dumps({"type": "brand-new-thing", "sessionId": SID}) + "\n")
    report = run_import(projects, store)
    assert report.unknown_types == {"brand-new-thing": 1}


def test_reimport_is_idempotent(tmp_path, store) -> None:
    basic_session(tmp_path / "projects")
    run_import(tmp_path / "projects", store)
    run_import(tmp_path / "projects", store)
    assert len(store.list_sessions()) == 1
    assert len(store.turns(SID)) == 3


def test_since_excludes_old_sessions(tmp_path, store) -> None:
    basic_session(tmp_path / "projects")
    now = datetime(2026, 12, 18, 10, 0, tzinfo=UTC) + timedelta(days=20)
    report = run_import(tmp_path / "projects", store, since=timedelta(days=14), now=now)
    assert report.sessions == 0
    assert report.too_old == 1
    assert store.list_sessions() == []


def test_parse_since() -> None:
    assert parse_since("14d") == timedelta(days=14)
    assert parse_since("12h") == timedelta(hours=12)
    assert parse_since("2w") == timedelta(weeks=2)
    with pytest.raises(ValueError):
        parse_since("soon")


def test_bash_paths_are_conservative() -> None:
    cwd = "/work/repo"
    assert bash_paths("ls -la src/", cwd) == ["/work/repo/src"]
    assert bash_paths("git status", cwd) == []
    assert bash_paths("curl https://example.com/a/b", cwd) == []
    assert bash_paths("python3 -m pytest --tb=short", cwd) == []
    assert bash_paths("cat README.md /etc/hosts", cwd) == ["/work/repo/README.md", "/etc/hosts"]
    assert bash_paths("echo 'unterminated", cwd) == []


def test_repo_state_from_real_git(tmp_path, store) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    git = ["git", "-C", str(repo), "-c", "user.email=t@t", "-c", "user.name=t"]
    subprocess.run([*git, "init", "-q", "-b", "main"], check=True)
    (repo / "a.txt").write_text("a")
    subprocess.run([*git, "add", "."], check=True)
    date = "2026-12-01T00:00:00Z"
    env = {**os.environ, "GIT_COMMITTER_DATE": date, "GIT_AUTHOR_DATE": date}
    subprocess.run([*git, "commit", "-q", "-m", "init"], check=True, env=env)
    rev = subprocess.run([*git, "rev-parse", "HEAD"], capture_output=True, text=True)
    head = rev.stdout.strip()

    from observatory.importers.claude_code import git_repo_state

    assert git_repo_state(str(repo), "main", ts(0)) == ("approximate", head)
    assert git_repo_state(str(tmp_path / "missing"), "main", ts(0)) == ("unknown", None)
    assert git_repo_state(None, None, None) == ("unknown", None)


def test_missing_projects_dir_is_an_error(tmp_path, store) -> None:
    with pytest.raises(FileNotFoundError):
        run_import(tmp_path / "nope", store)


def test_cli_import(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("OBSERVATORY_HOME", str(tmp_path / "home"))
    basic_session(tmp_path / "projects")
    result = CliRunner().invoke(
        app,
        ["import", "claude-code", "--projects-dir", str(tmp_path / "projects"), "--since", "3650d"],
    )
    assert result.exit_code == 0, result.output
    assert "1 sessions" in result.output
    assert "3 turns" in result.output


def test_cli_import_rejects_unknown_source(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("OBSERVATORY_HOME", str(tmp_path / "home"))
    result = CliRunner().invoke(app, ["import", "cursor"])
    assert result.exit_code != 0


def test_newer_record_types_are_known_not_unknown(tmp_path, store) -> None:
    projects = tmp_path / "projects"
    f = basic_session(projects)
    newer = [
        "api-request", "api-request-blob", "api-request-shape", "api-request-route",
        "call-started", "tools-used", "cost-state", "agent-name", "permission-mode",
        "session-owner", "file-history-delta", "data-flow-records", "atis-latch", "derived-from",
    ]
    with f.open("a") as fh:
        for t in newer:
            fh.write(json.dumps({"type": t, "sessionId": SID}) + "\n")
    report = run_import(projects, store)
    assert report.unknown_types == {}
    assert len(store.turns(SID)) == 3


def test_bash_paths_ignore_code_messages_and_hosts() -> None:
    cwd = "/work/repo"
    assert bash_paths("git commit -m 'Add store\n\nRaw request/response first'", cwd) == []
    assert bash_paths("python -c 'import pathlib; pathlib.Path(\"a/b\")'", cwd) == []
    assert bash_paths("curl -s localhost:11434/v1/models", cwd) == []
    assert bash_paths("echo hi > out/log.txt", cwd) == ["/work/repo/out/log.txt"]
    assert bash_paths("cd ~ && ls", cwd) == []
    home = os.path.expanduser("~")
    assert bash_paths("ls ~/notes/todo.md", cwd) == [f"{home}/notes/todo.md"]
