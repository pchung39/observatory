"""End to end: the offline support-logs example must produce exactly the checked-in reports.

To accept an intended change: OBSERVATORY_UPDATE_GOLDEN=1 pytest tests/test_golden.py,
then review the diff of tests/golden/ before committing.
"""

import os
import shutil
from pathlib import Path

import pytest
from typer.testing import CliRunner

from observatory.cli import app

ROOT = Path(__file__).parent.parent
EXAMPLE = ROOT / "examples" / "support-logs"
GOLDEN = Path(__file__).parent / "golden"


@pytest.mark.parametrize("split", ["dev", "holdout"])
def test_offline_example_matches_the_golden_report(tmp_path: Path, split: str) -> None:
    repo = tmp_path / "support-logs"
    shutil.copytree(EXAMPLE, repo, ignore=shutil.ignore_patterns("runs"))
    result = CliRunner().invoke(app, ["run", "--project", str(repo), "--workload",
                                      "deployment-lookup", "--split", split,
                                      "--run-id", f"golden-{split}"])
    assert result.exit_code == 0, result.output
    expected = GOLDEN / f"support-logs-{split}.txt"
    if os.environ.get("OBSERVATORY_UPDATE_GOLDEN"):
        expected.parent.mkdir(exist_ok=True)
        expected.write_text(result.output)
    assert expected.exists(), f"no golden report yet: {expected}"
    assert result.output == expected.read_text()
