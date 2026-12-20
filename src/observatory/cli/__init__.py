"""The `observatory` command line."""

import os
import shutil
import sys
from pathlib import Path
from typing import Annotated, Literal

import typer
from rich.console import Console

from observatory.contracts import ContractError, Project, load_project
from observatory.plan import (
    Plan,
    PlanError,
    build_plan,
    describe,
    load_plan,
    verify_plan,
    write_plan,
)
from observatory.report.pretty import pretty_report
from observatory.report.terminal import build_report
from observatory.runner.run import new_run_id, remaining, resume_run, run_plan
from observatory.runner.store import Store

app = typer.Typer(
    help="Observatory: test open-weight models on one workload of your app, with evidence.",
    no_args_is_help=True,
)

ProjectOpt = Annotated[Path, typer.Option(
    "--project", help="The app's repository, or its .observatory directory.")]
ViewOpt = Annotated[Literal["auto", "pretty", "plain"], typer.Option(
    "--view", help="pretty: colours and tables. plain: stable text for agents and files. "
                   "auto: pretty in a terminal, plain otherwise or when NO_COLOR is set.")]


def _print_report(p: Project, run_id: str, view: str) -> None:
    pretty = view == "pretty" or (
        view == "auto" and sys.stdout.isatty() and not os.environ.get("NO_COLOR"))
    if pretty:
        width = min(shutil.get_terminal_size((116, 40)).columns, 120)
        pretty_report(p, run_id, Console(width=width))
    else:
        typer.echo(build_report(p, run_id), nl=False)


@app.callback()
def main() -> None:
    """Observatory: test open-weight models on one workload of your app, with evidence."""


def _project(path: Path) -> Project:
    root = path if path.name == ".observatory" else path / ".observatory"
    try:
        return load_project(root)
    except ContractError as e:
        typer.echo(f"error: {e}", err=True)
        raise typer.Exit(2) from e


@app.command()
def run(
    plan: Annotated[Path | None, typer.Option(help="A plan made by `observatory plan`.")] = None,
    workload: Annotated[str | None, typer.Option(
        help="Plan and run this workload in one step instead of using --plan.")] = None,
    project: ProjectOpt = Path("."),
    split: Annotated[str, typer.Option(help="dev, holdout or all (with --workload).")] = "dev",
    deployment: Annotated[list[str] | None, typer.Option(
        help="Deployment id to include (with --workload); repeat for more.")] = None,
    budget_usd: Annotated[float | None, typer.Option(
        help="Spend cap (with --workload). Required for real providers.")] = None,
    yes: Annotated[bool, typer.Option(
        "--yes", help="Approve without asking. Only after the plan was reviewed.")] = False,
    run_id: Annotated[str | None, typer.Option(help="Name the run (default: generated).")] = None,
    view: ViewOpt = "auto",
) -> None:
    """Run a plan's cases on its deployments, then print the report.

    Asks before sending anything to a provider, unless --yes.
    """
    if (plan is None) == (workload is None):
        raise typer.BadParameter("give either --plan or --workload")
    if split not in ("dev", "holdout", "all"):
        raise typer.BadParameter("split must be dev, holdout or all")
    try:
        if plan is not None:
            p = _project(plan.parent.parent)
            the_plan = load_plan(plan)
        else:
            p = _project(project)
            the_plan = build_plan(p, workload or "", split=split,  # type: ignore[arg-type]
                                  deployment_ids=deployment, budget_usd=budget_usd)
        problems = verify_plan(p, the_plan)
    except (PlanError, ContractError) as e:
        typer.echo(f"error: {e}", err=True)
        raise typer.Exit(2) from e
    if problems:
        typer.echo("error: the project changed since the plan was made:\n  "
                   + "\n  ".join(problems) + "\nMake a new plan.", err=True)
        raise typer.Exit(2)
    if the_plan.remote and not yes:
        typer.echo(describe(the_plan, p))
        hosts = ", ".join(sorted({d.destination for d in the_plan.remote}))
        n = sum(d.requests for d in the_plan.remote)
        question = (f"Send {n} requests to {hosts}, worst case "
                    f"${sum(d.ceiling_usd for d in the_plan.remote):.4f}, "
                    f"budget ${the_plan.budget_usd:.2f}?")
        if not typer.confirm(question, default=False):
            typer.echo("Nothing was sent.")
            raise typer.Exit(1)
    rid = run_id or new_run_id()
    try:
        run_plan(p, the_plan, run_id=rid)
    except KeyboardInterrupt:
        typer.echo(f"\nInterrupted. Continue with: observatory resume {rid} --project {p.repo}")
        raise typer.Exit(130) from None
    _print_report(p, rid, view)


@app.command()
def resume(
    run_id: str,
    project: ProjectOpt = Path("."),
    retry_uncertain: Annotated[bool, typer.Option(
        "--retry-uncertain",
        help="Resend calls that were sent but have no result. They may have been billed.")]
        = False,
    yes: Annotated[bool, typer.Option("--yes", help="Approve without asking.")] = False,
    view: ViewOpt = "auto",
) -> None:
    """Continue an interrupted or paused run without repeating finished calls."""
    p = _project(project)
    try:
        todo = remaining(p, run_id, retry_uncertain)
        store_plan = _run_plan_of(p, run_id)
    except (KeyError, PlanError) as e:
        typer.echo(f"error: {e}", err=True)
        raise typer.Exit(2) from e
    remote = {d.id: d.destination for d in store_plan.remote}
    n = sum(v for k, v in todo.items() if k in remote)
    if n and not yes:
        hosts = ", ".join(sorted({remote[k] for k, v in todo.items() if k in remote and v}))
        if not typer.confirm(f"Resume {run_id}: send up to {n} requests to {hosts}, "
                             f"within the remaining budget?", default=False):
            typer.echo("Nothing was sent.")
            raise typer.Exit(1)
    try:
        resume_run(p, run_id, retry_uncertain=retry_uncertain)
    except PlanError as e:
        typer.echo(f"error: {e}", err=True)
        raise typer.Exit(2) from e
    except KeyboardInterrupt:
        typer.echo(f"\nInterrupted. Continue with: observatory resume {run_id} --project {p.repo}")
        raise typer.Exit(130) from None
    _print_report(p, run_id, view)


def _run_plan_of(p: Project, run_id: str) -> Plan:
    store = Store(p.root / "runs" / "observatory.db")
    try:
        run = store.get_run(run_id)
    finally:
        store.close()
    if run.plan_id is None:
        raise PlanError(f"run {run_id} has no plan to resume from")
    return load_plan(p.root / "plans" / f"{run.plan_id}.yaml")


@app.command()
def report(run_id: str, project: ProjectOpt = Path("."), view: ViewOpt = "auto") -> None:
    """Print the report for a finished run."""
    p = _project(project)
    try:
        _print_report(p, run_id, view)
    except KeyError as e:
        typer.echo(f"error: {e.args[0]}", err=True)
        raise typer.Exit(2) from e


@app.command()
def plan(
    workload: Annotated[str, typer.Option(help="Workload id from workloads.yaml.")],
    project: ProjectOpt = Path("."),
    split: Annotated[str, typer.Option(help="dev, holdout or all.")] = "dev",
    deployment: Annotated[list[str] | None, typer.Option(
        help="Deployment id to include; repeat for more. Default: all.")] = None,
    repeats: Annotated[int, typer.Option(help="Times to run each case.")] = 1,
    max_output_tokens: Annotated[int, typer.Option(help="Output cap per call.")] = 512,
    budget_usd: Annotated[float | None, typer.Option(
        help="Spend cap for the run. Required when any deployment is a real provider.")] = None,
) -> None:
    """Freeze what a run will do, show its cost and where data goes, and save it."""
    if split not in ("dev", "holdout", "all"):
        raise typer.BadParameter("split must be dev, holdout or all")
    p = _project(project)
    try:
        made = build_plan(p, workload, split=split,  # type: ignore[arg-type]
                          deployment_ids=deployment, repeats=repeats,
                          max_output_tokens=max_output_tokens, budget_usd=budget_usd)
    except (PlanError, ContractError) as e:
        typer.echo(f"error: {e}", err=True)
        raise typer.Exit(2) from e
    path = write_plan(p, made)
    typer.echo(describe(made, p), nl=False)
    typer.echo(f"\nSaved: {path}\nTo approve and run: observatory run --plan {path}")
