"""The recommendation for a verify run: the disposition and which way it leans, every
requirement with its interval and state, each wrong answer, what would change the answer,
and where each number came from.

Plain text for agents and files; the pretty view lays out the same content.
"""

from dataclasses import dataclass
from typing import Any
from urllib.parse import urlparse

from rich import box
from rich.console import Console, Group
from rich.panel import Panel
from rich.table import Table
from rich.text import Text

from observatory.contracts import Acceptance, FieldEquals, Project, Run
from observatory.decisions.disposition import REQUIREMENT, Recommendation, decide
from observatory.decisions.measures import DeploymentMeasures, Requirement, RunMeasures, measure
from observatory.decisions.verify import contamination
from observatory.grading.grade import GRADER_VERSION
from observatory.plan import Plan, load_plan
from observatory.report.pretty import CYAN, GREEN, GREY, RED, YELLOW
from observatory.report.terminal import RunView, load_view
from observatory.runner.inputs import load_inputs
from observatory.runner.store import Store

ORANGE = "orange1"
BADGE = {"pilot_open_weights": "black on green3", "pilot_hybrid": "black on cyan",
         "keep_current": "black on grey70", "insufficient_evidence": "black on gold1"}
SHOW_CASES = 12
ROWS = ("quality", "loss", "critical", "latency", "goal")


def mark(r: Requirement) -> tuple[str, str]:
    """The state in words and its colour. Uncertain says which way it leans."""
    if r.state == "meets":
        return "✓ meets", GREEN
    if r.state == "fails":
        return "✗ fails", RED
    if r.lean == "fails":
        return "? leans fail", ORANGE
    if r.lean == "meets":
        return "? leans pass", YELLOW
    return "? uncertain", YELLOW


@dataclass(frozen=True)
class Miss:
    who: str
    case_id: str
    what: str


@dataclass(frozen=True)
class ModelSource:
    name: str
    model: str
    settings: str
    price: str
    source: str


@dataclass
class RecView:
    project: Project
    run: Run
    plan: Plan | None
    measures: RunMeasures
    rec: Recommendation
    names: dict[str, str]
    results: RunView
    notes: list[str]  # where the inputs came from, and how today's files differ
    revised: bool = False  # judged by today's files, not by the run's own inputs

    @property
    def offline(self) -> bool:
        return all(d.provider == "offline" for d in self.project.deployments
                   if d.id in self.run.deployment_ids)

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

    @property
    def leaning(self) -> str | None:
        """Which way an undecided verdict leans, in words. None when it is decided."""
        lean = self.rec.leaning
        if self.rec.disposition != "insufficient_evidence" or lean is None:
            return None
        return (f"keep {self.name(self.measures.current.deployment_id)}"
                if lean == "keep_current" else self.name(lean))


def build_view(project: Project, run_id: str, *, revised: bool = False) -> RecView:
    """The recommendation, judged by the inputs the run was made with.

    With revised=True it is judged by today's files instead and labelled as a revised
    analysis: it is not the decision the run made.
    """
    store = Store(project.root / "runs" / "observatory.db")
    try:
        run = store.get_run(run_id)
    finally:
        store.close()
    path = project.root / "plans" / f"{run.plan_id}.yaml" if run.plan_id else None
    plan = load_plan(path) if path and path.exists() else None
    saved = load_inputs(project, run_id, run.workload_id)
    notes: list[str] = []
    used = project
    if saved is None:
        notes.append("This run predates saved inputs, so it is judged by today's files; "
                     "an edit since the run would change this report.")
    elif revised:
        notes.append("REVISED ANALYSIS: judged by today's files, not the decision this run "
                     "made. " + ("; ".join(saved.changes).capitalize() + "."
                                 if saved.changes else "Nothing has changed since."))
    else:
        used = saved.project
        if saved.changes:
            notes.append("Judged by the inputs this run was made with. Since then "
                          + "; ".join(saved.changes)
                          + ". Add --revised for a separate analysis with today's files.")
    names = {d.id: d.display_name for d in used.deployments}
    for f in plan.finalists if plan else []:
        if f.variant:
            names[f.deployment_id] += f" + {f.variant}"
    m = measure(used, run_id)
    spent = [*(plan.holdout_spent if plan else []), *contamination(used, run_id)]
    rec = decide(m, names=names, holdout_spent=spent or None)
    return RecView(used, run, plan, m, rec, names, load_view(used, run_id), notes,
                   revised and saved is not None)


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


def _v(value: Any) -> str:
    return "null" if value is None else repr(value)


def misses(view: RecView) -> dict[str, list[Miss]]:
    """Every case each deployment got wrong or could not answer, the current model first."""
    order = [view.measures.current.deployment_id, *view.measures.finalists]
    out: dict[str, list[Miss]] = {}
    for dep in order:
        rows = []
        for cid, r in view.results.results.get(dep, {}).items():
            g = r.grade
            if g.outcome == "pass":
                continue
            if g.outcome == "error":
                rows.append(Miss(dep, cid, f"no answer: {g.detail}"))
                continue
            check = next((c for c in view.results.cases[cid].expect
                          if isinstance(c, FieldEquals)), None)
            answer = g.answer if isinstance(g.answer, dict) else g.embedded
            if check is not None and isinstance(answer, dict) and check.field in answer:
                what = f"said {_v(answer[check.field])}, expected {_v(check.value)}"
            else:
                what = g.detail
            rows.append(Miss(dep, cid, f"{what} ({g.category})" if g.category else what))
        out[dep] = rows
    return out


def _source(text: str) -> str:
    """A price source in a few words: a URL becomes its site and what it lists."""
    if not text.startswith("http"):
        return text
    url = urlparse(text.split(" ")[0])
    what = "endpoints" if url.path.endswith("/endpoints") else "models"
    return f"{url.netloc} {what}"


def sources(view: RecView) -> list[ModelSource]:
    settings = {d.id: d.settings_hash[:8] for d in view.plan.deployments} if view.plan else {}
    out = []
    for d in view.project.deployments:
        if d.id not in view.run.deployment_ids:
            continue
        price = (f"${d.price.input_per_mtok:g} in / ${d.price.output_per_mtok:g} out"
                 if d.price else "unpriced")
        source = f"{_source(d.price.source)}, {d.price.as_of}" if d.price else "—"
        out.append(ModelSource(view.name(d.id), d.model + (f" on {d.host}" if d.host else ""),
                               settings.get(d.id, "—"), price, source))
    return out


def provenance(view: RecView) -> list[tuple[str, str]]:
    run, plan = view.run, view.plan
    shown = ", ".join(run.case_ids[:SHOW_CASES])
    more = len(run.case_ids) - SHOW_CASES
    return [
        ("run", f"verify run {run.id}" + (f" · plan {plan.id}" if plan else "")
         + (f" · from screen run {plan.screen_run}" if plan and plan.screen_run else "")),
        ("workload", run.workload_id + (f", version {plan.workload_hash[:8]}" if plan else "")),
        ("cases", f"{len(run.case_ids)} {run.split} cases: {shown}"
         + (f" … and {more} more, listed in the plan" if more > 0 else "")),
        ("grader", f"version {GRADER_VERSION}: exact field checks and known wrong answers, "
                   "no model judges"),
    ] + ([("change", f"{inv.arms[-1].intervention} on {view.names.get(inv.deployment, '')}, "
                     f"tested on dev cases in investigation run {inv.evidence_run}")]
         if plan and (inv := plan.investigation) and inv.evidence_run else [])


def recommendation_text(project: Project, run_id: str, *, revised: bool = False) -> str:
    v = build_view(project, run_id, revised=revised)
    rec, m, run = v.rec, v.measures, v.run
    cols = v.columns
    finals = [v.name(f.deployment_id) for f in (v.plan.finalists if v.plan else [])]
    out = [f"Observatory · {run.workload_id} · verify run {run.id}",
           f"{run.split} · {len(run.case_ids)} confirmed cases"
           + (f" · finalists: {', '.join(finals)}" if finals else "")
           + f" · current: {v.name(m.current.deployment_id)}"]
    if v.offline:
        out.append("Offline example: answers and timings are scripted, not measured.")
    out += [f"Note: {n}" for n in v.notes]
    out += ["", f"{rec.label.upper()}", f"  {rec.headline}"]
    if v.leaning:
        out.append(f"  Leaning (advisory): {v.leaning}")
    if rec.best:
        out.append(f"  Best tested: {v.name(rec.best)}"
                   + (f" · runner-up: {v.name(rec.runner_up)}" if rec.runner_up else ""))
    out += ["", "Judged against (set before the holdout): " + " · ".join(criteria(m.acceptance))]

    out += ["", "Requirements"]
    rows: list[tuple[str, list[str]]] = []
    for row in ROWS:
        reqs = [next((r for r in c.requirements if r.name == row), None) for c in cols]
        if any(r is not None for r in reqs):
            rows.append((row, ["—" if r is None else f"{cell(r, m.acceptance.goal)}  {mark(r)[0]}"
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

    out += ["", "Misses"]
    for dep, rows_ in misses(v).items():
        if not rows_:
            out.append(f"  {v.name(dep)}: no misses")
            continue
        out.append(f"  {v.name(dep)}")
        width = max(len(x.case_id) for x in rows_) + 2
        out += [f"    {x.case_id:<{width}}{x.what}" for x in rows_]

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

    out += ["", "Provenance"] + [f"  {k:<10}{val}" for k, val in provenance(v)]
    out.append("  models")
    src = sources(v)
    w = [max(len(getattr(s, f)) for s in src) + 2 for f in ("name", "model", "settings", "price")]
    for s in src:
        out.append(f"    {s.name:<{w[0]}}{s.model:<{w[1]}}settings {s.settings:<{w[2]}}"
                   f"{s.price + ' per M':<{w[3] + 6}}{s.source}")
    return "\n".join(out) + "\n"


def _bullets(console: Console, heading: str, lines: list[str], style: str = "") -> None:
    if not lines:
        return
    console.print(Text(f"  {heading}", style="bold " + CYAN))
    g = Table.grid(padding=(0, 1))
    g.add_column(no_wrap=True)
    g.add_column(ratio=1)
    for x in lines:
        g.add_row("  •", Text(x, style=style))
    console.print(g)
    console.print()


def render_recommendation(project: Project, run_id: str, console: Console, *,
                          revised: bool = False) -> None:
    v = build_view(project, run_id, revised=revised)
    rec, m, run = v.rec, v.measures, v.run
    cols = v.columns
    title = Text.assemble(
        ("◉ Observatory", "bold " + CYAN), ("  ·  ", GREY), (run.workload_id, "bold"),
        ("  ·  ", GREY), "verify", ("  ·  ", GREY), f"{run.split} · {len(run.case_ids)} cases")
    if v.offline:
        title.append("   ")
        title.append(" OFFLINE · scripted, not measured ", style="black on grey70")
    verdict = Text.assemble((f" {rec.label.upper()} ", BADGE[rec.disposition] + " bold"))
    if v.leaning:
        verdict.append_text(Text.assemble(("   leaning (advisory)  ", GREY),
                                          (v.leaning, "bold " + (ORANGE if rec.leaning ==
                                                                 "keep_current" else GREEN))))
    parts: list = [title, Text(""), verdict, Text(rec.headline, style="bold")]
    parts += [Text(n, style=(ORANGE if v.revised or "predates" in n else GREY))
              for n in v.notes]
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
            label, colour = mark(r)
            cells.append(Text.assemble(cell(r, m.acceptance.goal), "  ", (label, colour)))
        t.add_row(REQUIREMENT[row], *cells)
    t.add_row("cost per success", *(_usd(c.cost_per_success) for c in cols))
    console.print(t)
    console.print(Text.assemble(("  current model ", GREY), v.name(m.current.deployment_id),
                                ("  quality ", GREY), f"{m.current.passed}/{m.current.graded}",
                                ("  cost per success ", GREY), _usd(m.current.cost_per_success)))
    console.print()

    console.print(Text("  MISSES", style="bold " + CYAN))
    g = Table.grid(padding=(0, 2))
    g.add_column(no_wrap=True)
    g.add_column(no_wrap=True)
    g.add_column(ratio=1)
    for dep, rows in misses(v).items():
        if not rows:
            g.add_row(Text(f"  {v.name(dep)}", "bold"), Text("no misses", GREEN), "")
            continue
        for i, x in enumerate(rows):
            g.add_row(Text(f"  {v.name(dep)}" if i == 0 else "", "bold"), x.case_id,
                      Text(x.what, RED))
    console.print(g)
    console.print()

    _bullets(console, "WHY", rec.reasons)
    _bullets(console, "WHAT WOULD CHANGE IT", rec.would_change)
    if rec.rejections:
        console.print(Text("  REJECTED", style="bold " + CYAN))
        for k, fails in rec.rejections.items():
            console.print(Text.assemble("  ", (v.name(k), "bold"), "  ",
                                        (" · ".join(fails), RED)))
        console.print()
    if m.skipped_routes:
        _bullets(console, "HYBRID RULES NOT TESTED",
                 [f"{k}: {why}" for k, why in m.skipped_routes.items()], GREY)

    facts = Table.grid(padding=(0, 2))
    facts.add_column(style=GREY, no_wrap=True)
    facts.add_column(ratio=1)
    for k, val in provenance(v):
        facts.add_row(k, val)
    models = Table.grid(padding=(0, 2))
    models.add_column(style="bold", no_wrap=True)
    models.add_column(ratio=1)
    for i, src in enumerate(sources(v)):
        if i:
            models.add_row("", "")
        models.add_row(src.name, Text(src.model, CYAN))
        models.add_row("", Text.assemble(("settings ", GREY), src.settings, ("  ·  ", GREY),
                                         src.price, (" per M  ·  ", GREY),
                                         (src.source, GREY)))
    rule = Text("─" * 40, style="grey35")
    console.print(Panel(Group(facts, rule, models), title=f"[{GREY}]PROVENANCE[/]",
                        title_align="left", box=box.ROUNDED, border_style="grey35",
                        padding=(0, 1)))
