"""observatory run <trial.yaml>"""

from __future__ import annotations

import os
import statistics
import subprocess
from pathlib import Path
from typing import Annotated

import typer

from observatory.adapters.anthropic_compat import AnthropicCompatAdapter
from observatory.adapters.base import Adapter
from observatory.adapters.openai_compat import OpenAICompatAdapter
from observatory.runners.request import AttemptInfo, run_request_trial
from observatory.store import Store
from observatory.trial import Settings, Setup, TrialError, load_trial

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


def _total_cost(costs: list[float | None]) -> str:
    known = [c for c in costs if c is not None]
    return f"${sum(known):.4f}" if known else "-"


def _summary(store: Store, run_id: str) -> None:
    rows = store.conn.execute(
        "select a.setup_id, a.status, m.text, m.first_content_ms, m.total_ms, m.cost_usd,"
        " g.passed"
        " from attempt a join metrics m on m.attempt_id = a.id"
        " left join grade g on g.attempt_id = a.id where a.run_id = ? and a.warmup = 0"
        " order by a.id", (run_id,)).fetchall()
    order: list[str] = []
    by_setup: dict[str, list] = {}
    for r in rows:
        if r["setup_id"] not in by_setup:
            order.append(r["setup_id"])
        by_setup.setdefault(r["setup_id"], []).append(r)

    def med(vals: list[float | None]) -> str:
        clean = [v for v in vals if v is not None]
        return _fmt_ms(statistics.median(clean)) if clean else "-"

    typer.echo(f"\n{'setup':<12} {'ok':>6} {'answered':>9} {'passed':>7} {'errors':>7} "
               f"{'median first':>13} {'median total':>13} {'cost':>9}")
    for sid in order:
        rs = by_setup[sid]
        n = len(rs)
        ok = [r for r in rs if r["status"] == "ok"]
        answered = [r for r in ok if (r["text"] or "").strip()]
        passed = sum(1 for r in rs if r["passed"])
        typer.echo(f"{sid:<12} {f'{len(ok)}/{n}':>6} {f'{len(answered)}/{n}':>9} "
                   f"{f'{passed}/{n}':>7} "
                   f"{n - len(ok):>7} "
                   f"{med([r['first_content_ms'] for r in answered]):>13} "
                   f"{med([r['total_ms'] for r in answered]):>13} "
                   f"{_total_cost([r['cost_usd'] for r in rs]):>9}")
    typer.echo("\nok = request finished; answered = it also produced visible content;\n"
               "passed = the answer met the case's expect (fixed rules, see grading.py).\n"
               "Medians use answered attempts only; errors and non-answers are counted, "
               "never dropped.\n"
               "cost = total for measured attempts (warm-ups excluded); - = no price set.")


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
    typer.echo(f"run {run_id}\nraw logs: {store.dir / 'raw' / run_id}\n"
               f"database: {store.dir / 'observatory.db'}")
