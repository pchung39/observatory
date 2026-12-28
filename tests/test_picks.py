from dataclasses import replace
from datetime import UTC, datetime

from observatory.catalog.merge import load_licenses, resolve
from observatory.contracts.catalog import Catalog
from observatory.contracts.workload import Constraints
from observatory.selection.eligibility import eligible
from observatory.selection.picks import choose, lineage
from observatory.selection.profile import Finding, Profile

AT = datetime(2026, 12, 20, tzinfo=UTC)
SRC = {"kind": "fetched", "url": "https://openrouter.ai/api/v1/models", "at": AT}


def m(mid: str, params: float | None, aa: float | None = None, **kw: object) -> dict:
    scores = [] if aa is None else [{"name": "artificial_analysis.intelligence_index",
                                     "value": aa, "tier": "independent", "source": SRC}]
    return {"id": mid, "name": mid.split("/")[1], "family": mid.split("/")[0],
            "license": "apache-2.0", "context": 131072, "reasoning": "none",
            "params_b": params, "scores": scores, "sources": [SRC], **kw}


def e(mid: str, host: str, out: float, prec: str = "fp8", inp: float | None = None,
      **kw: object) -> dict:
    return {"model_id": mid, "provider": host, "tag": f"{host.lower()}/{prec}",
            "precision": prec, "input_per_mtok": inp if inp is not None else out / 3,
            "output_per_mtok": out, "context": 131072, "max_output": 16384,
            "structured_outputs": True, "response_format": True, "tools": True,
            "status_ok": True, "uptime_1d": 99.9, "source": SRC, **kw}


MODELS = [
    m("big/titan-400b", 400, aa=40), m("big/titan-mini-30b", 30, aa=30),   # same lineage
    m("deep/seeker-200b", 200, aa=36), m("mist/small-24b", 24),
    m("tiny/micro-3b", 3), m("cheap/lite-9b", 9, aa=18),
    m("fan/tune-12b", 12, base_model="deep-ai/Seeker-12B-Base"),           # deep lineage
]
ENDPOINTS = [
    e("big/titan-400b", "HostA", 0.90), e("big/titan-mini-30b", "HostA", 0.30),
    e("deep/seeker-200b", "HostA", 0.40), e("deep/seeker-200b", "HostB", 0.42, prec="bf16"),
    e("mist/small-24b", "HostC", 0.20), e("tiny/micro-3b", "HostA", 0.01),
    e("cheap/lite-9b", "HostA", 0.05), e("cheap/lite-9b", "HostD", 0.08),
    e("fan/tune-12b", "HostA", 0.50),
]

PROFILE = Profile(
    workload_id="w", task_type="extraction", confirmed_cases=9, dev_cases=9, holdout_cases=0,
    input_tokens_p95=200, input_tokens_max=220, output_cap=128, needs_json=True,
    needs_schema=True, needs_tools=False, min_context=None, calls_per_day=4000,
    incumbent_id="inc", incumbent_model="anthropic/claude-sonnet-5.5",
    incumbent_cost_per_call=0.001, incumbent_cost_source="measured",
    critical_errors=["wrong_environment"], input_tokens_mean=190, output_tokens_typical=34)


def select(models=MODELS, endpoints=ENDPOINTS, prof: Profile = PROFILE):
    cat = Catalog.model_validate({"version": 1, "fetched_at": AT, "models": models,
                                  "endpoints": endpoints})
    elig = eligible(resolve(cat, []), prof, Constraints(), load_licenses(), now=AT)
    return choose(elig, prof, licenses=load_licenses())


def roles(sel) -> dict[str, str]:
    return {p.role: p.model.id for p in sel.picks}


def test_three_distinct_hypotheses() -> None:
    sel = select()
    assert roles(sel) == {"strongest": "big/titan-400b", "cheapest": "cheap/lite-9b",
                          "best_value": "deep/seeker-200b"}
    assert len({lineage(p.model) for p in sel.picks}) == 3
    assert sel.shortfall == []


def test_lineage_follows_the_base_model_and_normalises_org_names() -> None:
    by_id = {x["id"]: x for x in MODELS}
    from observatory.contracts.catalog import CatalogModel
    tune = CatalogModel.model_validate(by_id["fan/tune-12b"])
    seeker = CatalogModel.model_validate(by_id["deep/seeker-200b"])
    assert lineage(tune) == lineage(seeker) == "deep"


def test_cheapest_respects_the_size_floor_and_says_so() -> None:
    sel = select()
    cheap = next(p for p in sel.picks if p.role == "cheapest")
    assert cheap.model.id == "cheap/lite-9b"  # micro-3b is cheaper but under the 7B floor
    assert any("7B" in r for r in cheap.reasons)


def test_a_critical_error_raises_the_floor_above_that_model() -> None:
    found = Finding(model="mist/small-24b", deployment_id="d", run_id="r1", split="dev",
                    cases=9, passed=6, errors=0, categories={"wrong_environment": 3})
    sel = select(prof=replace(PROFILE, findings=[found]))
    cheap = next(p for p in sel.picks if p.role == "cheapest")
    assert cheap.model.params_b is not None and cheap.model.params_b > 24
    assert any("24B" in r and "wrong_environment" in r for r in cheap.reasons)
    assert any(s.model_id == "mist/small-24b" and "r1" in s.reason for s in sel.skipped)


def test_a_format_only_failure_is_retested_with_schema_enforcement() -> None:
    found = Finding(model="mist/small-24b", deployment_id="d", run_id="r1", split="dev",
                    cases=9, passed=0, errors=0, categories={"bad_format": 9}, format_only=8)
    sel = select(prof=replace(PROFILE, findings=[found]))
    value = next(p for p in sel.picks if p.role == "best_value")
    assert value.model.id == "mist/small-24b"
    assert value.evidence[0].tier == "own" and "8/9" in value.evidence[0].label
    assert "schema-enforced JSON" in value.settings


def test_host_choice_prefers_higher_precision_within_ten_percent() -> None:
    sel = select()
    seeker = next(p for p in sel.picks if p.model.id == "deep/seeker-200b")
    assert seeker.candidate.endpoint.provider == "HostB"  # bf16 at +5%
    assert seeker.other_hosts == 1


def test_each_pick_has_costs_evidence_and_risks() -> None:
    sel = select()
    titan = next(p for p in sel.picks if p.role == "strongest")
    assert titan.monthly_cost is not None and titan.monthly_savings is not None
    assert titan.monthly_savings == PROFILE.monthly_cost - titan.monthly_cost
    assert titan.evidence[0].tier == "independent"
    assert any("one host" in r for r in titan.risks)
    assert any("fp8" in r for r in titan.risks)
    assert any("not yet reviewed" in r for r in titan.risks)
    lite = next(p for p in sel.picks if p.role == "cheapest")
    assert not any("one host" in r for r in lite.risks)


def test_proxy_evidence_is_labelled() -> None:
    sel = select(models=[m("a/one-70b", 70), m("b/two-30b", 30), m("c/three-8b", 8)],
                 endpoints=[e("a/one-70b", "H", 0.6), e("b/two-30b", "H", 0.3),
                            e("c/three-8b", "H", 0.05)])
    assert roles(sel)["strongest"] == "a/one-70b"
    strong = sel.picks[0]
    assert strong.evidence[0].tier == "proxy" and "parameters" in strong.evidence[0].label


def test_shortfall_is_explained() -> None:
    sel = select(models=[m("big/titan-400b", 400, aa=40), m("big/titan-mini-30b", 30, aa=30)],
                 endpoints=[e("big/titan-400b", "H", 0.9), e("big/titan-mini-30b", "H", 0.3)])
    assert len(sel.picks) == 1
    assert sel.shortfall and "1 lineage" in sel.shortfall[0]


def test_picks_are_deterministic() -> None:
    assert [p.model.id for p in select().picks] == [p.model.id for p in select().picks]


def test_optional_reasoning_is_turned_off() -> None:
    models = [{**x, "reasoning": "optional"} if x["id"] == "big/titan-400b" else x for x in MODELS]
    titan = next(p for p in select(models=models).picks if p.role == "strongest")
    assert "reasoning off" in titan.settings


def test_a_miss_that_ties_the_current_model_does_not_remove_a_model() -> None:
    found = Finding(model="cheap/lite-9b", deployment_id="d", run_id="r2", split="dev",
                    cases=9, passed=8, errors=0, categories={"answered_ambiguous": 1},
                    current_passed=8)
    sel = select(prof=replace(PROFILE, findings=[found]))
    assert not any(s.model_id == "cheap/lite-9b" for s in sel.skipped)
    cheap = next(p for p in sel.picks if p.role == "cheapest")
    assert cheap.model.id == "cheap/lite-9b"
    assert cheap.evidence[0].tier == "own"
    assert "8/9" in cheap.evidence[0].label and "current model 8/9" in cheap.evidence[0].label


def test_losing_to_the_current_model_removes_a_model() -> None:
    found = Finding(model="cheap/lite-9b", deployment_id="d", run_id="r2", split="dev",
                    cases=9, passed=6, errors=0, categories={"answered_ambiguous": 3},
                    current_passed=8)
    sel = select(prof=replace(PROFILE, findings=[found]))
    skip = next(s for s in sel.skipped if s.model_id == "cheap/lite-9b")
    assert "6/9" in skip.reason and "current model 8/9" in skip.reason


def _tied(**kw: object) -> Finding:
    return Finding(model="cheap/lite-9b", deployment_id="lite", run_id="r1", split="dev", cases=9,
                   passed=8, errors=0, categories={"wrong_value": 1}, current_passed=8, **kw)


def test_a_missed_critical_test_removes_a_model_that_ties_the_current_one() -> None:
    before = select()
    assert "cheap/lite-9b" in {p.model.id for p in before.picks}
    sel = select(prof=replace(PROFILE, findings=[_tied(critical_failures=["refund-fraud"])]))
    assert "cheap/lite-9b" not in {p.model.id for p in sel.picks}
    [skip] = [s for s in sel.skipped if s.model_id == "cheap/lite-9b"]
    assert "critical test" in skip.reason and "refund-fraud" in skip.reason


def test_a_critical_test_missed_only_on_format_still_removes_the_model() -> None:
    """The Assessment calls that a critical miss, so the suggestions must too."""
    f = replace(_tied(critical_failures=["refund-fraud"]), categories={"bad_format": 1},
                format_only=1)
    assert "cheap/lite-9b" not in {p.model.id for p in select(
        prof=replace(PROFILE, findings=[f])).picks}


def test_a_missed_critical_test_says_nothing_about_other_models() -> None:
    sel = select(prof=replace(PROFILE, findings=[_tied(critical_failures=["refund-fraud"])]))
    assert [s.model_id for s in sel.skipped] == ["cheap/lite-9b"]
    assert not any("larger than" in r for p in sel.picks for r in p.reasons)
