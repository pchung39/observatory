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


LIVE_DEPLOYMENTS = """version: 1
# Live run through OpenRouter.
deployments:
  - id: sonnet
    name: Claude Sonnet 5.5
    role: incumbent
    provider: openai_compat
    model: anthropic/claude-sonnet-5.5
    base_url: https://openrouter.ai/api/v1
    api_key_env: OPENROUTER_API_KEY
    price: {input_per_mtok: 2.0, output_per_mtok: 10.0,
            source: "https://openrouter.ai/api/v1/models", as_of: 2026-12-20}
  - id: old-candidate
    role: candidate
    provider: openai_compat
    model: x/y
    base_url: https://openrouter.ai/api/v1
    api_key_env: OPENROUTER_API_KEY
"""


@pytest.fixture
def live(repo: Path) -> Path:
    (repo / ".observatory" / "deployments.yaml").write_text(LIVE_DEPLOYMENTS)
    return repo


def test_add_offers_the_current_model_the_same_json_settings(live: Path) -> None:
    r = candidates(live, "--add", input="y\ny\n")
    assert r.exit_code == 0, r.output
    assert "Also give Claude Sonnet 5.5 (current) the same schema-enforced JSON" in r.output
    sonnet = load_project(live / ".observatory").incumbent
    rf = sonnet.params["response_format"]
    assert rf["json_schema"]["strict"] is True
    assert sonnet.params["provider"] == {"require_parameters": True}
    text = (live / ".observatory" / "deployments.yaml").read_text()
    assert "# Live run through OpenRouter." in text
    assert "Your app does not send this yet" in text
    assert "--deployment sonnet" in r.output  # the probe checks the current model too


def test_declining_the_current_model_change_leaves_it_alone(live: Path) -> None:
    r = candidates(live, "--add", input="y\nn\n")
    assert r.exit_code == 0, r.output
    assert load_project(live / ".observatory").incumbent.params == {}
    assert "--deployment sonnet" not in r.output


def test_the_offer_is_made_once(live: Path) -> None:
    candidates(live, "--add", "--yes")
    r = candidates(live, "--add", "--yes")
    assert "Also give" not in r.output


def test_existing_params_are_not_merged_by_hand(live: Path) -> None:
    path = live / ".observatory" / "deployments.yaml"
    path.write_text(LIVE_DEPLOYMENTS.replace(
        "    api_key_env: OPENROUTER_API_KEY\n    price",
        "    api_key_env: OPENROUTER_API_KEY\n    params: {temperature: 0}\n    price", 1))
    r = candidates(live, "--add", "--yes")
    assert r.exit_code == 0, r.output
    assert "add these lines to sonnet's params yourself" in r.output
    assert load_project(live / ".observatory").incumbent.params == {"temperature": 0}


def test_declining_the_picks_still_offers_the_current_model_change(live: Path) -> None:
    r = candidates(live, "--add", input="n\ny\n")
    assert r.exit_code == 0, r.output
    project = load_project(live / ".observatory")
    assert "response_format" in project.incumbent.params
    assert not [d for d in project.deployments if d.host]


def pretty(repo: Path, width: int = 120) -> str:
    r = cli.invoke(app, ["candidates", "--workload", "deployment-lookup", "--project",
                         str(repo), "--view", "pretty"], env={"COLUMNS": str(width)})
    assert r.exit_code == 0, r.output
    return r.output


def test_pretty_view_has_every_section(repo: Path) -> None:
    out = pretty(repo)
    for part in ("◉ Observatory", "candidates", "deployment-lookup", "THE PICKS",
                 "STRONGEST", "BEST VALUE", "CHEAPEST", "titan-400b", "lite-9b", "seeker-200b",
                 "If the strongest eligible model fails too", "Evidence", "Risks",
                 "EXCLUDED", "price_ceiling", "observatory candidates --workload "
                 "deployment-lookup --add"):
        assert part in out, part
    assert "\x1b[" not in out  # no colour codes when not a terminal


def test_pretty_view_labels_evidence_by_tier(repo: Path) -> None:
    out = pretty(repo)
    assert "independent" in out and "proxy" in out


def test_pretty_view_fits_a_narrow_terminal(repo: Path) -> None:
    out = pretty(repo, width=90)
    assert max(len(line) for line in out.splitlines()) <= 90
    assert "titan-400b" in out


def test_plain_view_is_unchanged(repo: Path) -> None:
    r = candidates(repo, "--view", "plain")
    assert r.output.startswith("Workload deployment-lookup")
