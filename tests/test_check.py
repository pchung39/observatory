"""observatory check: are the project files valid, and is the workload ready to screen or
verify? (M6.4)"""

import json
import shutil
from pathlib import Path

import pytest
from projects import drafts
from typer.testing import CliRunner

from observatory.check import check
from observatory.cli import app

SUPPORT = Path(__file__).parent.parent / "examples" / "support-logs"
cli = CliRunner()


@pytest.fixture
def support(tmp_path: Path) -> Path:
    repo = tmp_path / "support"
    for part in ("app", "logs", ".observatory"):
        shutil.copytree(SUPPORT / part, repo / part, ignore=shutil.ignore_patterns("runs"))
    return repo


@pytest.fixture
def draft(tmp_path: Path) -> Path:
    return drafts.make(tmp_path / "app")


def item(w, name: str):  # noqa: ANN001, ANN201
    return next(i for i in w.items if i.name == name)


def test_the_example_is_ready_to_screen_and_verify(support: Path) -> None:
    c = check(support)
    assert c.valid and c.errors == []
    [w] = c.workloads
    assert (w.workload, w.screen_ready, w.verify_ready) == ("deployment-lookup", True, True)
    assert item(w, "confirmed dev cases").detail.startswith("9 confirmed")
    groups = item(w, "holdout groups")
    assert groups.state == "ok" and "5 unseen" in groups.detail
    crit = item(w, "critical-failure bound")
    assert crit.state == "warn" and "59" in crit.detail and "8" in crit.detail
    assert any(n.startswith("observatory plan --workload deployment-lookup --split dev")
               for n in w.next)


def test_drafts_are_not_ready_and_the_next_steps_say_why(draft: Path) -> None:
    [w] = check(draft).workloads
    assert not w.screen_ready and not w.verify_ready
    assert item(w, "confirmed dev cases").state == "missing"
    assert item(w, "candidates").state == "missing"
    assert item(w, "acceptance").state == "missing"
    assert w.next[0] == ("observatory cases confirm receipts cafe taxi hotel  "
                         "(the developer runs this)")
    assert "observatory candidates --workload receipts" in w.next
    assert any("generated" in i.detail for i in w.items if i.state == "warn")


def test_a_missing_file_input_blocks_the_screen(draft: Path) -> None:
    path = draft / ".observatory" / "cases" / "receipts.yaml"
    path.write_text(path.read_text().replace(
        'input: {text: "BLUE DOOR CAFE  TOTAL USD 18.40"}',
        "files: {text: samples/missing.txt}\n    input: {}"))
    [w] = check(draft).workloads
    files = item(w, "file inputs")
    assert files.state == "missing" and "samples/missing.txt" in files.detail


def test_an_invalid_file_is_reported_not_raised(draft: Path) -> None:
    path = draft / ".observatory" / "workloads.yaml"
    path.write_text(path.read_text().replace("task_type: extraction",
                                             "task_type: extraction\n    purpose: stress"))
    c = check(draft)
    assert not c.valid and c.workloads == []
    assert "workloads.yaml" in c.errors[0] and "purpose" in c.errors[0]


def test_no_project_yet(tmp_path: Path) -> None:
    c = check(tmp_path)
    assert not c.valid and "no .observatory" in c.errors[0]


def test_cli_json_plain_and_exit_codes(draft: Path, support: Path) -> None:
    r = cli.invoke(app, ["check", "--project", str(draft), "--json"])
    assert r.exit_code == 0, r.output
    assert json.loads(r.output)["version"] == "1"
    r = cli.invoke(app, ["check", "--project", str(draft), "--view", "plain"])
    assert "ready to screen: no" in r.output and "confirmed dev cases" in r.output
    r = cli.invoke(app, ["check", "--project", str(support), "--view", "plain"])
    assert "ready to screen: yes" in r.output and "ready to verify: yes" in r.output
    (draft / ".observatory" / "deployments.yaml").write_text("version: 1\ndeployments: []\n")
    r = cli.invoke(app, ["check", "--project", str(draft), "--json"])
    assert r.exit_code == 2 and json.loads(r.output)["valid"] is False


def test_check_writes_nothing(draft: Path) -> None:
    before = sorted((str(p), p.stat().st_mtime_ns) for p in draft.rglob("*"))
    for args in (["--json"], ["--view", "plain"], ["--view", "pretty"]):
        cli.invoke(app, ["check", "--project", str(draft), *args])
    assert sorted((str(p), p.stat().st_mtime_ns) for p in draft.rglob("*")) == before
