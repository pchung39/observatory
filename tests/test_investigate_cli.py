"""`observatory investigate` end to end on the offline example, against checked-in reports.

To accept an intended change: OBSERVATORY_UPDATE_GOLDEN=1 pytest tests/test_investigate_cli.py,
then review the diff of tests/golden/ before committing.
"""

import json
import os
import re
import shutil
from pathlib import Path

import pytest
from typer.testing import CliRunner

from observatory.cli import app

ROOT = Path(__file__).parent.parent
GOLDEN = Path(__file__).parent / "golden"
cli = CliRunner()


def invoke(*args: str, code: int = 0) -> str:
    r = cli.invoke(app, list(args))
    assert r.exit_code == code, r.output
    return r.output


def stable(text: str, repo: Path) -> str:
    text = text.replace(str(repo), "<repo>")
    return re.sub(r"(p|r)-\d{8}-\d{6}-[0-9a-f]{4}", r"\1-<id>", text)


@pytest.fixture(scope="module")
def repo(tmp_path_factory) -> Path:
    dst = tmp_path_factory.mktemp("cli") / "support-logs"
    shutil.copytree(ROOT / "examples" / "support-logs", dst,
                    ignore=shutil.ignore_patterns("runs"))
    invoke("run", "--project", str(dst), "--workload", "deployment-lookup", "--run-id", "s",
           "--view", "plain")
    return dst


@pytest.mark.parametrize(("name", "args", "verdict"), [
    ("distractor", ["--test", "distractor", "--deployment", "cand-a"], "SUPPORTED"),
    ("retrieval", ["--test", "retrieval", "--field", "service", "--deployment", "cand-a"],
     "NO EFFECT"),
    ("position", ["--test", "position", "--deployment", "cand-a"], "NO EFFECT"),
    ("schema-mode", ["--test", "schema_mode", "--deployment", "cand-b"], "SUPPORTED"),
    ("integrity", ["--test", "input_integrity", "--deployment", "cand-a"], "INTACT"),
])
def test_investigations_match_the_golden_reports(repo: Path, name: str, args: list[str],
                                                 verdict: str) -> None:
    out = stable(invoke("investigate", "--run", "s", "--project", str(repo), *args,
                        "--view", "plain"), repo)
    assert verdict in out
    expected = GOLDEN / f"investigate-{name}.txt"
    if os.environ.get("OBSERVATORY_UPDATE_GOLDEN"):
        expected.write_text(out)
    assert expected.exists(), f"no golden report yet: {expected}"
    assert out == expected.read_text()


def test_json_report_and_text_agree(repo: Path) -> None:
    data = json.loads(invoke("investigate", "--run", "s", "--project", str(repo), "--test",
                             "distractor", "--deployment", "cand-a", "--json"))
    assert (data["version"], data["kind"], data["verdict"]) == ("1", "investigation",
                                                                "supports")
    rid = data["run"]["id"]
    assert json.loads(invoke("report", rid, "--project", str(repo), "--json")) == data
    text = invoke("report", rid, "--project", str(repo), "--view", "plain")
    assert data["reading"] in text and data["method"] in text
    for arm in data["arms"]:
        for c in arm["cases"]:
            if c["change"] != "both_pass":
                assert c["before"] in text and c["after"] in text and c["what"] in text
    for n in data["next"]:
        assert n in text


def test_dry_run_sends_nothing(repo: Path) -> None:
    before = sorted(p.name for p in (repo / ".observatory" / "runs").iterdir())
    data = json.loads(invoke("investigate", "--run", "s", "--project", str(repo), "--test",
                             "position", "--deployment", "cand-a", "--dry-run", "--json"))
    assert data["kind"] == "plan" and data["plan"]["kind"] == "investigate"
    assert data["investigation"]["test"] == "position"
    assert data["totals"]["requests"] == 6 * len(data["plan"]["case_ids"])
    assert data["next"][0].endswith("--yes")
    assert sorted(p.name for p in (repo / ".observatory" / "runs").iterdir()) == before


def test_errors_exit_2(repo: Path) -> None:
    out = invoke("investigate", "--run", "s", "--project", str(repo), "--test", "retrieval",
                 "--deployment", "cand-a", code=2)
    assert "--field" in out
    out = invoke("investigate", "--run", "nope", "--project", str(repo), "--test",
                 "input_integrity", "--deployment", "cand-a", code=2)
    assert "no run" in out
