from dataclasses import replace
from datetime import UTC, date, datetime

import pytest

from observatory.catalog.merge import load_licenses, resolve
from observatory.contracts.catalog import Catalog
from observatory.contracts.workload import Constraints
from observatory.selection.eligibility import eligible
from observatory.selection.profile import Profile

AT = datetime(2026, 12, 20, tzinfo=UTC)
NOW = AT
SRC = {"kind": "fetched", "url": "https://openrouter.ai/api/v1/models", "at": AT}


def m(mid: str, **kw: object) -> dict:
    return {"id": mid, "name": mid, "family": mid.split("/")[0], "license": "apache-2.0",
            "context": 131072, "reasoning": "none", "sources": [SRC], **kw}


def e(mid: str, tag: str, **kw: object) -> dict:
    return {"model_id": mid, "provider": tag.split("/")[0].title(), "tag": tag,
            "precision": "fp8", "input_per_mtok": 0.1, "output_per_mtok": 0.3,
            "context": 131072, "max_output": 16384, "structured_outputs": True,
            "response_format": True, "tools": True, "status_ok": True, "uptime_1d": 99.9,
            "source": SRC, **kw}


CASES = {
    "ok":            (m("ok/model"), e("ok/model", "good/fp8")),
    "variant":       (m("var/model"), e("var/model", "good/fp8", variant="batch")),
    "tier":          (m("tier/model"), e("tier/model", "good/fp8/flex", service_tier="flex")),
    "down":          (m("down/model"), e("down/model", "good/fp8", status_ok=False)),
    "uptime":        (m("up/model"), e("up/model", "good/fp8", uptime_1d=95.0)),
    "license":       (m("nc/model", license="cc-by-nc-4.0"), e("nc/model", "good/fp8")),
    "unclassified":  (m("odd/model", license="odd-license"), e("odd/model", "good/fp8")),
    "precision":     (m("p/model"), e("p/model", "good/fp4", precision="fp4")),
    "unknown_prec":  (m("u/model"), e("u/model", "good/x", precision="unknown")),
    "schema":        (m("s/model"), e("s/model", "good/fp8", structured_outputs=False)),
    "context":       (m("c/model"), e("c/model", "good/fp8", context=300)),
    "max_output":    (m("o/model"), e("o/model", "good/fp8", max_output=64)),
    "reasoning":     (m("r/model", reasoning="mandatory"), e("r/model", "good/fp8")),
    "expiring":      (m("x/model", expires=date(2027, 1, 5)), e("x/model", "good/fp8")),
    "unpriced":      (m("n/model"), e("n/model", "good/fp8", output_per_mtok=None)),
    "pricier":       (m("big/model"), e("big/model", "good/fp8", input_per_mtok=40.0,
                                        output_per_mtok=90.0)),
    "provider":      (m("bad/model"), e("bad/model", "shady/fp8")),
}

EXPECTED_RULE = {
    "variant": "variant", "tier": "service_tier", "down": "status", "uptime": "uptime",
    "license": "license", "unclassified": "license", "precision": "precision",
    "unknown_prec": "precision", "schema": "structured_outputs", "context": "context",
    "max_output": "max_output", "reasoning": "reasoning", "expiring": "expiring",
    "unpriced": "price", "pricier": "cost_vs_current", "provider": "provider",
}


def catalog() -> Catalog:
    return Catalog.model_validate({"version": 1, "fetched_at": AT,
                                   "models": [c[0] for c in CASES.values()],
                                   "endpoints": [c[1] for c in CASES.values()]})


PROFILE = Profile(
    workload_id="w", task_type="extraction", confirmed_cases=9, dev_cases=9, holdout_cases=0,
    input_tokens_p95=200, input_tokens_max=220, output_cap=128, needs_json=True,
    needs_schema=True, needs_tools=False, min_context=None, calls_per_day=4000,
    incumbent_id="inc", incumbent_model="anthropic/claude-sonnet-5.5",
    incumbent_cost_per_call=0.001, incumbent_cost_source="measured",
    critical_errors=["wrong_environment"])


DEFAULT = Constraints(exclude_providers=["Shady"])


def run(constraints: Constraints = DEFAULT, prof: Profile = PROFILE):
    return eligible(resolve(catalog(), []), prof, constraints, load_licenses(), now=NOW)


def test_only_the_clean_endpoint_survives() -> None:
    result = run()
    assert [c.endpoint.model_id for c in result.eligible] == ["ok/model"]


@pytest.mark.parametrize("name", list(EXPECTED_RULE))
def test_each_rule_excludes_its_case_with_a_reason(name: str) -> None:
    mid = CASES[name][0]["id"]
    ex = [x for x in run().excluded if x.model_id == mid]
    assert len(ex) == 1 and ex[0].rule == EXPECTED_RULE[name], ex
    assert ex[0].reason  # a sentence a developer can act on


def test_reasons_quote_the_numbers() -> None:
    by_rule = {x.rule: x.reason for x in run().excluded}
    assert "300 tokens < 403" in by_rule["context"] and "needs" in by_rule["context"]
    assert "128" in by_rule["reasoning"]
    assert "cc-by-nc-4.0" in by_rule["license"] or "odd-license" in by_rule["license"]


def test_constraints_can_loosen_the_defaults() -> None:
    loose = Constraints(exclude_providers=["Shady"], precisions=["bf16", "fp16", "fp8", "fp4"],
                        variants=["batch"], allow_mandatory_reasoning=True)
    ok = {c.endpoint.model_id for c in run(loose).eligible}
    assert {"p/model", "var/model", "r/model"} <= ok


def test_a_price_ceiling_applies() -> None:
    tight = Constraints(exclude_providers=["Shady"], max_output_per_mtok=0.2)
    assert run(tight).eligible == []
    assert {x.rule for x in run(tight).excluded if x.model_id == "ok/model"} == {"price_ceiling"}


def test_tools_are_required_only_when_the_workload_uses_them() -> None:
    cat = catalog()
    no_tools = Catalog.model_validate({**cat.model_dump(), "endpoints": [
        {**x.model_dump(), "tools": False} for x in cat.endpoints]})
    res = eligible(resolve(no_tools, []), PROFILE, Constraints(exclude_providers=["Shady"]),
                   load_licenses(), now=NOW)
    assert [c.endpoint.model_id for c in res.eligible] == ["ok/model"]
    res = eligible(resolve(no_tools, []), replace(PROFILE, needs_tools=True),
                   Constraints(exclude_providers=["Shady"]), load_licenses(), now=NOW)
    assert res.eligible == [] and any(x.rule == "tools" for x in res.excluded)


def test_allowed_providers_list_limits_hosts() -> None:
    res = run(Constraints(providers=["Other"]))
    assert res.eligible == [] and any(x.rule == "provider" for x in res.excluded)


def test_summary_groups_exclusions_by_rule() -> None:
    groups = run().by_rule()
    assert groups["license"] == 2 and sum(groups.values()) == len(CASES) - 1
