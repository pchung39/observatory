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


def test_make_adapter_picks_by_api() -> None:
    from observatory.adapters.anthropic_compat import AnthropicCompatAdapter
    from observatory.adapters.openai_compat import OpenAICompatAdapter
    from observatory.trial import Settings, Setup

    def setup(api: str) -> Setup:
        return Setup(id="s", api=api, base_url="http://x", model="m")  # type: ignore[arg-type]

    assert isinstance(cli.make_adapter(setup("openai"), Settings()), OpenAICompatAdapter)
    assert isinstance(cli.make_adapter(setup("anthropic"), Settings()), AnthropicCompatAdapter)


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


def test_pass_fail_shown_per_attempt_and_in_summary(trial_path: Path, tmp_path: Path,
                                                    monkeypatch: pytest.MonkeyPatch) -> None:
    # FakeAdapter always answers "ok": c1 expects "ok" (pass), c2 expects "x" (fail).
    (trial_path.parent / "cases.jsonl").write_text(
        '{"id": "c1", "prompt": "one", "expect": "ok"}\n'
        '{"id": "c2", "prompt": "two", "expect": "x"}\n'
    )
    monkeypatch.setattr(cli, "make_adapter", lambda s, settings: FakeAdapter())
    result = CliRunner().invoke(cli.app, ["run", str(trial_path),
                                          "--runs-dir", str(tmp_path / "runs")])
    assert result.exit_code == 0, result.output
    lines = result.output.splitlines()
    c1 = next(line for line in lines if " c1 " in line and " r1 " in line)
    c2 = next(line for line in lines if " c2 " in line and " r1 " in line)
    assert "PASS" in c1
    assert "FAIL" in c2 and "does not contain 'x'" in c2
    good_line = next(line for line in lines if line.startswith("good "))
    assert good_line.split()[1:4] == ["2/2", "2/2", "1/2"]  # ok, answered, passed


def test_summary_shows_total_cost_or_dash(trial_path: Path, tmp_path: Path,
                                          monkeypatch: pytest.MonkeyPatch) -> None:
    trial_path.write_text(TRIAL.replace(
        "{id: good, api: openai, base_url: http://x/v1, model: m}",
        "{id: good, api: openai, base_url: http://x/v1, model: m,"
        " price: {input_per_mtok: 1, output_per_mtok: 2}}"))
    monkeypatch.setattr(cli, "make_adapter", lambda s, settings: FakeAdapter())
    result = CliRunner().invoke(cli.app, ["run", str(trial_path),
                                          "--runs-dir", str(tmp_path / "runs")])
    assert result.exit_code == 0, result.output
    lines = result.output.splitlines()
    good_line = next(line for line in lines if line.startswith("good "))
    flaky_line = next(line for line in lines if line.startswith("flaky "))
    # 2 measured attempts x (0.5M in x $1 + 0.25M out x $2) = $2.00; warm-up excluded
    assert good_line.split()[-1] == "$2.0000"
    assert flaky_line.split()[-1] == "-"  # no price: unknown, not $0


def test_warns_when_api_key_env_missing(trial_path: Path, tmp_path: Path,
                                        monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("OBS_TEST_MISSING_KEY", raising=False)
    trial_path.write_text(TRIAL.replace(
        "{id: flaky, api: openai, base_url: http://x/v1, model: m}",
        "{id: flaky, api: openai, base_url: http://x/v1, model: m,"
        " api_key_env: OBS_TEST_MISSING_KEY}"))
    monkeypatch.setattr(cli, "make_adapter", lambda s, settings: FakeAdapter())
    result = CliRunner().invoke(cli.app, ["run", str(trial_path),
                                          "--runs-dir", str(tmp_path / "runs")])
    assert result.exit_code == 0
    assert "OBS_TEST_MISSING_KEY is not set" in result.output


def test_summary_prints_headline_and_decisions(trial_path: Path, tmp_path: Path,
                                               monkeypatch: pytest.MonkeyPatch) -> None:
    # good is the baseline (first setup); flaky errors on c2 -> incomplete.
    monkeypatch.setattr(cli, "make_adapter",
                        lambda s, settings: FakeAdapter(fail_on="two" if s.id == "flaky" else ""))
    result = CliRunner().invoke(cli.app, ["run", str(trial_path),
                                          "--runs-dir", str(tmp_path / "runs")])
    out = result.output
    assert "Incomplete: flaky" in out
    assert "good: baseline" in out
    assert "flaky: incomplete" in out


class Alternating(FakeAdapter):
    """Answers 'ok' then 'nope' then 'ok'... so a case passes on some repeats only."""

    def __init__(self) -> None:
        super().__init__()
        self.n = 0

    def stream(self, request):  # type: ignore[no-untyped-def]
        self.n += 1
        for e in super().stream(request):
            if e.kind == "done" and self.n % 2 == 0:
                e = type(e)("done", e.t_ns, {"text": "nope", "finish_reason": "stop"})
            yield e


def test_cli_names_unstable_cases(trial_path: Path, tmp_path: Path,
                                  monkeypatch: pytest.MonkeyPatch) -> None:
    (trial_path.parent / "cases.jsonl").write_text(
        '{"id": "c1", "prompt": "one", "expect": "ok"}\n')
    trial_path.write_text(TRIAL.replace("settings: {warmups: 1}",
                                        "settings: {warmups: 0, repeats: 2, seed: 1}"))
    monkeypatch.setattr(cli, "make_adapter", lambda s, settings: Alternating())
    result = CliRunner().invoke(cli.app, ["run", str(trial_path),
                                          "--runs-dir", str(tmp_path / "runs")])
    assert result.exit_code == 0, result.output
    assert "unstable: c1 (1/2)" in result.output
