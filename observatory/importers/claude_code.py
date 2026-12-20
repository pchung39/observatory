"""Import Claude Code's local session transcripts (~/.claude/projects/**.jsonl).

The transcript format is not a stable contract, so everything that depends on
it lives here, behind IMPORTER_VERSION. What this version relies on:

- One JSON entry per line. `type` is user | assistant | (bookkeeping types).
- One API call can span several assistant entries sharing a `requestId`
  (thinking, text and tool_use blocks arrive as separate entries). Usage is
  repeated on each, so it is taken once per requestId.
- Subagents write to <session>/subagents/agent-*.jsonl with the parent's
  `sessionId`, `isSidechain: true` and an `agentId`.
- model "<synthetic>" marks locally generated messages, not API calls.

What transcripts lack: the system prompt, tool definitions and the exact
request body. So imported turns are never replayable; they feed the workload
report. Repo state can only be matched approximately (branch + timestamp).

Unknown entry types and unparseable lines are counted and reported, never
guessed at.
"""

from __future__ import annotations

import json
import os
import re
import shlex
import subprocess
from collections import Counter, defaultdict
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from observatory.capture import (
    CapturedSession,
    CapturedTurn,
    CaptureStore,
    PathOp,
    PathTouch,
    RepoState,
)

IMPORTER_VERSION = "2"  # 2: stricter Bash path extraction
SOURCE = "import:claude-code"

KNOWN_TYPES = frozenset(
    {
        "user",
        "assistant",
        "attachment",
        "ai-title",
        "custom-title",
        "queue-operation",
        "last-prompt",
        "mode",
        "summary",
        "system",
        "file-history-snapshot",
        "progress",
        # Newer Claude Code bookkeeping. The api-request* records describe the
        # exact request, but can't yet be rebuilt reliably; see
        # docs/decisions/0001-imported-turns-not-replayable.md.
        "api-request",
        "api-request-blob",
        "api-request-shape",
        "api-request-route",
        "call-started",
        "tools-used",
        "cost-state",
        "agent-name",
        "permission-mode",
        "session-owner",
        "file-history-delta",
        "data-flow-records",
        "atis-latch",
        "derived-from",
    }
)

# Tool name -> (input key holding a path, operation).
FILE_TOOLS: dict[str, tuple[str, PathOp]] = {
    "Read": ("file_path", "read"),
    "Edit": ("file_path", "edit"),
    "MultiEdit": ("file_path", "edit"),
    "Write": ("file_path", "write"),
    "NotebookEdit": ("notebook_path", "edit"),
    "Grep": ("path", "search"),
    "Glob": ("path", "search"),
}

RepoResolver = Callable[[str | None, str | None, str | None], tuple[RepoState, str | None]]


@dataclass
class BadLine:
    file: str
    line: int
    reason: str


@dataclass
class ImportReport:
    files: int = 0
    sessions: int = 0
    turns: int = 0
    sidechain_turns: int = 0
    synthetic_skipped: int = 0
    no_request_id: int = 0
    too_old: int = 0
    bad_lines: list[BadLine] = field(default_factory=list)
    unknown_types: dict[str, int] = field(default_factory=dict)


def default_projects_dir() -> Path:
    return Path.home() / ".claude" / "projects"


def parse_since(text: str) -> timedelta:
    """'14d', '12h', '2w' -> timedelta."""
    m = re.fullmatch(r"\s*(\d+)\s*([hdw])\s*", text)
    if not m:
        raise ValueError(f"expected a duration like 14d, 12h or 2w, got {text!r}")
    n, unit = int(m.group(1)), m.group(2)
    return {"h": timedelta(hours=n), "d": timedelta(days=n), "w": timedelta(weeks=n)}[unit]


def iso(dt: datetime) -> str:
    return dt.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%S.000Z")


# --- paths ------------------------------------------------------------------

_FILE_LIKE = re.compile(r"^[\w./-]+\.[A-Za-z][A-Za-z0-9]{0,5}$")
# Only plain path characters: no spaces, quotes, parens, colons or shell syntax.
# This drops code passed to `python -c`, commit messages and host:port URLs.
_PATH_TOKEN = re.compile(r"^(~/|\.{1,2}/|/)?[\w.@+-]+(/[\w.@+-]+)*/?$")


def _absolute(path: str, cwd: str | None) -> str:
    path = os.path.expanduser(path)
    if not os.path.isabs(path) and cwd:
        path = os.path.join(cwd, path)
    return os.path.normpath(path)


def bash_paths(command: str, cwd: str | None) -> list[str]:
    """Paths a shell command plausibly names. Conservative: misses beat guesses."""
    try:
        tokens = shlex.split(command)
    except ValueError:
        return []
    out: list[str] = []
    for tok in tokens:
        if tok.startswith("-") or not _PATH_TOKEN.match(tok):
            continue
        if "/" in tok or _FILE_LIKE.match(tok):
            p = _absolute(tok, cwd)
            if p not in out:
                out.append(p)
    return out


def paths_from_calls(calls: list[dict[str, Any]], cwd: str | None) -> list[PathTouch]:
    out: list[PathTouch] = []
    for call in calls:
        name, args = call["name"], call.get("arguments") or {}
        found: list[PathTouch] = []
        if name in FILE_TOOLS:
            key, op = FILE_TOOLS[name]
            if isinstance(args.get(key), str):
                found.append(PathTouch(_absolute(args[key], cwd), op))
        elif name == "Bash" and isinstance(args.get("command"), str):
            found = [PathTouch(p, "bash") for p in bash_paths(args["command"], cwd)]
        for touch in found:
            if touch not in out:
                out.append(touch)
    return out


# --- repo state ---------------------------------------------------------------


def git_repo_state(
    cwd: str | None, branch: str | None, at: str | None
) -> tuple[RepoState, str | None]:
    """The last commit on `branch` before `at`. Always approximate: uncommitted
    changes at session start are unknowable from a transcript."""
    if not cwd or not at or not os.path.isdir(cwd):
        return ("unknown", None)
    try:
        result = subprocess.run(
            ["git", "-C", cwd, "rev-list", "-1", f"--before={at}", branch or "HEAD", "--"],
            capture_output=True,
            text=True,
            timeout=10,
        )
    except (OSError, subprocess.TimeoutExpired):
        return ("unknown", None)
    commit = result.stdout.strip()
    if result.returncode != 0 or not commit:
        return ("unknown", None)
    return ("approximate", commit)


# --- parsing ------------------------------------------------------------------


@dataclass
class _Call:
    request_id: str
    thread: str
    is_sidechain: bool
    started_at: str
    model: str | None
    usage: dict[str, Any] | None
    calls: list[dict[str, Any]] = field(default_factory=list)
    has_text: bool = False
    stop_reason: str | None = None
    order: int = 0


@dataclass
class _Session:
    session_id: str
    timestamps: list[str] = field(default_factory=list)
    cwd: str | None = None
    git_branch: str | None = None
    first_prompt: str | None = None
    calls: dict[str, _Call] = field(default_factory=dict)


def _prompt_text(entry: dict[str, Any]) -> str | None:
    if any(entry.get(k) for k in ("isMeta", "isCompactSummary", "isVisibleInTranscriptOnly")):
        return None
    content = (entry.get("message") or {}).get("content")
    if isinstance(content, str):
        text = content
    elif isinstance(content, list):
        if any(isinstance(b, dict) and b.get("type") == "tool_result" for b in content):
            return None
        text = "\n".join(
            b.get("text", "") for b in content if isinstance(b, dict) and b.get("type") == "text"
        )
    else:
        return None
    text = text.strip()
    if not text or text.startswith("<"):
        return None
    return text


def _read_file(
    path: Path,
    rel: str,
    fallback_sid: str,
    sessions: dict[str, _Session],
    report: ImportReport,
    unknown: Counter[str],
    counter: list[int],
) -> None:
    with path.open(encoding="utf-8", errors="replace") as fh:
        for lineno, line in enumerate(fh, start=1):
            if not line.strip():
                continue
            try:
                entry = json.loads(line)
            except json.JSONDecodeError as e:
                report.bad_lines.append(BadLine(rel, lineno, f"invalid JSON: {e.msg}"))
                continue
            if not isinstance(entry, dict):
                report.bad_lines.append(BadLine(rel, lineno, "not a JSON object"))
                continue
            etype = entry.get("type")
            if etype not in KNOWN_TYPES:
                unknown[str(etype)] += 1
                continue
            sid = entry.get("sessionId") or fallback_sid
            s = sessions.setdefault(sid, _Session(sid))
            if isinstance(entry.get("timestamp"), str):
                s.timestamps.append(entry["timestamp"])
            sidechain = bool(entry.get("isSidechain"))
            if not sidechain:
                s.cwd = s.cwd or entry.get("cwd")
                s.git_branch = s.git_branch or entry.get("gitBranch")
            if etype == "user" and not sidechain and s.first_prompt is None:
                s.first_prompt = _prompt_text(entry)
            elif etype == "assistant":
                _add_assistant(entry, s, sidechain, report, counter)


def _add_assistant(
    entry: dict[str, Any], s: _Session, sidechain: bool, report: ImportReport, counter: list[int]
) -> None:
    msg = entry.get("message") or {}
    if msg.get("model") == "<synthetic>":
        report.synthetic_skipped += 1
        return
    req = entry.get("requestId")
    if not req:
        report.no_request_id += 1
        return
    call = s.calls.get(req)
    if call is None:
        counter[0] += 1
        call = _Call(
            request_id=req,
            thread=str(entry.get("agentId") or "sidechain") if sidechain else "main",
            is_sidechain=sidechain,
            started_at=entry.get("timestamp") or "",
            model=msg.get("model"),
            usage=msg.get("usage"),
            order=counter[0],
        )
        s.calls[req] = call
    for block in msg.get("content") or []:
        if not isinstance(block, dict):
            continue
        if block.get("type") == "tool_use":
            call.calls.append({"name": block.get("name"), "arguments": block.get("input") or {}})
        elif block.get("type") == "text" and str(block.get("text", "")).strip():
            call.has_text = True
    if msg.get("stop_reason"):
        call.stop_reason = msg["stop_reason"]


def _to_turns(s: _Session) -> list[CapturedTurn]:
    by_thread: dict[str, list[_Call]] = defaultdict(list)
    for c in s.calls.values():
        by_thread[c.thread].append(c)
    turns: list[CapturedTurn] = []
    for thread in sorted(by_thread, key=lambda t: (t != "main", t)):
        for idx, c in enumerate(sorted(by_thread[thread], key=lambda c: (c.started_at, c.order))):
            kind = "tool_call" if c.calls else "text" if c.has_text else "stop"
            turns.append(
                CapturedTurn(
                    turn_id=f"{s.session_id}:{c.request_id}",
                    session_id=s.session_id,
                    index=idx,
                    started_at=c.started_at or None,
                    model=c.model,
                    action={"type": kind, "calls": c.calls, "stop_reason": c.stop_reason},
                    usage=c.usage,
                    paths_touched=paths_from_calls(c.calls, s.cwd),
                    replayable=False,
                    is_sidechain=c.is_sidechain,
                )
            )
    return turns


def import_claude_code(
    store: CaptureStore,
    projects_dir: Path | None = None,
    since: timedelta | None = None,
    now: datetime | None = None,
    repo_resolver: RepoResolver = git_repo_state,
) -> ImportReport:
    projects_dir = projects_dir or default_projects_dir()
    if not projects_dir.is_dir():
        raise FileNotFoundError(f"no Claude Code projects folder at {projects_dir}")
    cutoff = iso((now or datetime.now(UTC)) - since) if since else None

    report = ImportReport()
    unknown: Counter[str] = Counter()
    sessions: dict[str, _Session] = {}
    counter = [0]
    for path in sorted(projects_dir.rglob("*.jsonl")):
        rel = str(path.relative_to(projects_dir))
        # <project>/<sid>.jsonl, or <project>/<sid>/subagents/agent-*.jsonl
        fallback = path.parent.parent.name if path.parent.name == "subagents" else path.stem
        report.files += 1
        _read_file(path, rel, fallback, sessions, report, unknown, counter)
    report.unknown_types = dict(unknown)

    for s in sessions.values():
        if not s.calls:
            continue
        started = min(s.timestamps) if s.timestamps else None
        if cutoff and (started is None or started < cutoff):
            report.too_old += 1
            continue
        state, commit = repo_resolver(s.cwd, s.git_branch, started)
        session = CapturedSession(
            session_id=s.session_id,
            source=SOURCE,
            importer_version=IMPORTER_VERSION,
            started_at=started,
            ended_at=max(s.timestamps) if s.timestamps else None,
            cwd=s.cwd,
            git_branch=s.git_branch,
            repo_state=state,
            repo_commit=commit,
            first_prompt=s.first_prompt,
        )
        turns = _to_turns(s)
        store.save_session(session, turns)
        report.sessions += 1
        report.turns += len(turns)
        report.sidechain_turns += sum(t.is_sidechain for t in turns)
    return report
