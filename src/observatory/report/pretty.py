"""The pretty view of a run's report, for a person at a terminal.

It lays out the same content as the plain view (report.terminal.build), adding only
layout: a bottom-line card per candidate, a scoreboard, and a case-by-case grid.
"""

from rich import box
from rich.console import Console, Group
from rich.panel import Panel
from rich.table import Table
from rich.text import Text

from observatory.contracts import FieldEquals, Project
from observatory.report.terminal import (
    CaseResult,
    Kind,
    Report,
    build,
    cell_kind,
    evidence_limits,
    notices,
)

GREEN, YELLOW, RED, GREY, CYAN = "green3", "gold1", "red1", "grey50", "cyan"
SYMBOL: dict[Kind, tuple[str, str]] = {
    "pass": ("✓", GREEN), "format": ("◐", YELLOW), "wrong": ("✗", RED), "error": ("!", GREY)}
BADGE = {
    "baseline": ("CURRENT", "black on grey70"),
    "investigate": ("INVESTIGATE", "black on gold1"),
    "incomplete": ("INCOMPLETE", "white on grey35"),
    "retest": ("RETEST", "black on orange1"),
    "rule_out": ("RULE OUT", "white on red3"),
}
TAKEAWAY_TONE = {"Knows": YELLOW, "Gives": RED, "Passed": GREEN}
GRID_ALL_ROWS = 20  # above this many cases, the grid hides cases every model passed


def _badge(status: str) -> Text:
    label, style = BADGE[status]
    return Text(f" {label} ", style=style + " bold")


def _ms(v: float | None) -> str:
    return "—" if v is None else f"{v:,.0f} ms"


def _usd(v: float | None) -> str:
    return "unpriced" if v is None else f"${v:.5f}"


def _v(value: object) -> str:
    return "null" if value is None else repr(value)


def _detail(rep: Report, dep: str, r: CaseResult) -> str:
    """A short note for a cell that is wrong or has no answer."""
    name, kind = rep.names[dep], cell_kind(r)
    if kind == "error":
        why = r.trial.error_kind or "error"
        tries = f", {r.trial.attempt} tries" if r.trial.attempt > 1 else ""
        return f"{name}: no answer ({why}{tries})"
    if kind != "wrong":
        return ""
    check = next((c for c in rep.view.cases[r.trial.case_id].expect
                  if isinstance(c, FieldEquals)), None)
    answer = r.grade.answer if isinstance(r.grade.answer, dict) else r.grade.embedded
    if check is not None and isinstance(answer, dict) and check.field in answer:
        return f"{name} said {_v(answer[check.field])}, expected {_v(check.value)}"
    return f"{name}: {r.grade.category}"


def _header(rep: Report) -> Panel:
    run = rep.run
    title = Text.assemble(
        ("◉ Observatory", "bold " + CYAN), ("  ·  ", GREY), (run.workload_id, "bold"),
        ("  ·  ", GREY), f"{run.split} split", ("  ·  ", GREY), f"{len(run.case_ids)} cases")
    if rep.offline:
        title.append("   ")
        title.append(" OFFLINE · scripted, not measured ", style="black on grey70")
    money = ("nothing sent" if rep.offline else
             f"${rep.spent_usd:.4f}" + (f" of ${run.budget_usd:.2f}" if run.budget_usd else ""))
    meta = Text.assemble(("run ", GREY), run.id, ("   spent ", GREY), (money, "bold"),
                         ("   models ", GREY), ", ".join(rep.names[d] for d in rep.view.trials))
    parts: list[Text] = [title, meta]
    parts += [Text(n, style=YELLOW) for n in notices(rep)]
    return Panel(Group(*parts), box=box.ROUNDED, border_style=CYAN, padding=(0, 1))


def _card(rep: Report, dep: str) -> Panel:
    row, names = rep.rows[dep], rep.names
    base = rep.rows.get(rep.incumbent)
    headline = Text.assemble(_badge(row.status), "  ", (names[dep], "bold"))
    if rep.has_incumbent:
        headline.append_text(Text.assemble(("  vs ", GREY), names[rep.incumbent],
                                           (" (current)", GREY)))
    said = rep.takeaways[dep]
    tone = next((c for word, c in TAKEAWAY_TONE.items() if said.startswith(word)), GREY)
    parts: list[Text | Table] = [headline, Text(said, style=tone + " italic"), Text("")]

    kinds = rep.kinds(dep)
    knew = kinds.count("pass") + kinds.count("format")
    pair = rep.pairs.get(dep)
    crit = len(pair.critical_failures) if pair else 0
    crit_fmt = sum(1 for c in (pair.critical_failures if pair else [])
                   if cell_kind(rep.view.results[dep][c]) == "format")
    speed = cheaper = ""
    if base and base.p50_total_ms and row.p50_total_ms:
        ratio = base.p50_total_ms / row.p50_total_ms
        speed = f"{ratio:.1f}× faster" if ratio >= 1 else f"{1 / ratio:.1f}× slower"
    if base and base.cost_per_case and row.cost_per_case:
        ratio = base.cost_per_case / row.cost_per_case
        cheaper = f"{ratio:.0f}× cheaper" if ratio >= 1 else f"{1 / ratio:.1f}× pricier"

    tiles = Table.grid(padding=(0, 3))
    for _ in range(4):
        tiles.add_column()
    tiles.add_row(*(Text(h, GREY) for h in ("QUALITY", "CRITICAL", "SPEED", "COST")))
    tiles.add_row(
        Text(f"{row.passed}/{row.cases} pass",
             "bold " + (GREEN if row.passed == row.cases else RED)),
        Text(f"{crit} failed", "bold " + (RED if crit else GREEN)),
        Text(_ms(row.p50_total_ms), "bold"),
        Text(_usd(row.cost_per_case) + ("/case" if row.cost_per_case is not None else ""),
             "bold"))
    crit_note = ("none" if not crit else "all format only" if crit_fmt == crit
                 else f"{crit_fmt} format only" if crit_fmt else "real mistakes")
    tiles.add_row(
        Text(f"knew {knew}/{row.cases} answers", YELLOW if knew > row.passed else GREY),
        Text(crit_note, YELLOW if crit_fmt else GREY),
        Text(speed, GREEN if "faster" in speed else RED),
        Text(cheaper, GREEN if "cheaper" in cheaper else RED))
    parts += [tiles, Text("")]

    steps = rep.next_steps[dep]
    if not steps:
        parts.append(Text("→ nothing failed on these cases", GREEN))
    for name, why in steps:
        parts.append(Text.assemble(("→ next  ", CYAN + " bold"), (name.replace("_", " "), "bold"),
                                   "  ", (why.split(". ")[0].rstrip(".") + ".", GREY)))
    return Panel(Group(*parts), title="[bold]Bottom line[/]", title_align="left",
                 box=box.ROUNDED, border_style=YELLOW, padding=(0, 2))


def _strip(rep: Report, dep: str) -> Text:
    """One coloured block per case, in case order."""
    t = Text()
    for cid in rep.run.case_ids:
        r = rep.view.results[dep].get(cid)
        t.append("■", style=SYMBOL[cell_kind(r)][1] if r else GREY)
    return t


def _scoreboard(rep: Report) -> Table:
    t = Table(box=box.SIMPLE_HEAD, header_style=GREY, pad_edge=False, padding=(0, 1),
              expand=True)
    for name, justify in (("model", "left"), ("status", "left"), ("cases", "left"),
                          ("pass", "right"), ("errors", "right"), ("1st text", "right"),
                          ("total", "right"), ("$/case", "right"), ("$/pass", "right")):
        t.add_column(name, justify=justify, no_wrap=True,  # type: ignore[arg-type]
                     style="bold" if name == "model" else None)
    for d, r in rep.rows.items():
        per_pass = "—" if r.passed == 0 and r.cost_per_case is not None else _usd(r.cost_per_pass)
        t.add_row(rep.names[d], _badge(r.status), _strip(rep, d), f"{r.passed}/{r.cases}",
                  str(r.errors), _ms(r.p50_first_content_ms), _ms(r.p50_total_ms),
                  _usd(r.cost_per_case), per_pass)
    return t


def _grid(rep: Report) -> tuple[Table, int, list[tuple[str, str]]]:
    """The case-by-case grid, how many all-pass cases it left out, and a note per wrong or
    missing answer. Notes go under the grid so the grid keeps its width with many models."""
    deps = list(rep.view.trials)
    m = Table(box=box.SIMPLE_HEAD, header_style=GREY, pad_edge=False, padding=(0, 1),
              expand=True)
    m.add_column("case", no_wrap=True)
    m.add_column("", width=1)
    for d in deps:
        m.add_column(Text(rep.names[d], justify="center"), justify="center", ratio=1)
    hidden, notes = 0, []
    for cid in rep.run.case_ids:
        results = [rep.view.results[d].get(cid) for d in deps]
        if len(rep.run.case_ids) > GRID_ALL_ROWS and all(
                r is not None and cell_kind(r) == "pass" for r in results):
            hidden += 1
            continue
        cells = []
        for d, r in zip(deps, results, strict=True):
            if r is None:
                cells.append(Text("·", GREY))
                continue
            symbol, colour = SYMBOL[cell_kind(r)]
            cells.append(Text(symbol, "bold " + colour))
            if note := _detail(rep, d, r):
                notes.append((cid, note))
        star = Text("★", RED) if rep.view.cases[cid].critical else Text("")
        m.add_row(cid, star, *cells)
    return m, hidden, notes


def render(rep: Report, console: Console) -> None:
    run, names = rep.run, rep.names
    console.print(_header(rep))
    for d in rep.candidates:
        console.print(_card(rep, d))

    console.print(Text("  SCOREBOARD", style="bold " + CYAN))
    console.print(_scoreboard(rep))
    if run.repeats > 1:
        console.print(Text(f"  {run.repeats} repeats per case; a case passes only if it "
                           "passed every time.", style=GREY))
    for d, rs in rep.view.results.items():
        unstable = [cid for cid, r in rs.items() if r.unstable]
        if unstable:
            console.print(Text(f"  Unstable: {names[d]}: {', '.join(unstable)}", style=YELLOW))

    console.print(Text("  CASE BY CASE", style="bold " + CYAN))
    grid, hidden, notes = _grid(rep)
    console.print(grid)
    if hidden:
        console.print(Text(f"  {hidden} more cases: every model passed.", style=GREY))
    if notes:
        width = max(len(cid) for cid, _ in notes) + 2
        for cid, note in notes:
            console.print(Text.assemble("  ", (f"{cid:<{width}}", "bold"), (note, GREY)))
        console.print()
    console.print(Text.assemble(
        ("  ✓", GREEN), " pass   ", ("◐", YELLOW), " right value, wrong format   ",
        ("✗", RED), " wrong answer   ", ("!", GREY), " no answer   ", ("★", RED),
        " critical case"))
    console.print()

    inc = names[rep.incumbent]
    console.print(Text(f"  AGAINST {inc.upper()} (CURRENT)", style="bold " + CYAN))
    if not rep.has_incumbent:
        console.print(Text(f"  {inc} was not in this run: nothing to compare with.", GREY))
    width = max([12, *(len(names[d]) for d in rep.pairs)]) + 2
    for d, p in rep.pairs.items():
        fmt, fmt_fixed = rep.format_only(d), rep.format_only_fixes(d)
        console.print(Text.assemble(
            "  ", (f"{names[d]:<{width}}", "bold"),
            ("fixed ", GREY), (str(p.fixed), GREEN + " bold"),
            (f" ({fmt_fixed} format only)" if fmt_fixed else "", YELLOW),
            ("   broken ", GREY), (str(p.broken), RED + " bold"),
            (f" ({fmt} format only)" if fmt else "", YELLOW),
            ("   net ", GREY), (f"{p.net:+d}" if p.net else "0",
                                (GREEN if p.net >= 0 else RED) + " bold"),
            ("   incomplete ", GREY), str(p.incomplete)))
        if p.critical_failures:
            console.print(Text.assemble(" " * (width + 2), ("critical: ", GREY),
                                        (", ".join(p.critical_failures), RED)))
    console.print()
    console.print(Panel(Text("  ".join(evidence_limits(rep)), GREY),
                        title=f"[{GREY}]evidence limits[/]", title_align="left",
                        box=box.ROUNDED, border_style="grey35", padding=(0, 1)))


def pretty_report(project: Project, run_id: str, console: Console) -> None:
    render(build(project, run_id), console)
