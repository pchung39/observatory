"""Plain and pretty views of an investigation and of an input-integrity check. Both read the
same report objects as the JSON."""

from rich import box
from rich.console import Console, Group
from rich.panel import Panel
from rich.table import Table
from rich.text import Text

from observatory.investigations.integrity import IntegrityReport
from observatory.investigations.report import InvestigationReport

CYAN, GREEN, YELLOW, RED, GREY = "cyan", "green", "yellow", "red", "grey50"
VERDICT = {"supports": ("SUPPORTED", GREEN), "mixed": ("MIXED", YELLOW),
           "worse": ("WORSE", RED), "no_effect": ("NO EFFECT", GREY),
           "inconclusive": ("INCONCLUSIVE", YELLOW)}
CHANGE = {"fixed": "fixed", "broken": "broken", "both_pass": "still passing",
          "both_fail": "still failing", "incomplete": "incomplete"}
ORDER = ("broken", "fixed", "both_fail", "incomplete", "both_pass")


def _counts(a) -> str:
    return (f"{a.baseline_passed}/{a.cases_n} → {a.changed_passed}/{a.cases_n} · fixed "
            f"{a.fixed} · broken {a.broken} · still passing {a.still_passing} · still failing "
            f"{a.still_failing} · incomplete {a.incomplete}")


def investigation_text(r: InvestigationReport) -> str:
    out = [f"Observatory · {r.run.workload} · investigation {r.run.id} · {r.test}"
           + (f" on {r.field}" if r.field else ""),
           f"{r.name}, from screen run {r.source_run} · "
           f"{max(a.cases_n for a in r.arms)} dev cases"]
    if r.run.offline:
        out.append("Offline example: answers and timings are scripted, not measured.")
    out += ["", VERDICT[r.verdict][0], f"  {r.reading}", "", "What changed", f"  {r.method}"]
    many = len(r.arms) > 1
    out += ["", "Results (unchanged → changed)"]
    for a in r.arms:
        out.append(f"  {a.intervention:<14} {_counts(a)}" if many else f"  {_counts(a)}")
        if a.critical_fixed:
            out.append(f"    critical fixed: {', '.join(a.critical_fixed)}")
        if a.critical_broken:
            out.append(f"    critical broken: {', '.join(a.critical_broken)}")
        if a.target_dropped:
            out.append(f"    expected record dropped: {', '.join(a.target_dropped)}")
    for a in r.arms:
        moved = [c for c in a.cases if c.change not in ("both_pass",)]
        if not moved:
            continue
        out += ["", f"Cases · {a.intervention}" if many else "Cases"]
        for kind in ORDER[:-1]:
            for c in (c for c in moved if c.change == kind):
                out.append(f"  {CHANGE[kind]:<14} {c.case_id}" + (" (critical)" if c.critical
                                                                  else ""))
                out.append(f"    change: {c.what}")
                out.append(f"    before: {c.before}")
                out.append(f"    after:  {c.after}")
    passing = sorted({c.case_id for a in r.arms for c in a.cases if c.change == "both_pass"})
    if passing:
        out += ["", "Still passing: " + ", ".join(passing)]
    if r.not_applicable:
        out += ["", "Not changed (not sent)"]
        out += [f"  {cid}: {why}" for cid, why in r.not_applicable.items()]
    if r.next:
        out += ["", "Next"] + [f"  {n}" for n in r.next]
    out += ["", "Limits"] + [f"  {x}" for x in r.limits]
    spent = "offline, no cost" if r.run.offline else f"${r.run.spent_usd:.4f}"
    out += ["", f"{r.run.sent} of {r.run.planned} requests · {spent} · raw: {r.run.raw}"]
    return "\n".join(out) + "\n"


def render_investigation(r: InvestigationReport, console: Console) -> None:
    label, colour = VERDICT[r.verdict]
    head = Text.assemble(("◉ Observatory", "bold " + CYAN), ("  ·  ", GREY),
                         f"investigation · {r.test}" + (f" on {r.field}" if r.field else ""),
                         ("  ·  ", GREY), r.name)
    sub = Text(f"from screen run {r.source_run} · run {r.run.id}"
               + (" · offline example: scripted, not measured" if r.run.offline else ""),
               style=GREY)
    verdict = Text.assemble((f" {label} ", f"bold black on {colour}"), "  ", r.reading)
    console.print(Panel(Group(head, sub, Text(""), verdict), box=box.ROUNDED,
                        border_style=CYAN, padding=(0, 1)))
    console.print(Text(r.method, style=GREY))
    t = Table(box=box.SIMPLE_HEAD, expand=True, pad_edge=False)
    for col in ("change", "passed", "fixed", "broken", "still failing", "incomplete"):
        t.add_column(col, justify="left" if col == "change" else "right")
    for a in r.arms:
        t.add_row(a.intervention, f"{a.baseline_passed} → {a.changed_passed} / {a.cases_n}",
                  Text(str(a.fixed), GREEN if a.fixed else ""),
                  Text(str(a.broken), RED if a.broken else ""), str(a.still_failing),
                  str(a.incomplete))
    console.print(t)
    cases = Table(box=box.SIMPLE_HEAD, expand=True, pad_edge=False, show_header=True)
    cases.add_column("case", no_wrap=True)
    cases.add_column("result", no_wrap=True)
    cases.add_column("before → after", ratio=1)
    colours = {"fixed": GREEN, "broken": RED, "both_fail": YELLOW, "incomplete": YELLOW}
    for a in r.arms:
        for kind in ORDER[:-1]:
            for c in (c for c in a.cases if c.change == kind):
                cases.add_row(c.case_id + (" ⚑" if c.critical else ""),
                              Text(CHANGE[kind], colours[kind]),
                              f"{c.before}\n→ {c.after}")
    if cases.row_count:
        console.print(cases)
    for heading, lines in (("Next", r.next), ("Limits", r.limits)):
        if lines:
            console.print(Text(heading, style="bold " + CYAN))
            for line in lines:
                console.print(Text(f"  {line}"))
    console.print(Text(f"raw: {r.run.raw}", style=GREY))


def integrity_text(r: IntegrityReport) -> str:
    out = [f"Observatory · input integrity · run {r.source_run} · {r.name}", "",
           r.verdict.upper(), f"  {r.reading}", "",
           "  case                      outcome  expected sent  input tokens (server / text)"]
    for c in r.cases:
        sent = {True: "yes", False: "NO", None: "—"}[c.expected_in_prompt]
        server = "—" if c.server_input_tokens is None else str(c.server_input_tokens)
        out.append(f"  {c.case_id:<26}{c.outcome:<9}{sent:<15}"
                   f"{server} / {c.estimated_input_tokens}")
        out += [f"    {n}" for n in c.notes]
    if r.next:
        out += ["", "Next"] + [f"  {n}" for n in r.next]
    out += ["", "Read from the run's raw requests; nothing was sent."]
    return "\n".join(out) + "\n"
