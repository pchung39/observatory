"""The `observatory` command line."""

import os
import shutil
import sys
from pathlib import Path
from typing import Annotated, Literal

import typer
import yaml
from rich.console import Console

from observatory.catalog.sync import catalog_client, diff, load_snapshot, sync, write_snapshot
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


def _pretty(view: str) -> bool:
    return view == "pretty" or (
        view == "auto" and sys.stdout.isatty() and not os.environ.get("NO_COLOR"))


def _console() -> Console:
    return Console(width=min(shutil.get_terminal_size((116, 40)).columns, 120))


def _print_report(p: Project, run_id: str, view: str, revised: bool = False,
                  as_json: bool = False) -> None:
    if as_json:
        from observatory.report.machine import report_json
        typer.echo(report_json(p, run_id, revised=revised), nl=False)
        return
    store = Store(p.root / "runs" / "observatory.db")
    try:
        kind = store.get_run(run_id).kind
    finally:
        store.close()
    if kind == "investigate":
        from observatory.investigations.report import investigation_report
        from observatory.report.investigation import investigation_text, render_investigation
        r = investigation_report(p, run_id)
        if _pretty(view):
            render_investigation(r, _console())
        else:
            typer.echo(investigation_text(r), nl=False)
        return
    if kind == "verify":
        from observatory.report.recommendation import recommendation_text, render_recommendation
        if _pretty(view):
            render_recommendation(p, run_id, _console(), revised=revised)
        else:
            typer.echo(recommendation_text(p, run_id, revised=revised), nl=False)
        return
    if _pretty(view):
        pretty_report(p, run_id, _console())
    else:
        typer.echo(build_report(p, run_id), nl=False)


JsonOpt = Annotated[bool, typer.Option(
    "--json", help="Print versioned JSON for agents. Never asks: a plan that sends data "
    "needs --yes, given only after the developer approved the plan.")]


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
    as_json: JsonOpt = False,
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
    _approve(p, the_plan, yes, as_json)
    rid = run_id or new_run_id()
    try:
        run_plan(p, the_plan, run_id=rid)
    except KeyboardInterrupt:
        typer.echo(f"\nInterrupted. Continue with: observatory resume {rid} --project {p.repo}")
        raise typer.Exit(130) from None
    _print_report(p, rid, view, as_json=as_json)


def _approve(p: Project, the_plan: Plan, yes: bool, as_json: bool = False) -> None:
    """Show the plan and ask before anything is sent to a provider."""
    if not the_plan.remote or yes:
        return
    if as_json:
        hosts = ", ".join(sorted({d.destination for d in the_plan.remote}))
        typer.echo(f"error: this plan sends data to {hosts}, and --json never asks. Show the "
                   f"developer the plan (observatory plan ... --json), and pass --yes only "
                   "after they approve it. Nothing was sent.", err=True)
        raise typer.Exit(2)
    typer.echo(describe(the_plan, p))
    hosts = ", ".join(sorted({d.destination for d in the_plan.remote}))
    n = sum(d.requests for d in the_plan.remote)
    question = (f"Send {n} requests to {hosts}, worst case "
                f"${sum(d.ceiling_usd for d in the_plan.remote):.4f}, "
                f"budget ${the_plan.budget_usd:.2f}?")
    if not typer.confirm(question, default=False):
        typer.echo("Nothing was sent.")
        raise typer.Exit(1)


@app.command()
def probe(
    workload: Annotated[str, typer.Option(help="Workload id from workloads.yaml.")],
    deployment: Annotated[list[str], typer.Option(
        help="Deployment id to probe; repeat for more.")],
    project: ProjectOpt = Path("."),
    budget_usd: Annotated[float | None, typer.Option(
        help="Spend cap. Required for real providers.")] = None,
    yes: Annotated[bool, typer.Option("--yes", help="Approve without asking.")] = False,
    dry_run: Annotated[bool, typer.Option(
        "--dry-run", help="Show what the probe would send, and its cost, then stop.")] = False,
    as_json: JsonOpt = False,
) -> None:
    """Check pinned deployments on the shortest and longest cases before screening.

    Fixed checks: the call works with the pinned settings, the pinned host served it,
    the answer is strict JSON matching the case schema, and no hidden reasoning when it is
    turned off. A failure rules the deployment out, with the reason, in later reports.
    """
    from observatory.selection.probes import probe_plan, probe_results, record_measured

    p = _project(project)
    try:
        the_plan = probe_plan(p, workload, deployment, budget_usd=budget_usd)
    except (PlanError, ContractError) as e:
        typer.echo(f"error: {e}", err=True)
        raise typer.Exit(2) from e
    if dry_run:
        again = " ".join(["observatory probe --workload", workload,
                          *(f"--deployment {d}" for d in deployment),
                          *([f"--budget-usd {budget_usd:g}"] if budget_usd is not None else []),
                          "--project", str(p.repo), "--yes"])
        if as_json:
            from observatory.report.machine import plan_out
            typer.echo(plan_out(the_plan, p, path=None, next=[again]).model_dump_json(indent=2))
        else:
            typer.echo(describe(the_plan, p) + f"\nNothing was sent. To run it: {again}")
        return
    _approve(p, the_plan, yes, as_json)
    rid = new_run_id()
    try:
        run_plan(p, the_plan, run_id=rid)
    except KeyboardInterrupt:
        typer.echo(f"\nInterrupted. Continue with: observatory resume {rid} --project {p.repo}")
        raise typer.Exit(130) from None
    names = {d.id: d.display_name for d in p.deployments}
    if as_json:
        from observatory.report.machine import ProbeOut, ProbeResultOut
        verdicts = {True: "passed", False: "rule_out", None: "not_probed"}
        results = probe_results(p, rid)
        facts = record_measured(p, rid)
        typer.echo(ProbeOut(
            run_id=rid, workload=workload, cases=the_plan.case_ids,
            results=[ProbeResultOut(deployment_id=d, name=names[d], verdict=verdicts[r.ok],
                                    problems=r.problems, schema_checked=r.schema_checked)
                     for d, r in results.items()],
            measured_facts=len(facts),
            measured_path=str(p.root / "catalog" / "measured.yaml"),
            raw=str(p.root / "runs" / rid / "raw")).model_dump_json(indent=2))
        return
    typer.echo(f"Probe {rid} · {workload} · cases {', '.join(the_plan.case_ids)}")
    for dep_id, r in probe_results(p, rid).items():
        verdict = {True: "passed", False: "rule out", None: "not probed"}[r.ok]
        detail = f": {'; '.join(r.problems)}" if r.problems else ""
        typer.echo(f"  {names[dep_id]}: {verdict}{detail}")
    facts = record_measured(p, rid)
    if facts:
        typer.echo(f"Recorded {len(facts)} measured fact{'s' if len(facts) != 1 else ''} "
                   f"in {p.root / 'catalog' / 'measured.yaml'}.")
    typer.echo(f"Raw requests and responses: {p.root / 'runs' / rid / 'raw'}")


@app.command()
def investigate(
    run: Annotated[str, typer.Option("--run", help="The dev screen run to investigate.")],
    test: Annotated[str, typer.Option(
        help="input_integrity (sends nothing), position, distractor, retrieval or "
        "schema_mode.")],
    deployment: Annotated[str, typer.Option(help="The deployment whose failures to test.")],
    field: Annotated[str | None, typer.Option(
        help="retrieval: the request field that identifies the right records.")] = None,
    project: ProjectOpt = Path("."),
    budget_usd: Annotated[float | None, typer.Option(
        help="Spend cap. Required for real providers.")] = None,
    yes: Annotated[bool, typer.Option("--yes", help="Approve without asking.")] = False,
    dry_run: Annotated[bool, typer.Option(
        "--dry-run", help="Show what it would send, and its cost, then stop.")] = False,
    view: ViewOpt = "auto",
    as_json: JsonOpt = False,
) -> None:
    """Test one hypothesis about a candidate's failures: change one thing, replay the same
    dev cases unchanged and changed, and report what was fixed, broken or unchanged."""
    p = _project(project)
    if test == "input_integrity":
        from observatory.investigations.integrity import integrity_report
        from observatory.report.investigation import integrity_text
        try:
            r = integrity_report(p, run, deployment)
        except KeyError as e:
            typer.echo(f"error: {e.args[0]}", err=True)
            raise typer.Exit(2) from e
        if as_json:
            typer.echo(r.model_dump_json(indent=2))
        else:
            typer.echo(integrity_text(r), nl=False)
        return
    from observatory.investigations.plan import build_investigation_plan
    try:
        the_plan = build_investigation_plan(p, run, test, deployment, field=field,
                                            budget_usd=budget_usd)
    except (PlanError, ContractError) as e:
        typer.echo(f"error: {e}", err=True)
        raise typer.Exit(2) from e
    if dry_run:
        again = " ".join(["observatory investigate --run", run, "--test", test,
                          "--deployment", deployment,
                          *([f"--field {field}"] if field else []),
                          *([f"--budget-usd {budget_usd:g}"] if budget_usd is not None else []),
                          "--project", str(p.repo), "--yes"])
        if as_json:
            from observatory.report.machine import plan_out
            typer.echo(plan_out(the_plan, p, path=None, next=[again]).model_dump_json(indent=2))
        else:
            typer.echo(describe(the_plan, p) + f"\nNothing was sent. To run it: {again}")
        return
    write_plan(p, the_plan)
    _approve(p, the_plan, yes, as_json)
    rid = new_run_id()
    try:
        run_plan(p, the_plan, run_id=rid)
    except KeyboardInterrupt:
        typer.echo(f"\nInterrupted. Continue with: observatory resume {rid} --project {p.repo}")
        raise typer.Exit(130) from None
    _print_report(p, rid, view, as_json=as_json)


@app.command()
def verify(
    run: Annotated[str, typer.Option("--run", help="The screen run the finalists come from.")],
    finalist: Annotated[list[str], typer.Option(
        help="Deployment id to verify; repeat for more.")],
    variant: Annotated[str | None, typer.Option(
        help="Verify the finalist with a change an investigation tested on dev cases, e.g. "
        "schema_mode or retrieval:service. Needs exactly one --finalist.")] = None,
    project: ProjectOpt = Path("."),
    budget_usd: Annotated[float | None, typer.Option(
        help="Spend cap. Required for real providers.")] = None,
    yes: Annotated[bool, typer.Option("--yes", help="Approve without asking.")] = False,
    view: ViewOpt = "auto",
    as_json: JsonOpt = False,
) -> None:
    """Run finalists and the current model on the untouched holdout, then recommend.

    Needs acceptance criteria in workloads.yaml, set before the holdout is seen.
    """
    from observatory.decisions.verify import Finalist, build_verify_plan

    if variant is not None and len(finalist) != 1:
        typer.echo("error: --variant applies to one finalist: give exactly one --finalist",
                   err=True)
        raise typer.Exit(2)
    p = _project(project)
    try:
        the_plan = build_verify_plan(p, run, [Finalist(deployment_id=f, variant=variant)
                                              for f in finalist], budget_usd=budget_usd)
    except (PlanError, ContractError) as e:
        typer.echo(f"error: {e}", err=True)
        raise typer.Exit(2) from e
    write_plan(p, the_plan)
    _approve(p, the_plan, yes, as_json)
    rid = new_run_id()
    try:
        run_plan(p, the_plan, run_id=rid)
    except KeyboardInterrupt:
        typer.echo(f"\nInterrupted. Continue with: observatory resume {rid} --project {p.repo}")
        raise typer.Exit(130) from None
    _print_report(p, rid, view, as_json=as_json)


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
def report(run_id: str, project: ProjectOpt = Path("."), view: ViewOpt = "auto",
           revised: Annotated[bool, typer.Option(
               "--revised", help="Judge a verify run by today's files instead of the inputs it "
               "was made with. Labelled as a revised analysis.")] = False,
           as_json: JsonOpt = False) -> None:
    """Print the report for a finished run."""
    p = _project(project)
    try:
        _print_report(p, run_id, view, revised, as_json)
    except KeyError as e:
        typer.echo(f"error: {e.args[0]}", err=True)
        raise typer.Exit(2) from e


@app.command()
def discover(
    path: Annotated[Path, typer.Argument(help="The app's repository.")] = Path("."),
    as_json: Annotated[bool, typer.Option(
        "--json", help="Print the inventory as JSON, for the skill.")] = False,
    view: ViewOpt = "auto",
) -> None:
    """List the app's model calls and what the code shows about each. Read-only: nothing is
    run, sent or written."""
    from observatory.discovery import discover as find
    from observatory.report.discovery import discovery_text, render_discovery
    if not path.is_dir():
        typer.echo(f"error: {path} is not a folder", err=True)
        raise typer.Exit(2)
    inv = find(path)
    if as_json:
        typer.echo(inv.model_dump_json(indent=2))
    elif _pretty(view):
        render_discovery(inv, _console())
    else:
        typer.echo(discovery_text(inv), nl=False)


@app.command()
def profile(
    entry: Annotated[str, typer.Argument(help="The workload's entry function, from discover.")],
    path: Annotated[Path, typer.Argument(help="The app's repository.")] = Path("."),
    as_json: Annotated[bool, typer.Option(
        "--json", help="Print the profile as JSON, for the skill.")] = False,
    view: ViewOpt = "auto",
) -> None:
    """Follow one workload upstream and downstream: callers, schema, null and bad answers,
    fallbacks, retries and side effects. Read-only: nothing is run, sent or written."""
    from observatory.discovery import profile as follow
    from observatory.report.discovery import profile_text, render_profile
    if not path.is_dir():
        typer.echo(f"error: {path} is not a folder", err=True)
        raise typer.Exit(2)
    try:
        p = follow(path, entry)
    except LookupError as e:
        typer.echo(f"error: {e.args[0]}", err=True)
        raise typer.Exit(2) from e
    if as_json:
        typer.echo(p.model_dump_json(indent=2, by_alias=True))
    elif _pretty(view):
        render_profile(p, _console())
    else:
        typer.echo(profile_text(p), nl=False)


cases_app = typer.Typer(help="Test cases as evidence: review coverage, confirm drafts.",
                        no_args_is_help=True)
app.add_typer(cases_app, name="cases")


@cases_app.command("review")
def cases_review(
    workload: Annotated[str, typer.Argument(help="The workload id.")],
    project: ProjectOpt = Path("."),
    as_json: Annotated[bool, typer.Option("--json", help="Print the review as JSON.")] = False,
    view: ViewOpt = "auto",
) -> None:
    """What the cases cover by split, origin, tag and group, and which are still drafts.
    Read-only."""
    from observatory.cases.review import review
    from observatory.report.cases import render_review, review_text
    p = _project(project)
    if workload not in {w.id for w in p.workloads}:
        known = ", ".join(w.id for w in p.workloads)
        typer.echo(f"error: no workload {workload!r}; workloads: {known}", err=True)
        raise typer.Exit(2)
    r = review(p, workload)
    if as_json:
        typer.echo(r.model_dump_json(indent=2))
    elif _pretty(view):
        render_review(r, _console())
    else:
        typer.echo(review_text(r), nl=False)


@cases_app.command("confirm")
def cases_confirm(
    workload: Annotated[str, typer.Argument(help="The workload id.")],
    ids: Annotated[list[str] | None, typer.Argument(
        help="Case ids. Default: every draft and every case changed since confirmed.")] = None,
    project: ProjectOpt = Path("."),
) -> None:
    """Check each drafted case and confirm the ones whose expected answer is right. For the
    developer only: it needs an interactive terminal, so an agent cannot confirm its own
    answer key."""
    import json as _json

    from observatory.cases import confirm as c
    from observatory.cases.review import draft
    p = _project(project)
    if workload not in {w.id for w in p.workloads}:
        known = ", ".join(w.id for w in p.workloads)
        typer.echo(f"error: no workload {workload!r}; workloads: {known}", err=True)
        raise typer.Exit(2)
    cases = {case.id: case for case in p.cases[workload].cases} if workload in p.cases else {}
    st = c.status(p, workload)
    missing = [i for i in ids or [] if i not in cases]
    if missing:
        typer.echo(f"error: no case {missing[0]!r} in {workload}", err=True)
        raise typer.Exit(2)
    targets = ids or [i for i, s in st.items() if s in ("draft", "changed")]
    if not c.interactive():
        typer.echo("error: cases confirm asks you, the developer, to check each expected "
                   "answer, so it needs an interactive terminal; an agent cannot confirm its "
                   "own answer key. Run it yourself:\n  observatory cases confirm "
                   f"{workload} {' '.join(targets)}".rstrip(), err=True)
        raise typer.Exit(2)
    done = left = 0
    for i in targets:
        if st[i] in ("confirmed", "by hand"):
            typer.echo(f"{i}: already confirmed")
            continue
        d = draft(cases[i])
        typer.echo(f"\n{d.id}  ({d.split} · group {d.group} · {d.origin})")
        if st[i] == "changed":
            typer.echo("  changed since it was confirmed: check it again")
        for k, v in cases[i].input.items():
            typer.echo(f"  input  {k}: {_json.dumps(v, ensure_ascii=False)}")
        for k, rel in d.files.items():
            path = p.repo / rel
            typer.echo(f"  file   {k}: {rel}")
            if path.is_file():
                for line in path.read_text(errors="replace").splitlines()[:12]:
                    typer.echo(f"         | {line}")
        typer.echo(f"  expect {'; '.join(d.checks)}")
        for k in d.known_wrong:
            typer.echo(f"  wrong  {k}")
        answer = typer.prompt("Is this the right expected answer? [y]es, [n]o, [q]uit",
                              default="n", show_default=False).strip().lower()
        if answer.startswith("q"):
            left += 1
            break
        if answer.startswith("y"):
            try:
                c.confirm_case(p, workload, cases[i])
            except c.ConfirmError as e:
                typer.echo(f"error: {e}", err=True)
                raise typer.Exit(2) from e
            done += 1
        else:
            left += 1
            typer.echo("  left as a draft: fix the case, or tell the agent what is wrong")
    if done or left:
        typer.echo(f"\n{done} confirmed, {left} left as a draft")


@app.command("check")
def check_cmd(
    project: ProjectOpt = Path("."),
    as_json: Annotated[bool, typer.Option("--json", help="Print the check as JSON.")] = False,
    view: ViewOpt = "auto",
) -> None:
    """Validate the .observatory files and say whether each workload is ready to screen or
    verify, and what to do next. Read-only. Exits 2 when the files are not valid."""
    from observatory.check import check
    from observatory.report.cases import check_text, render_check
    c = check(project)
    if as_json:
        typer.echo(c.model_dump_json(indent=2))
    elif _pretty(view):
        render_check(c, _console())
    else:
        typer.echo(check_text(c), nl=False)
    if not c.valid:
        raise typer.Exit(2)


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
    as_json: Annotated[bool, typer.Option("--json", help="Print the plan as JSON.")] = False,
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
    if as_json:
        from observatory.report.machine import plan_out
        typer.echo(plan_out(made, p, path=str(path),
                            next=[f"observatory run --plan {path}"]).model_dump_json(indent=2))
        return
    typer.echo(describe(made, p), nl=False)
    typer.echo(f"\nSaved: {path}\nTo approve and run: observatory run --plan {path}")


@app.command()
def candidates(
    workload: Annotated[str, typer.Option(help="Workload id from workloads.yaml.")],
    project: ProjectOpt = Path("."),
    add: Annotated[bool, typer.Option(
        "--add", help="Add the picks to deployments.yaml, pinned to their host.")] = False,
    yes: Annotated[bool, typer.Option("--yes", help="Add without asking.")] = False,
    view: ViewOpt = "auto",
    as_json: Annotated[bool, typer.Option(
        "--json", help="Print the picks as JSON. Read-only: cannot be combined with --add.")]
        = False,
) -> None:
    """Pick three open-weight candidates for a workload from the catalog snapshot.

    Uses the workload's cases, earlier runs and constraints. Sends nothing anywhere.
    """
    from datetime import UTC, datetime

    from observatory.catalog.merge import (
        MergeError,
        load_licenses,
        load_patches,
        resolve,
        staleness,
    )
    from observatory.selection.deploy import add_params, current_model_params, deployment_for
    from observatory.selection.eligibility import eligible
    from observatory.selection.picks import choose
    from observatory.selection.probes import case_schema
    from observatory.selection.profile import profile
    from observatory.selection.view import describe_selection

    if as_json and add:
        typer.echo("error: --json only lists the picks. Show them to the developer, then "
                   "add the approved ones with --add.", err=True)
        raise typer.Exit(2)
    p = _project(project)
    snapshot = p.root / "catalog" / "snapshot.json"
    cat = load_snapshot(snapshot)
    if cat is None:
        typer.echo(f"error: no catalog snapshot at {snapshot}. "
                   f"Run: observatory catalog sync --project {p.repo}", err=True)
        raise typer.Exit(2)
    now = datetime.now(UTC)
    try:
        prof = profile(p, workload)
        licenses = load_licenses()
        resolved = resolve(cat, load_patches(p.root / "catalog"))
    except (ContractError, MergeError, KeyError) as e:
        typer.echo(f"error: {e}", err=True)
        raise typer.Exit(2) from e
    elig = eligible(resolved, prof, p.workload(workload).constraints, licenses, now=now)
    sel = choose(elig, prof, licenses=licenses)
    if as_json:
        from observatory.report.machine import candidates_out
        typer.echo(candidates_out(prof, elig, sel, staleness(cat, now),
                                  schema=case_schema(p, workload)).model_dump_json(indent=2))
        return
    if _pretty(view):
        from observatory.selection.pretty import render
        render(prof, elig, sel, _console(), current=p.incumbent.display_name,
               fetched=cat.fetched_at, warnings=staleness(cat, now))
    else:
        typer.echo(describe_selection(prof, elig, sel, staleness(cat, now)), nl=False)
    if not add or not sel.picks:
        return

    path = p.root / "deployments.yaml"
    known = {d.id for d in p.deployments} | {(d.model, d.host) for d in p.deployments}
    schema = case_schema(p, workload)
    new = []
    for pick in sel.picks:
        d = deployment_for(pick, prof, schema=schema)
        if d.id in known or (d.model, d.host) in known:
            typer.echo(f"{d.id} is already in deployments.yaml; not added again.")
            continue
        new.append((pick, d))
    probe_ids: list[str] = []
    declined = False
    if new and not yes and not typer.confirm(
            f"Add {len(new)} pinned deployment{'s' if len(new) != 1 else ''} "
            f"({', '.join(d.id for _, d in new)}) to {path}?", default=False):
        declined, new = True, []
    if new:
        probe_ids = [d.id for _, d in new]
        block = [f"  # Added by `observatory candidates` on {now.date()} for {workload}."]
        for pick, d in new:
            block.append(f"  # {pick.role}: {pick.reasons[0]}")
            item = yaml.safe_dump([d.model_dump(mode="json", exclude_none=True,
                                                exclude_defaults=True) | {"role": d.role}],
                                  sort_keys=False, width=100)
            block += ["  " + line for line in item.splitlines()]
        before = path.read_text()
        _write_deployments(p, path, before.rstrip("\n") + "\n" + "\n".join(block) + "\n",
                           before)
        typer.echo(f"Added {len(new)} to {path}.")

    current = p.incumbent
    if (schema is not None and prof.needs_schema and current.provider == "openai_compat"
            and "response_format" not in current.params):
        params = current_model_params(schema)
        before = path.read_text()
        updated = add_params(before, current.id, params)
        if updated is None:
            snippet = yaml.safe_dump({"params": params}, sort_keys=False, width=100)
            typer.echo(f"The candidates send schema-enforced JSON and {current.display_name} "
                       "(current) does not. For a like-for-like comparison, add these lines "
                       f"to {current.id}'s params yourself:\n{snippet}")
        elif yes or typer.confirm(
                f"Also give {current.display_name} (current) the same schema-enforced JSON, "
                "so the comparison is like for like?", default=False):
            _write_deployments(p, path, updated, before)
            typer.echo(f"Gave {current.id} schema-enforced JSON. Your app does not send it "
                       "yet: add it there too if you keep this model.")
            probe_ids.insert(0, current.id)
        else:
            declined = True
    if declined and not probe_ids:
        typer.echo("Nothing was written.")
        raise typer.Exit(1)
    if probe_ids:
        ids = " ".join(f"--deployment {i}" for i in probe_ids)
        typer.echo(f"Next, check each one does what it says (a few cents): "
                   f"observatory probe --workload {workload} {ids} --budget-usd 0.05 "
                   f"--project {p.repo}")


def _write_deployments(p: Project, path: Path, text: str, before: str) -> None:
    """Write deployments.yaml; restore it if the result does not load."""
    path.write_text(text)
    try:
        load_project(p.root)
    except ContractError as e:
        path.write_text(before)
        typer.echo(f"error: could not update deployments.yaml ({e}); the file is unchanged.",
                   err=True)
        raise typer.Exit(2) from e


catalog_app = typer.Typer(help="The open-weight model catalog: sync it, inspect it.",
                          no_args_is_help=True)
app.add_typer(catalog_app, name="catalog")


def _observatory_dir(path: Path) -> Path:
    root = path if path.name == ".observatory" else path / ".observatory"
    if not root.is_dir():
        typer.echo(f"error: no .observatory directory at {path}", err=True)
        raise typer.Exit(2)
    return root


@catalog_app.command("sync")
def catalog_sync(
    project: ProjectOpt = Path("."),
    yes: Annotated[bool, typer.Option("--yes", help="Write without asking.")] = False,
) -> None:
    """Fetch open-weight models and their hosts from OpenRouter and Hugging Face.

    Public data only: nothing from your project is sent. Shows what changed since the last
    snapshot and writes the new one after you approve.
    """
    from datetime import UTC, datetime

    path = _observatory_dir(project) / "catalog" / "snapshot.json"
    typer.echo("Fetching from openrouter.ai and huggingface.co (public data, no key) …")
    try:
        result = sync(catalog_client(), at=datetime.now(UTC))
    except RuntimeError as e:
        typer.echo(f"error: {e}", err=True)
        raise typer.Exit(2) from e
    cat = result.catalog
    old = load_snapshot(path)
    d = diff(old, cat)
    typer.echo(f"{len(cat.models)} open-weight models · {len(cat.endpoints)} endpoints")
    typer.echo(f"Since the last snapshot: {d.summary()}")
    for line in (d.added_models[:20] + d.removed_models[:20]):
        typer.echo(f"  {'+' if line in d.added_models else '-'} {line}")
    for line in d.changes[:30]:
        typer.echo(f"  ~ {line}")
    if len(d.changes) > 30:
        typer.echo(f"  … and {len(d.changes) - 30} more changes")
    for w in result.warnings:
        typer.echo(f"Warning: {w}")
    if d.empty and old is not None:
        typer.echo("Nothing changed.")
        return
    if not yes and not typer.confirm(f"Write the new snapshot to {path}?", default=False):
        typer.echo("Nothing was written.")
        raise typer.Exit(1)
    write_snapshot(cat, path)
    typer.echo(f"Saved: {path}")
