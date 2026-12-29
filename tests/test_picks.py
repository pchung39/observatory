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


def select(models=MODELS, endpoints=ENDPOINTS, prof: Profile = PROFILE, priority="quality"):
    cat = Catalog.model_validate({"version": 1, "fetched_at": AT, "models": models,
                                  "endpoints": endpoints})
    elig = eligible(resolve(cat, []), prof, Constraints(), load_licenses(), now=AT)
    return choose(elig, prof, priority)


def ids(sel) -> list[str]:
    return [p.model.id for p in sel.picks]


def found(mid: str, passed: int, cases: int = 9, **kw: object) -> Finding:
    return Finding(**{"model": mid, "deployment_id": "d", "run_id": "r1", "split": "dev",
                      "cases": cases, "passed": passed, "errors": 0, "categories": {},
                      "current_passed": cases} | kw)


def after(*findings: Finding):
    return select(prof=replace(PROFILE, findings=list(findings)))


# --- the field ----------------------------------------------------------------------------------

def crowd(n: int, **kw: object) -> tuple[list[dict], list[dict]]:
    """n unrelated large models, dearer and better scored as they go."""
    return ([m(f"org{i}/m{i:02d}", 200 + i, aa=10 + i, **kw) for i in range(n)],
            [e(f"org{i}/m{i:02d}", "H", 0.02 * (i + 1)) for i in range(n)])


def test_everything_that_fits_gets_to_try_when_there_is_room_cheapest_first() -> None:
    """A 3B model is no longer too small to be given a chance."""
    assert ids(select()) == ["tiny/micro-3b", "cheap/lite-9b", "mist/small-24b",
                             "big/titan-mini-30b", "deep/seeker-200b", "fan/tune-12b",
                             "big/titan-400b"]


def test_half_go_to_the_best_scores_and_half_to_one_of_each_size() -> None:
    models, endpoints = crowd(20)
    small = [m("a/one-3b", 3), m("b/two-8b", 8), m("c/three-24b", 24), m("d/four-70b", 70),
             m("f/five-300b", 300)]
    hosts = [e("a/one-3b", "H", 0.01), e("b/two-8b", "H", 0.05), e("b/two-8b", "I", 0.06),
             e("c/three-24b", "H", 0.1), e("d/four-70b", "H", 0.2),
             e("f/five-300b", "H", 0.3), e("f/five-300b", "I", 0.31)]
    got = set(ids(select(models + small, endpoints + hosts)))
    assert got == {"org16/m16", "org17/m17", "org18/m18", "org19/m19",  # the best scores
                   "b/two-8b", "c/three-24b", "d/four-70b", "f/five-300b"}  # most hosts, by size


def test_a_recent_model_beats_an_old_one_with_more_hosts() -> None:
    models, endpoints = crowd(20, released="2026-12-01")
    pair = [m("a/old-8b", 8, released="2024-07-01"), m("b/new-8b", 8, released="2026-08-01"),
            m("c/three-24b", 24), m("d/four-70b", 70)]
    hosts = [e("a/old-8b", h, 0.05) for h in "HIJ"] + [e(x["id"], "H", 0.05) for x in pair[1:]]
    got = ids(select(models + pair, endpoints + hosts))
    assert "b/new-8b" in got and "a/old-8b" not in got


def test_near_twins_from_one_family_do_not_both_take_a_place() -> None:
    models = [m("same/v1-300b", 300, aa=30), m("same/v2-300b", 300, aa=40), m("same/s-30b", 30),
              m("same/xs-3b", 3)]
    got = ids(select(models, [e(x["id"], "H", 0.1) for x in models]))
    assert "same/v2-300b" in got and "same/v1-300b" not in got and len(got) == 2


def test_lineage_follows_the_base_model_and_normalises_org_names() -> None:
    by_id = {x["id"]: x for x in MODELS}
    from observatory.contracts.catalog import CatalogModel
    tune = CatalogModel.model_validate(by_id["fan/tune-12b"])
    seeker = CatalogModel.model_validate(by_id["deep/seeker-200b"])
    assert lineage(tune) == lineage(seeker) == "deep"


# --- what matters most --------------------------------------------------------------------------

def speeds(n: int = 6) -> tuple[list[dict], list[dict]]:
    """n models of each size. The later ones are dearer, start sooner and write slower."""
    models, endpoints = [], []
    for size, b in {"s": 8, "m": 30, "l": 100, "x": 300}.items():
        for i in range(n):
            mid = f"{size}{i}/m-{b}b"
            models.append(m(mid, b))
            endpoints.append(e(mid, "H", 0.05 * (i + 1), latency_ms=1000 - 100 * i,
                               throughput_tps=200 / (i + 1)))
    return models, endpoints


def first(priority: str, **kw: object) -> dict[str, str]:
    """The models that got a place for the priority, and the fact shown for each."""
    sel = select(*speeds(), priority=priority, **kw)
    assert len(sel.picks) == 8
    return {p.model.id: p.why for p in sel.picks if p.way == "priority"}


def test_low_cost_takes_the_cheapest_of_each_size() -> None:
    """The cheapest four overall could all be tiny."""
    assert set(first("cost")) == {"s0/m-8b", "m0/m-30b", "l0/m-100b", "x0/m-300b"}
    assert first("cost")["s0/m-8b"] == "$0.005 per 1,000 calls"


def test_a_fast_first_word_takes_the_shortest_waits() -> None:
    assert first("first_word") == {f"{s}5/m-{b}b": "0.50 s to first word"
                                   for s, b in (("s", 8), ("m", 30), ("l", 100), ("x", 300))}


def test_a_fast_full_answer_counts_the_wait_and_the_writing() -> None:
    prof = replace(PROFILE, output_tokens_typical=400)  # 1 s + 400/200 beats 0.5 s + 400/33
    got = first("full_answer", prof=prof)
    assert got["s0/m-8b"] == "3.0 s for a full answer" and len(got) == 4
    short = replace(PROFILE, output_tokens_typical=5)
    assert "s5/m-8b" in first("full_answer", prof=short)


def test_a_speed_priority_runs_each_model_on_its_fastest_host() -> None:
    hosts = [e("deep/seeker-200b", "Cheap", 0.40, latency_ms=900, throughput_tps=40),
             e("deep/seeker-200b", "Quick", 0.90, latency_ms=200, throughput_tps=50),
             e("deep/seeker-200b", "Writer", 0.80, latency_ms=500, throughput_tps=900),
             e("deep/seeker-200b", "Silent", 0.35)]
    prof = replace(PROFILE, output_tokens_typical=400)
    for priority, host in {"cost": "Silent", "quality": "Silent", "first_word": "Quick",
                           "full_answer": "Writer"}.items():
        pick, = select([MODELS[2]], hosts, prof, priority).picks
        assert pick.candidate.endpoint.provider == host, priority


def test_a_model_with_no_known_speed_never_claims_one() -> None:
    sel = select(priority="first_word")
    assert sel.picks and {p.way for p in sel.picks} == {"size"}
    assert all(p.fact is None for p in sel.picks)


def test_your_own_results_still_come_before_the_priority() -> None:
    prof = replace(PROFILE, findings=[found("s3/m-8b", 9)])
    pick, = [p for p in select(*speeds(), prof, "first_word").picks if p.way == "yours"]
    assert pick.model.id == "s3/m-8b" and pick.fact == "0.70 s to first word"


# --- your own results come first ----------------------------------------------------------------

def test_a_model_that_passed_your_tests_always_gets_a_place() -> None:
    """Even a tiny one with no public score, in a crowded field."""
    models, endpoints = crowd(40)
    prof = replace(PROFILE, findings=[found("org30/m30", 9, current_passed=8)])
    assert "org30/m30" not in ids(select(models, endpoints))
    sel = select(models, endpoints, prof)
    assert ids(sel).count("org30/m30") == 1 and len(sel.picks) == 8
    pick = next(p for p in sel.picks if p.model.id == "org30/m30")
    assert pick.way == "yours" and pick.why == "9 of 9 right last time"


def test_old_favourites_leave_room_for_new_models() -> None:
    models, endpoints = crowd(40)
    known = [found(f"org{i}/m{i:02d}", 9) for i in range(6)]
    sel = select(models, endpoints, replace(PROFILE, findings=known))
    assert [p.way for p in sel.picks].count("yours") == 3 and len(sel.picks) == 8


def test_falling_short_of_the_current_model_rules_a_model_out() -> None:
    sel = after(found("cheap/lite-9b", 6, current_passed=8))
    assert "cheap/lite-9b" not in ids(sel)
    assert [(s.model_id, s.why) for s in sel.skipped] == [
        ("cheap/lite-9b", "got 6 of 9 right; your model got 8")]


def test_a_tie_does_not_rule_a_model_out() -> None:
    sel = after(found("cheap/lite-9b", 8, current_passed=8))
    assert "cheap/lite-9b" in ids(sel) and sel.skipped == []


def test_a_missed_critical_test_rules_out_that_model_and_no_other() -> None:
    sel = after(found("mist/small-24b", 8, current_passed=8, critical_failures=["refund-fraud"]))
    assert set(ids(select())) - set(ids(sel)) == {"mist/small-24b"}  # smaller ones keep a place
    assert [(s.model_id, s.why) for s in sel.skipped] == [
        ("mist/small-24b", "missed the critical test refund-fraud")]


def test_a_host_that_did_not_answer_is_not_a_model_that_was_wrong() -> None:
    assert "cheap/lite-9b" in ids(after(found("cheap/lite-9b", 7, errors=2)))


# --- each pick ----------------------------------------------------------------------------------

def test_host_choice_prefers_higher_precision_within_ten_percent() -> None:
    seeker = next(p for p in select().picks if p.model.id == "deep/seeker-200b")
    assert seeker.candidate.endpoint.provider == "HostB"  # bf16 at +5%
    assert seeker.other_hosts == 1


def test_each_pick_has_a_cost_a_reason_and_its_risks() -> None:
    by = {p.model.id: p for p in select().picks}
    titan = by["big/titan-400b"]
    assert titan.monthly_savings == PROFILE.monthly_cost - titan.monthly_cost
    assert (titan.way, titan.why, titan.score) == ("priority", "Score 40", 40)
    micro = by["tiny/micro-3b"]
    assert (micro.way, micro.why, micro.score) == ("size", "Small, 3B", None)
    for risk in ("one host", "fp8", "not yet reviewed"):
        assert any(risk in r for r in titan.risks)
    assert not any("one host" in r for r in by["cheap/lite-9b"].risks)


def test_a_model_picked_for_its_size_never_claims_its_score() -> None:
    """It may have a public score, but that is not how it got its place."""
    models, endpoints = crowd(40)
    models = [{**x, "scores": m("a/b", 1, aa=50 - i)["scores"]} for i, x in enumerate(models)]
    picks = select(models, endpoints).picks
    assert [p.way for p in picks].count("priority") == 4 == [p.way for p in picks].count("size")
    lowest = min(p.score for p in picks if p.way == "priority")
    for p in picks:
        if p.way == "size":
            assert p.score <= lowest and "core" not in p.why and p.why.endswith("B")


def test_a_size_nobody_published_is_not_guessed() -> None:
    models = [*MODELS, m("tiny/micro", None)]
    micro = next(p for p in select(models, [*ENDPOINTS, e("tiny/micro", "HostA", 0.01)]).picks
                 if p.model.id == "tiny/micro")
    assert micro.why == "Size not published"


def test_a_size_is_the_one_in_the_models_name() -> None:
    sizes = {"tiny/micro-3b": 3.85, "mist/small-24b": 27.78}  # as counted, with its extra parts
    models = [{**x, "params_b": sizes.get(x["id"], x["params_b"])} for x in MODELS]
    why = {p.model.id: p.why for p in select(models=models).picks}
    assert why["tiny/micro-3b"] == "Small, 3B" and why["mist/small-24b"] == "Medium, 24B"


def test_picks_are_deterministic() -> None:
    assert ids(select()) == ids(select())


def test_optional_reasoning_is_turned_off() -> None:
    models = [{**x, "reasoning": "optional"} if x["id"] == "big/titan-400b" else x for x in MODELS]
    titan = next(p for p in select(models=models).picks if p.model.id == "big/titan-400b")
    assert "reasoning off" in titan.settings


def test_nothing_left_to_try_is_said() -> None:
    sel = select(models=MODELS[:1], endpoints=ENDPOINTS[:1],
                 prof=replace(PROFILE, findings=[found("big/titan-400b", 1)]))
    assert sel.picks == [] and "already been tested" in sel.shortfall[0]
