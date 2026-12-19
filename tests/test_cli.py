from pathlib import Path

import pytest
from typer.testing import CliRunner

from observatory import cli
from tests.test_request_runner import FakeAdapter

TRIAL = """
name: cli-demo
kind: request
cases: cases.jsonl
bar: {parity_margin: 0.05, cost_per_task_max: 0.5, wall_clock_max: 1.5}
setups:
  - {id: good, api: openai, base_url: http://x/v1, model: m}
  - {id: flaky, api: openai, base_url: http://x/v1, model: m}
settings: {warmups: 1}
"""
CASES = (
    '{"id": "c1", "prompt": "one", "expect": "x"}\n'
    '{"id": "c2", "prompt": "two", "expect": "x"}\n'
)


@pytest.fixture
def trial_path(tmp_path: Path) -> Path:
    (tmp_path / "cases.jsonl").write_text(CASES)
    p = tmp_path / "trial.yaml"
    p.write_text(TRIAL)
    return p


def test_run_prints_summary_and_keeps_errors(trial_path: Path, tmp_path: Path,
                                             monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(cli, "make_adapter",
                        lambda s, settings: FakeAdapter(fail_on="two" if s.id == "flaky" else ""))
    result = CliRunner().invoke(cli.app, ["run", str(trial_path),
                                          "--runs-dir", str(tmp_path / "runs")])
    assert result.exit_code == 0, result.output
    out = result.output
    assert "good" in out and "flaky" in out
    assert "HTTP 500" in out  # the failure is shown, not hidden
    good_line = next(line for line in out.splitlines() if line.startswith("good "))
    flaky_line = next(line for line in out.splitlines() if line.startswith("flaky "))
    assert "2/2" in good_line
    assert "1/2" in flaky_line
    assert (tmp_path / "runs" / "cli-demo" / "observatory.db").is_file()


def test_invalid_trial_exits_nonzero_with_line_numbers(trial_path: Path, tmp_path: Path) -> None:
    (trial_path.parent / "cases.jsonl").write_text('{"id": "c1"}\n')
    result = CliRunner().invoke(cli.app, ["run", str(trial_path),
                                          "--runs-dir", str(tmp_path / "runs")])
    assert result.exit_code == 2
    assert "line 1" in result.output


def test_anthropic_setup_not_supported_yet(trial_path: Path, tmp_path: Path) -> None:
    trial_path.write_text(TRIAL.replace("id: flaky, api: openai", "id: flaky, api: anthropic"))
    result = CliRunner().invoke(cli.app, ["run", str(trial_path),
                                          "--runs-dir", str(tmp_path / "runs")])
    assert result.exit_code == 2
    assert "anthropic" in result.output


def test_no_answer_is_flagged_not_counted_as_answered(trial_path: Path, tmp_path: Path,
                                                      monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(cli, "make_adapter",
                        lambda s, settings: FakeAdapter(silent_on="two"))
    result = CliRunner().invoke(cli.app, ["run", str(trial_path),
                                          "--runs-dir", str(tmp_path / "runs")])
    assert result.exit_code == 0, result.output
    assert "no answer (length)" in result.output
    good_line = next(line for line in result.output.splitlines() if line.startswith("good "))
    assert good_line.split()[1:3] == ["2/2", "1/2"]  # ok, answered
