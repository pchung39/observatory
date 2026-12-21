"""End to end: verify runs produce all four dispositions, matching checked-in reports.

To accept an intended change: OBSERVATORY_UPDATE_GOLDEN=1 pytest tests/test_golden_verify.py,
then review the diff of tests/golden/ before committing.
"""

import os
import re
import shutil
from pathlib import Path

import pytest
from fixtures.verify_scenarios import make_project
from typer.testing import CliRunner

from observatory.cli import app

ROOT = Path(__file__).parent.parent
GOLDEN = Path(__file__).parent / "golden"
cli = CliRunner()


def invoke(*args: str) -> str:
    r = cli.invoke(app, list(args))
    assert r.exit_code == 0, r.output
    return re.sub(r"(p|r)-\d{8}-\d{6}-[0-9a-f]{4}", r"\1-<id>", r.output)


def check(name: str, output: str) -> None:
    expected = GOLDEN / f"verify-{name}.txt"
    if os.environ.get("OBSERVATORY_UPDATE_GOLDEN"):
        expected.write_text(output)
    assert expected.exists(), f"no golden report yet: {expected}"
    assert output == expected.read_text()


@pytest.fixture(scope="module")
def synthetic(tmp_path_factory) -> Path:
    repo = make_project(tmp_path_factory.mktemp("v") / "synthetic")
    invoke("run", "--project", str(repo), "--workload", "lookup", "--run-id", "s",
           "--view", "plain")
    return repo


@pytest.mark.parametrize(("name", "finalist", "verdict"), [
    ("pilot", "good", "PILOT OPEN WEIGHTS"),
    ("hybrid", "split", "PILOT A HYBRID"),
    ("keep", "crit", "KEEP THE CURRENT MODEL"),
])
def test_synthetic_verify_dispositions(synthetic: Path, name: str, finalist: str,
                                       verdict: str) -> None:
    out = invoke("verify", "--run", "s", "--finalist", finalist, "--project", str(synthetic),
                 "--view", "plain")
    assert verdict in out
    check(name, out)


def test_an_apparent_winner_with_weak_evidence(tmp_path: Path) -> None:
    repo = tmp_path / "support-logs"
    shutil.copytree(ROOT / "examples" / "support-logs", repo,
                    ignore=shutil.ignore_patterns("runs"))
    invoke("run", "--project", str(repo), "--workload", "deployment-lookup", "--run-id", "s",
           "--view", "plain")
    out = invoke("verify", "--run", "s", "--finalist", "cand-a", "--finalist", "cand-b",
                 "--project", str(repo), "--view", "plain")
    assert "INSUFFICIENT EVIDENCE" in out and "Open Model B" in out
    check("insufficient", out)


def test_the_same_evidence_gives_the_same_interval_in_any_run(synthetic: Path) -> None:
    def loss_row() -> str:
        out = invoke("verify", "--run", "s", "--finalist", "split", "--project",
                     str(synthetic), "--view", "plain")
        return next(line for line in out.splitlines() if line.strip().startswith("loss"))
    assert len({loss_row() for _ in range(4)}) == 1
