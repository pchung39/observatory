"""What an investigation found: per case fixed, broken or unchanged, and a fixed reading."""

import shutil
from pathlib import Path

import pytest

from observatory.contracts import load_project
from observatory.investigations.integrity import integrity_report
from observatory.investigations.plan import build_investigation_plan
from observatory.investigations.report import investigation_report
from observatory.runner.run import run_plan, run_workload

ROOT = Path(__file__).parent.parent


@pytest.fixture(scope="module")
def repo(tmp_path_factory) -> Path:
    dst = tmp_path_factory.mktemp("inv") / "support-logs"
    shutil.copytree(ROOT / "examples" / "support-logs", dst,
                    ignore=shutil.ignore_patterns("runs"))
    run_workload(load_project(dst / ".observatory"), "deployment-lookup", run_id="s")
    return dst


def investigate(repo: Path, test: str, dep: str, field: str | None = None):
    p = load_project(repo / ".observatory")
    plan = build_investigation_plan(p, "s", test, dep, field=field, budget_usd=None)
    rid = run_plan(p, plan, run_id=f"{test}-{dep}")
    return investigation_report(p, rid)


def test_removing_lookalikes_fixes_model_a(repo: Path) -> None:
    rep = investigate(repo, "distractor", "cand-a")
    assert (rep.version, rep.kind, rep.test, rep.deployment) == (
        "1", "investigation", "distractor", "cand-a")
    assert rep.name == "Open Model A" and rep.source_run == "s"
    (arm,) = rep.arms
    assert (arm.intervention, arm.fixed, arm.broken) == ("distractor", 3, 0)
    assert arm.baseline_passed + 3 == arm.changed_passed
    fixed = {c.case_id for c in arm.cases if c.change == "fixed"}
    assert fixed == {"checkout-lookalike", "notifications-lookalike", "search-missing"}
    assert set(arm.critical_fixed) == fixed
    c = next(c for c in arm.cases if c.case_id == "checkout-lookalike")
    assert c.what.startswith("replaced 1 record") and "expected 'dep-7f3a21'" in c.before
    assert rep.verdict == "supports"
    assert "lookalike" in rep.reading and "3 of 3" in rep.reading
    assert any("--test retrieval" in n for n in rep.next)
    assert rep.not_applicable == {}  # every dev log holds a staging record
    assert "answer key was used to find the records to replace" in rep.method
    assert rep.run.offline is True


def test_filtering_by_service_does_not_help(repo: Path) -> None:
    rep = investigate(repo, "retrieval", "cand-a", field="service")
    (arm,) = rep.arms
    assert (arm.fixed, arm.broken) == (0, 0) and arm.target_dropped == []
    assert rep.verdict == "no_effect"
    assert "did not change" in rep.reading


def test_moving_the_record_changes_nothing(repo: Path) -> None:
    rep = investigate(repo, "position", "cand-a")
    assert [a.intervention for a in rep.arms] == [
        "position:0", "position:25", "position:50", "position:75", "position:100"]
    assert all(a.fixed == a.broken == 0 for a in rep.arms)
    assert rep.verdict == "no_effect" and "placement" in rep.reading
    assert "search-missing" in rep.not_applicable


def test_schema_mode_fixes_model_b_formatting(repo: Path) -> None:
    rep = investigate(repo, "schema_mode", "cand-b")
    (arm,) = rep.arms
    assert (arm.fixed, arm.broken, arm.incomplete) == (2, 0, 2)
    assert rep.verdict == "supports"
    assert any("observatory verify --run s --finalist cand-b --variant schema_mode" in n
               for n in rep.next)


def test_input_integrity_needs_no_calls(repo: Path) -> None:
    p = load_project(repo / ".observatory")
    rep = integrity_report(p, "s", "cand-a")
    assert (rep.kind, rep.deployment) == ("input_integrity", "cand-a")
    rows = {r.case_id: r for r in rep.cases}
    assert rows["checkout-lookalike"].expected_in_prompt is True
    assert rows["search-missing"].expected_in_prompt is None  # the answer is null
    assert not any(r.hit_output_cap for r in rows.values())
    assert rep.verdict == "intact"
    assert "reached the model" in rep.reading
