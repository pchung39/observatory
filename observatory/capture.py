"""Capture store: the developer's real work, kept locally.

Sessions and turns from imports and from the recording proxy live in
~/.observatory/captures/ (or $OBSERVATORY_HOME/captures). The directory is
owner-only (0700), and the database and every raw file are 0600.

The store keeps facts only: what was sent, what came back, which files were
touched. Classifications (task type, length bucket, code area) are computed
later by workload.py, so they can change without re-importing.

Exact request and response bodies are kept byte-for-byte, because turn replay
depends on them. Headers are a different matter: they reach disk only through
sanitize_headers(), which drops auth, key and cookie headers.
"""

from __future__ import annotations

import json
import os
import sqlite3
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal

RepoState = Literal["exact", "approximate", "unknown"]
PathOp = Literal["read", "edit", "write", "search", "bash"]

DIR_MODE = 0o700
FILE_MODE = 0o600

# Lower-cased header names that are never written to disk.
SECRET_HEADERS = frozenset(
    {
        "authorization",
        "proxy-authorization",
        "x-api-key",
        "api-key",
        "cookie",
        "set-cookie",
    }
)

SCHEMA = """
create table if not exists capture_session (
    session_id        text primary key,
    source            text not null,     -- proxy | import:claude-code
    importer_version  text,              -- null for proxy captures
    started_at        text,
    ended_at          text,
    cwd               text,
    git_branch        text,
    repo_state        text not null,     -- exact | approximate | unknown
    repo_commit       text,
    repo_diff_path    text,              -- relative to the capture root
    first_prompt      text
);
create table if not exists capture_turn (
    turn_id        text primary key,
    session_id     text not null references capture_session(session_id),
    idx            integer not null,     -- turn depth within the session
    started_at     text,
    model          text,
    request_path   text,                 -- exact body; null when not captured
    response_path  text,
    action         text,                 -- JSON: tool_call / text / stop
    usage          text,                 -- JSON, as reported
    timings        text,                 -- JSON, client timings of the original call
    paths_touched  text not null,        -- JSON list of {path, op}
    replayable     integer not null,     -- 1 = exact request body available
    is_sidechain   integer not null      -- 1 = subagent call
);
create index if not exists capture_turn_session on capture_turn(session_id, idx);
"""


def observatory_home() -> Path:
    env = os.environ.get("OBSERVATORY_HOME")
    return Path(env).expanduser() if env else Path.home() / ".observatory"


def capture_root() -> Path:
    return observatory_home() / "captures"


def sanitize_headers(headers: dict[str, str]) -> dict[str, str]:
    """Return headers safe to store: auth, key and cookie headers removed."""
    return {k: v for k, v in headers.items() if k.lower() not in SECRET_HEADERS}


@dataclass(frozen=True)
class PathTouch:
    path: str
    op: PathOp


@dataclass
class CapturedSession:
    session_id: str
    source: str
    repo_state: RepoState
    importer_version: str | None = None
    started_at: str | None = None
    ended_at: str | None = None
    cwd: str | None = None
    git_branch: str | None = None
    repo_commit: str | None = None
    repo_diff_path: str | None = None
    first_prompt: str | None = None


@dataclass
class CapturedTurn:
    turn_id: str
    session_id: str
    index: int
    replayable: bool
    is_sidechain: bool = False
    started_at: str | None = None
    model: str | None = None
    request_path: str | None = None
    response_path: str | None = None
    action: dict[str, Any] | None = None
    usage: dict[str, Any] | None = None
    timings: dict[str, Any] | None = None
    paths_touched: list[PathTouch] = field(default_factory=list)


def _make_private_dir(path: Path) -> None:
    path.mkdir(parents=True, exist_ok=True)
    os.chmod(path, DIR_MODE)


def _dump(value: Any) -> str | None:
    return None if value is None else json.dumps(value, sort_keys=True)


def _load(text: str | None) -> Any:
    return None if text is None else json.loads(text)


class CaptureStore:
    def __init__(self, root: Path | None = None) -> None:
        self.root = root or capture_root()
        _make_private_dir(self.root)
        self.db_path = self.root / "captures.db"
        if not self.db_path.exists():
            os.close(os.open(self.db_path, os.O_CREAT | os.O_WRONLY, FILE_MODE))
        os.chmod(self.db_path, FILE_MODE)
        self.db = sqlite3.connect(self.db_path)
        self.db.executescript(SCHEMA)

    def close(self) -> None:
        self.db.close()

    # --- raw files ---------------------------------------------------------

    def write_blob(self, rel_path: str, data: bytes) -> Path:
        """Write exact bytes under the store, owner-only. Returns the full path."""
        target = (self.root / "raw" / rel_path).resolve()
        raw_root = (self.root / "raw").resolve()
        if not target.is_relative_to(raw_root):
            raise ValueError(f"blob path escapes the capture store: {rel_path}")
        _make_private_dir(raw_root)
        for parent in reversed(target.relative_to(raw_root).parents):
            _make_private_dir(raw_root / parent)
        fd = os.open(target, os.O_CREAT | os.O_WRONLY | os.O_TRUNC, FILE_MODE)
        with os.fdopen(fd, "wb") as f:
            f.write(data)
        os.chmod(target, FILE_MODE)
        return target

    # --- sessions and turns ------------------------------------------------

    def save_session(self, session: CapturedSession, turns: list[CapturedTurn]) -> None:
        """Insert or replace a session and all its turns, in one transaction."""
        with self.db:
            self.db.execute("delete from capture_turn where session_id = ?", (session.session_id,))
            self.db.execute(
                """insert or replace into capture_session (
                    session_id, source, importer_version, started_at, ended_at, cwd,
                    git_branch, repo_state, repo_commit, repo_diff_path, first_prompt
                ) values (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    session.session_id,
                    session.source,
                    session.importer_version,
                    session.started_at,
                    session.ended_at,
                    session.cwd,
                    session.git_branch,
                    session.repo_state,
                    session.repo_commit,
                    session.repo_diff_path,
                    session.first_prompt,
                ),
            )
            self.db.executemany(
                """insert into capture_turn (
                    turn_id, session_id, idx, started_at, model, request_path,
                    response_path, action, usage, timings, paths_touched,
                    replayable, is_sidechain
                ) values (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                [
                    (
                        t.turn_id,
                        session.session_id,
                        t.index,
                        t.started_at,
                        t.model,
                        t.request_path,
                        t.response_path,
                        _dump(t.action),
                        _dump(t.usage),
                        _dump(t.timings),
                        json.dumps([{"path": p.path, "op": p.op} for p in t.paths_touched]),
                        int(t.replayable),
                        int(t.is_sidechain),
                    )
                    for t in turns
                ],
            )

    def get_session(self, session_id: str) -> CapturedSession | None:
        row = self.db.execute(
            """select session_id, source, importer_version, started_at, ended_at, cwd,
                      git_branch, repo_state, repo_commit, repo_diff_path, first_prompt
               from capture_session where session_id = ?""",
            (session_id,),
        ).fetchone()
        return None if row is None else _session_from_row(row)

    def list_sessions(self, since: str | None = None) -> list[CapturedSession]:
        """Sessions ordered by start time. `since` is an ISO timestamp (inclusive)."""
        sql = """select session_id, source, importer_version, started_at, ended_at, cwd,
                        git_branch, repo_state, repo_commit, repo_diff_path, first_prompt
                 from capture_session"""
        args: tuple[str, ...] = ()
        if since is not None:
            sql += " where started_at >= ?"
            args = (since,)
        sql += " order by started_at, session_id"
        return [_session_from_row(r) for r in self.db.execute(sql, args)]

    def turns(self, session_id: str) -> list[CapturedTurn]:
        rows = self.db.execute(
            """select turn_id, session_id, idx, started_at, model, request_path,
                      response_path, action, usage, timings, paths_touched,
                      replayable, is_sidechain
               from capture_turn where session_id = ? order by idx""",
            (session_id,),
        )
        return [
            CapturedTurn(
                turn_id=r[0],
                session_id=r[1],
                index=r[2],
                started_at=r[3],
                model=r[4],
                request_path=r[5],
                response_path=r[6],
                action=_load(r[7]),
                usage=_load(r[8]),
                timings=_load(r[9]),
                paths_touched=[PathTouch(path=p["path"], op=p["op"]) for p in json.loads(r[10])],
                replayable=bool(r[11]),
                is_sidechain=bool(r[12]),
            )
            for r in rows
        ]


def _session_from_row(r: tuple[Any, ...]) -> CapturedSession:
    return CapturedSession(
        session_id=r[0],
        source=r[1],
        importer_version=r[2],
        started_at=r[3],
        ended_at=r[4],
        cwd=r[5],
        git_branch=r[6],
        repo_state=r[7],
        repo_commit=r[8],
        repo_diff_path=r[9],
        first_prompt=r[10],
    )
