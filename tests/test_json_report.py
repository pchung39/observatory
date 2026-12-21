"""`report --json` and `run --json`: versioned, and they agree with the plain report."""

import json
import shutil
from pathlib import Path

import pytest
from fixtures.verify_scenarios import make_project
from typer.testing import CliRunner

from observatory.cli import app

ROOT = Path(__file__).parent.parent
cli = CliRunner()


def invoke(*args: str, code: int = 0) -> str:
    r = cli.invoke(app, list(args))
    assert r.exit_code == code, r.output
    return r.output


@pytest.fixture(scope="module")
def support(tmp_path_factory) -> Path:
    repo = tmp_path_factory.mktemp("j") / "support-logs"
    shutil.copytree(ROOT / "examples" / "support-logs", repo,
                    ignore=shutil.ignore_patterns("runs"))
    invoke("run", "--project", str(repo), "--workload", "deployment-lookup", "--run-id", "s",
           "--view", "plain")
    return repo


def test_screen_report_json_agrees_with_the_plain_report(support: Path) -> None:
    data = json.loads(invoke("report", "s", "--project", str(support), "--json"))
    text = invoke("report", "s", "--project", str(support), "--view", "plain")
    assert (data["version"], data["kind"]) == ("1", "screen")
    run = data["run"]
    assert (run["id"], run["workload"], run["split"], run["status"]) == (
        "s", "deployment-lookup", "dev", "done")
    assert run["cases"] == 9 and run["offline"] is True
    assert run["raw"].endswith("runs/s/raw")
    assert data["current"] == "incumbent"
    deps = {d["id"]: d for d in data["deployments"]}
    assert set(deps) == {"incumbent", "cand-a", "cand-b"}
    assert deps["incumbent"]["role"] == "current" and deps["incumbent"]["vs_current"] is None
    for d in deps.values():
        line = next(x for x in text.splitlines() if x.startswith(f"  {d['name']} ")
                    and "/" in x)
        assert f"{d['passed']}/{d['cases']}" in line
        for f in d["failures"]:
            for c in f["cases"]:
                assert c["detail"] in text
    for d in (deps["cand-a"], deps["cand-b"]):
        assert f"  {d['name']}: {d['takeaway']}" in text
        vs = d["vs_current"]
        assert f"fixed {vs['fixed']}" in text and f"broken {vs['broken']}" in text
        for step in d["next_tests"]:
            assert f"{step['name']}: {step['why']}" in text
    for line in data["evidence_limits"]:
        assert line in text


def test_run_json_prints_the_same_report(support: Path) -> None:
    data = json.loads(invoke("run", "--project", str(support), "--workload",
                             "deployment-lookup", "--run-id", "s2", "--json"))
    again = json.loads(invoke("report", "s2", "--project", str(support), "--json"))
    assert data == again and data["run"]["id"] == "s2"


def test_json_never_asks_before_sending(support: Path, tmp_path: Path) -> None:
    repo = tmp_path / "remote"
    shutil.copytree(support, repo, ignore=shutil.ignore_patterns("runs"))
    deps = repo / ".observatory" / "deployments.yaml"
    deps.write_text(deps.read_text() + """  - id: remote
    name: Remote Model
    role: candidate
    provider: openai_compat
    model: some/model
    base_url: https://example.invalid/v1
    api_key_env: OBSERVATORY_TEST_KEY
    price: {input_per_mtok: 0.1, output_per_mtok: 0.1, source: "test", as_of: 2026-12-20}
""")
    out = invoke("run", "--project", str(repo), "--workload", "deployment-lookup",
                 "--deployment", "remote", "--budget-usd", "1", "--json", code=2)
    assert "--yes" in out and "observatory plan" in out
    runs = repo / ".observatory" / "runs"
    assert not any(x.is_dir() for x in runs.glob("*")), "nothing may be sent or recorded"


def test_verify_report_json_agrees_with_the_plain_report(tmp_path: Path) -> None:
    repo = make_project(tmp_path / "synthetic")
    invoke("run", "--project", str(repo), "--workload", "lookup", "--run-id", "s",
           "--view", "plain")
    data = json.loads(invoke("verify", "--run", "s", "--finalist", "crit", "--project",
                             str(repo), "--json"))
    text = invoke("report", data["run"]["id"], "--project", str(repo), "--view", "plain")
    assert (data["version"], data["kind"]) == ("1", "verify")
    assert data["disposition"] == "keep_current"
    assert data["label"].upper() in text and data["headline"] in text
    criteria = data["acceptance"]["criteria"]
    assert criteria and all(c in text for c in criteria)
    for reason in data["reasons"]:
        assert reason in text
    opts = {o["deployment_id"]: o for o in data["options"]}
    crit = opts["crit"]
    assert crit["state"] == "fails" and crit["fails"]
    states = {r["name"]: r["state"] for r in crit["requirements"]}
    assert states["critical"] == "fails"
    for miss in data["misses"]:
        assert miss["case"] in text and miss["what"] in text
    assert data["run"]["raw"].endswith(f"runs/{data['run']['id']}/raw")
    again = json.loads(invoke("report", data["run"]["id"], "--project", str(repo), "--json"))
    assert again == data
