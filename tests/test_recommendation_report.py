import os
import shutil
from pathlib import Path

import pytest
from rich.console import Console
from typer.testing import CliRunner

from observatory.cli import app
from observatory.contracts import load_project
from observatory.decisions.verify import Finalist, build_verify_plan
from observatory.report.recommendation import recommendation_text, render_recommendation
from observatory.runner.run import run_plan, run_workload

EXAMPLE = Path(__file__).parent.parent / "examples" / "support-logs"
cli = CliRunner()


@pytest.fixture(scope="module")
def verified(tmp_path_factory) -> tuple[Path, str]:
    dst = tmp_path_factory.mktemp("rec") / "support-logs"
    shutil.copytree(EXAMPLE, dst, ignore=shutil.ignore_patterns("runs"))
    p = load_project(dst / ".observatory")
    run_workload(p, "deployment-lookup", run_id="s")
    plan = build_verify_plan(p, "s", [Finalist(deployment_id="cand-a"),
                                      Finalist(deployment_id="cand-b")], budget_usd=None)
    run_plan(p, plan, run_id="v")
    return dst, "v"


@pytest.fixture(scope="module")
def text(verified) -> str:
    repo, rid = verified
    return recommendation_text(load_project(repo / ".observatory"), rid)


def test_the_verdict_and_its_reason_come_first(text: str) -> None:
    head = text.split("\n\n")[1]
    assert "INSUFFICIENT EVIDENCE" in head and "Open Model B" in head
    assert "Keep Frontier Model for now" in head
    assert "Leaning (advisory): Open Model B" in head
    assert "a loss of up to" in head


def test_it_shows_the_bar_it_was_judged_against(text: str) -> None:
    assert "Judged against (set before the holdout)" in text
    assert "quality ≥ 95%" in text and "loss ≤ 2 points" in text
    assert "p95 ≤ 3,000 ms" in text and "cost at least 20% lower" in text


def test_every_requirement_has_a_value_an_interval_and_a_state(text: str) -> None:
    table = text.split("Requirements")[1].split("\n\n")[0]
    assert "100% [68%, 100%]" in table and "? leans pass" in table
    assert "? leans fail" in table
    assert "✗ fails" in table and "2 failed" in table


def test_it_says_what_would_settle_it(text: str) -> None:
    assert "(now 8; a projection, not a guarantee): quality about 73" in text


def test_rejections_name_the_cases(text: str) -> None:
    rejected = text.split("Rejected")[1]
    assert "Open Model A" in rejected and "billing-lookalike, shipping-missing" in rejected
    assert "critical failures: critical failures" not in text


def test_cost_per_successful_task_is_shown_for_everyone(text: str) -> None:
    line = next(x for x in text.splitlines() if x.strip().startswith("cost per success"))
    assert line.count("$") == 3


def test_provenance_links_workload_settings_cases_grader_and_prices(text: str) -> None:
    prov = text.split("Provenance")[1]
    for part in ("workload  deployment-lookup", "plan p-", "screen run s", "8 holdout cases",
                 "billing-lookalike", "version 2", "illustrative price", "2026-12-20",
                 "settings"):
        assert part in prov, part


def test_report_command_shows_a_verify_run_as_a_recommendation(verified) -> None:
    repo, rid = verified
    r = cli.invoke(app, ["report", rid, "--project", str(repo), "--view", "plain"])
    assert r.exit_code == 0 and "INSUFFICIENT EVIDENCE" in r.output


def test_pretty_view_has_the_same_verdict(verified) -> None:
    repo, rid = verified
    console = Console(record=True, width=120, file=open(os.devnull, "w"))  # noqa: SIM115
    render_recommendation(load_project(repo / ".observatory"), rid, console)
    out = console.export_text()
    for part in ("INSUFFICIENT EVIDENCE", "Open Model B", "REQUIREMENTS", "leans pass",
                 "leaning", "MISSES", "WHAT WOULD CHANGE IT", "PROVENANCE", "per M  ·"):
        assert part in out, part


def test_misses_list_every_wrong_answer_including_the_current_models(text: str) -> None:
    misses = text.split("Misses")[1].split("\n\n")[0]
    assert "billing-lookalike" in misses and "said 'dep-b7710b', expected 'dep-b7710d'" in misses
    assert "Frontier Model" in misses and "edge-ambiguous" in misses
    assert "Open Model B: no misses" in misses


def test_provenance_is_laid_out_by_kind(text: str) -> None:
    prov = text.split("Provenance")[1]
    for label in ("run ", "workload ", "cases ", "grader ", "models"):
        assert f"\n  {label}" in prov, label
