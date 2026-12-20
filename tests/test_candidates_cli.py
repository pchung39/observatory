import shutil
from pathlib import Path

import pytest
import yaml
from test_picks import AT, ENDPOINTS, MODELS, e
from typer.testing import CliRunner

from observatory.catalog.sync import write_snapshot
from observatory.cli import app
from observatory.contracts import load_project
from observatory.contracts.catalog import Catalog

EXAMPLE = Path(__file__).parent.parent / "examples" / "support-logs"
cli = CliRunner()


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    dst = tmp_path / "support-logs"
    shutil.copytree(EXAMPLE, dst, ignore=shutil.ignore_patterns("runs"))
    cat = Catalog.model_validate({"version": 1, "fetched_at": AT, "models": MODELS,
                                  "endpoints": [*ENDPOINTS, e("big/titan-400b", "HostZ", 1.5)]})
    write_snapshot(cat, dst / ".observatory" / "catalog" / "snapshot.json")
    return dst


def candidates(repo: Path, *args: str, input: str | None = None):
    return cli.invoke(app, ["candidates", "--workload", "deployment-lookup",
                            "--project", str(repo), *args], input=input)


def test_shows_the_profile_picks_and_exclusions(repo: Path) -> None:
    r = candidates(repo)
    assert r.exit_code == 0, r.output
    out = r.output
    assert "deployment-lookup" in out and "17 confirmed cases" in out
    assert "Strongest" in out and "titan-400b" in out and "HostA fp8" in out
    assert "Best value" in out and "Cheapest" in out
    assert "If the strongest eligible model fails too" in out
    assert "Evidence" in out and "Risks" in out
    assert "Excluded" in out and "price_ceiling" in out  # the example caps output at $1/M
    assert "observatory candidates --workload deployment-lookup --add" in out


def test_without_a_snapshot_it_says_how_to_get_one(repo: Path) -> None:
    (repo / ".observatory" / "catalog" / "snapshot.json").unlink()
    r = candidates(repo)
    assert r.exit_code == 2
    assert "observatory catalog sync" in r.output


def test_add_asks_first_and_declining_writes_nothing(repo: Path) -> None:
    path = repo / ".observatory" / "deployments.yaml"
    before = path.read_text()
    r = candidates(repo, "--add", input="n\n")
    assert r.exit_code == 1 and "Nothing was written." in r.output
    assert path.read_text() == before


def test_add_writes_pinned_deployments_and_keeps_the_file(repo: Path) -> None:
    path = repo / ".observatory" / "deployments.yaml"
    r = candidates(repo, "--add", "--yes")
    assert r.exit_code == 0, r.output
    text = path.read_text()
    assert "# Offline deployments for the golden example." in text  # comments survive
    project = load_project(repo / ".observatory")
    added = [d for d in project.deployments if d.host]
    assert [d.model for d in added] == ["big/titan-400b", "deep/seeker-200b", "cheap/lite-9b"]
    assert added[0].params["provider"]["allow_fallbacks"] is False
    assert "observatory probe --workload deployment-lookup" in r.output


def test_add_twice_does_not_duplicate(repo: Path) -> None:
    candidates(repo, "--add", "--yes")
    r = candidates(repo, "--add", "--yes")
    assert r.exit_code == 0
    assert "already in deployments.yaml" in r.output
    data = yaml.safe_load((repo / ".observatory" / "deployments.yaml").read_text())
    assert len(data["deployments"]) == 6
