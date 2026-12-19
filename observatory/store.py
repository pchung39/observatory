"""SQLite store and raw logs.

Order matters: the raw log is written first, then metrics and grades are
computed by reading that file back. So every stored number can be recomputed
from raw.
"""

from __future__ import annotations

import json
import secrets
import sqlite3
from dataclasses import asdict
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from observatory.adapters.base import Event
from observatory.cost import cost_usd
from observatory.grading import Grade, grade_answer
from observatory.timing import from_events
from observatory.trial import Bar, Price, Setup

SCHEMA = """
create table if not exists trial_run (
    run_id      text primary key,
    name        text not null,
    kind        text not null,
    bar         text not null,          -- JSON, saved with the run
    created_at  text not null,
    git_commit  text,
    baseline    text,                   -- setup id the others are compared against
    settings    text                    -- JSON, incl. the shuffle seed actually used
);
create table if not exists setup (
    run_id    text not null references trial_run(run_id),
    id        text not null,
    api       text not null,
    base_url  text not null,
    model     text not null,
    params    text,                     -- JSON
    price     text,                     -- JSON; null = cost unknown
    primary key (run_id, id)
);
create table if not exists attempt (
    id          integer primary key,
    run_id      text not null references trial_run(run_id),
    setup_id    text not null,
    case_id     text not null,
    repeat      integer not null,
    warmup      integer not null,       -- 1 = excluded from results
    status      text not null,          -- ok | error
    error       text,
    started_at  text not null,
    raw_path    text not null
);
create table if not exists metrics (
    attempt_id         integer primary key references attempt(id),
    first_byte_ms      real,
    first_content_ms   real,
    generation_ms      real,
    total_ms           real,
    prompt_tokens      integer,
    completion_tokens  integer,
    finish_reason      text,
    text               text,
    server_timing      text,          -- JSON; never added to client times
    cost_usd           real           -- null = unknown price, not free
);
create table if not exists grade (
    attempt_id        integer primary key references attempt(id),
    passed            integer not null,
    method            text not null,   -- contains | abstain | json | no_answer
    reason            text not null,
    leaked_reasoning  integer not null -- <think> found in visible content
);
"""


def now_iso() -> str:
    return datetime.now(UTC).isoformat(timespec="milliseconds")


def _safe(name: str) -> str:
    return "".join(c if c.isalnum() or c in "-_." else "_" for c in name)


def metrics_from_raw(raw_path: Path) -> dict[str, Any]:
    """Compute every stored metric from a raw log file alone."""
    raw = json.loads(raw_path.read_text())
    events = [Event(e["kind"], e["t_ns"], e["data"]) for e in raw["events"]]
    out: dict[str, Any] = {
        "first_byte_ms": None, "first_content_ms": None, "generation_ms": None,
        "total_ms": None, "prompt_tokens": None, "completion_tokens": None,
        "finish_reason": None, "text": None, "server_timing": None, "cost_usd": None,
    }
    try:
        t = from_events(events)
    except ValueError:
        pass
    else:
        out.update(first_byte_ms=t.first_byte_ms, first_content_ms=t.first_content_ms,
                   generation_ms=t.generation_ms, total_ms=t.total_ms)
    server: dict[str, Any] = {}
    usage: dict[str, Any] | None = None
    for e in events:
        if e.kind == "usage":
            usage = e.data
            out["prompt_tokens"] = e.data.get("prompt_tokens")
            out["completion_tokens"] = e.data.get("completion_tokens")
        elif e.kind == "server_timing":
            server.update(e.data)
        elif e.kind == "done":
            out["finish_reason"] = e.data.get("finish_reason")
            out["text"] = e.data.get("text")
    out["server_timing"] = json.dumps(server) if server else None
    price = Price.model_validate(raw["price"]) if raw.get("price") else None
    out["cost_usd"] = cost_usd(usage, price)
    return out


def grade_from_raw(raw_path: Path) -> Grade:
    """Grade an attempt from its raw log alone (expect and answer text are both in it)."""
    raw = json.loads(raw_path.read_text())
    text = next((e["data"].get("text") for e in raw["events"] if e["kind"] == "done"), None)
    return grade_answer(raw["expect"], text)


def _migrate(conn: sqlite3.Connection) -> None:
    """Add columns that newer code expects to a database made by older code."""
    ref = sqlite3.connect(":memory:")
    ref.executescript(SCHEMA)
    tables = [r[0] for r in ref.execute("select name from sqlite_master where type='table'")]
    for table in tables:
        have = {r[1] for r in conn.execute(f"pragma table_info({table})")}
        for _, col, typ, *_ in ref.execute(f"pragma table_info({table})"):
            if col not in have:
                conn.execute(f"alter table {table} add column {col} {typ}")
    ref.close()
    conn.commit()


def _status(events: list[Event]) -> tuple[str, str | None]:
    last = events[-1] if events else None
    if last is not None and last.kind == "done":
        return "ok", None
    if last is not None and last.kind == "error":
        return "error", str(last.data.get("message", "unknown error"))
    return "error", "attempt ended without done or error event"


class Store:
    def __init__(self, runs_root: Path, trial_name: str) -> None:
        self.dir = Path(runs_root) / _safe(trial_name)
        self.dir.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(self.dir / "observatory.db")
        self.conn.row_factory = sqlite3.Row
        self.conn.executescript(SCHEMA)
        _migrate(self.conn)

    def start_run(self, *, name: str, kind: str, bar: Bar, setups: list[Setup],
                  git_commit: str | None, baseline: str | None = None,
                  settings: dict[str, Any] | None = None) -> str:
        run_id = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ") + "-" + secrets.token_hex(3)
        with self.conn:
            self.conn.execute(
                "insert into trial_run (run_id, name, kind, bar, created_at, git_commit,"
                " baseline, settings) values (?, ?, ?, ?, ?, ?, ?, ?)",
                (run_id, name, kind, bar.model_dump_json(), now_iso(), git_commit,
                 baseline or (setups[0].id if setups else None),
                 json.dumps(settings) if settings is not None else None),
            )
            self.conn.executemany(
                "insert into setup (run_id, id, api, base_url, model, params, price)"
                " values (?, ?, ?, ?, ?, ?, ?)",
                [(run_id, s.id, s.api, s.base_url, s.model, json.dumps(s.params),
                  s.price.model_dump_json() if s.price else None) for s in setups],
            )
        return run_id

    def record_attempt(self, *, run_id: str, setup_id: str, case_id: str, repeat: int,
                       warmup: bool, events: list[Event], raw_request: dict[str, Any],
                       raw_response: str, started_at: str | None = None,
                       expect: str | None = None, price: Price | None = None) -> int:
        # 1. Raw log first.
        tag = f"warmup{repeat}" if warmup else f"r{repeat}"
        raw_dir = self.dir / "raw" / run_id
        raw_dir.mkdir(parents=True, exist_ok=True)
        raw_path = raw_dir / f"{_safe(setup_id)}__{_safe(case_id)}__{tag}.json"
        raw_path.write_text(json.dumps({
            "run_id": run_id, "setup_id": setup_id, "case_id": case_id, "repeat": repeat,
            "warmup": warmup, "expect": expect,
            "price": price.model_dump() if price else None,
            "request": raw_request, "response": raw_response,
            "events": [asdict(e) for e in events],
        }, indent=2))

        # 2. Metrics and grade from the raw file, not from memory.
        status, error = _status(events)
        m = metrics_from_raw(raw_path)
        g = grade_from_raw(raw_path) if expect is not None else None
        with self.conn:
            cur = self.conn.execute(
                "insert into attempt (run_id, setup_id, case_id, repeat, warmup, status, error,"
                " started_at, raw_path) values (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (run_id, setup_id, case_id, repeat, int(warmup), status, error,
                 started_at or now_iso(), str(raw_path)),
            )
            attempt_id = cur.lastrowid
            assert attempt_id is not None
            cols = ["attempt_id", *m]
            self.conn.execute(
                f"insert into metrics ({', '.join(cols)}) values ({', '.join('?' * len(cols))})",
                (attempt_id, *m.values()),
            )
            if g is not None:
                self.conn.execute(
                    "insert into grade (attempt_id, passed, method, reason, leaked_reasoning)"
                    " values (?, ?, ?, ?, ?)",
                    (attempt_id, int(g.passed), g.method, g.reason, int(g.leaked_reasoning)),
                )
        return attempt_id
