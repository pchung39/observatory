"""Case coverage for people: plain text for files and agents, pretty for terminals."""

import json

from rich import box
from rich.console import Console, Group
from rich.panel import Panel
from rich.table import Table
from rich.text import Text

from observatory.cases.review import Count, Review
from observatory.check import Check as CheckResult
from observatory.report.pretty import CYAN, GREEN, GREY, YELLOW


def _c(c: Count) -> str:
    return f"{c.confirmed}/{c.total}"


def headline(r: Review) -> str:
    parts = [f"{r.cases.confirmed} of {r.cases.total} confirmed"]
    parts += [f"{s} {_c(c)}" for s, c in sorted(r.by_split.items())]
    if r.by_origin:
        parts.append("origins: " + ", ".join(f"{o} {_c(c)}" for o, c in
                                             sorted(r.by_origin.items())))
    return " · ".join(parts)


def next_step(r: Review) -> str | None:
    if not r.unconfirmed:
        return None
    ids = " ".join(d.id for d in r.unconfirmed)
    return f"Confirm in your own terminal: observatory cases confirm {r.workload} {ids}"


def review_text(r: Review) -> str:
    out = [f"Observatory · cases review · {r.workload}", headline(r), ""]
    if r.groups:
        out.append("Groups")
        width = max(len(g.group) for g in r.groups)
        for g in sorted(r.groups, key=lambda g: (g.split, g.group)):
            out.append(f"   {g.split:<9}{g.group:<{width + 2}}{g.confirmed}/{g.cases} confirmed"
                       f"   {', '.join(g.origins)}")
    if r.by_tag:
        out.append("Tags     " + " · ".join(f"{t} {_c(c)}" for t, c in r.by_tag.items()))
    out.append(f"Critical {_c(r.critical)}")
    if r.unconfirmed:
        out += ["", f"Not confirmed ({len(r.unconfirmed)})"]
        for d in r.unconfirmed:
            tags = f" · tags {', '.join(d.tags)}" if d.tags else ""
            crit = " · critical" if d.critical else ""
            out.append(f"   {d.id}  {d.split} · group {d.group} · {d.origin}{tags}{crit}")
            for k, v in d.input.items():
                out.append(f"      input  {k}: {json.dumps(v, ensure_ascii=False)}")
            for k, v in d.files.items():
                out.append(f"      file   {k}: {v}")
            out.append(f"      checks {'; '.join(d.checks)}")
            for k in d.known_wrong:
                out.append(f"      wrong  {k}")
    if r.warnings:
        out += ["", "Warnings"] + [f"   · {w}" for w in r.warnings]
    step = next_step(r)
    if step:
        out += ["", step]
    return "\n".join(out) + "\n"


def render_review(r: Review, console: Console) -> None:
    head = Text.assemble(("◉ Observatory", "bold " + CYAN), ("  ·  ", GREY), "cases review",
                         ("  ·  ", GREY), (r.workload, "bold"))
    console.print(Panel(Group(head, Text(""), Text(headline(r))), box=box.ROUNDED,
                        border_style=CYAN, padding=(0, 1)))
    if r.groups:
        t = Table(box=box.SIMPLE_HEAD, header_style=GREY, pad_edge=False, title="Groups",
                  title_justify="left", title_style="bold " + CYAN)
        for col in ("split", "group", "confirmed", "origin"):
            t.add_column(col)
        for g in sorted(r.groups, key=lambda g: (g.split, g.group)):
            style = GREEN if g.confirmed == g.cases else YELLOW
            t.add_row(g.split, g.group, Text(f"{g.confirmed}/{g.cases}", style),
                      ", ".join(g.origins))
        console.print(t)
    if r.unconfirmed:
        t = Table(box=box.SIMPLE_HEAD, header_style=GREY, pad_edge=False, expand=True,
                  title=f"Not confirmed ({len(r.unconfirmed)})", title_justify="left",
                  title_style="bold " + YELLOW)
        t.add_column("case", style="bold", no_wrap=True)
        t.add_column("where", style=GREY)
        t.add_column("input", ratio=2)
        t.add_column("expected", ratio=2)
        for d in r.unconfirmed:
            inputs = "\n".join(f"{k}: {v}" for k, v in d.input.items())
            inputs += "".join(f"\n{k}: file {v}" for k, v in d.files.items())
            expected = Text("\n".join(d.checks))
            for k in d.known_wrong:
                expected.append(f"\nwrong: {k}", style=GREY)
            t.add_row(d.id, f"{d.split} · {d.group}\n{d.origin}", inputs, expected)
        console.print(t)
    for w in r.warnings:
        console.print(Text(f"  ! {w}", style=YELLOW))
    step = next_step(r)
    if step:
        console.print(Text(f"\n{step}", style="bold"))


# --- observatory check ---------------------------------------------------------------------

MARKS = {"ok": ("✓", GREEN), "missing": ("✗", "red"), "warn": ("!", YELLOW)}


def _yes(flag: bool) -> str:
    return "yes" if flag else "no"


def check_text(c: CheckResult) -> str:
    out = [f"Observatory · check · {c.project}",
           "valid: yes" if c.valid else "valid: no"]
    out += [f"   {e}" for e in c.errors]
    for w in c.workloads:
        out += ["", f"{w.workload}  ready to screen: {_yes(w.screen_ready)} · ready to verify: "
                    f"{_yes(w.verify_ready)}"]
        width = max(len(i.name) for i in w.items)
        out += [f"   {MARKS[i.state][0]} {i.name:<{width}}  {i.detail}" for i in w.items]
        if w.next:
            out += ["   next"] + [f"     {n}" for n in w.next]
    return "\n".join(out) + "\n"


def render_check(c: CheckResult, console: Console) -> None:
    head = Text.assemble(("◉ Observatory", "bold " + CYAN), ("  ·  ", GREY), "check")
    state = Text("valid", GREEN) if c.valid else Text("not valid", "red")
    console.print(Panel(Group(head, Text(""), state, *(Text(e) for e in c.errors)),
                        box=box.ROUNDED, border_style=CYAN, padding=(0, 1)))
    for w in c.workloads:
        t = Table(box=box.SIMPLE_HEAD, show_header=False, pad_edge=False, expand=True)
        t.add_column("", no_wrap=True)
        t.add_column("", style="bold", no_wrap=True)
        t.add_column("", ratio=1)
        for i in w.items:
            mark, colour = MARKS[i.state]
            t.add_row(Text(mark, colour), i.name, i.detail)
        title = (f"[bold]{w.workload}[/]  screen {'✓' if w.screen_ready else '✗'}  "
                 f"verify {'✓' if w.verify_ready else '✗'}")
        body: list = [t]
        if w.next:
            body += [Text("next", style="bold " + CYAN)] + [Text(f"  {n}") for n in w.next]
        console.print(Panel(Group(*body), title=title, title_align="left", box=box.ROUNDED,
                            border_style="grey35", padding=(0, 1)))
