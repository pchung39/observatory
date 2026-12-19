from pathlib import Path

import pytest

from observatory.trial import TrialError, load_trial

TRIAL_YAML = """
name: screen-sample
kind: request
cases: cases.jsonl
bar:
  parity_margin: 0.05
  cost_per_task_max: 0.5
  wall_clock_max: 1.5
setups:
  - id: laptop
    api: openai
    base_url: http://localhost:11434/v1
    model: qwen3:4b
settings: {warmups: 1}
"""

GOOD_CASES = (
    '{"id": "c01", "prompt": "Hi", "expect": "greeting"}\n'
    '{"id": "c02", "prompt": "Bye", "expect": "farewell", "note": "x"}\n'
)


def write(tmp_path: Path, cases: str, trial: str = TRIAL_YAML) -> Path:
    (tmp_path / "cases.jsonl").write_text(cases)
    path = tmp_path / "trial.yaml"
    path.write_text(trial)
    return path


def test_valid_trial_loads(tmp_path: Path) -> None:
    trial = load_trial(write(tmp_path, GOOD_CASES))
    assert trial.name == "screen-sample"
    assert [s.id for s in trial.setups] == ["laptop"]
    assert [c.id for c in trial.cases] == ["c01", "c02"]
    assert trial.settings.warmups == 1
    assert trial.bar.parity_margin == 0.05


def test_bad_case_rows_reported_by_line_number(tmp_path: Path) -> None:
    cases = (
        '{"id": "c01", "prompt": "Hi", "expect": "x"}\n'
        '{"id": "c02", "expect": "x"}\n'  # missing prompt
        "not json\n"
    )
    with pytest.raises(TrialError) as exc:
        load_trial(write(tmp_path, cases))
    msg = str(exc.value)
    assert "line 2" in msg
    assert "line 3" in msg
    assert "line 1" not in msg


def test_duplicate_case_id_rejected(tmp_path: Path) -> None:
    cases = (
        '{"id": "c01", "prompt": "a", "expect": "x"}\n'
        '{"id": "c01", "prompt": "b", "expect": "x"}\n'
    )
    with pytest.raises(TrialError, match="line 2.*duplicate"):
        load_trial(write(tmp_path, cases))


def test_blank_lines_are_skipped(tmp_path: Path) -> None:
    trial = load_trial(write(tmp_path, GOOD_CASES + "\n\n"))
    assert len(trial.cases) == 2


def test_invalid_trial_yaml_rejected(tmp_path: Path) -> None:
    bad = TRIAL_YAML.replace("api: openai", "api: carrier-pigeon")
    with pytest.raises(TrialError, match="api"):
        load_trial(write(tmp_path, GOOD_CASES, bad))


def test_setup_params_passthrough(tmp_path: Path) -> None:
    trial_yaml = TRIAL_YAML.replace(
        "    model: qwen3:4b\n",
        "    model: qwen3:4b\n    params: {output_config: {effort: low}}\n",
    )
    trial = load_trial(write(tmp_path, GOOD_CASES, trial_yaml))
    assert trial.setups[0].params == {"output_config": {"effort": "low"}}


def test_params_cannot_override_core_fields(tmp_path: Path) -> None:
    trial_yaml = TRIAL_YAML.replace(
        "    model: qwen3:4b\n", "    model: qwen3:4b\n    params: {stream: false}\n"
    )
    with pytest.raises(TrialError, match="stream"):
        load_trial(write(tmp_path, GOOD_CASES, trial_yaml))


def test_baseline_defaults_and_validation(tmp_path: Path) -> None:
    trial = load_trial(write(tmp_path, GOOD_CASES))
    assert trial.baseline_id == "laptop"  # no 'baseline' setup: first setup
    explicit = TRIAL_YAML + "baseline: nope\n"
    with pytest.raises(TrialError, match="baseline"):
        load_trial(write(tmp_path, GOOD_CASES, explicit))
