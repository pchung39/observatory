from pathlib import Path

import pytest
import yaml
from pydantic import ValidationError

from observatory.contracts import (
    CaseFile,
    ContractError,
    Deployment,
    FieldEquals,
    JsonSchemaCheck,
    Trial,
    load_project,
)

WORKLOADS = {
    "version": 1,
    "workloads": [
        {
            "id": "deployment-lookup",
            "description": "Finds the production deployment ID in log records.",
            "task_type": "extraction",
            "sources": ["app/lookup.py:12"],
            "request": {
                "system": "Answer with JSON {\"deployment_id\": ...}.",
                "user": "Logs:\n{logs}\n\nQuestion: {question}",
            },
            "required": {"json_output": True},
        }
    ],
}

DEPLOYMENTS = {
    "version": 1,
    "deployments": [
        {"id": "incumbent", "role": "incumbent", "provider": "offline",
         "model": "frontier-x", "script": "offline/incumbent.yaml"},
        {"id": "cand-a", "role": "candidate", "provider": "openai_compat",
         "model": "open-a", "base_url": "https://example.test/v1", "api_key_env": "EX_KEY",
         "price": {"input_per_mtok": 0.2, "output_per_mtok": 0.6,
                   "source": "https://example.test/pricing", "as_of": "2026-12-20"}},
    ],
}


def case(cid: str, group: str, split: str = "dev", **extra: object) -> dict:
    c = {
        "id": cid, "group": group, "split": split, "origin": "fixture",
        "input": {"question": "prod id?", "logs": "line"},
        "expect": [{"type": "json_object"},
                   {"type": "field_equals", "field": "deployment_id", "value": "dep-1"}],
        "confirmed": True,
    }
    c.update(extra)
    return c


def write_project(root: Path, cases: list[dict], workload: str = "deployment-lookup") -> Path:
    obs = root / ".observatory"
    (obs / "cases").mkdir(parents=True)
    (obs / "workloads.yaml").write_text(yaml.safe_dump(WORKLOADS))
    (obs / "deployments.yaml").write_text(yaml.safe_dump(DEPLOYMENTS))
    (obs / "cases" / f"{workload}.yaml").write_text(
        yaml.safe_dump({"version": 1, "workload": workload, "cases": cases}))
    return obs


def test_valid_project_loads(tmp_path: Path) -> None:
    obs = write_project(tmp_path, [case("a", "svc-1"), case("b", "svc-2", "holdout")])
    project = load_project(obs)
    assert [w.id for w in project.workloads] == ["deployment-lookup"]
    cf = project.cases["deployment-lookup"]
    assert [c.id for c in cf.cases] == ["a", "b"]
    checks = cf.cases[0].expect
    assert isinstance(checks[1], FieldEquals) and checks[1].value == "dep-1"
    assert project.incumbent.id == "incumbent"


def test_cases_file_naming_a_missing_workload_is_rejected(tmp_path: Path) -> None:
    obs = write_project(tmp_path, [case("a", "svc-1")], workload="no-such-workload")
    with pytest.raises(ContractError, match="no-such-workload"):
        load_project(obs)


def test_duplicate_case_ids_are_rejected() -> None:
    with pytest.raises(ValidationError, match="duplicate case id: a"):
        CaseFile.model_validate(
            {"version": 1, "workload": "w", "cases": [case("a", "g1"), case("a", "g2")]})


def test_group_split_across_dev_and_holdout_is_rejected() -> None:
    with pytest.raises(ValidationError, match="group svc-1 is in both dev and holdout"):
        CaseFile.model_validate({"version": 1, "workload": "w", "cases": [
            case("a", "svc-1", "dev"), case("b", "svc-1", "holdout")]})


def test_unknown_fields_fail_loudly() -> None:
    with pytest.raises(ValidationError, match="expcet"):
        CaseFile.model_validate({"version": 1, "workload": "w", "cases": [
            case("a", "g", expcet=[])]})


def test_unknown_check_type_is_rejected() -> None:
    bad = case("a", "g")
    bad["expect"] = [{"type": "vibes"}]
    with pytest.raises(ValidationError):
        CaseFile.model_validate({"version": 1, "workload": "w", "cases": [bad]})


def test_case_needs_at_least_one_check() -> None:
    with pytest.raises(ValidationError):
        CaseFile.model_validate(
            {"version": 1, "workload": "w", "cases": [case("a", "g", expect=[])]})


def test_control_must_name_an_existing_case() -> None:
    with pytest.raises(ValidationError, match="control"):
        CaseFile.model_validate({"version": 1, "workload": "w", "cases": [
            case("a", "g", control="missing", change="adds noise")]})


def test_known_wrong_allows_null_values() -> None:
    cf = CaseFile.model_validate({"version": 1, "workload": "w", "cases": [
        case("a", "g", known_wrong=[
            {"field": "deployment_id", "value": "dep-stg-1", "category": "wrong_environment"},
            {"field": "deployment_id", "value": None, "category": "missing_id"},
        ])]})
    assert cf.cases[0].known_wrong[1].value is None


def test_json_schema_check_keeps_its_schema() -> None:
    cf = CaseFile.model_validate({"version": 1, "workload": "w", "cases": [
        case("a", "g", expect=[{"type": "json_schema",
                                "schema": {"type": "object", "required": ["x"]}}])]})
    check = cf.cases[0].expect[0]
    assert isinstance(check, JsonSchemaCheck) and check.json_schema["required"] == ["x"]


def test_api_keys_in_files_are_refused() -> None:
    with pytest.raises(ValidationError, match="api_key"):
        Deployment.model_validate({"id": "x", "role": "candidate", "provider": "openai_compat",
                                   "model": "m", "base_url": "https://x.test", "api_key": "sk-1"})


def test_offline_deployment_needs_a_script() -> None:
    with pytest.raises(ValidationError, match="script"):
        Deployment.model_validate({"id": "x", "role": "candidate", "provider": "offline",
                                   "model": "m"})


def test_exactly_one_incumbent(tmp_path: Path) -> None:
    obs = write_project(tmp_path, [case("a", "g")])
    data = yaml.safe_load((obs / "deployments.yaml").read_text())
    data["deployments"][1]["role"] = "incumbent"
    (obs / "deployments.yaml").write_text(yaml.safe_dump(data))
    with pytest.raises(ContractError, match="exactly one incumbent"):
        load_project(obs)


def test_trial_key_identifies_a_repeatable_attempt() -> None:
    t = Trial(run_id="r1", case_id="a", deployment_id="cand-a", status="error",
              error="timeout", attempt=1)
    assert t.key == ("a", "cand-a", "none", 0)
    assert t.first_content_ms is None  # missing stays None, never 0


def test_case_can_read_inputs_from_files() -> None:
    cf = CaseFile.model_validate({"version": 1, "workload": "w", "cases": [
        case("a", "g", input={"question": "q"}, files={"logs": "logs/a.log"})]})
    assert cf.cases[0].files == {"logs": "logs/a.log"}


def test_file_inputs_cannot_shadow_inline_inputs() -> None:
    with pytest.raises(ValidationError, match="both input and files: logs"):
        CaseFile.model_validate({"version": 1, "workload": "w", "cases": [
            case("a", "g", files={"logs": "logs/a.log"})]})


def test_x_keys_hold_yaml_anchors_and_are_ignored() -> None:
    text = """
version: 1
workload: w
x-format: &format {type: json_object}
cases:
  - {id: a, group: g, split: dev, origin: fixture, input: {q: x}, expect: [*format],
     confirmed: true}
"""
    cf = CaseFile.model_validate(yaml.safe_load(text))
    assert cf.cases[0].expect[0].type == "json_object"
    with pytest.raises(ValidationError, match="y-format"):
        CaseFile.model_validate({**yaml.safe_load(text), "y-format": 1})


def _dep(**extra: object) -> Deployment:
    return Deployment.model_validate({"id": "mistral", "role": "candidate",
                                      "provider": "openai_compat", "base_url": "https://x.test",
                                      "model": "mistralai/mistral-small-3.2", **extra})


def test_display_name_defaults_to_the_model_without_its_org() -> None:
    assert _dep().display_name == "mistral-small-3.2"


def test_display_name_uses_the_name_when_given() -> None:
    assert _dep(name="Mistral Small 3.2").display_name == "Mistral Small 3.2"
