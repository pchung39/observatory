"""An assessment describes the models a run really tested, whatever the project says today."""

import shutil
import sqlite3
from pathlib import Path

import pytest
import yaml

from observatory.contracts import Run, load_project
from observatory.runner.run import run_workload
from observatory.web import workspace as ws
from observatory.web.assess import assess

EXAMPLE = Path(__file__).parents[1] / "examples" / "support-logs"


@pytest.fixture
def obs(tmp_path: Path) -> Path:
    dest = tmp_path / "app"
    shutil.copytree(EXAMPLE, dest, ignore=shutil.ignore_patterns("runs"))
    return dest / ".observatory"


def _edit(obs: Path, change) -> None:
    path = obs / "deployments.yaml"
    data = yaml.safe_load(path.read_text())
    data["deployments"] = change(data["deployments"])
    path.write_text(yaml.safe_dump(data, sort_keys=False))


def _swap_models(deployments: list[dict]) -> list[dict]:
    """A new current model under the same id, and a different open model."""
    inc = next(d for d in deployments if d["role"] == "incumbent")
    other = next(d for d in deployments if d["role"] == "candidate")
    return [inc | {"name": "Another Model", "model": "org/another"},
            other | {"id": "brand-new", "name": "Brand New", "model": "org/brand-new"}]


def _forget_models(obs: Path, rid: str) -> None:
    """Make the run look like one saved before runs kept their models."""
    db = sqlite3.connect(obs / "runs" / "observatory.db")
    run = Run.model_validate_json(
        db.execute("SELECT data FROM run WHERE id = ?", (rid,)).fetchone()[0])
    db.execute("UPDATE run SET data = ? WHERE id = ?",
               (run.model_dump_json(exclude={"deployments"}), rid))
    db.commit()
    db.close()


def test_an_assessment_does_not_change_when_other_models_are_chosen(obs: Path) -> None:
    rid = run_workload(load_project(obs), "deployment-lookup")
    before = assess(load_project(obs), rid)
    _edit(obs, _swap_models)
    assert assess(load_project(obs), rid) == before


def test_the_run_page_names_the_models_the_run_used(obs: Path) -> None:
    rid = run_workload(load_project(obs), "deployment-lookup")
    before = ws.run_status(obs.parent, rid)["names"]
    _edit(obs, _swap_models)
    assert ws.run_status(obs.parent, rid)["names"] == before
    assert "Another Model" not in before.values()


def test_an_older_run_takes_its_model_names_from_its_plan(obs: Path) -> None:
    p = load_project(obs)
    rid = run_workload(p, "deployment-lookup")
    models = {d.id: d.model.split("/")[-1] for d in p.deployments}
    _forget_models(obs, rid)
    _edit(obs, _swap_models)
    a = assess(load_project(obs), rid)
    assert {m["id"]: m["name"] for m in a["models"]} == models
    assert [m["id"] for m in a["models"] if m["current"]] == [p.incumbent.id]


def test_an_older_run_keeps_full_names_when_its_models_have_not_changed(obs: Path) -> None:
    rid = run_workload(load_project(obs), "deployment-lookup")
    before = assess(load_project(obs), rid)
    _forget_models(obs, rid)
    assert assess(load_project(obs), rid) == before


def test_a_run_saves_the_name_of_a_key_never_its_value(
        obs: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SOME_KEY", "secret-value")
    _edit(obs, lambda ds: [d | {"api_key_env": "SOME_KEY"} for d in ds])
    run_workload(load_project(obs), "deployment-lookup")
    assert b"secret-value" not in (obs / "runs" / "observatory.db").read_bytes()
