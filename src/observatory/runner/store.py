"""SQLite store for runs and trials. Raw files live beside it, written first."""

import json
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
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
        self._db = sqlite3.connect(path, isolation_level=None)  # transactions are explicit
        self._db.executescript(_SCHEMA)

    @contextmanager
    def _tx(self) -> Iterator[None]:
        """One write transaction that takes the database lock up front."""
        self._db.execute("BEGIN IMMEDIATE")
        try:
            yield
        except BaseException:
            self._db.execute("ROLLBACK")
            raise
        self._db.execute("COMMIT")

    def close(self) -> None:
        self._db.close()

    def add_run(self, run: Run) -> None:
        try:
            with self._tx():
                self._db.execute("INSERT INTO run (id, data) VALUES (?, ?)",
                                 (run.id, run.model_dump_json()))
        except sqlite3.IntegrityError as e:
            raise ValueError(f"run {run.id} already exists") from e

    def update_run(self, run: Run) -> None:
        with self._tx():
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

    def _insert(self, t: Trial) -> None:
        self._db.execute(
            "INSERT INTO trial (run_id, case_id, deployment_id, intervention, repetition,"
            " attempt, status, data) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (t.run_id, t.case_id, t.deployment_id, t.intervention, t.repetition, t.attempt,
             t.status, t.model_dump_json()),
        )

    def add_trial(self, t: Trial) -> None:
        with self._tx():
            self._insert(t)

    def _spent(self, run_id: str) -> float:
        total = 0.0
        for status, data in self._db.execute(
                "SELECT status, data FROM trial WHERE run_id = ?", (run_id,)):
            t = json.loads(data)
            held = t.get("reserved_usd") if status == "sent" else t.get("charged_usd")
            total += held or 0.0
        return total

    def spent(self, run_id: str) -> float:
        """Settled charges plus open reservations."""
        return self._spent(run_id)

    def reserve(self, t: Trial, budget_usd: float | None) -> bool:
        """Record a trial as sent, holding its reservation, if the budget allows it."""
        with self._tx():
            if budget_usd is not None and \
                    self._spent(t.run_id) + (t.reserved_usd or 0.0) > budget_usd:
                return False
            self._insert(t)
        return True

    def finish_trial(self, t: Trial) -> None:
        """Replace a sent trial's row with its result."""
        with self._tx():
            cur = self._db.execute(
                "UPDATE trial SET status = ?, data = ? WHERE run_id = ? AND case_id = ? AND"
                " deployment_id = ? AND intervention = ? AND repetition = ? AND attempt = ?",
                (t.status, t.model_dump_json(), t.run_id, t.case_id, t.deployment_id,
                 t.intervention, t.repetition, t.attempt),
            )
            if cur.rowcount != 1:
                raise KeyError(f"no sent trial {t.key} attempt {t.attempt} to finish")

    def trials(self, run_id: str) -> list[Trial]:
        rows = self._db.execute("SELECT data FROM trial WHERE run_id = ? ORDER BY rowid",
                                (run_id,)).fetchall()
        return [Trial.model_validate(json.loads(r[0])) for r in rows]
