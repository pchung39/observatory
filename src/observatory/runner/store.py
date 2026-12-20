"""SQLite store for runs and trials. Raw files live beside it, written first."""

import json
import sqlite3
from pathlib import Path

from observatory.contracts import Run, Trial

_SCHEMA = """
CREATE TABLE IF NOT EXISTS run (
    id TEXT PRIMARY KEY,
    data TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS trial (
    run_id TEXT NOT NULL REFERENCES run(id),
    case_id TEXT NOT NULL,
    deployment_id TEXT NOT NULL,
    intervention TEXT NOT NULL,
    repetition INTEGER NOT NULL,
    attempt INTEGER NOT NULL,
    status TEXT NOT NULL,
    data TEXT NOT NULL,
    UNIQUE (run_id, case_id, deployment_id, intervention, repetition, attempt)
);
"""


class Store:
    def __init__(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        self.path = path
        self._db = sqlite3.connect(path)
        self._db.executescript(_SCHEMA)

    def close(self) -> None:
        self._db.close()

    def add_run(self, run: Run) -> None:
        try:
            with self._db:
                self._db.execute("INSERT INTO run (id, data) VALUES (?, ?)",
                                 (run.id, run.model_dump_json()))
        except sqlite3.IntegrityError as e:
            raise ValueError(f"run {run.id} already exists") from e

    def update_run(self, run: Run) -> None:
        with self._db:
            self._db.execute("UPDATE run SET data = ? WHERE id = ?",
                             (run.model_dump_json(), run.id))

    def get_run(self, run_id: str) -> Run:
        row = self._db.execute("SELECT data FROM run WHERE id = ?", (run_id,)).fetchone()
        if row is None:
            raise KeyError(f"no run {run_id}")
        return Run.model_validate_json(row[0])

    def list_runs(self) -> list[Run]:
        rows = self._db.execute("SELECT data FROM run ORDER BY rowid").fetchall()
        return [Run.model_validate_json(r[0]) for r in rows]

    def add_trial(self, t: Trial) -> None:
        with self._db:
            self._db.execute(
                "INSERT INTO trial (run_id, case_id, deployment_id, intervention, repetition,"
                " attempt, status, data) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (t.run_id, t.case_id, t.deployment_id, t.intervention, t.repetition, t.attempt,
                 t.status, t.model_dump_json()),
            )

    def trials(self, run_id: str) -> list[Trial]:
        rows = self._db.execute("SELECT data FROM trial WHERE run_id = ? ORDER BY rowid",
                                (run_id,)).fetchall()
        return [Trial.model_validate(json.loads(r[0])) for r in rows]
