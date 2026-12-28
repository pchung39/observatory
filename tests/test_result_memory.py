"""Saved results: a run is graded against its own tests, and only results that still apply shape
the next suggestions."""

import shutil
import sqlite3
from collections.abc import Callable
from pathlib import Path

import pytest
import yaml

from observatory.contracts import load_project
from observatory.runner.run import run_workload
from observatory.runner.store import Store
from observatory.web.assess import assess

EXAMPLE = Path(__file__).parent.parent / "examples" / "support-logs"
W = "deployment-lookup"


@pytest.fixture
def obs(tmp_path: Path) -> Path:
    shutil.copytree(EXAMPLE, tmp_path / "app", ignore=shutil.ignore_patterns("runs"))
    return tmp_path / "app" / ".observatory"


def _run(obs: Path, run_id: str = "r1", **kw: object) -> None:
    run_workload(load_project(obs), W, run_id=run_id, **kw)


def _edit(path: Path, change: Callable[[dict], None]) -> None:
    data = yaml.safe_load(path.read_text())
    change(data)
    path.write_text(yaml.safe_dump(data, sort_keys=False))


def _cases(obs: Path, change: Callable[[list[dict]], None]) -> None:
    _edit(obs / "cases" / f"{W}.yaml", lambda d: change(d["cases"]))


def _workload(obs: Path, change: Callable[[dict], None]) -> None:
    _edit(obs / "workloads.yaml", lambda d: change(next(w for w in d["workloads"]
                                                        if w["id"] == W)))


def _new_answers(cases: list[dict]) -> None:
    for c in cases:
        for e in c["expect"]:
            if e["type"] == "field_equals":
                e["value"] = "CHANGED"


def _drop_first(cases: list[dict]) -> None:
    gone = next(c for c in cases if c["split"] == "dev")
    cases.remove(gone)
    for c in cases:
        if c.get("control") == gone["id"]:
            c.pop("control"), c.pop("change", None)


def _scores(obs: Path, run_id: str = "r1") -> dict[str, tuple[int, int]]:
    return {m["id"]: (m["passed"], m["total"])
            for m in assess(load_project(obs), run_id)["models"]}


def _forget_tests(obs: Path) -> None:
    """Make every saved run look like one from before runs kept their tests."""
    db = sqlite3.connect(obs / "runs" / "observatory.db")
    with db:
        db.execute("UPDATE run SET data = json_remove(data, '$.workload', '$.cases', "
                   "'$.case_hashes')")
    db.close()


# --- a run is graded against its own tests ------------------------------------------------------

def test_a_run_keeps_the_tests_and_request_it_used(obs: Path) -> None:
    _run(obs)
    p = load_project(obs)
    store = Store(obs / "runs" / "observatory.db")
    run = store.get_run("r1")
    store.close()
    assert run.workload == p.workload(W)
    assert run.cases == [c for c in p.cases[W].cases if c.id in run.case_ids]


@pytest.mark.parametrize("change", [_new_answers, _drop_first])
def test_editing_tests_never_changes_an_old_result(
        obs: Path, change: Callable[[list[dict]], None]) -> None:
    _run(obs)
    before = _scores(obs)
    _cases(obs, change)
    assert _scores(obs) == before


def test_an_old_result_still_opens_when_its_call_is_gone(obs: Path) -> None:
    _run(obs)
    before = _scores(obs)
    _edit(obs / "workloads.yaml", lambda d: next(
        w for w in d["workloads"] if w["id"] == W).update(id="renamed"))
    (obs / "cases" / f"{W}.yaml").unlink()
    assert _scores(obs) == before


def test_a_run_that_kept_no_tests_still_opens_and_says_so(obs: Path) -> None:
    _run(obs)
    assert assess(load_project(obs), "r1")["old_tests"] is None
    _forget_tests(obs)
    _cases(obs, _drop_first)
    a = assess(load_project(obs), "r1")
    assert len(a["tests"]) == 8 and "1 test it used is gone" in a["old_tests"]
    assert "today's tests" in a["old_tests"]
