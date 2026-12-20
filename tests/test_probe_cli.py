from pathlib import Path

import pytest
from test_probes import Host, project  # noqa: F401  (fixture)
from typer.testing import CliRunner

import observatory.runner.run as runner
from observatory.cli import app

cli = CliRunner()


def probe(project, *args: str, input: str | None = None):  # noqa: F811
    return cli.invoke(app, ["probe", "--workload", "deployment-lookup", "--deployment",
                            "pinned", "--budget-usd", "0.05", "--project",
                            str(project.repo), *args], input=input)


@pytest.fixture
def host(monkeypatch) -> Host:
    h = Host()
    monkeypatch.setattr(runner, "make_provider", lambda d, root: h)
    monkeypatch.setattr(runner, "BACKOFF_S", (0, 0))
    return h


def test_asks_before_sending_and_declining_sends_nothing(project, host) -> None:  # noqa: F811
    r = probe(project, input="n\n")
    assert r.exit_code == 1
    assert "probe" in r.output and "Send 2 requests to openrouter.ai" in r.output
    assert "Nothing was sent." in r.output
    assert not list((Path(project.root) / "runs").glob("r-*"))


def test_a_passing_probe(project, host) -> None:  # noqa: F811
    r = probe(project, "--yes")
    assert r.exit_code == 0, r.output
    assert "Pinned Model: passed" in r.output
    assert "measured.yaml" in r.output


def test_a_failing_probe_says_rule_out_and_why(project, host) -> None:  # noqa: F811
    host.served = "OtherHost"
    r = probe(project, "--yes")
    assert r.exit_code == 0, r.output
    assert "Pinned Model: rule out" in r.output
    assert "served by OtherHost, not the pinned FastHost" in r.output


def test_probe_needs_a_budget_for_paid_hosts(project, host) -> None:  # noqa: F811
    r = cli.invoke(app, ["probe", "--workload", "deployment-lookup", "--deployment", "pinned",
                         "--project", str(project.repo), "--yes"])
    assert r.exit_code == 2
    assert "budget" in r.output
