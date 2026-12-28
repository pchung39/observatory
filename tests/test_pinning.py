import shutil
from pathlib import Path

import pytest
import yaml
from test_picks import PROFILE, select

from observatory.contracts import Deployment, Trial, load_project
from observatory.report.terminal import build_report
from observatory.runner.store import Store
from observatory.selection.deploy import deployment_for, slug

EXAMPLE = Path(__file__).parent.parent / "examples" / "support-logs"
SCHEMA = {"type": "object", "required": ["deployment_id"],
          "properties": {"deployment_id": {"type": ["string", "null"]}}}


def pick():
    return next(p for p in select().picks if p.model.id == "big/titan-400b")


def test_the_public_score_is_kept_but_changes_no_result() -> None:
    from observatory.plan import settings_hash
    d = deployment_for(pick(), PROFILE, schema=None)
    assert d.public_score == 40
    assert settings_hash(d) == settings_hash(d.model_copy(update={"public_score": None}))


def test_a_pick_becomes_a_pinned_openrouter_deployment() -> None:
    d = deployment_for(pick(), PROFILE, schema=SCHEMA)
    assert isinstance(d, Deployment)
    assert d.role == "candidate" and d.provider == "openai_compat"
    assert d.base_url == "https://openrouter.ai/api/v1" and d.api_key_env == "OPENROUTER_API_KEY"
    assert d.model == "big/titan-400b" and d.name == "titan-400b"
    assert d.host == "HostA" and d.precision == "fp8"
    assert d.params["provider"] == {"order": ["hosta/fp8"], "allow_fallbacks": False,
                                    "quantizations": ["fp8"], "require_parameters": True}


def test_schema_enforcement_uses_a_strict_copy_of_the_case_schema() -> None:
    d = deployment_for(pick(), PROFILE, schema=SCHEMA)
    rf = d.params["response_format"]
    assert rf["type"] == "json_schema" and rf["json_schema"]["strict"] is True
    assert rf["json_schema"]["schema"]["additionalProperties"] is False
    assert "additionalProperties" not in SCHEMA  # the case's own schema is untouched


def test_reasoning_is_turned_off_only_when_the_pick_says_so() -> None:
    d = deployment_for(pick(), PROFILE, schema=SCHEMA)
    assert "reasoning" not in d.params


def test_the_price_comes_from_the_catalog_with_its_source() -> None:
    p = pick()
    d = deployment_for(p, PROFILE, schema=SCHEMA)
    assert d.price is not None
    assert d.price.output_per_mtok == p.candidate.endpoint.output_per_mtok
    assert d.price.source == p.candidate.endpoint.source.url


def test_ids_are_short_slugs() -> None:
    assert slug("Mistral Small 3.2 24B", "DeepInfra") == "mistral-small-3-2-24b-deepinfra"


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    dst = tmp_path / "support-logs"
    shutil.copytree(EXAMPLE, dst, ignore=shutil.ignore_patterns("runs"))
    return dst


def test_report_flags_calls_served_by_another_host(repo: Path) -> None:
    from observatory.runner.run import run_workload
    path = repo / ".observatory" / "deployments.yaml"
    data = yaml.safe_load(path.read_text())
    data["deployments"][1]["host"] = "DeepInfra"
    path.write_text(yaml.safe_dump(data))
    project = load_project(repo / ".observatory")
    run_workload(project, "deployment-lookup", split="dev", run_id="r")
    store = Store(project.root / "runs" / "observatory.db")
    try:
        for t in store.trials("r"):
            if t.deployment_id == "cand-a":
                store.finish_trial(Trial.model_validate(
                    {**t.model_dump(), "served_provider": "Parasail"}))
    finally:
        store.close()
    text = build_report(project, "r")
    assert "Open Model A: pinned to DeepInfra, but 9 calls were served by Parasail" in text
