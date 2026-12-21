"""Investigation plans and runs: the baseline and the change, paired, raw kept, resumable."""

import json
import shutil
from pathlib import Path

import pytest
import yaml

import observatory.runner.run as runner
from observatory.contracts import load_project
from observatory.investigations.plan import build_investigation_plan
from observatory.plan import PlanError, load_plan
from observatory.runner.run import latest_attempts, remaining, resume_run, run_plan, run_workload
from observatory.runner.store import Store

ROOT = Path(__file__).parent.parent
LOOKALIKES = {"checkout-lookalike", "notifications-lookalike", "search-missing"}


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    dst = tmp_path / "support-logs"
    shutil.copytree(ROOT / "examples" / "support-logs", dst,
                    ignore=shutil.ignore_patterns("runs"))
    run_workload(load_project(dst / ".observatory"), "deployment-lookup", run_id="s")
    return dst


def project(repo: Path):
    return load_project(repo / ".observatory")


def trials(repo: Path, run_id: str):
    store = Store(repo / ".observatory" / "runs" / "observatory.db")
    try:
        return list(latest_attempts(store.trials(run_id)).values())
    finally:
        store.close()


def test_a_distractor_plan_pairs_the_baseline_and_the_change(repo: Path) -> None:
    plan = build_investigation_plan(project(repo), "s", "distractor", "cand-a",
                                    budget_usd=None)
    assert plan.kind == "investigate" and plan.split == "dev"
    inv = plan.investigation
    assert (inv.test, inv.source_run, inv.deployment) == ("distractor", "s", "cand-a")
    arms = {a.intervention: a.case_ids for a in inv.arms}
    assert set(arms) == {"none", "distractor"} and arms["none"] == arms["distractor"]
    assert LOOKALIKES <= set(arms["distractor"])
    assert set(plan.case_ids) == set(arms["none"])
    assert all(c not in arms["none"] for c in inv.not_applicable)
    assert "payments-match" not in inv.not_applicable  # payments logs a staging record too
    assert inv.what["distractor"]["checkout-lookalike"].startswith("replaced 1 record")
    (d,) = plan.deployments
    assert d.id == "cand-a" and d.requests == 2 * len(arms["none"])


def test_position_has_five_arms_and_skips_null_answers(repo: Path) -> None:
    plan = build_investigation_plan(project(repo), "s", "position", "cand-a", budget_usd=None)
    arms = [a.intervention for a in plan.investigation.arms]
    assert arms == ["none", "position:0", "position:25", "position:50", "position:75",
                    "position:100"]
    assert "search-missing" in plan.investigation.not_applicable


def test_refusals(repo: Path) -> None:
    p = project(repo)
    with pytest.raises(PlanError, match="no test 'vibes'"):
        build_investigation_plan(p, "s", "vibes", "cand-a", budget_usd=None)
    with pytest.raises(PlanError, match="--field"):
        build_investigation_plan(p, "s", "retrieval", "cand-a", budget_usd=None)
    with pytest.raises(PlanError, match="not in run s"):
        build_investigation_plan(p, "s", "distractor", "nope", budget_usd=None)
    run_workload(p, "deployment-lookup", split="holdout", run_id="h")
    with pytest.raises(PlanError, match="dev cases only"):
        build_investigation_plan(p, "h", "distractor", "cand-a", budget_usd=None)
    with pytest.raises(PlanError, match="no case"):
        build_investigation_plan(p, "s", "retrieval", "cand-a", field="region",
                                 budget_usd=None)


def test_running_it_records_each_arm_with_its_own_raw_files(repo: Path) -> None:
    script = repo / ".observatory" / "offline" / "cand-a.yaml"
    data = yaml.safe_load(script.read_text())
    data["variants"] = {"distractor": {"checkout-lookalike": {
        "text": '{"deployment_id": "dep-7f3a21"}', "input_tokens": 230, "output_tokens": 8}}}
    script.write_text(yaml.safe_dump(data))
    p = project(repo)
    plan = build_investigation_plan(p, "s", "distractor", "cand-a", budget_usd=None)
    rid = run_plan(p, plan, run_id="i")
    ts = trials(repo, rid)
    arms = {a.intervention: a.case_ids for a in plan.investigation.arms}
    assert len(ts) == sum(len(c) for c in arms.values())
    by = {(t.intervention, t.case_id): t for t in ts}
    assert by[("none", "checkout-lookalike")].output_text == '{"deployment_id": "dep-7f3a27"}'
    assert by[("distractor", "checkout-lookalike")].output_text == \
        '{"deployment_id": "dep-7f3a21"}'
    # no variant answer scripted: the unchanged answer
    assert by[("distractor", "search-missing")].output_text == \
        by[("none", "search-missing")].output_text
    base, changed = by[("none", "checkout-lookalike")], by[("distractor", "checkout-lookalike")]
    assert base.raw_request_path != changed.raw_request_path
    assert base.input_hash != changed.input_hash
    sent = json.loads((repo / ".observatory" / changed.raw_request_path).read_text())
    assert "dep-7f3a27" not in json.dumps(sent) and "dep-7f3a21" in json.dumps(sent)
    assert load_plan(repo / ".observatory" / "plans" / f"{plan.id}.yaml") == plan
    assert Store(repo / ".observatory" / "runs" / "observatory.db").get_run(rid).kind == \
        "investigate"


def test_schema_mode_sends_the_schema(repo: Path) -> None:
    p = project(repo)
    plan = build_investigation_plan(p, "s", "schema_mode", "cand-b", budget_usd=None)
    run_plan(p, plan, run_id="sm")
    t = next(t for t in trials(repo, "sm") if t.intervention == "schema_mode")
    body = json.loads((repo / ".observatory" / t.raw_request_path).read_text())
    assert body["response_format"]["type"] == "json_schema"


def test_an_interrupted_investigation_resumes_every_arm(repo: Path, monkeypatch) -> None:
    p = project(repo)
    plan = build_investigation_plan(p, "s", "distractor", "cand-a", budget_usd=None)
    real = runner.make_provider
    calls = {"n": 0}

    class Stopping:
        def __init__(self, inner) -> None:
            self.inner = inner

        @property
        def raw_request(self):
            return self.inner.raw_request

        @property
        def raw_response(self):
            return self.inner.raw_response

        def stream(self, request):
            calls["n"] += 1
            if calls["n"] == 4:
                raise KeyboardInterrupt
            return self.inner.stream(request)

    with pytest.raises(KeyboardInterrupt):
        run_plan(p, plan, run_id="ri", provider_factory=lambda d, root: Stopping(real(d, root)))
    left = remaining(p, "ri")["cand-a"]
    total = plan.deployments[0].requests
    assert left == total - 3
    resume_run(p, "ri")
    ts = trials(repo, "ri")
    assert len(ts) == total and all(t.status == "ok" for t in ts)
    assert remaining(p, "ri")["cand-a"] == 0
