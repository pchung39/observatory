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
from observatory.selection.profile import Profile, profile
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


# --- only results that still apply shape the next suggestions -----------------------------------

def _learned(obs: Path, cap: int | None = None) -> Profile:
    return profile(load_project(obs), W, cap)


def _found(prof: Profile) -> dict[str, str]:
    return {f.model: f.run_id for f in prof.findings}


BOTH = {"open-model-a": "r1", "open-model-b": "r1"}


def test_a_result_outlives_swapping_its_model_out(obs: Path) -> None:
    _run(obs)
    _edit(obs / "deployments.yaml", lambda d: d.update(deployments=[
        x for x in d["deployments"] if x["role"] == "incumbent"]))
    assert _found(_learned(obs)) == BOTH and _learned(obs).history is None


def _set(obs: Path, file: str, key: str, value: object) -> None:
    _edit(obs / file, lambda d: next(
        x for x in d["deployments"] if x["role"] == "incumbent").update({key: value}))


@pytest.mark.parametrize("change", [
    lambda o: _workload(o, lambda w: w.update(description="Reworded", traffic={
        "calls_per_day": 5})),
    lambda o: _cases(o, lambda cs: cs[0].update(tags=["renamed"])),
    lambda o: _set(o, "deployments.yaml", "name", "A nicer name"),
    lambda o: _set(o, "deployments.yaml", "price", {
        "input_per_mtok": 9, "output_per_mtok": 9, "source": "s", "as_of": "2026-12-01"}),
])
def test_changes_that_cannot_change_an_answer_keep_results(
        obs: Path, change: Callable[[Path], None]) -> None:
    _run(obs)
    change(obs)
    assert _found(_learned(obs)) == BOTH


def _dev(cases: list[dict]) -> dict:
    return next(c for c in cases if c["split"] == "dev")


@pytest.mark.parametrize(("change", "why"), [
    (lambda o: _cases(o, _new_answers), "tests"),
    (lambda o: _cases(o, _drop_first), "tests"),
    (lambda o: _cases(o, lambda cs: _dev(cs).update(critical=not _dev(cs).get("critical"))),
     "tests"),
    (lambda o: _cases(o, lambda cs: _dev(cs)["input"].update(question="Another one?")), "tests"),
    (lambda o: [f.write_text(f.read_text() + "more\n")
                for f in (o.parent / "logs").glob("*.log")], "tests"),
    (lambda o: _workload(o, lambda w: w["request"].update(system="Be brief.")), "prompt"),
    (lambda o: _workload(o, lambda w: w["request"].update(settings={"temperature": 1})), "prompt"),
    (lambda o: _workload(o, lambda w: w.update(parsing={"code_fence": True})), "prompt"),
    (lambda o: _set(o, "deployments.yaml", "model", "another-model"), "current model"),
    (_forget_tests, "kept a copy"),
])
def test_results_stop_counting_when_what_they_tested_changed(
        obs: Path, change: Callable[[Path], object], why: str) -> None:
    _run(obs)
    change(obs)
    p = _learned(obs)
    assert p.findings == [] and why in (p.history or "")


def test_results_under_another_answer_limit_do_not_count(obs: Path) -> None:
    _run(obs)  # at 512 tokens
    assert _found(_learned(obs, 512)) == BOTH
    p = _learned(obs, 4096)
    assert p.findings == [] and "answer limit" in p.history


def test_a_run_that_did_not_finish_never_replaces_one_that_did(obs: Path) -> None:
    _run(obs)
    _run(obs, "r2")
    db = sqlite3.connect(obs / "runs" / "observatory.db")
    with db:
        db.execute("UPDATE run SET data = json_set(data, '$.status', 'interrupted') "
                   "WHERE id = 'r2'")
        db.execute("DELETE FROM trial WHERE run_id = 'r2' AND case_id != "
                   "(SELECT min(case_id) FROM trial)")
    db.close()
    p = _learned(obs)
    assert _found(p) == BOTH and "didn't finish" in p.history


def test_what_the_current_model_costs_is_still_known_after_an_edit(obs: Path) -> None:
    _run(obs)
    cost = _learned(obs).incumbent_cost_per_call
    _cases(obs, _new_answers)
    p = _learned(obs)
    assert p.incumbent_cost_source == "measured" and p.incumbent_cost_per_call == cost


def test_the_newest_run_that_applies_leaves_nothing_to_explain(obs: Path) -> None:
    _run(obs)
    _cases(obs, _new_answers)
    _run(obs, "r2")
    p = _learned(obs)
    assert set(_found(p).values()) == {"r2"} and p.history is None


# --- a missed critical test ---------------------------------------------------------------------

def test_the_profile_and_the_assessment_name_the_same_critical_misses(obs: Path) -> None:
    _run(obs)
    seen = {m["id"]: m.get("critical", []) for m in assess(load_project(obs), "r1")["models"]}
    found = {f.deployment_id: f.critical_failures for f in _learned(obs).findings}
    assert found == {d: seen[d] for d in found}
    assert any(found.values())


# --- holdout tests never shape the suggestions --------------------------------------------------

def _holdout(cases: list[dict]) -> list[dict]:
    return [c for c in cases if c["split"] == "holdout"]


@pytest.mark.parametrize("change", [
    lambda cs: _holdout(cs)[0]["input"].update(question="long " * 100_000),
    lambda cs: [c["expect"].append({"type": "json_object"}) for c in _holdout(cs)],
    lambda cs: [c["expect"].append({"type": "json_schema", "schema": {"type": "object"}})
                for c in _holdout(cs)],
])
def test_a_holdout_test_changes_nothing_the_picker_sees(
        obs: Path, change: Callable[[list[dict]], object]) -> None:
    def plain(cs: list[dict]) -> None:  # so that only a holdout test could ask for JSON
        for c in cs:
            c["expect"] = [e for e in c["expect"] if not e["type"].startswith("json")]

    _cases(obs, plain)
    _workload(obs, lambda w: w.setdefault("required", {}).update(json_output=False))
    _run(obs)
    before = _learned(obs)
    _cases(obs, change)
    assert _learned(obs) == before
