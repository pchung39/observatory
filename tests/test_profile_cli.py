"""observatory profile: one workload in depth, JSON for the skill, plain and pretty for people."""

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


def test_json_is_the_profile(clean: Path) -> None:
    r = cli.invoke(app, ["profile", "lookup", str(clean), "--json"])
    assert r.exit_code == 0, r.output
    data = json.loads(r.output)
    assert data["workload"]["entry"] == "lookup" and data["schema"]["status"] == "inferred"


def test_plain_view_lists_each_fact_with_its_citation(clean: Path) -> None:
    r = cli.invoke(app, ["profile", "lookup", str(clean), "--view", "plain"])
    assert r.exit_code == 0, r.output
    out = r.output
    assert "read-only: nothing was run, sent or written" in out
    assert "lookup  app/lookup.py:18" in out
    for label, where in (("schema", "app/lookup.py:26"), ("bad output", "app/lookup.py:28"),
                         ("fallback", "app/lookup.py:20")):
        line = next(x for x in out.splitlines() if x.strip().startswith(label))
        assert where in line, line
    assert "Unknown" in out and "LOOKUP_MODEL" in out


def test_pretty_view_has_the_same_facts(clean: Path) -> None:
    r = cli.invoke(app, ["profile", "lookup", str(clean), "--view", "pretty"])
    assert r.exit_code == 0, r.output
    for part in ("lookup", "deployment_id", "nothing catches", "LOOKUP_MODEL"):
        assert part in r.output


def test_an_unknown_entry_is_an_error_naming_what_exists(clean: Path) -> None:
    r = cli.invoke(app, ["profile", "nope", str(clean)])
    assert r.exit_code == 2 and "lookup" in r.output


def test_profile_writes_nothing(clean: Path) -> None:
    before = sorted((str(p), p.stat().st_mtime_ns) for p in clean.rglob("*"))
    for args in (["--json"], ["--view", "plain"], ["--view", "pretty"]):
        assert cli.invoke(app, ["profile", "lookup", str(clean), *args]).exit_code == 0
    assert sorted((str(p), p.stat().st_mtime_ns) for p in clean.rglob("*")) == before
