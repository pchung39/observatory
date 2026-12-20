"""observatory run <trial.yaml>"""

from __future__ import annotations

import os
import subprocess
from datetime import UTC, datetime
from pathlib import Path
from typing import Annotated

import typer
import yaml

from observatory.adapters.anthropic_compat import AnthropicCompatAdapter
from observatory.adapters.base import Adapter
from observatory.adapters.openai_compat import OpenAICompatAdapter
from observatory.areas import AreasConfig, build_repo_map, suggestions_yaml
from observatory.capture import CaptureStore
from observatory.importers.claude_code import import_claude_code, iso, parse_since
from observatory.report import latest_run_id, render_report
from observatory.report.workload import render_workload_report
from observatory.runners.request import AttemptInfo, run_request_trial
from observatory.store import Store
from observatory.summary import summarize
from observatory.trial import Settings, Setup, TrialError, load_trial
from observatory.workload import analyze_workload
from observatory.workload_trial import load_workload_trial

app = typer.Typer(no_args_is_help=True, add_completion=False)


@app.callback()
def main() -> None:
    """Observatory: can you move this AI work to an open-weight model?"""


def make_adapter(setup: Setup, settings: Settings) -> Adapter:
    if setup.api == "openai":
        return OpenAICompatAdapter(setup.base_url, api_key_env=setup.api_key_env,
                                   timeout_s=settings.timeout_s)
    if setup.api == "anthropic":
        return AnthropicCompatAdapter(setup.base_url, api_key_env=setup.api_key_env,
                                      timeout_s=settings.timeout_s)
    raise NotImplementedError(f"setup {setup.id!r}: api {setup.api!r} is not supported yet")


def _git_commit() -> str | None:
    try:
        out = subprocess.run(["git", "rev-parse", "HEAD"], capture_output=True, text=True,
                             cwd=Path(__file__).parent, timeout=5)
    except (OSError, subprocess.SubprocessError):
        return None
    return out.stdout.strip() or None


def _fmt_ms(v: float | None) -> str:
    return "-" if v is None else f"{v:,.0f}ms"


def _verdict(a: AttemptInfo) -> str:
    if a.passed is None:
        return ""
    return f"  {'PASS' if a.passed else 'FAIL'}: {a.grade_reason}"


def _print_attempt(a: AttemptInfo) -> None:
    tag = "warmup" if a.warmup else f"r{a.repeat}"
    if a.status == "ok" and not a.answered:
        typer.echo(f"  {a.setup_id:<12} {a.case_id:<8} {tag:<7} no answer ({a.finish_reason}) "
                   f"total={_fmt_ms(a.total_ms):>9}{_verdict(a)}")
    elif a.status == "ok":
        preview = (a.text or "").strip().replace("\n", " ")[:60]
        typer.echo(f"  {a.setup_id:<12} {a.case_id:<8} {tag:<7} ok     "
                   f"first={_fmt_ms(a.first_content_ms):>9} total={_fmt_ms(a.total_ms):>9}  "
                   f"{preview!r}{_verdict(a)}")
    else:
        typer.echo(f"  {a.setup_id:<12} {a.case_id:<8} {tag:<7} ERROR  {a.error}{_verdict(a)}")


def _money(v: float | None) -> str:
    return "-" if v is None else f"${v:.4f}"


def _usd(v: float | None) -> str:
    """Workload amounts: cents, except sub-cent values."""
    if v is None:
        return "-"
    return f"${v:,.2f}" if v == 0 or abs(v) >= 0.01 else f"${v:.4f}"


def _summary(store: Store, run_id: str) -> None:
    summ = summarize(store, run_id)
    typer.echo(f"\n{'setup':<12} {'ok':>6} {'answered':>9} {'passed':>7} {'errors':>7} "
               f"{'median first':>13} {'median total':>13} {'cost':>9}")
    for st in summ.setups.values():
        n = st.n
        typer.echo(f"{st.id:<12} {f'{st.ok}/{n}':>6} {f'{st.answered}/{n}':>9} "
                   f"{f'{st.passed}/{n}':>7} {st.errors:>7} "
                   f"{_fmt_ms(st.median_first_ms):>13} {_fmt_ms(st.median_total_ms):>13} "
                   f"{_money(st.cost_total):>9}")
    typer.echo("\nok = request finished; answered = it also produced visible content;\n"
               "passed = the answer met the case's expect (fixed rules, see grading.py).\n"
               "Medians use answered attempts only; errors and non-answers are counted, "
               "never dropped.\n"
               "cost = total for measured attempts (warm-ups excluded); - = no price set.")
    typer.echo(f"\n{summ.headline}")
    for sid, d in summ.decisions.items():
        typer.echo(f"  {sid}: {d.status} - {d.reason}")
        st = summ.setups[sid]
        if st.unstable_cases:
            cases = ", ".join(f"{c} ({st.per_case[c][0]}/{st.per_case[c][1]})"
                              for c in st.unstable_cases)
            typer.echo(f"    unstable: {cases}")


@app.command()
def run(
    trial_path: Annotated[Path, typer.Argument(exists=True, dir_okay=False, help="trial.yaml")],
    runs_dir: Annotated[Path, typer.Option(help="Where raw logs and the DB go.")] = Path("runs"),
) -> None:
    """Run a request trial: every case on every setup, everything recorded."""
    try:
        trial = load_trial(trial_path)
        settings = trial.settings
        adapters = {s.id: make_adapter(s, settings) for s in trial.setups}
    except (TrialError, NotImplementedError) as e:
        typer.echo(f"error: {e}", err=True)
        raise typer.Exit(2) from e

    for s in trial.setups:
        if s.api_key_env and not os.environ.get(s.api_key_env):
            typer.echo(f"warning: {s.api_key_env} is not set; setup {s.id!r} will likely fail "
                       "(its attempts are still recorded)", err=True)

    store = Store(runs_dir, trial.name)
    typer.echo(f"trial {trial.name}: {len(trial.setups)} setups x {len(trial.cases)} cases x "
               f"{settings.repeats} repeats (+{settings.warmups} warm-up per setup)")
    run_id = run_request_trial(trial, store, lambda s: adapters[s.id],
                               git_commit=_git_commit(), on_attempt=_print_attempt)
    _summary(store, run_id)
    report = render_report(store, run_id)
    typer.echo(f"\nrun {run_id}\nraw logs: {store.dir / 'raw' / run_id}\n"
               f"database: {store.dir / 'observatory.db'}\nreport: {report}")


@app.command()
def report(
    trial_path: Annotated[Path, typer.Argument(exists=True, dir_okay=False, help="trial.yaml")],
    runs_dir: Annotated[Path, typer.Option(help="Where raw logs and the DB go.")] = Path("runs"),
    run_id: Annotated[str | None, typer.Option(help="Run to report (default: latest).")] = None,
) -> None:
    """Write the offline HTML report for a run (default: the latest)."""
    try:
        trial = load_trial(trial_path)
    except TrialError as e:
        typer.echo(f"error: {e}", err=True)
        raise typer.Exit(2) from e
    store = Store(runs_dir, trial.name)
    rid = run_id or latest_run_id(store)
    if rid is None:
        typer.echo(f"error: no runs for trial {trial.name!r} in {runs_dir}", err=True)
        raise typer.Exit(2)
    try:
        path = render_report(store, rid)
    except KeyError as e:
        typer.echo(f"error: {e.args[0]}", err=True)
        raise typer.Exit(2) from e
    typer.echo(f"report: {path}")


@app.command("import")
def import_(
    source: Annotated[str, typer.Argument(help="Where to import from: claude-code")],
    since: Annotated[str, typer.Option(help="How far back: 14d, 12h, 2w.")] = "14d",
    projects_dir: Annotated[
        Path | None, typer.Option(help="Claude Code projects folder (default ~/.claude/projects).")
    ] = None,
) -> None:
    """Import existing sessions into the local capture store. Nothing is sent anywhere."""
    if source != "claude-code":
        typer.echo(f"error: unknown source {source!r}; supported: claude-code", err=True)
        raise typer.Exit(2)
    try:
        window = parse_since(since)
    except ValueError as e:
        typer.echo(f"error: {e}", err=True)
        raise typer.Exit(2) from e
    store = CaptureStore()
    try:
        r = import_claude_code(store, projects_dir=projects_dir, since=window)
    except FileNotFoundError as e:
        typer.echo(f"error: {e}", err=True)
        raise typer.Exit(2) from e
    finally:
        store.close()

    typer.echo(
        f"imported {r.sessions} sessions, {r.turns} turns "
        f"({r.sidechain_turns} from subagents) from the last {since}"
    )
    typer.echo(f"read {r.files} transcript files; {r.too_old} older sessions skipped")
    if r.synthetic_skipped or r.no_request_id:
        typer.echo(
            f"skipped {r.synthetic_skipped} local (synthetic) messages, "
            f"{r.no_request_id} assistant entries without a request id"
        )
    if r.unknown_types:
        kinds = ", ".join(f"{k} ×{n}" for k, n in sorted(r.unknown_types.items()))
        typer.echo(f"ignored unknown entry types (format may have changed): {kinds}")
    for b in r.bad_lines[:10]:
        typer.echo(f"bad line: {b.file}:{b.line}: {b.reason}", err=True)
    if len(r.bad_lines) > 10:
        typer.echo(f"... and {len(r.bad_lines) - 10} more bad lines", err=True)
    typer.echo("turns are not replayable (transcripts lack the exact request); "
               "use `observatory record` for replayable turns")
    typer.echo(f"store: {store.root}")


@app.command("map")
def map_(
    repo: Annotated[Path, typer.Argument(exists=True, file_okay=False, help="Repository to map.")],
    config: Annotated[
        Path | None, typer.Option(exists=True, dir_okay=False, help="trial.yaml with `areas:`.")
    ] = None,
    depth: Annotated[
        int | None, typer.Option(min=1, help="Folder levels per auto area (2 for monorepos).")
    ] = None,
) -> None:
    """Split a repo into code areas, with test coverage and suggested risk flags. Local only."""
    try:
        raw = (yaml.safe_load(config.read_text()) or {}).get("areas", {}) if config else {}
        cfg = AreasConfig(**(raw or {}))
    except (ValueError, yaml.YAMLError) as e:
        typer.echo(f"error: bad `areas:` block in {config}: {e}", err=True)
        raise typer.Exit(2) from e
    if depth is not None:
        cfg = cfg.model_copy(update={"depth": depth})
    m = build_repo_map(repo, cfg)

    typer.echo(f"{len(m.files)} files in {len(m.areas)} areas  ({m.root})\n")
    typer.echo(f"{'area':<28} {'files':>6}  {'tests':<5}  {'risk':<5}  languages")
    for a in sorted(m.areas.values(), key=lambda a: (-a.files, a.name)):
        typer.echo(
            f"{a.name:<28} {a.files:>6}  {'yes' if a.has_tests else 'no':<5}  "
            f"{a.risk or '-':<5}  {', '.join(a.languages) or '-'}"
            + ("  (defined)" if a.source == "defined" else "")
        )
    if m.suggestions:
        typer.echo("\nsuggested risk flags (not applied; paste into trial.yaml to confirm):\n")
        typer.echo(suggestions_yaml(m.suggestions))
    else:
        typer.echo("\nno risk flags suggested")


@app.command()
def workload(
    trial_path: Annotated[Path, typer.Argument(exists=True, dir_okay=False, help="trial.yaml")],
    runs_dir: Annotated[Path, typer.Option(help="Where the report goes.")] = Path("runs"),
    prompts: Annotated[
        bool, typer.Option("--prompts/--no-prompts", help="Show first prompts in the report.")
    ] = True,
) -> None:
    """Stage 0: where your captured work's spend goes, and what candidates would cost.
    No model runs; nothing is sent anywhere."""
    try:
        trial = load_workload_trial(trial_path)
    except TrialError as e:
        typer.echo(f"error: {e}", err=True)
        raise typer.Exit(2) from e
    repo_map = build_repo_map(trial.repo_root, trial.areas)
    store = CaptureStore()
    try:
        cutoff = iso(datetime.now(UTC) - parse_since(trial.workload.since))
        w = analyze_workload(
            store, repo_map, trial.baseline_price, trial.candidate_prices(),
            trial.workload_config(), since=cutoff, source=trial.workload.source,
        )
    finally:
        store.close()
    out = render_workload_report(
        trial, w, repo_map, runs_dir / trial.name / "workload.html", include_prompts=prompts
    )

    typer.echo(f"workload: {trial.name} · last {trial.workload.since} · repo {repo_map.root}")
    if not w.sessions:
        typer.echo("no captured sessions for this repo yet. Run `observatory import claude-code`"
                   " (or `observatory record -- claude`), then run this again.")
        if w.excluded_other_repos:
            typer.echo(f"({w.excluded_other_repos} captured sessions are from other repos)")
        typer.echo(f"report: {out}")
        return
    typer.echo(
        f"{len(w.sessions)} session{'' if len(w.sessions) == 1 else 's'}, "
        f"{w.total_turns} API calls · "
        f"API-equivalent spend {_usd(w.total_spend_usd)} at {trial.baseline_id} list prices"
    )
    typer.echo("(subscription users don't pay per token; read this as the value of the work)")
    if w.cache_read_share is not None:
        typer.echo(f"cache reads are {w.cache_read_share:.0%} of input tokens")

    typer.echo("\nwhere the spend goes:")
    for a in sorted(w.by_area.values(), key=lambda a: -a.spend_usd)[:12]:
        share = a.spend_usd / w.total_spend_usd if w.total_spend_usd else 0
        flags = " ".join(f for f in ("risk" if a.risk else "", "tests" if a.has_tests else "") if f)
        typer.echo(f"  {a.name:<28} {_usd(a.spend_usd):>10}  {share:>4.0%}  {flags}")

    typer.echo("\ncandidates, if quality held:")
    for c in sorted(w.candidates.values(), key=lambda c: -(c.saving_share or -9)):
        note = "  ! no cache price: cached input billed at full input rate" \
            if c.cache_priced_as_input else ""
        share = "-" if c.saving_share is None else f"{c.saving_share:+.0%}"
        typer.echo(f"  {c.setup_id:<28} {_usd(c.cost_usd):>10}  saving {share}{note}")
    for sid in trial.unpriced_candidates():
        typer.echo(f"  {sid:<28} {'-':>10}  unpriced (add a price to estimate)")

    o = w.outlook
    typer.echo(
        f"\noutlook (not a verdict): tested low-risk {o.tested_low_risk_share:.0%} · "
        f"risk-flagged {o.risk_share:.0%} · untested {o.untested_share:.0%} · "
        f"not one area {o.unattributed_share:.0%}"
    )
    if w.unpriced_turns:
        typer.echo(f"{w.unpriced_turns} API calls had no usage data (unpriced, not free)")
    typer.echo(f"report: {out}")
