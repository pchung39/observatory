"""`plan --json`, `probe --dry-run` and `probe --json`: what will be sent, before it is sent."""

import json
import shutil
from pathlib import Path

import pytest
from test_probes import Host, project  # noqa: F401  (fixture)
from typer.testing import CliRunner

import observatory.runner.run as runner
from observatory.cli import app

ROOT = Path(__file__).parent.parent
cli = CliRunner()
REMOTE = """  - id: remote
    name: Remote Model
    role: candidate
    provider: openai_compat
    model: some/model
    base_url: https://example.invalid/v1
    api_key_env: OBSERVATORY_TEST_KEY
    price: {input_per_mtok: 0.1, output_per_mtok: 0.1, source: "test", as_of: 2026-12-20}
"""


def invoke(*args: str, code: int = 0) -> str:
    r = cli.invoke(app, list(args))
    assert r.exit_code == code, r.output
    return r.output


@pytest.fixture
def support(tmp_path: Path) -> Path:
    repo = tmp_path / "support-logs"
    shutil.copytree(ROOT / "examples" / "support-logs", repo,
                    ignore=shutil.ignore_patterns("runs"))
    deps = repo / ".observatory" / "deployments.yaml"
    deps.write_text(deps.read_text() + REMOTE)
    return repo


def test_an_offline_plan(support: Path) -> None:
    data = json.loads(invoke("plan", "--workload", "deployment-lookup", "--project",
                             str(support), "--deployment", "incumbent", "--deployment",
                             "cand-a", "--json"))
    assert (data["version"], data["kind"]) == ("1", "plan")
    plan = data["plan"]
    assert plan["kind"] == "screen" and plan["split"] == "dev" and len(plan["case_ids"]) == 9
    assert [d["requests"] for d in data["deployments"]] == [9, 9]
    assert data["totals"]["requests"] == 18 and data["leaves_machine"] is False
    assert data["destinations"] == [] and data["sample_payload"] is None
    assert Path(data["path"]).is_file()
    assert data["next"] == [f"observatory run --plan {data['path']}"]


def test_a_remote_plan_shows_what_leaves_and_no_secret(support: Path, monkeypatch) -> None:
    monkeypatch.setenv("OBSERVATORY_TEST_KEY", "sk-not-for-output")
    args = ("plan", "--workload", "deployment-lookup", "--project", str(support),
            "--deployment", "incumbent", "--deployment", "remote", "--budget-usd", "0.5")
    raw = invoke(*args, "--json")
    assert "sk-not-for-output" not in raw
    data = json.loads(raw)
    text = invoke(*args)
    assert data["leaves_machine"] is True and data["destinations"] == ["example.invalid"]
    assert data["totals"]["budget_usd"] == 0.5
    t = data["totals"]
    assert f"Total: {t['requests']} requests · typical ${t['typical_usd']:.4f} · " \
           f"ceiling ${t['ceiling_usd']:.4f} · budget $0.50" in text
    sample = data["sample_payload"]
    assert sample["deployment"] == "remote" and sample["messages"]
    for m in sample["messages"]:
        assert f"  {m['role']}: {m['content']}" in text
        assert len(m["content"]) <= 161
    assert data["files_sent"] and all(f"  {f}" in text for f in data["files_sent"])


@pytest.fixture
def host(monkeypatch) -> Host:
    h = Host()
    monkeypatch.setattr(runner, "make_provider", lambda d, root: h)
    monkeypatch.setattr(runner, "BACKOFF_S", (0, 0))
    return h


def probe(project, *args: str, code: int = 0) -> str:  # noqa: F811
    return invoke("probe", "--workload", "deployment-lookup", "--deployment", "pinned",
                  "--budget-usd", "0.05", "--project", str(project.repo), *args, code=code)


def test_probe_dry_run_shows_the_plan_and_sends_nothing(project, host) -> None:  # noqa: F811
    data = json.loads(probe(project, "--dry-run", "--json"))
    assert data["kind"] == "plan" and data["plan"]["kind"] == "probe"
    assert data["totals"]["requests"] == 2 and data["destinations"] == ["openrouter.ai"]
    assert "--yes" in data["next"][0]
    text = probe(project, "--dry-run")
    assert "Send" not in text and "requests" in text
    assert not list((Path(project.root) / "runs").glob("r-*"))


def test_probe_json_refuses_without_yes(project, host) -> None:  # noqa: F811
    out = probe(project, "--json", code=2)
    assert "--yes" in out and "Nothing was sent" in out
    assert not list((Path(project.root) / "runs").glob("r-*"))


def test_probe_json_results(project, host) -> None:  # noqa: F811
    data = json.loads(probe(project, "--json", "--yes"))
    assert (data["version"], data["kind"]) == ("1", "probe_results")
    assert data["workload"] == "deployment-lookup" and len(data["cases"]) == 2
    (r,) = data["results"]
    assert (r["deployment_id"], r["name"], r["verdict"]) == ("pinned", "Pinned Model", "passed")
    assert data["measured_facts"] >= 1 and data["measured_path"].endswith("measured.yaml")
    assert data["raw"].endswith(f"runs/{data['run_id']}/raw")


def test_probe_json_rule_out(project, host) -> None:  # noqa: F811
    host.served = "OtherHost"
    data = json.loads(probe(project, "--json", "--yes"))
    (r,) = data["results"]
    assert r["verdict"] == "rule_out"
    assert any("served by OtherHost" in x for x in r["problems"])
