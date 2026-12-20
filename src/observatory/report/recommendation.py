"""The recommendation for a verify run: the disposition, every requirement with its
interval and state, what would change the answer, and where each number came from.

Plain text for agents and files; the pretty view lays out the same content.
"""

from dataclasses import dataclass

from rich import box
from rich.console import Console, Group
from rich.panel import Panel
from rich.table import Table
from rich.text import Text

from observatory.contracts import Acceptance, Project, Run
from observatory.decisions.disposition import REQUIREMENT, Recommendation, decide
from observatory.decisions.measures import DeploymentMeasures, Requirement, RunMeasures, measure
from observatory.grading.grade import GRADER_VERSION
from observatory.plan import Plan, load_plan
from observatory.report.pretty import CYAN, GREEN, GREY, RED, YELLOW
from observatory.runner.store import Store

MARK = {"meets": ("✓ meets", GREEN), "fails": ("✗ fails", RED),
        "uncertain": ("? uncertain", YELLOW)}
BADGE = {"pilot_open_weights": "black on green3", "pilot_hybrid": "black on cyan",
         "keep_current": "black on grey70", "insufficient_evidence": "black on gold1"}
SHOW_CASES = 12
ROWS = ("quality", "loss", "critical", "latency", "goal")


@dataclass
class RecView:
    project: Project
    run: Run
    plan: Plan | None
    measures: RunMeasures
    rec: Recommendation
    names: dict[str, str]

    @property
    def offline(self) -> bool:
        ids = {self.run.deployment_ids[0], *self.run.deployment_ids}
        return all(d.provider == "offline" for d in self.project.deployments if d.id in ids)

    def name(self, key: str) -> str:
        if key.startswith("hybrid:"):
            return f"hybrid {key.split(':', 1)[1]}"
        return self.names.get(key, key)

    @property
    def columns(self) -> list[DeploymentMeasures]:
        order = [o.name for o in self.rec.options]
        every = {**self.measures.finalists,
                 **{h.deployment_id: h for h in self.measures.hybrids.values()}}
        return [every[k] for k in order if k in every]


def build_view(project: Project, run_id: str) -> RecView:
    store = Store(project.root / "runs" / "observatory.db")
    try:
        run = store.get_run(run_id)
    finally:
        store.close()
    path = project.root / "plans" / f"{run.plan_id}.yaml" if run.plan_id else None
    plan = load_plan(path) if path and path.exists() else None
    names = {d.id: d.display_name for d in project.deployments}
    m = measure(project, run_id)
    rec = decide(m, names=names, holdout_spent=plan.holdout_spent if plan else None)
    return RecView(project, run, plan, m, rec, names)


def criteria(a: Acceptance) -> list[str]:
    out = [f"quality ≥ {a.min_quality:.0%}", f"loss ≤ {a.max_loss * 100:g} points",
           f"critical failures ≤ {a.max_critical_rate:.0%} (upper bound)"]
    if a.max_p95_ms is not None:
        out.append(f"p95 ≤ {a.max_p95_ms:,.0f} ms")
    out.append({"cost": f"cost at least {a.min_improvement:.0%} lower",
                "latency": f"p95 at least {a.min_improvement:.0%} faster",
                "quality": f"quality at least {a.min_improvement * 100:+g} points"}[a.goal])
    return out


def cell(r: Requirement, goal: str) -> str:
    """A requirement's value and interval, in words a developer reads."""
    v, i = r.value, r.interval
    if v is None:
        return "unknown"
    match r.name:
        case "quality":
            return f"{v:.0%} [{i[0]:.0%}, {i[1]:.0%}]" if i else f"{v:.0%}"
        case "loss":
            return (f"{v * 100:+.1f} pts [{i[0] * 100:+.1f}, {i[1] * 100:+.1f}]" if i
                    else f"{v * 100:+.1f} pts")
        case "critical":
            return f"{v:.0f} failed" if v else f"0 seen, ≤{i[1]:.0%}" if i else "0 seen"
        case "latency":
            return f"{v:,.0f} ms"
    if goal == "quality":
        return f"{v * 100:+.1f} pts"
    return f"{v:.0%} {'cheaper' if goal == 'cost' else 'faster'}"


def _usd(v: float | None) -> str:
    return "unpriced" if v is None else f"${v:.5f}"


def provenance(view: RecView) -> list[str]:
    run, plan, p = view.run, view.plan, view.project
    out = [f"workload {run.workload_id}"
           + (f" (version {plan.workload_hash[:8]})" if plan else "")
           + (f" · plan {plan.id}" if plan else "")
           + (f" · screen run {plan.screen_run}" if plan and plan.screen_run else ""),
           f"{len(run.case_ids)} {run.split} cases: {', '.join(run.case_ids[:SHOW_CASES])}"
           + (f" … and {len(run.case_ids) - SHOW_CASES} more, listed in the plan"
              if len(run.case_ids) > SHOW_CASES else ""),
           f"grader {GRADER_VERSION}: exact field checks and known wrong answers, no model "
           "judges"]
    settings = {d.id: d.settings_hash[:8] for d in plan.deployments} if plan else {}
    for d in p.deployments:
        if d.id not in run.deployment_ids:
            continue
        price = (f"${d.price.input_per_mtok:g} in / ${d.price.output_per_mtok:g} out per M "
                 f"tokens ({d.price.source}, as of {d.price.as_of})" if d.price else "unpriced")
        out.append(f"{view.name(d.id)}: {d.model}"
                   + (f" on {d.host}" if d.host else "")
                   + (f" · settings {settings[d.id]}" if d.id in settings else "")
                   + f" · {price}")
    return out


def recommendation_text(project: Project, run_id: str) -> str:
    v = build_view(project, run_id)
    rec, m, run = v.rec, v.measures, v.run
    cols = v.columns
    finals = [v.name(f.deployment_id) for f in (v.plan.finalists if v.plan else [])]
    out = [f"Observatory · {run.workload_id} · verify run {run.id}",
           f"{run.split} · {len(run.case_ids)} confirmed cases"
           + (f" · finalists: {', '.join(finals)}" if finals else "")
           + f" · current: {v.name(m.current.deployment_id)}"]
    if v.offline:
        out.append("Offline example: answers and timings are scripted, not measured.")
    out += ["", f"{rec.label.upper()}", f"  {rec.headline}"]
    if rec.best:
        out.append(f"  Best tested: {v.name(rec.best)}"
                   + (f" · runner-up: {v.name(rec.runner_up)}" if rec.runner_up else ""))
    out += ["", "Judged against (set before the holdout): " + " · ".join(criteria(m.acceptance))]

    out += ["", "Requirements"]
    rows: list[tuple[str, list[str]]] = []
    for row in ROWS:
        reqs = [next((r for r in c.requirements if r.name == row), None) for c in cols]
        if any(r is not None for r in reqs):
            rows.append((row, ["—" if r is None else
                               f"{cell(r, m.acceptance.goal)}  {MARK[r.state][0]}"
                               for r in reqs]))
    heads = [v.name(c.deployment_id) for c in cols]
    widths = [max([len(h), *(len(cells[i]) for _, cells in rows)]) + 3
              for i, h in enumerate(heads)]
    out.append("  " + " " * 12 + "".join(f"{h:<{w}}" for h, w in zip(heads, widths,
                                                                     strict=True)).rstrip())
    for row, cells in rows:
        out.append(f"  {row:<12}" + "".join(f"{c:<{w}}" for c, w in zip(cells, widths,
                                                                        strict=True)).rstrip())
    costs = [m.current, *cols]
    out.append("  cost per success  " + " · ".join(
        f"{v.name(c.deployment_id)} {_usd(c.cost_per_success)}" for c in costs))

    if rec.reasons:
        out += ["", "Why"] + [f"  - {x}" for x in rec.reasons]
    if rec.would_change:
        out += ["", "What would change the answer"] + [f"  - {x}" for x in rec.would_change]
    if rec.rejections:
        out += ["", "Rejected"]
        for k, fails in rec.rejections.items():
            out.append(f"  {v.name(k)}: " + "; ".join(fails))
    if m.skipped_routes:
        out += ["", "Hybrid rules not tested"]
        out += [f"  {k}: {why}" for k, why in m.skipped_routes.items()]
    out += ["", "Provenance"] + [f"  {x}" for x in provenance(v)]
    return "\n".join(out) + "\n"


def render_recommendation(project: Project, run_id: str, console: Console) -> None:
    v = build_view(project, run_id)
    rec, m, run = v.rec, v.measures, v.run
    cols = v.columns
    title = Text.assemble(
        ("◉ Observatory", "bold " + CYAN), ("  ·  ", GREY), (run.workload_id, "bold"),
        ("  ·  ", GREY), "verify", ("  ·  ", GREY), f"{run.split} · {len(run.case_ids)} cases")
    if v.offline:
        title.append("   ")
        title.append(" OFFLINE · scripted, not measured ", style="black on grey70")
    verdict = Text.assemble((f" {rec.label.upper()} ", BADGE[rec.disposition] + " bold"))
    parts: list = [title, Text(""), verdict, Text(rec.headline, style="bold")]
    if rec.best:
        parts.append(Text.assemble(("best tested ", GREY), v.name(rec.best),
                                   (("   runner-up " if rec.runner_up else ""), GREY),
                                   v.name(rec.runner_up) if rec.runner_up else ""))
    parts.append(Text.assemble(("judged against  ", GREY), " · ".join(criteria(m.acceptance))))
    console.print(Panel(Group(*parts), box=box.ROUNDED, border_style=CYAN, padding=(0, 1)))

    console.print(Text("  REQUIREMENTS", style="bold " + CYAN))
    t = Table(box=box.SIMPLE_HEAD, header_style=GREY, pad_edge=False, padding=(0, 1),
              expand=True)
    t.add_column("", style="bold", no_wrap=True)
    for c in cols:
        t.add_column(v.name(c.deployment_id), ratio=1)
    for row in ROWS:
        reqs = [next((r for r in c.requirements if r.name == row), None) for c in cols]
        if all(r is None for r in reqs):
            continue
        cells = []
        for r in reqs:
            if r is None:
                cells.append(Text("—", GREY))
                continue
            label, colour = MARK[r.state]
            cells.append(Text.assemble(cell(r, m.acceptance.goal), "  ", (label, colour)))
        t.add_row(REQUIREMENT[row], *cells)
    t.add_row("cost per success", *(_usd(c.cost_per_success) for c in cols))
    console.print(t)
    console.print(Text.assemble(("  current model ", GREY), v.name(m.current.deployment_id),
                                ("  cost per success ", GREY), _usd(m.current.cost_per_success),
                                ("  quality ", GREY), f"{m.current.passed}/{m.current.graded}"))
    console.print()
    for heading, lines, colour in (("WHY", rec.reasons, None),
                                   ("WHAT WOULD CHANGE IT", rec.would_change, None)):
        if lines:
            console.print(Text(f"  {heading}", style="bold " + CYAN))
            g = Table.grid(padding=(0, 1))
            g.add_column(no_wrap=True)
            g.add_column(ratio=1)
            for x in lines:
                g.add_row("  •", Text(x, style=colour or ""))
            console.print(g)
            console.print()
    if rec.rejections:
        console.print(Text("  REJECTED", style="bold " + CYAN))
        for k, fails in rec.rejections.items():
            console.print(Text.assemble("  ", (v.name(k), "bold"), "  ",
                                        (" · ".join(fails), RED)))
        console.print()
    console.print(Panel(Text("\n".join(provenance(v)), GREY), title=f"[{GREY}]PROVENANCE[/]",
                        title_align="left", box=box.ROUNDED, border_style="grey35",
                        padding=(0, 1)))
