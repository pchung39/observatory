"""Verify an investigated change on the holdout: the finalist runs changed, the current model
unchanged, and the recommendation names the change."""

import json
import shutil
from pathlib import Path

import pytest
from typer.testing import CliRunner

from observatory.cli import app
from observatory.contracts import load_project
from observatory.decisions.verify import build_verify_plan
from observatory.plan import Finalist, PlanError
from observatory.runner.run import latest_attempts
from observatory.runner.store import Store

ROOT = Path(__file__).parent.parent
cli = CliRunner()


def invoke(*args: str, code: int = 0) -> str:
    r = cli.invoke(app, list(args))
    assert r.exit_code == code, r.output
    return r.output


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    dst = tmp_path / "support-logs"
    shutil.copytree(ROOT / "examples" / "support-logs", dst,
                    ignore=shutil.ignore_patterns("runs"))
    invoke("run", "--project", str(dst), "--workload", "deployment-lookup", "--run-id", "s",
           "--view", "plain")
    return dst


def investigated(repo: Path) -> None:
    invoke("investigate", "--run", "s", "--project", str(repo), "--test", "schema_mode",
           "--deployment", "cand-b", "--view", "plain")


def test_a_change_needs_its_investigation_first(repo: Path) -> None:
    p = load_project(repo / ".observatory")
    with pytest.raises(PlanError, match="observatory investigate"):
        build_verify_plan(p, "s", [Finalist(deployment_id="cand-b", variant="schema_mode")],
                          budget_usd=None)


def test_diagnostic_changes_cannot_be_verified(repo: Path) -> None:
    invoke("investigate", "--run", "s", "--project", str(repo), "--test", "distractor",
           "--deployment", "cand-a", "--view", "plain")
    p = load_project(repo / ".observatory")
    with pytest.raises(PlanError, match="diagnostic"):
        build_verify_plan(p, "s", [Finalist(deployment_id="cand-a", variant="distractor")],
                          budget_usd=None)


def test_the_finalist_runs_changed_and_the_current_model_unchanged(repo: Path) -> None:
    investigated(repo)
    p = load_project(repo / ".observatory")
    plan = build_verify_plan(p, "s", [Finalist(deployment_id="cand-b", variant="schema_mode")],
                             budget_usd=None)
    arms = {a.intervention: a for a in plan.investigation.arms}
    assert arms["none"].deployment_ids == ["incumbent"]
    assert arms["schema_mode"].deployment_ids == ["cand-b"]
    assert plan.investigation.evidence_run  # the investigation that motivated it

    data = json.loads(invoke("verify", "--run", "s", "--finalist", "cand-b", "--variant",
                             "schema_mode", "--project", str(repo), "--json"))
    assert data["variants"] == {"cand-b": "schema_mode"}
    assert "Open Model B + schema_mode" in json.dumps(data)
    store = Store(repo / ".observatory" / "runs" / "observatory.db")
    try:
        trials = list(latest_attempts(store.trials(data["run"]["id"])).values())
    finally:
        store.close()
    assert {t.deployment_id for t in trials} == {"incumbent", "cand-b"}
    assert {t.intervention for t in trials if t.deployment_id == "cand-b"} == {"schema_mode"}
    assert {t.intervention for t in trials if t.deployment_id == "incumbent"} == {"none"}
    t = next(t for t in trials if t.deployment_id == "cand-b")
    body = json.loads((repo / ".observatory" / t.raw_request_path).read_text())
    assert body["response_format"]["type"] == "json_schema"
    text = invoke("report", data["run"]["id"], "--project", str(repo), "--view", "plain")
    assert "Open Model B + schema_mode" in text
    assert "tested on dev cases in investigation run" in text


def test_variant_needs_one_finalist(repo: Path) -> None:
    investigated(repo)
    out = invoke("verify", "--run", "s", "--finalist", "cand-a", "--finalist", "cand-b",
                 "--variant", "schema_mode", "--project", str(repo), code=2)
    assert "one --finalist" in out
