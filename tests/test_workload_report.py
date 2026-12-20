import re
import subprocess
from pathlib import Path

import pytest
import yaml
from typer.testing import CliRunner

from observatory.areas import build_repo_map
from observatory.capture import CapturedSession, CapturedTurn, CaptureStore, PathTouch
from observatory.cli import app
from observatory.report.workload import render_workload_report
from observatory.trial import TrialError
from observatory.workload import analyze_workload
from observatory.workload_trial import load_workload_trial

TRIAL = {
    "name": "migration",
    "workload": {"source": "captures", "since": "3650d", "buckets": {"short": 2, "medium": 5}},
    "areas": {
        "root": "repo",
        "define": [{"name": "billing", "paths": ["billing/**"], "risk": "high"}],
        "min_evidence": {"turns": 1, "sessions": 1},
    },
    "bar": {"parity_margin": 0.05, "cost_per_task_max": 0.5, "wall_clock_max": 1.5},
    "stages": {"screen": {"turns": 300}},
    "setups": [
        {"id": "baseline", "api": "anthropic", "base_url": "https://api.anthropic.com",
         "model": "claude-opus-5-5",
         "price": {"input_per_mtok": 4, "output_per_mtok": 20,
                   "cache_read_per_mtok": 0.4, "cache_write_per_mtok": 5}},
        {"id": "hosted", "api": "anthropic", "base_url": "https://example.invalid",
         "model": "open-model", "price": {"input_per_mtok": 0.5, "output_per_mtok": 1}},
        {"id": "unpriced", "api": "anthropic", "base_url": "http://localhost:11434",
         "model": "qwen3:4b", "transforms": ["strip_cache_control"]},
        {"id": "cascade", "kind": "cascade", "first": "hosted", "fallback": "baseline"},
    ],
    "settings": {"max_turns": 60, "warmups": 1},
}


def write_trial(tmp_path: Path, data: dict | None = None) -> Path:
    p = tmp_path / "trial.yaml"
    p.write_text(yaml.safe_dump(data or TRIAL, sort_keys=False))
    return p


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    root = tmp_path / "repo"
    for f in ["api/routes.py", "billing/charge.py", "tests/test_routes.py"]:
        (root / f).parent.mkdir(parents=True, exist_ok=True)
        (root / f).write_text("x\n")
    subprocess.run(["git", "-C", str(root), "init", "-q"], check=True)
    return root


@pytest.fixture
def store(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> CaptureStore:
    monkeypatch.setenv("OBSERVATORY_HOME", str(tmp_path / "home"))
    return CaptureStore()


def seed(store: CaptureStore, repo: Path, sid: str = "s1", source: str = "import:claude-code",
         prompt: str = "add <script>alert(1)</script> export", path: str = "api/routes.py",
         cached: bool = True) -> None:
    usage = {"input_tokens": 1000, "output_tokens": 500}
    if cached:
        usage["cache_read_input_tokens"] = 1_000_000
    store.save_session(
        CapturedSession(session_id=sid, source=source, repo_state="approximate", cwd=str(repo),
                        started_at="2026-12-18T10:00:00.000Z", first_prompt=prompt),
        [CapturedTurn(turn_id=f"{sid}:{i}", session_id=sid, index=i, replayable=False,
                      model="claude-opus-5-5", usage=usage,
                      action={"type": "tool_call", "calls": [{"name": "Edit", "arguments": {}}]},
                      paths_touched=[PathTouch(str(repo / path), "edit")])
         for i in range(3)],
    )


# --- trial loading ------------------------------------------------------------


def test_load_workload_trial(tmp_path: Path) -> None:
    t = load_workload_trial(write_trial(tmp_path))
    assert t.name == "migration"
    assert t.baseline_id == "baseline"
    assert t.repo_root == (tmp_path / "repo").resolve()
    assert set(t.candidate_prices()) == {"hosted"}
    assert t.unpriced_candidates() == ["unpriced"]
    assert t.workload_config().buckets.short == 2
    assert t.workload_config().min_sessions == 1


def test_baseline_needs_a_price(tmp_path: Path) -> None:
    data = yaml.safe_load(yaml.safe_dump(TRIAL))
    del data["setups"][0]["price"]
    with pytest.raises(TrialError, match="price"):
        load_workload_trial(write_trial(tmp_path, data))


def test_unknown_top_level_key_is_an_error(tmp_path: Path) -> None:
    data = {**TRIAL, "workloda": {}}
    with pytest.raises(TrialError):
        load_workload_trial(write_trial(tmp_path, data))


def test_bad_since_is_an_error(tmp_path: Path) -> None:
    data = {**TRIAL, "workload": {"since": "a while"}}
    with pytest.raises(TrialError, match="since"):
        load_workload_trial(write_trial(tmp_path, data))


def test_duplicate_setup_ids_are_an_error(tmp_path: Path) -> None:
    data = {**TRIAL, "setups": [TRIAL["setups"][0], TRIAL["setups"][0]]}
    with pytest.raises(TrialError, match="duplicate"):
        load_workload_trial(write_trial(tmp_path, data))


# --- source filter --------------------------------------------------------------


def test_source_filter(store, repo) -> None:
    seed(store, repo, "imported", source="import:claude-code")
    seed(store, repo, "recorded", source="proxy")
    t = load_workload_trial(write_trial(repo.parent))
    m = build_repo_map(repo)
    all_ = analyze_workload(store, m, t.baseline_price, source="captures")
    imported = analyze_workload(store, m, t.baseline_price, source="import:claude-code")
    assert {s.session_id for s in all_.sessions} == {"imported", "recorded"}
    assert {s.session_id for s in imported.sessions} == {"imported"}


# --- HTML report ----------------------------------------------------------------


def render(tmp_path: Path, store: CaptureStore, repo: Path, **kw) -> str:
    t = load_workload_trial(write_trial(tmp_path))
    m = build_repo_map(t.repo_root, t.areas)
    w = analyze_workload(store, m, t.baseline_price, t.candidate_prices(), t.workload_config())
    out = render_workload_report(t, w, m, tmp_path / "out" / "workload.html", **kw)
    return out.read_text()


def test_report_sections_and_labels(tmp_path, store, repo) -> None:
    seed(store, repo)
    seed(store, repo, "s2", path="billing/charge.py")
    html = render(tmp_path, store, repo)
    for section in ["spend", "areas", "types", "lengths", "candidates", "outlook", "segments",
                    "sessions", "method"]:
        assert f'id="{section}"' in html, section
    assert "API-equivalent" in html
    assert "if quality held" in html
    assert "billing" in html and "risk" in html
    assert "unpriced" in html  # candidate without a price is listed, not shown as free


def test_report_warns_when_cache_priced_as_input(tmp_path, store, repo) -> None:
    seed(store, repo, cached=True)
    html = render(tmp_path, store, repo)
    assert "cache" in html.lower()
    assert 'class="warn"' in html


def test_report_escapes_prompts(tmp_path, store, repo) -> None:
    seed(store, repo)
    html = render(tmp_path, store, repo)
    assert "<script>alert(1)</script>" not in html
    assert "&lt;script&gt;" in html


def test_report_can_omit_prompts(tmp_path, store, repo) -> None:
    seed(store, repo, prompt="secret plan for the export endpoint")
    html = render(tmp_path, store, repo, include_prompts=False)
    assert "secret plan" not in html


def test_report_is_offline(tmp_path, store, repo) -> None:
    seed(store, repo)
    html = render(tmp_path, store, repo)
    assert not re.search(r'(src|href)="https?://', html)
    assert "url(http" not in html


def test_report_with_no_sessions(tmp_path, store, repo) -> None:
    html = render(tmp_path, store, repo)
    assert "No captured sessions" in html


# --- CLI ------------------------------------------------------------------------


def test_cli_workload(tmp_path, store, repo) -> None:
    seed(store, repo)
    trial = write_trial(tmp_path)
    runs = tmp_path / "runs"
    result = CliRunner().invoke(app, ["workload", str(trial), "--runs-dir", str(runs)])
    assert result.exit_code == 0, result.output
    assert "API-equivalent" in result.output
    assert "hosted" in result.output
    assert (runs / "migration" / "workload.html").exists()


def test_cli_workload_empty_store_hints_import(tmp_path, store, repo) -> None:
    trial = write_trial(tmp_path)
    result = CliRunner().invoke(app, ["workload", str(trial), "--runs-dir", str(tmp_path / "r")])
    assert result.exit_code == 0, result.output
    assert "observatory import claude-code" in result.output


def test_cli_workload_bad_trial(tmp_path, store) -> None:
    trial = write_trial(tmp_path, {**TRIAL, "nope": 1})
    result = CliRunner().invoke(app, ["workload", str(trial)])
    assert result.exit_code == 2
