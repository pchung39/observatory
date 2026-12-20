"""The `observatory` command line."""

from pathlib import Path
from typing import Annotated, Literal

import typer

from observatory.contracts import ContractError, Project, load_project
from observatory.plan import PlanError, build_plan, describe, write_plan
from observatory.report.terminal import build_report
from observatory.runner.run import run_workload

app = typer.Typer(
    help="Observatory: test open-weight models on one workload of your app, with evidence.",
    no_args_is_help=True,
)

ProjectOpt = Annotated[Path, typer.Option(
    "--project", help="The app's repository, or its .observatory directory.")]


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
    workload: Annotated[str, typer.Option(help="Workload id from workloads.yaml.")],
    project: ProjectOpt = Path("."),
    split: Annotated[str, typer.Option(help="dev, holdout or all.")] = "dev",
    deployment: Annotated[list[str] | None, typer.Option(
        help="Deployment id to include; repeat for more. Default: all.")] = None,
    run_id: Annotated[str | None, typer.Option(help="Name the run (default: generated).")] = None,
) -> None:
    """Run a workload's confirmed cases on its deployments, then print the report."""
    if split not in ("dev", "holdout", "all"):
        raise typer.BadParameter("split must be dev, holdout or all")
    p = _project(project)
    try:
        p.workload(workload)
    except ContractError as e:
        typer.echo(f"error: {e}", err=True)
        raise typer.Exit(2) from e
    chosen: Literal["dev", "holdout", "all"] = split  # type: ignore[assignment]
    rid = run_workload(p, workload, split=chosen, deployment_ids=deployment, run_id=run_id)
    typer.echo(build_report(p, rid), nl=False)


@app.command()
def report(run_id: str, project: ProjectOpt = Path(".")) -> None:
    """Print the report for a finished run."""
    p = _project(project)
    try:
        text = build_report(p, run_id)
    except KeyError as e:
        typer.echo(f"error: {e.args[0]}", err=True)
        raise typer.Exit(2) from e
    typer.echo(text, nl=False)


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
