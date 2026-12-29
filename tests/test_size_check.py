"""The size check: every size of the models that took all your tests takes them too, and fixed
rules say which size fits. The families here have a known breaking point."""

import sqlite3
from datetime import UTC, datetime
from pathlib import Path

import pytest
import yaml
from test_picks import e, m
from test_tryout import FIELD, TESTS, _finished, _saved, make_project

from observatory.contracts import load_project
from observatory.contracts.catalog import Catalog
from observatory.plan import load_plan
from observatory.runner.run import run_workload
from observatory.runner.store import Store
from observatory.selection.deploy import deployment_for
from observatory.web import sizecheck
from observatory.web import workspace as ws
from observatory.web.assess import assess

NOW = datetime.now(UTC)


def listed(prices: dict[str, float], **kw: dict) -> Catalog:
    """A model list: names under org/, with a price for each. `kw` changes a model's one host."""
    ids = {n: f"org/{n}" for n in prices}
    return Catalog.model_validate({
        "version": 1, "fetched_at": NOW,
        "models": [m(i, None, name=n.title()) for n, i in ids.items()],
        "endpoints": [e(i, "Host", prices[n]) | kw.get(n.replace("-", "_"), {})
                      for n, i in ids.items()]})


@pytest.fixture
def sized(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """Run `took`, with a list that also has the models of `rest`. Both map a name to its marks."""
    def make(took: dict[str, str], rest: dict[str, str], prices: dict[str, float] | None = None,
             priority: str = "cost", **hosts: dict) -> Path:
        obs = make_project(tmp_path, took)
        path = obs / "workloads.yaml"
        data = yaml.safe_load(path.read_text())
        data["workloads"][0]["priority"] = priority
        path.write_text(yaml.safe_dump(data))
        for name, marks in rest.items():
            (obs / "offline" / f"{name}.yaml").write_text(yaml.safe_dump({
                "version": 1, "responses": {
                    t: {"text": f"right-{t}" if x == "+" else "no", "input_tokens": 100,
                        "output_tokens": 10} for t, x in zip(TESTS, marks, strict=True)}}))
        names = [n for n in took if n != "current"] + list(rest)
        cat = listed({n: (prices or {}).get(n, 1.0) for n in names}, **hosts)
        monkeypatch.setattr(ws, "_catalog", lambda *a: (cat, []))
        real = sizecheck.deployment_for
        monkeypatch.setattr(sizecheck, "deployment_for", lambda *a, **k: (
            d := real(*a, **k)).model_copy(update={
                "id": d.model.split("/")[1], "provider": "offline",
                "script": f"offline/{d.model.split('/')[1]}.yaml"}))
        run_workload(load_project(obs), "w", run_id="r1")
        return obs
    return make


def check(obs: Path) -> dict:
    return sizecheck.size_check(obs.parent, "r1")


def try_all(obs: Path) -> dict:
    sizecheck.start(obs.parent, "r1")
    _finished(obs)
    return check(obs)


def states(family: dict) -> list[tuple[str, str]]:
    return [(r["label"], r["state"]) for r in family["rows"]]


BREAKS_AT_9 = {"q3-3b": "+xxxxx", "q3-9b": "+++++x", "q3-70b": "++++++"}


def test_it_offers_every_other_size_with_what_testing_them_takes(sized) -> None:
    c = check(sized({"current": "++++++", "q3-27b": "++++++"}, BREAKS_AT_9))
    [f] = c["families"]
    assert f["name"] == "Q3" and f["fit"] is None  # nothing is claimed before they are tested
    assert states(f) == [("3B", "ready"), ("9B", "ready"), ("27B", "tested"), ("70B", "ready")]
    assert c["offer"]["sizes"] == 3 and c["offer"]["calls"] == 18  # not a tryout: every test


def test_every_size_takes_every_test_and_nothing_is_sent_twice(sized) -> None:
    obs = sized({"current": "++++++", "q3-27b": "++++++"}, BREAKS_AT_9)
    before = _saved(obs)[0]
    c = try_all(obs)
    run, took = _saved(obs)
    assert c["offer"] is None and all(r["state"] == "tested" for r in c["families"][0]["rows"])
    assert all(t == TESTS for t in took.values()) and set(took) == {
        "current", "q3-3b", "q3-9b", "q3-27b", "q3-70b"}
    assert run.sizes == ["q3-3b", "q3-9b", "q3-70b"] and run.plan_id != before.plan_id
    assert load_plan(obs / "plans" / f"{before.plan_id}.yaml").deployments == \
        load_plan(obs / "plans" / f"{run.plan_id}.yaml").deployments[:2]  # what was agreed stays


def test_the_smallest_size_that_does_the_job_is_the_right_one(sized) -> None:
    obs = sized({"current": "++++++", "q3-27b": "++++++"}, BREAKS_AT_9 | {"q3-9b": "++++++"},
                {"q3-3b": 0.1, "q3-9b": 0.2, "q3-27b": 0.5, "q3-70b": 0.9})
    f = try_all(obs)["families"][0]
    assert (f["fit"], f["smallest"]) == ("q3-9b", "q3-9b")
    assert f["title"] == "Q3-9B is the right size."
    a = assess(load_project(obs), "r1")
    assert a["best"] == "q3-9b"  # so the page recommends that one


def test_a_bigger_size_gets_its_chance_when_the_first_one_fell_short(sized) -> None:
    obs = sized({"current": "++++++", "q3-9b": "+++xxx"}, {"q3-70b": "++++++"})
    assert assess(load_project(obs), "r1")["models"][1]["verdict"] == "not_yet"
    assert try_all(obs)["families"][0]["fit"] == "q3-70b"
    assert assess(load_project(obs), "r1")["best"] == "q3-70b"


def test_a_middle_size_can_fail_where_a_smaller_one_does_not(sized) -> None:
    """Seen for real: a 4B kept closing tickets nobody asked it to, and the 2B did not."""
    obs = sized({"current": "++++++", "q3-27b": "++++++"}, {"q3-4b": "+xxx++", "q3-2b": "++++++"},
                {"q3-2b": 0.1, "q3-4b": 0.2, "q3-27b": 0.5})
    f = try_all(obs)["families"][0]
    assert f["fit"] == "q3-2b"
    assert [r["match"] for r in f["rows"]] == [True, False, True]


def test_a_smaller_size_that_costs_more_is_not_recommended_for_cost(sized) -> None:
    """A 27B can cost more than a 35B that uses 3B at a time."""
    obs = sized({"current": "++++++", "q3-27b": "++++++"}, {"q3-35b-a3b": "++++++"},
                {"q3-27b": 0.9, "q3-35b-a3b": 0.1})
    f = try_all(obs)["families"][0]
    assert (f["fit"], f["smallest"]) == ("q3-35b-a3b", "q3-27b")
    assert "Q3-27B" in f["text"] and "costs less" in f["text"]


def test_no_size_does_the_job(sized) -> None:
    obs = sized({"current": "++++++", "q3-27b": "+++xxx"}, {"q3-9b": "+xxxxx"})
    f = try_all(obs)["families"][0]
    assert f["fit"] is None and f["title"] == "No size of Q3 does this job yet."
    assert "Q3-27B came closest" in f["text"]


def test_a_near_miss_on_few_tests_is_called_a_near_miss(sized) -> None:
    obs = sized({"current": "++++++", "q3-27b": "++++++"}, {"q3-9b": "+++++x", "q3-3b": "+xxxxx"})
    note = try_all(obs)["families"][0]["note"]
    assert "9B" in note and "3B" not in note and "6 tests" in note


def test_a_size_that_cannot_be_tested_says_why(sized) -> None:
    obs = sized({"current": "++++++", "q3-27b": "++++++"}, {"q3-9b": "++++++", "q3-70b": "++++++"},
                q3_70b={"uptime_1d": 80.0})
    c = check(obs)
    big = c["families"][0]["rows"][-1]
    assert (big["state"], big["why"]) == ("unfit", "unreliable uptime")
    assert c["offer"]["sizes"] == 1


def test_the_one_you_tested_stands_for_its_size(sized) -> None:
    """The same size can be listed twice, as an update of the one before."""
    obs = sized({"current": "++++++", "q3-9b": "++++++", "q3-27b": "++++++"},
                {"q3-9b-0901": "++++++", "q3-27b-0901": "++++++", "q3-70b-0901": "++++++",
                 "q3-70b": "++++++"}, q3_70b_0901={"uptime_1d": 80.0})
    assert [r["model"] for r in check(obs)["families"][0]["rows"]] == [
        "org/q3-9b", "org/q3-27b", "org/q3-70b"]


def test_a_host_that_does_not_publish_its_precision_is_used_only_when_no_other_can(sized) -> None:
    obs = sized({"current": "++++++", "q3-27b": "++++++"}, {"q3-9b": "++++++"},
                q3_9b={"precision": None})
    row = check(obs)["families"][0]["rows"][0]
    assert row["state"] == "ready" and "precision" in row["caution"]


def test_a_model_that_comes_in_one_size_has_nothing_to_check(sized) -> None:
    c = check(sized({"current": "++++++", "solo-27b": "++++++"}, {"other-9b": "++++++"}))
    assert c == {"families": [], "offer": None, "running": False}


def test_every_finalist_with_other_sizes_is_checked(sized) -> None:
    obs = sized({"current": "++++++", "q3-27b": "++++++", "z5-30b": "++++++", "solo-8b": "++++++"},
                {"q3-9b": "++++++", "z5-7b": "++++++"})
    c = check(obs)
    assert sorted(f["name"] for f in c["families"]) == ["Q3", "Z5"] and c["offer"]["sizes"] == 2


def test_after_a_tryout_only_finalists_count_and_the_tryout_keeps_its_result(sized) -> None:
    field = {"current": "++++++", "slip-9b": "x+++++", "low": "++xxxx", "solid-27b": "++++++",
             "fine": "+++++x", "dear": "++++++"}
    obs = sized(field, {"slip-70b": "++++++", "solid-9b": "++++++"})
    before = assess(load_project(obs), "r1")
    c = check(obs)
    assert [f["name"] for f in c["families"]] == ["Solid"]
    try_all(obs)
    run, took = _saved(obs)
    after = assess(load_project(obs), "r1")
    assert took["solid-9b"] == TESTS and took["slip-9b"] == TESTS[:3]
    assert after["out"] == before["out"] and after["brought_back"] == []
    assert [x["id"] for x in after["models"] if x["size_only"]] == ["solid-9b"]


def test_a_size_that_went_out_in_the_tryout_takes_the_rest(sized) -> None:
    """Three tests can be bad luck, and here its size is the question."""
    field = {"current": "++++++", "q3-9b": "++x+++", "low": "++xxxx", "q3-27b": "++++++",
             "fine": "+++++x", "dear": "++++++"}
    obs = sized(field, {})
    c = check(obs)
    assert states(c["families"][0]) == [("9B", "ready"), ("27B", "tested")]
    assert c["offer"]["calls"] == 3
    try_all(obs)
    assert _saved(obs)[1]["q3-9b"] == TESTS


def test_no_size_is_judged_by_tests_your_own_model_fails(sized) -> None:
    assert check(sized({"current": "+xxxxx", "q3-27b": "++++++"}, {"q3-9b": "++++++"})) == {
        "families": [], "offer": None, "running": False}


def test_it_cannot_start_twice_or_with_nothing_to_test(sized) -> None:
    obs = sized({"current": "++++++", "q3-27b": "++++++"}, {"q3-9b": "++++++"})
    try_all(obs)
    with pytest.raises(ws.WorkspaceError, match="no other size"):
        sizecheck.start(obs.parent, "r1")


def test_the_limit_goes_up_by_just_what_was_shown(sized, monkeypatch: pytest.MonkeyPatch) -> None:
    obs = sized({"current": "++++++", "q3-27b": "++++++"}, {"q3-9b": "++++++"})
    store = Store(obs / "runs" / "observatory.db")
    run = store.get_run("r1")
    run.budget_usd = 1.0
    store.update_run(run)
    store.close()
    monkeypatch.setattr(sizecheck, "deployment_for", deployment_for)  # priced, as in a real run
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)  # so that nothing can be sent
    offer = check(obs)["offer"]
    assert offer["max_usd"] > offer["typical_usd"] > 0 and offer["hosts"] == ["Host"]
    f = try_all(obs)["families"][0]
    assert _saved(obs)[0].budget_usd == pytest.approx(1.0 + offer["max_usd"])
    assert [r["passed"] for r in f["rows"]] == [0, 6]  # calls that failed are kept, not hidden


def test_a_check_that_stopped_halfway_can_be_finished(sized) -> None:
    """The server was closed: a size with half its answers is not a result, and only the missing
    calls are sent."""
    obs = sized({"current": "++++++", "q3-27b": "++++++"}, {"q3-9b": "++++++", "q3-3b": "+xxxxx"})
    try_all(obs)
    with sqlite3.connect(obs / "runs" / "observatory.db") as db:
        db.execute("DELETE FROM trial WHERE deployment_id = 'q3-9b' AND case_id > 't2'")
    c = check(obs)
    assert states(c["families"][0]) == [("3B", "tested"), ("9B", "ready"), ("27B", "tested")]
    assert c["offer"]["sizes"] == 1 and c["offer"]["calls"] == 4
    f = try_all(obs)["families"][0]
    run, took = _saved(obs)
    assert f["fit"] and sorted(took["q3-9b"]) == TESTS and run.sizes == ["q3-3b", "q3-9b"]


def test_while_it_runs_nothing_is_claimed(sized, monkeypatch: pytest.MonkeyPatch) -> None:
    obs = sized({"current": "++++++", "q3-27b": "++++++"}, {"q3-9b": "++++++"})
    monkeypatch.setitem(ws._RUNNING, "r1", {"planned": 6, "error": None, "done": False})
    assert check(obs) == {"families": [], "offer": None, "running": True}


def test_a_tryout_without_sizes_is_untouched(sized) -> None:
    assert check(sized(FIELD, {})) == {"families": [], "offer": None, "running": False}
