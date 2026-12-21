"""observatory discover: JSON for the skill, plain and pretty text for people (M6.1)."""

import json
import shutil
from pathlib import Path

import pytest
from typer.testing import CliRunner

from observatory.cli import app

SUPPORT = Path(__file__).parent.parent / "examples" / "support-logs"
cli = CliRunner()


@pytest.fixture
def clean(tmp_path: Path) -> Path:
    repo = tmp_path / "support-logs"
    shutil.copytree(SUPPORT / "app", repo / "app")
    shutil.copytree(SUPPORT / "logs", repo / "logs")
    return repo


def listing(root: Path) -> list[tuple[str, int]]:
    return sorted((str(p.relative_to(root)), p.stat().st_mtime_ns) for p in root.rglob("*"))


def test_json_is_the_inventory(clean: Path) -> None:
    r = cli.invoke(app, ["discover", str(clean), "--json"])
    assert r.exit_code == 0, r.output
    data = json.loads(r.output)
    assert data["version"] == "1"
    assert [w["entry"] for w in data["workloads"]] == ["lookup"]
    assert data["workloads"][0]["call"]["model"]["status"] == "unknown"


def test_plain_view_cites_every_fact(clean: Path) -> None:
    r = cli.invoke(app, ["discover", str(clean), "--view", "plain"])
    assert r.exit_code == 0, r.output
    out = r.output
    assert "read-only: nothing was run, sent or written" in out
    assert "1 workload" in out and "1 source file read" in out
    assert "lookup" in out and "app/lookup.py:18" in out
    for fact, where in (("model", "app/lookup.py:21"), ("prompt", "app/lookup.py:9-13"),
                        ("format", "app/lookup.py:26"), ("answer", "app/lookup.py:28")):
        line = next(x for x in out.splitlines() if x.strip().startswith(fact))
        assert where in line, line
    assert "LOOKUP_MODEL" in out and "logs/ (11 files, not read)" in out


def test_pretty_view_has_the_same_facts(clean: Path) -> None:
    r = cli.invoke(app, ["discover", str(clean), "--view", "pretty"])
    assert r.exit_code == 0, r.output
    for part in ("lookup", "frontier-model", "unknown", "LOOKUP_MODEL", "app/lookup.py:21"):
        assert part in r.output


def test_discover_writes_nothing(clean: Path) -> None:
    before = listing(clean)
    for args in (["--json"], ["--view", "plain"], ["--view", "pretty"]):
        assert cli.invoke(app, ["discover", str(clean), *args]).exit_code == 0
    assert listing(clean) == before


def test_an_empty_repo_says_so(tmp_path: Path) -> None:
    (tmp_path / "main.py").write_text("print('hi')\n")
    r = cli.invoke(app, ["discover", str(tmp_path), "--view", "plain"])
    assert r.exit_code == 0 and "No supported model calls found" in r.output


def test_a_missing_folder_is_an_error(tmp_path: Path) -> None:
    r = cli.invoke(app, ["discover", str(tmp_path / "nope")])
    assert r.exit_code == 2 and "not a folder" in r.output
