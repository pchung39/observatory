"""Adding a model by name: it comes on top of the picks, and the same rules and tests judge it."""

import shutil
import time
from dataclasses import replace
from pathlib import Path

import pytest
import yaml
from fastapi.testclient import TestClient
from test_demo import _go_on, offline  # noqa: F401
from test_picks import AT, ENDPOINTS, MODELS, PROFILE, crowd, e, found, m

from observatory.catalog.merge import load_licenses, resolve
from observatory.catalog.sync import write_snapshot
from observatory.contracts.catalog import Catalog
from observatory.contracts.workload import Constraints
from observatory.selection.eligibility import eligible
from observatory.selection.picks import add
from observatory.web import workspace as ws
from observatory.web.assess import assess
from observatory.web.server import app

EXAMPLE = Path(__file__).parents[1] / "examples" / "support-logs"
CALL = "deployment-lookup"


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    dest = tmp_path / "app"
    shutil.copytree(EXAMPLE, dest, ignore=shutil.ignore_patterns("runs"))
    spec = dest / ".observatory" / "workloads.yaml"
    data = yaml.safe_load(spec.read_text())
    for w in data["workloads"]:
        w["constraints"] = {k: v for k, v in (w.get("constraints") or {}).items()
                            if not k.startswith("max_")}  # no price limit of the user's own
    spec.write_text(yaml.safe_dump(data, sort_keys=False))
    # Cheap models of every size, and three that are never picked: one costs far more than any
    # current model, one comes in two sizes, and one cannot take the input.
    models, hosts = crowd(3)
    for kind, b in (("s", 5), ("m", 20), ("l", 90)):
        models += [m(f"{kind}{i}/{kind}{i}", b + i) for i in range(3)]
        hosts += [e(f"{kind}{i}/{kind}{i}", "H", 0.02) for i in range(3)]
    models += [m("lux/grand-900b", 900), m("duo/pair-7b", 7), m("duo/pair-70b", 70),
               m("old/short-8b", 8, context=64)]
    hosts += [e("lux/grand-900b", "H", 900.0), e("duo/pair-7b", "H", 0.9),
              e("duo/pair-70b", "H", 0.95), e("old/short-8b", "H", 0.01, context=64)]
    write_snapshot(Catalog.model_validate(
        {"version": 1, "fetched_at": AT, "models": models, "endpoints": hosts}),
        dest / ".observatory" / "catalog" / "snapshot.json")
    return dest


def picked(c: dict) -> dict[str, str]:
    return {p["model"]: p["way"] for p in c["picks"]}


def test_an_added_model_comes_on_top_of_the_picks(repo: Path) -> None:
    before = ws.candidates(repo, CALL)
    assert "duo/pair-70b" not in picked(before) and before["left_out"] == []
    after = ws.candidates(repo, CALL, also=["duo/pair-70b", "duo/pair-70b"])
    assert picked(after) == picked(before) | {"duo/pair-70b": "added"}
    assert len(after["picks"]) == len(before["picks"]) + 1
    extra = after["picks"][-1]
    assert extra["why"] == "Large, 70B" and extra["host"] == "H" and extra["deployment"]["model"]


def test_a_picked_model_is_not_added_twice(repo: Path) -> None:
    before = ws.candidates(repo, CALL)
    mid = before["picks"][0]["model"]
    assert picked(ws.candidates(repo, CALL, also=[mid])) == picked(before)


def test_an_added_model_may_cost_more_than_the_current_one(repo: Path) -> None:
    c = ws.candidates(repo, CALL, also=["lux/grand-900b"])
    assert picked(c)["lux/grand-900b"] == "added"
    assert picked(ws.candidates(repo, CALL)).get("lux/grand-900b") is None  # never picked for you


def test_a_model_that_cannot_take_the_tests_is_left_out_and_says_why(repo: Path) -> None:
    c = ws.candidates(repo, CALL, also=["old/short-8b", "gone/model"])
    assert not {"old/short-8b", "gone/model"} & set(picked(c))
    assert [(x["name"], x["why"]) for x in c["left_out"]] == [
        ("short-8b", "too small for your inputs"), ("gone/model", "no longer listed")]


def test_the_full_list_has_every_model_its_sizes_and_why_not(repo: Path) -> None:
    every = {x["model"]: x for x in ws.every_model(repo, CALL)}
    assert len(every) == 16
    assert every["duo/pair-7b"]["sizes"] == ["duo/pair-7b", "duo/pair-70b"]
    assert every["lux/grand-900b"]["why"] is None and every["lux/grand-900b"]["output_per_mtok"]
    assert every["old/short-8b"]["why"] == "too small for your inputs"
    addable = [mid for mid, x in every.items() if x["why"] is None]
    assert not ws.candidates(repo, CALL, also=addable)["left_out"]  # the two never disagree


def test_the_page_can_ask_for_both(repo: Path) -> None:
    client, at = TestClient(app), {"path": str(repo), "workload": CALL}
    got = client.get("/api/models", params=at | {"also": ["duo/pair-7b", "duo/pair-70b"]}).json()
    assert [p["model"] for p in got["picks"] if p["way"] == "added"] == [
        "duo/pair-7b", "duo/pair-70b"]
    assert len(client.get("/api/models/all", params=at).json()) == 16


def test_a_model_that_fell_short_can_be_added_back_and_says_how_it_did() -> None:
    prof = replace(PROFILE, findings=[found("cheap/lite-9b", 4)])
    cat = Catalog.model_validate({"version": 1, "fetched_at": AT, "models": MODELS,
                                  "endpoints": ENDPOINTS})
    elig = eligible(resolve(cat, []), prof, Constraints(), load_licenses(), now=AT)
    pick = add("cheap/lite-9b", elig, prof, "cost", "got 4 of 9 right; your model got 9")
    assert pick is not None and pick.why == "Last time it got 4 of 9 right; your model got 9"
    assert add("no/such-model", elig, prof, "cost") is None


def test_added_models_go_through_a_whole_demo_run(
        repo: Path, offline: None) -> None:  # noqa: F811
    call = ws.scan(repo)["calls"][0]["id"]
    ws.save_tests(repo, call, ws.draft_tests(repo, call), ws.frontier_models()[0], 1000)
    every = {x["model"]: x for x in ws.every_model(repo, call)}
    assert any(x["why"] for x in every.values()) and len(every["openai/gpt-oss-20b"]["sizes"]) == 2
    c = ws.candidates(repo, call, also=["openai/gpt-oss-20b", "z-ai/glm-5.3"])
    assert len(c["picks"]) == 10
    ws.use_models(repo, [p["deployment"] for p in c["picks"]], call, "cost")
    rid = ws.start_run(repo, call, 1.0)
    for _ in range(600):
        s = ws.run_status(repo, rid)
        if s["waiting"] or s["error"]:
            break
        time.sleep(0.02)
    assert len(s["models"]) == 11  # ten open models and the current one
    ws.start_final(repo, rid, ["glm-5-3"])
    assert _go_on(repo, rid)["error"] is None
    assert "glm-5-3" in {x["id"] for x in assess(ws.load_project(ws.obs_dir(repo)),
                                                rid)["models"]}


def test_a_price_limit_of_the_users_own_still_holds(repo: Path) -> None:
    spec = repo / ".observatory" / "workloads.yaml"
    data = yaml.safe_load(spec.read_text())
    for w in data["workloads"]:
        w["constraints"]["max_output_per_mtok"] = 5.0
    spec.write_text(yaml.safe_dump(data, sort_keys=False))
    assert ws.candidates(repo, CALL, also=["lux/grand-900b"])["left_out"][0]["why"] == \
        "over your price limit"


def test_each_pick_lists_its_other_sizes_ready_to_test(repo: Path) -> None:
    """Small to large, priced, and only sizes that can take the tests."""
    c = ws.candidates(repo, CALL, also=["duo/pair-7b"])
    pair = next(p for p in c["picks"] if p["model"] == "duo/pair-7b")
    assert pair["size"] == "7B" and [x["model"] for x in pair["sizes"]] == ["duo/pair-70b"]
    other = pair["sizes"][0]
    assert other["size"] == "70B" and other["deployment"]["model"] == "duo/pair-70b"
    assert all(p["sizes"] == [] for p in c["picks"] if p["model"] != "duo/pair-7b")
