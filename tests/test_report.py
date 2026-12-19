import re
from pathlib import Path

import pytest
from typer.testing import CliRunner

from observatory import cli
from observatory.adapters.base import Event
from observatory.report import render_report
from observatory.store import Store
from observatory.trial import Bar, Price, Setup
from tests.test_request_runner import FakeAdapter

MS = 1_000_000
BAR = Bar(parity_margin=0.05, cost_per_task_max=0.5, wall_clock_max=1.5)


def answer(text: str, ms: float = 100) -> list[Event]:
    return [Event("sent", 0), Event("first_content", int(ms / 2 * MS)),
            Event("usage", int(ms * MS), {"prompt_tokens": 10, "completion_tokens": 5}),
            Event("done", int(ms * MS), {"text": text, "finish_reason": "stop"})]


@pytest.fixture
def run(tmp_path: Path) -> tuple[Store, str]:
    price = Price(input_per_mtok=4, output_per_mtok=20)
    setups = [Setup(id="base", api="anthropic", base_url="u", model="claude-opus-5-5",
                    price=price),
              Setup(id="cand", api="openai", base_url="u", model="qwen3:4b",
                    price=Price(input_per_mtok=0, output_per_mtok=0))]
    store = Store(tmp_path / "runs", "demo")
    run_id = store.start_run(name="demo", kind="request", bar=BAR, setups=setups,
                             git_commit="abc123", baseline="base")
    prices = {s.id: s.price for s in setups}

    def add(sid: str, cid: str, evs: list[Event], expect: str = "yes") -> None:
        store.record_attempt(run_id=run_id, setup_id=sid, case_id=cid, repeat=1, warmup=False,
                             events=evs, raw_request={}, raw_response="", expect=expect,
                             price=prices[sid])

    add("base", "c1", answer("yes"))
    add("base", "c2", answer("yes"))
    add("cand", "c1", answer("yes <script>alert(1)</script>"))
    add("cand", "c2", [Event("sent", 0), Event("error", MS, {"message": "HTTP 500 <b>x</b>"})])
    return store, run_id


def test_report_written_with_headline_and_setups(run: tuple[Store, str]) -> None:
    store, run_id = run
    path = render_report(store, run_id)
    assert path == store.dir / f"report-{run_id}.html"
    html = path.read_text()
    assert "<title>" in html
    assert "Incomplete: cand" in html  # headline
    assert "claude-opus-5-5" in html and "qwen3:4b" in html
    assert "on these 2 cases" in html or "2 cases" in html
    assert "abc123" in html  # method section


def test_model_output_is_escaped(run: tuple[Store, str]) -> None:
    html = render_report(*run).read_text()
    assert "<script>alert(1)</script>" not in html
    assert "&lt;script&gt;" in html
    assert "<b>x</b>" not in html


def test_failures_listed_with_error(run: tuple[Store, str]) -> None:
    html = render_report(*run).read_text()
    failures = html[html.index('id="failures"'):]
    assert "HTTP 500" in failures
    assert "c2" in failures


def test_raw_links_resolve_relative_to_report(run: tuple[Store, str]) -> None:
    path = render_report(*run)
    links = set(re.findall(r'href="([^"#]+\.json)"', path.read_text()))
    assert len(links) == 4
    for link in links:
        assert not Path(link).is_absolute()
        assert (path.parent / link).is_file()


def test_no_external_resources(run: tuple[Store, str]) -> None:
    html = render_report(*run).read_text()
    assert not re.search(r'(src|href)="https?:', html)
    assert "url(http" not in html
    assert "@import" not in html


def test_run_writes_report_and_report_command_finds_latest(tmp_path: Path,
                                                          monkeypatch: pytest.MonkeyPatch
                                                          ) -> None:
    (tmp_path / "cases.jsonl").write_text('{"id": "c1", "prompt": "one", "expect": "ok"}\n')
    trial = tmp_path / "trial.yaml"
    trial.write_text("""
name: cli-report
kind: request
cases: cases.jsonl
bar: {parity_margin: 0.05, cost_per_task_max: 0.5, wall_clock_max: 1.5}
setups:
  - {id: a, api: openai, base_url: http://x/v1, model: m}
settings: {warmups: 0}
""")
    monkeypatch.setattr(cli, "make_adapter", lambda s, settings: FakeAdapter())
    runs = tmp_path / "runs"
    result = CliRunner().invoke(cli.app, ["run", str(trial), "--runs-dir", str(runs)])
    assert result.exit_code == 0, result.output
    reports = list((runs / "cli-report").glob("report-*.html"))
    assert len(reports) == 1
    assert "report:" in result.output

    reports[0].unlink()
    result = CliRunner().invoke(cli.app, ["report", str(trial), "--runs-dir", str(runs)])
    assert result.exit_code == 0, result.output
    assert len(list((runs / "cli-report").glob("report-*.html"))) == 1


def test_report_command_without_runs_fails_cleanly(tmp_path: Path) -> None:
    (tmp_path / "cases.jsonl").write_text('{"id": "c1", "prompt": "one", "expect": "ok"}\n')
    trial = tmp_path / "trial.yaml"
    trial.write_text("""
name: never-run
kind: request
cases: cases.jsonl
bar: {parity_margin: 0.05, cost_per_task_max: 0.5, wall_clock_max: 1.5}
setups:
  - {id: a, api: openai, base_url: http://x/v1, model: m}
""")
    result = CliRunner().invoke(cli.app, ["report", str(trial),
                                          "--runs-dir", str(tmp_path / "runs")])
    assert result.exit_code == 2
    assert "no runs" in result.output


def test_baseline_row_without_data_shows_dash_not_one(tmp_path: Path) -> None:
    store = Store(tmp_path / "runs", "demo")
    setups = [Setup(id="base", api="openai", base_url="u", model="m")]
    run_id = store.start_run(name="demo", kind="request", bar=BAR, setups=setups,
                             git_commit=None, baseline="base")
    store.record_attempt(run_id=run_id, setup_id="base", case_id="c1", repeat=1, warmup=False,
                         events=[Event("sent", 0), Event("error", MS, {"message": "401"})],
                         raw_request={}, raw_response="", expect="yes")
    html = render_report(store, run_id).read_text()
    assert "1.00x" not in html
    assert "<title>Observatory · demo</title>" in html


def test_per_case_grid_flags_unstable_cases(tmp_path: Path) -> None:
    store = Store(tmp_path / "runs", "demo")
    setups = [Setup(id="base", api="openai", base_url="u", model="m")]
    run_id = store.start_run(name="demo", kind="request", bar=BAR, setups=setups,
                             git_commit=None, baseline="base",
                             settings={"repeats": 2, "warmups": 1, "seed": 42})
    for r, text in ((1, "yes"), (2, "no")):
        store.record_attempt(run_id=run_id, setup_id="base", case_id="c10", repeat=r,
                             warmup=False, events=answer(text), raw_request={},
                             raw_response="", expect="yes")
    html = render_report(store, run_id).read_text()
    grid = html[html.index('id="per-case"'):]
    assert "1/2" in grid
    assert "unstable" in grid
    method = html[html.index("<h2>Method"):]
    assert "42" in method  # seed shown so the order can be reproduced
