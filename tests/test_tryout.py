"""The tryout: with more than three open models, each first takes the three most telling tests, and
only the best three take the rest."""

import time
from dataclasses import replace
from pathlib import Path

import pytest
import yaml

from observatory.contracts import Case, Project, Run, Trial, load_project
from observatory.grading import Grade
from observatory.plan import build_plan
from observatory.report.terminal import CaseResult
from observatory.runner.run import make_provider, resume_run, run_plan, run_workload
from observatory.runner.store import Store
from observatory.selection.profile import profile
from observatory.selection.tryout import Decision, decide, telling
from observatory.web import workspace as ws
from observatory.web.assess import assess


def _case(cid: str, tag: str = "common", critical: bool = False) -> Case:
    return Case.model_validate({
        "id": cid, "group": cid, "split": "dev", "origin": "written", "critical": critical,
        "tags": [tag], "input": {"q": cid}, "confirmed": True,
        "expect": [{"type": "contains", "value": f"right-{cid}"}]})


# --- which tests --------------------------------------------------------------------------------

def test_critical_tests_come_first_then_different_situations() -> None:
    cases = [_case("a"), _case("b"), _case("c", "edge"), _case("d", "trick", critical=True),
             _case("e", "edge")]
    assert telling(cases) == ["d", "a", "c"]


def test_many_critical_tests_are_spread_over_situations_too() -> None:
    cases = [_case("a", "x", True), _case("b", "x", True), _case("c", "y", True),
             _case("d", "z", True)]
    assert telling(cases) == ["a", "c", "d"]


# --- who goes through ---------------------------------------------------------------------------

CASES = [_case("t1", critical=True), _case("t2"), _case("t3")]


def _took(dep: str, marks: str, cost: float = 0.01) -> dict[str, CaseResult]:
    """One mark a test: + right, x wrong, - no answer."""
    out = {}
    for c, mark in zip(CASES, marks, strict=True):
        outcome = {"+": "pass", "x": "fail", "-": "error"}[mark]
        t = Trial(run_id="r", case_id=c.id, deployment_id=dep, attempt=1, input_hash="h",
                  status="error" if mark == "-" else "ok", cost_usd=cost)
        g = Grade(case_id=c.id, deployment_id=dep, outcome=outcome, detail="",
                  category="wrong_value" if mark == "x" else None)
        out[c.id] = CaseResult(g, t, int(mark == "+"), int(mark != "-"), 1)
    return out


def _decide(current: str = "+++", **marks: tuple[str, float]) -> Decision:
    results = {"current": _took("current", current)} | {
        d: _took(d, m, cost) for d, (m, cost) in marks.items()}
    return decide(CASES, set(), results, "current")


def test_most_right_goes_through_and_ties_go_to_the_cheaper_model() -> None:
    d = _decide(dear=("+++", 0.09), cheap=("+++", 0.01), mid=("+++", 0.05), ok=("++x", 0.001),
                last=("+xx", 0.001))
    assert d.finalists == ["cheap", "mid", "dear"]
    assert d.out["ok"].why == "Got 2 of 3 right; the finalists got more"
    assert set(d.out) == {"ok", "last"}


def test_a_tie_lost_on_price_says_so() -> None:
    d = _decide(a=("+++", 1), b=("+++", 2), c=("+++", 3), e=("+++", 4))
    assert d.out["e"].why == "Got 3 of 3 right, but costs more than the finalists"


def _tie(priority: str, scores: dict[str, float] | None = None, marks: str = "+++") -> Decision:
    """Four equally good models: the dearer, the quicker to start but the slower to finish."""
    results = {"current": _took("current", "+++")}
    for i, dep in enumerate("abcd"):
        row = _took(dep, marks if dep == "d" else "+++", 0.01 * (i + 1))
        results[dep] = {c: replace(r, trial=r.trial.model_copy(update={
            "first_content_ms": 900.0 - 100 * i, "total_ms": 1000.0 + 100 * i}))
            for c, r in row.items()}
    return decide(CASES, set(), results, "current", priority, scores)


def test_what_matters_most_settles_a_tie() -> None:
    assert _tie("cost").finalists == ["a", "b", "c"]
    quick = _tie("first_word")
    assert quick.finalists == ["d", "c", "b"]
    assert quick.out["a"].why == "Got 3 of 3 right, but its first word came later"
    done = _tie("full_answer")
    assert done.finalists == ["a", "b", "c"]
    assert done.out["d"].why == "Got 3 of 3 right, but took longer to answer"
    best = _tie("quality", {"a": 10, "b": 20, "c": 30, "d": 40})
    assert best.finalists == ["d", "c", "b"]
    assert best.out["a"].why == "Got 3 of 3 right, but has a lower public score"
    unknown = _tie("quality", {"b": 20, "c": 30, "d": 40})
    assert unknown.out["a"].why == "Got 3 of 3 right, but has no public score"
    assert _tie("quality").finalists == ["a", "b", "c"]  # no scores at all: the cheaper


def test_speed_never_beats_a_right_answer() -> None:
    d = _tie("first_word", marks="++x")
    assert d.finalists == ["c", "b", "a"]
    assert d.out["d"].why == "Got 2 of 3 right; the finalists got more"


def test_a_critical_miss_puts_a_model_out_whatever_its_score() -> None:
    d = _decide(a=("x++", 0.01), b=("+xx", 0.01))
    assert d.finalists == ["b"]
    assert d.out["a"].test == "t1" and "critical test" in d.out["a"].why


def test_a_critical_test_your_own_model_misses_puts_nobody_out() -> None:
    assert _decide("x++", a=("x++", 0.01)).finalists == ["a"]


def test_no_answer_is_never_counted_as_a_wrong_answer() -> None:
    d = _decide(silent=("-++", 0.01), wrong=("+x+", 0.001), dead=("---", 0.001))
    assert d.finalists == ["silent", "wrong"]
    assert d.out["dead"].why == "Its host didn't answer"


def test_a_model_with_nothing_right_never_goes_through() -> None:
    d = _decide("x++", a=("xxx", 0.01))
    assert d.finalists == [] and d.out["a"].why == "Got none of the 3 tests right"


# --- the run ------------------------------------------------------------------------------------

TESTS = ["t1", "t2", "t3", "t4", "t5", "t6"]  # t1 is critical, so it is always in the tryout


def make_project(root: Path, models: dict[str, str], tests: list[str] = TESTS,
                 traffic: int | None = 1000) -> Path:
    """An offline project. `models` maps a name to a mark a test: + right, x wrong, - no answer.
    The first is the current model; each later one costs more than the one before it."""
    obs = root / "app" / ".observatory"
    (obs / "cases").mkdir(parents=True)
    (obs / "offline").mkdir()
    cases = [_case(t, critical=t == "t1").model_dump(mode="json") for t in tests]
    work = {"id": "w", "description": "d", "task_type": "extraction", "request": {"user": "{q}"},
            "traffic": {"calls_per_day": traffic}}
    deps = []
    for i, (name, marks) in enumerate(models.items()):
        deps.append({"id": name, "name": name.title(), "model": f"org/{name}",
                     "role": "candidate" if i else "incumbent",
                     "provider": "offline", "script": f"offline/{name}.yaml",
                     "price": {"input_per_mtok": i or 50, "output_per_mtok": i or 50,
                               "source": "s", "as_of": "2026-12-01"}})
        said = {"+": lambda t: {"text": f"right-{t}"}, "x": lambda t: {"text": "no"},
                "-": lambda t: {"error": "invalid_request"}}
        (obs / "offline" / f"{name}.yaml").write_text(yaml.safe_dump({"version": 1, "responses": {
            t: said[m](t) | {"input_tokens": 100, "output_tokens": 10}
            if m != "-" else said[m](t) for t, m in zip(tests, marks, strict=True)}}))
    for name, data in (("workloads", {"workloads": [work]}), ("deployments", {"deployments": deps}),
                       ("cases/w", {"workload": "w", "cases": cases})):
        (obs / f"{name}.yaml").write_text(yaml.safe_dump({"version": 1} | data, sort_keys=False))
    return obs


FIELD = {"current": "++++++", "slip": "x+++++", "low": "++xxxx", "solid": "++++++",
         "fine": "+++++x", "dear": "++++++"}


def _saved(obs: Path, run_id: str = "r1") -> tuple[Run, dict[str, list[str]]]:
    store = Store(obs / "runs" / "observatory.db")
    try:
        run, took = store.get_run(run_id), {}
        for t in store.trials(run_id):
            took.setdefault(t.deployment_id, []).append(t.case_id)
    finally:
        store.close()
    return run, took


def test_only_finalists_and_the_current_model_take_every_test(tmp_path: Path) -> None:
    obs = make_project(tmp_path, FIELD)
    run_workload(load_project(obs), "w", run_id="r1")
    run, took = _saved(obs)
    assert run.tryout == ["t1", "t2", "t3"] and run.status == "done"
    assert run.finalists == ["solid", "fine", "dear"]  # equal on the tryout, so cheapest first
    assert took["slip"] == took["low"] == ["t1", "t2", "t3"]
    for d in ("current", "solid", "fine", "dear"):  # each test once: tryout answers count
        assert took[d] == TESTS


def test_three_models_or_fewer_skip_the_tryout(tmp_path: Path) -> None:
    few = dict(list(FIELD.items())[:4])
    obs = make_project(tmp_path, few)
    run_workload(load_project(obs), "w", run_id="r1")
    run, took = _saved(obs)
    assert run.tryout == [] and run.finalists is None
    assert all(t == TESTS for t in took.values())


def test_so_few_tests_that_a_tryout_saves_nothing_skip_it(tmp_path: Path) -> None:
    obs = make_project(tmp_path, {k: v[:3] for k, v in FIELD.items()}, TESTS[:3])
    assert build_plan(load_project(obs), "w").tryout == []


def test_nobody_through_stops_the_run_early(tmp_path: Path) -> None:
    obs = make_project(tmp_path, {"current": "++++++"} | {f"m{i}": "x+++++" for i in range(4)})
    run_workload(load_project(obs), "w", run_id="r1")
    run, took = _saved(obs)
    assert run.finalists == [] and run.status == "done"
    assert all(t == ["t1", "t2", "t3"] for t in took.values())


def _priced(obs: Path) -> Project:
    """The same project as if its models were remote, so the plan prices every call."""
    path = obs / "deployments.yaml"
    data = yaml.safe_load(path.read_text())
    for d in data["deployments"]:
        d |= {"provider": "openai_compat", "base_url": "https://example.test/v1",
              "api_key_env": "NO_SUCH_KEY"}
        d.pop("script")
    path.write_text(yaml.safe_dump(data))
    return load_project(obs)


def test_the_plan_covers_the_three_dearest_finalists_and_no_more(tmp_path: Path) -> None:
    plan = build_plan(_priced(make_project(tmp_path, FIELD)), "w", budget_usd=1)
    assert plan.requests == 6 + 5 * 3 + 3 * 3
    by = {d.id: d for d in plan.deployments}
    dearest = ["solid", "fine", "dear"]
    for kind in ("typical_usd", "ceiling_usd"):
        whole = sum(getattr(d, kind) for d in plan.deployments)
        spared = sum(getattr(by[d], f"rest_{kind}") for d in by
                     if d not in dearest and d != "current")
        assert getattr(plan, kind) == pytest.approx(whole - spared)
        assert 0 < spared < whole


def test_a_run_stopped_in_the_tryout_picks_up_where_it_was(tmp_path: Path) -> None:
    obs = make_project(tmp_path, FIELD)
    calls = 0

    class Stops:
        def __init__(self, inner: object) -> None:
            self.inner = inner

        def __getattr__(self, name: str) -> object:
            return getattr(self.inner, name)

        def stream(self, request: object) -> object:
            nonlocal calls
            calls += 1
            if calls == 8:
                raise KeyboardInterrupt
            return self.inner.stream(request)

    with pytest.raises(KeyboardInterrupt):
        run_workload(load_project(obs), "w", run_id="r1",
                     provider_factory=lambda d, root: Stops(make_provider(d, root)))
    assert _saved(obs)[0].finalists is None
    resume_run(load_project(obs), "r1")
    run, took = _saved(obs)
    assert run.status == "done" and run.finalists == ["solid", "fine", "dear"]
    assert sum(map(len, took.values())) == 6 * 4 + 3 * 2 + 1  # one call was sent twice


def test_a_call_with_no_known_result_in_the_tryout_still_shows_at_the_end(tmp_path: Path) -> None:
    obs = make_project(tmp_path, FIELD)
    run_workload(load_project(obs), "w", run_id="r1")
    store = Store(obs / "runs" / "observatory.db")
    lost = next(t for t in store.trials("r1") if t.deployment_id == "low")
    store.finish_trial(lost.model_copy(update={"status": "sent"}))  # as if the app had died there
    store.close()
    resume_run(load_project(obs), "r1")
    assert _saved(obs)[0].status == "uncertain"


# --- what it says afterwards --------------------------------------------------------------------

def _assessed(tmp_path: Path, models: dict[str, str] = FIELD) -> tuple[Path, dict]:
    obs = make_project(tmp_path, models)
    run_workload(load_project(obs), "w", run_id="r1")
    return obs, assess(load_project(obs), "r1")


def test_the_assessment_compares_finalists_and_lists_the_rest(tmp_path: Path) -> None:
    _, a = _assessed(tmp_path)
    assert {m["id"] for m in a["models"]} == {"current", "solid", "fine", "dear"}
    assert all(m["total"] == 6 for m in a["models"])
    assert a["best"] == "solid" and a["tryout"] == ["t1", "t2", "t3"]
    assert [(o["id"], o["passed"], o["total"], o["why"], o["test"]) for o in a["out"]] == [
        ("slip", 2, 3, "Missed a critical test your model got right", "t1"),
        ("low", 2, 3, "Got 2 of 3 right; the finalists got more", None)]
    assert set(a["grid"]["slip"]) == {"t1", "t2", "t3"}  # its answers can still be read


def test_nobody_through_is_said_plainly(tmp_path: Path) -> None:
    _, a = _assessed(tmp_path, {"current": "++++++"} | {f"m{i}": "x+++++" for i in range(4)})
    assert a["headline"] == "Keep Current." and a["best"] is None and a["health"] is None
    assert "None of the 4 open models" in a["subline"]
    assert len(a["out"]) == 4 and len(a["tests"]) == 3 and a["next"]["action"] == "models"


def test_without_a_tryout_nothing_is_listed_as_out(tmp_path: Path) -> None:
    _, a = _assessed(tmp_path, dict(list(FIELD.items())[:4]))
    assert a["out"] == [] and a["tryout"] == [] and len(a["models"]) == 4


def test_going_out_is_remembered_on_the_tests_it_took(tmp_path: Path) -> None:
    obs, _ = _assessed(tmp_path)
    found = {f.model: f for f in profile(load_project(obs), "w").findings}
    assert len(found) == 5
    slip, low, solid = (found[f"org/{m}"] for m in ("slip", "low", "solid"))
    assert (slip.cases, slip.passed, slip.current_passed) == (3, 2, 3)
    assert slip.critical_failures == ["t1"]
    assert (low.cases, low.passed, low.current_passed) == (3, 2, 3)
    assert (solid.cases, solid.passed, solid.current_passed) == (6, 6, 6)


def test_the_live_page_knows_who_went_out_and_what_is_left(tmp_path: Path) -> None:
    obs, a = _assessed(tmp_path)
    s = ws.run_status(obs.parent, "r1")
    assert s["tryout"] == ["t1", "t2", "t3"] and s["finalists"] == ["solid", "fine", "dear"]
    assert s["out"] == {o["id"]: o["why"] for o in a["out"]}
    assert s["planned"] == s["finished"] == 6 * 3 + 4 * 3


def test_a_run_that_could_pass_the_limit_does_not_start(tmp_path: Path) -> None:
    """The page promises not to start one; it used to start and stop part way."""
    obs = make_project(tmp_path, FIELD)
    _priced(obs)
    with pytest.raises(ws.WorkspaceError, match="limit"):
        ws.start_run(obs.parent, "w", 0.000001)


def test_a_run_is_judged_by_the_priority_it_was_started_with(tmp_path: Path) -> None:
    """Changing it afterwards must not change who went out of a finished run."""
    obs, a = _assessed(tmp_path)
    path = obs / "workloads.yaml"
    data = yaml.safe_load(path.read_text())
    data["workloads"][0]["priority"] = "first_word"
    path.write_text(yaml.safe_dump(data))
    b = assess(load_project(obs), "r1")
    assert b["priority"] == "cost" and b["out"] == a["out"] and b["best"] == a["best"]


def test_what_matters_most_is_not_part_of_what_a_run_sends(tmp_path: Path) -> None:
    """Changing it must not make an earlier plan look out of date."""
    project = load_project(make_project(tmp_path, FIELD))
    w = project.workload("w")
    quick = replace(project, workloads=[w.model_copy(update={"priority": "first_word"})])
    assert build_plan(project, "w").workload_hash == build_plan(quick, "w").workload_hash


# --- giving one that went out the full test -----------------------------------------------------

def _finished(obs: Path, run_id: str = "r1") -> dict:
    for _ in range(200):
        if ws.run_status(obs.parent, run_id)["done"]:
            break
        time.sleep(0.01)
    s = ws.run_status(obs.parent, run_id)
    assert s["done"] and s["error"] is None
    return s


def _full(obs: Path, model: str) -> dict:
    ws.full_test(obs.parent, "r1", model)
    _finished(obs)
    return assess(load_project(obs), "r1")


def test_a_model_that_went_out_can_take_the_rest(tmp_path: Path) -> None:
    obs, a = _assessed(tmp_path)
    assert [(o["id"], o["rest_calls"]) for o in a["out"]] == [("slip", 3), ("low", 3)]
    b = _full(obs, "slip")
    slip = next(m for m in b["models"] if m["id"] == "slip")
    assert (slip["passed"], slip["total"]) == (5, 6) and [o["id"] for o in b["out"]] == ["low"]
    _, took = _saved(obs)
    assert took["slip"] == TESTS and len(took["current"]) == 6  # nothing is sent twice


def test_when_nobody_went_on_the_current_model_takes_the_rest_too(tmp_path: Path) -> None:
    obs, a = _assessed(tmp_path, {"current": "++++++"} | {f"m{i}": "x+++++" for i in range(4)})
    assert a["out"][0]["rest_calls"] == 6
    b = _full(obs, a["out"][0]["id"])
    assert [m["total"] for m in b["models"]] == [6, 6] and len(b["tests"]) == 6


def test_the_full_test_uses_the_runs_own_tests_and_models(tmp_path: Path) -> None:
    obs, _ = _assessed(tmp_path)
    for name, key, keep in (("deployments", "deployments", 1), ("cases/w", "cases", 5)):
        path = obs / f"{name}.yaml"
        data = yaml.safe_load(path.read_text())
        data[key] = data[key][:keep]
        path.write_text(yaml.safe_dump(data))
    assert next(m for m in _full(obs, "slip")["models"] if m["id"] == "slip")["total"] == 6


def test_the_full_test_says_its_cost_and_raises_the_limit_by_just_that(tmp_path: Path) -> None:
    obs = make_project(tmp_path, FIELD)
    plan = build_plan(_priced(obs), "w", budget_usd=1)
    slip = next(d for d in plan.deployments if d.id == "slip")
    run_workload(load_project(obs), "w", run_id="r1", budget_usd=plan.ceiling_usd,
                 provider_factory=lambda d, root: make_provider(d.model_copy(update={
                     "provider": "offline", "script": f"offline/{d.id}.yaml"}), root))
    out = assess(load_project(obs), "r1")["out"]
    assert next(o for o in out if o["id"] == "slip")["rest_usd"] == slip.rest_ceiling_usd > 0
    ws.full_test(obs.parent, "r1", "slip")
    assert _saved(obs)[0].budget_usd == pytest.approx(plan.ceiling_usd + slip.rest_ceiling_usd)


def test_only_a_model_that_went_out_can_be_given_the_rest(tmp_path: Path) -> None:
    obs, _ = _assessed(tmp_path)
    for model in ("solid", "current", "nobody"):
        with pytest.raises(ws.WorkspaceError):
            ws.full_test(obs.parent, "r1", model)


# --- choosing who goes on -----------------------------------------------------------------------

def _waiting(tmp_path: Path, models: dict[str, str] = FIELD) -> Path:
    obs = make_project(tmp_path, models)
    p = load_project(obs)
    run_plan(p, build_plan(p, "w"), run_id="r1", wait=True)
    return obs


def test_the_run_waits_after_the_tryout_and_sends_nothing_more(tmp_path: Path) -> None:
    obs = _waiting(tmp_path)
    run, took = _saved(obs)
    assert run.status == "waiting" and run.finalists is None
    assert all(t == ["t1", "t2", "t3"] for t in took.values()) and len(took) == 6
    s = ws.run_status(obs.parent, "r1")
    assert s["waiting"] and not s["done"]
    line = s["lineup"]
    assert line["through"] == ["solid", "fine", "dear"]  # the order the rules put them in
    assert s["out"] == {"slip": "Missed a critical test your model got right",
                        "low": "Got 2 of 3 right; the finalists got more"}
    assert {d: e["calls"] for d, e in line["each"].items()} == dict.fromkeys(FIELD, 3)
    assert line["critical"] == ["t1"] and s["models"] == list(FIELD) and s["tests"] == TESTS
    slip = line["answers"]["slip"]["t1"]  # why it went out can be read, beside the current model
    assert (slip["kind"], slip["answer"]) == ("wrong", "no") and "right-t1" in slip["detail"]
    assert line["answers"]["current"]["t1"]["answer"] == "right-t1"


def test_without_a_tryout_a_run_never_waits(tmp_path: Path) -> None:
    obs = _waiting(tmp_path, dict(list(FIELD.items())[:4]))
    run, took = _saved(obs)
    assert run.status == "done" and all(t == TESTS for t in took.values())


def test_the_final_runs_with_the_models_you_approve(tmp_path: Path) -> None:
    obs = _waiting(tmp_path)
    ws.start_final(obs.parent, "r1", ["slip", "dear", "solid"])
    s = _finished(obs)
    run, took = _saved(obs)
    assert run.status == "done" and run.finalists == ["solid", "dear", "slip"]  # best first
    assert took["slip"] == took["solid"] == took["dear"] == took["current"] == TESTS
    assert took["fine"] == took["low"] == ["t1", "t2", "t3"]
    assert s["finished"] == s["planned"] == 6 * 3 + 4 * 3 and s["lineup"] is None
    assert s["out"]["fine"] == "You left it out of the final"


def test_a_waiting_run_finishes_on_the_tests_it_started_with(tmp_path: Path) -> None:
    obs = _waiting(tmp_path)
    path = obs / "cases" / "w.yaml"
    data = yaml.safe_load(path.read_text())
    data["cases"] = data["cases"][1:4]
    data["cases"][0]["critical"] = True
    path.write_text(yaml.safe_dump(data, sort_keys=False))
    ws.start_final(obs.parent, "r1", ["solid", "fine", "dear"])
    s = _finished(obs)
    run, took = _saved(obs)
    assert run.status == "done" and s["error"] is None
    assert took["solid"] == took["current"] == s["tests"] == TESTS


def test_the_assessment_says_when_you_changed_who_went_on(tmp_path: Path) -> None:
    """A choice of yours must never read as something the rules decided."""
    obs = _waiting(tmp_path)
    ws.start_final(obs.parent, "r1", ["solid", "slip"])
    _finished(obs)
    a = assess(load_project(obs), "r1")
    assert a["brought_back"] == [
        {"id": "slip", "name": "Slip", "why": "Missed a critical test your model got right"}]
    assert {o["id"]: o["why"] for o in a["out"]}["fine"] == "You left it out of the final"
    assert next(m for m in a["models"] if m["id"] == "slip")["verdict"] == "not_yet"
    _full(obs, "fine")  # one you left out can still take the rest
    assert "fine" in {m["id"] for m in assess(load_project(obs), "r1")["models"]}


def test_the_rules_own_choice_is_not_called_yours(tmp_path: Path) -> None:
    obs = _waiting(tmp_path)
    ws.start_final(obs.parent, "r1", ["dear", "fine", "solid"])
    _finished(obs)
    a = assess(load_project(obs), "r1")
    assert a["brought_back"] == [] and [o["id"] for o in a["out"]] == ["slip", "low"]


def test_you_can_stop_after_the_tryout(tmp_path: Path) -> None:
    obs = _waiting(tmp_path)
    ws.start_final(obs.parent, "r1", [])
    s = _finished(obs)
    assert s["finished"] == s["planned"] == 6 * 3
    a = assess(load_project(obs), "r1")
    assert a["headline"] == "No verdict yet." and "stopped after the tryout" in a["subline"]
    assert "None of the" not in a["subline"]  # three of them did get through


def test_when_nobody_gets_through_you_can_still_bring_one_back(tmp_path: Path) -> None:
    obs = _waiting(tmp_path, {"current": "++++++"} | {f"m{i}": "x+++++" for i in range(4)})
    assert ws.run_status(obs.parent, "r1")["lineup"]["through"] == []
    ws.start_final(obs.parent, "r1", ["m2"])
    _finished(obs)
    _, took = _saved(obs)
    assert took["m2"] == took["current"] == TESTS and len(took["m1"]) == 3


def test_a_final_is_only_for_a_waiting_run_and_its_own_models(tmp_path: Path) -> None:
    obs = _waiting(tmp_path)
    for models in (["nobody"], ["current"]):
        with pytest.raises(ws.WorkspaceError):
            ws.start_final(obs.parent, "r1", models)
    ws.start_final(obs.parent, "r1", ["solid"])
    with pytest.raises(ws.WorkspaceError, match="waiting"):  # a second click sends nothing twice
        ws.start_final(obs.parent, "r1", ["solid"])
    _finished(obs)


def test_a_bigger_final_never_passes_the_limit_unasked(tmp_path: Path) -> None:
    obs = make_project(tmp_path, FIELD)
    p = _priced(obs)
    plan = build_plan(p, "w", budget_usd=1)
    plan = build_plan(p, "w", budget_usd=plan.ceiling_usd)
    run_plan(p, plan, run_id="r1", wait=True, provider_factory=lambda d, root: make_provider(
        d.model_copy(update={"provider": "offline", "script": f"offline/{d.id}.yaml"}), root))
    line = ws.run_status(obs.parent, "r1")["lineup"]
    assert line["limit_usd"] == pytest.approx(plan.ceiling_usd)
    everyone = [d for d in FIELD if d != "current"]
    most = line["spent_usd"] + sum(line["each"][d]["max_usd"] for d in FIELD)
    # answers in the tryout were short, so squeeze the limit to what would be passed
    store = Store(obs / "runs" / "observatory.db")
    run = store.get_run("r1")
    run.budget_usd = most * 0.9
    store.update_run(run)
    store.close()
    for limit in (None, most * 0.95):
        with pytest.raises(ws.WorkspaceError, match="limit"):
            ws.start_final(obs.parent, "r1", everyone, limit)
    assert _saved(obs)[0].status == "waiting"  # refused, so still yours to decide
    ws.start_final(obs.parent, "r1", everyone, most * 1.01)
    assert _saved(obs)[0].budget_usd == pytest.approx(most * 1.01)


def test_a_waiting_run_can_be_found_again(tmp_path: Path) -> None:
    obs = _waiting(tmp_path)
    assert ws.open_run(obs.parent, "w") == {"run_id": "r1", "waiting": True}
    ws.start_final(obs.parent, "r1", ["solid"])
    _finished(obs)
    assert ws.open_run(obs.parent, "w") == {"run_id": None, "waiting": False}
    assert ws.open_run(obs.parent, "other")["run_id"] is None


def test_changing_the_tests_while_it_waits_does_not_change_the_run(tmp_path: Path) -> None:
    obs = _waiting(tmp_path)
    path = obs / "cases" / "w.yaml"
    data = yaml.safe_load(path.read_text())
    data["cases"] = data["cases"][:4]
    path.write_text(yaml.safe_dump(data))
    ws.start_final(obs.parent, "r1", ["solid"])
    _finished(obs)
    assert _saved(obs)[1]["solid"] == TESTS


def test_what_a_tryout_showed_counts_even_if_you_never_ran_the_final(tmp_path: Path) -> None:
    found = {f.model for f in profile(load_project(_waiting(tmp_path)), "w").findings}
    assert {"org/slip", "org/solid"} <= found


def test_a_tryout_that_ends_while_the_page_asks_is_never_called_done(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    obs = _waiting(tmp_path)
    store = Store(obs / "runs" / "observatory.db")
    ended = store.get_run("r1")
    store.update_run(ended.model_copy(update={"status": "running"}))
    store.close()
    state = {"planned": 18, "error": None, "done": False}
    monkeypatch.setitem(ws._RUNNING, "r1", state)
    read = Store.trials

    def ends_now(self: Store, run_id: str) -> list[Trial]:
        out = read(self, run_id)
        state["done"] = True
        return out

    monkeypatch.setattr(Store, "trials", ends_now)
    s = ws.run_status(obs.parent, "r1")
    assert not s["done"] and not s["waiting"]  # ask again and it will know


# --- why a model gave no answer -----------------------------------------------------------------

RETIRED = "model: claude-sonnet-4-5 was not found. It was retired on 2026-11-30."


@pytest.mark.parametrize(("error", "said"), [
    ('HTTP 404: {"type":"error","error":{"type":"not_found_error","message":"' + RETIRED + '"}}',
     RETIRED),
    ('HTTP 400: {"error":{"message":"Provider returned error","code":400,"metadata":{"raw":'
     '"{\\"error\\":{\\"message\\":\\"temperature is not supported\\"}}"}}}',
     "temperature is not supported"),
    ('HTTP 400: {"error":{"message":"Provider returned error","metadata":{"raw":"too busy"}}}',
     "too busy"),
    ('HTTP 400: {"error": {"message": "say \\"no\\" twice", "more": "cut off he',
     'say "no" twice'),  # only the start of a long error is kept
    ('HTTP 400: {"error":"plain words"}', "plain words"),
    ("HTTP 502: <html>Bad gateway</html>", "HTTP 502: <html>Bad gateway</html>"),
    ("ConnectError: no route", "ConnectError: no route"),
    ("HTTP 500: [1, 2]", "HTTP 500: [1, 2]"),
])
def test_an_error_is_told_in_the_providers_own_words(error: str, said: str) -> None:
    assert ws._said(error) == said


def test_the_run_says_who_gave_no_answer_and_why(tmp_path: Path) -> None:
    obs = _waiting(tmp_path, FIELD | {"current": "------", "low": "+-++++"})
    s = ws.run_status(obs.parent, "r1")
    failed = s["failed"]
    assert set(failed) == {"current", "low"} and failed["current"]["count"] == 3
    assert all(f["count"] == s["stats"][d]["errors"] for d, f in failed.items())
    assert failed["current"]["said"] and failed["current"]["by"] is None  # offline: no provider


@pytest.mark.parametrize(("base", "by"), [
    ("https://api.anthropic.com", "Anthropic"), ("https://openrouter.ai/api/v1", "OpenRouter"),
    ("http://localhost:11434/v1", "localhost")])
def test_the_provider_is_named(base: str, by: str) -> None:
    assert ws._provider(base) == by
