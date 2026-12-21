"""The discovery inventory for people: plain text for files and agents, pretty for terminals.

The skill reads the JSON; these views show the same facts with their status and citations.
"""

from pathlib import Path

from rich import box
from rich.console import Console, Group
from rich.panel import Panel
from rich.table import Table
from rich.text import Text

from observatory.discovery.inventory import CallSite, Fact, Inventory, Workload
from observatory.report.pretty import CYAN, GREEN, GREY, YELLOW

MARK = {"observed": ("● observed", GREEN), "inferred": ("◐ inferred", YELLOW),
        "unknown": ("○ unknown", GREY)}


def rows(c: CallSite) -> list[tuple[str, Fact]]:
    call = Fact(value=f"{c.provider.value} {c.api}", status=c.provider.status,
                cite=[f"{c.path}:{c.line}", *c.provider.cite], note=c.provider.note)
    return [("call", call), ("model", c.model), ("prompt", c.prompt), ("inputs", c.inputs),
            ("format", c.response_format), ("answer", c.downstream),
            ("validation", c.validation), ("retries", c.retries),
            ("side effects", c.side_effects)]


def _plural(n: int, word: str) -> str:
    return f"{n} {word}{'' if n == 1 else 's'}"


def summary(inv: Inventory) -> str:
    parts = [_plural(len(inv.workloads), "workload"),
             f"{_plural(len(inv.files_read), 'Python file')} read"]
    if inv.data:
        parts.append("data counted, not read: " + ", ".join(
            f"{k}/ ({v})" for k, v in sorted(inv.data.items())))
    return " · ".join(parts)


def _title(w: Workload) -> str:
    via = f" (via {' → '.join(w.via)})" if w.via else ""
    return f"{w.entry}{via}"


def discovery_text(inv: Inventory) -> str:
    out = [f"Observatory · discover · {inv.root}",
           "read-only: nothing was run, sent or written", summary(inv)]
    for i, w in enumerate(inv.workloads, start=1):
        out += ["", f"{i}. {_title(w)}  {w.path}:{w.line}"]
        facts = rows(w.call)
        width = min(max(len(f.value) for _, f in facts), 64) + 2
        for label, f in facts:
            out.append(f"   {label:<13}{f.value:<{width}}{f.status:<10}{', '.join(f.cite)}")
            if f.note:
                out.append(f"   {'':<13}↳ {f.note}")
        for j, e in enumerate(w.evidence):
            label = "evidence" if j == 0 else ""
            out.append(f"   {label:<13}{e.value:<{width}}{e.status:<10}{', '.join(e.cite)}")
    if inv.other_calls:
        out += ["", "Also found, not workloads (tests, mocks and examples)"]
        out += [f"   {c.path}:{c.line}  {c.kind}  {c.provider.value} {c.api}"
                for c in inv.other_calls]
    if inv.possible:
        out += ["", "Possible model calls (could not be traced)"]
        out += [f"   {p.path}:{p.line}  {p.why}" for p in inv.possible]
    if inv.skipped:
        out += ["", "Not read"]
        out += [f"   {reason}: {', '.join(paths)}" for reason, paths in inv.skipped.items()]
    if inv.notes:
        out += ["", "Notes"] + [f"   {n}" for n in inv.notes]
    return "\n".join(out) + "\n"


def render_discovery(inv: Inventory, console: Console) -> None:
    head = Text.assemble(("◉ Observatory", "bold " + CYAN), ("  ·  ", GREY), "discover",
                         ("  ·  ", GREY), (Path(inv.root).name, "bold"))
    console.print(Panel(Group(head, Text(""), Text("read-only: nothing was run, sent or written",
                                                   style=GREEN), Text(summary(inv))),
                        box=box.ROUNDED, border_style=CYAN, padding=(0, 1)))
    for i, w in enumerate(inv.workloads, start=1):
        t = Table(box=box.SIMPLE_HEAD, header_style=GREY, pad_edge=False, padding=(0, 1),
                  expand=True)
        t.add_column("", style="bold", no_wrap=True)
        t.add_column("what the code shows", ratio=3)
        t.add_column("status", no_wrap=True)
        t.add_column("where", ratio=1, style=GREY)
        for label, f in [*rows(w.call), *(("evidence" if j == 0 else "", e)
                                          for j, e in enumerate(w.evidence))]:
            mark, colour = MARK[f.status]
            value = Text(f.value)
            if f.note:
                value.append(f"\n{f.note}", style=GREY)
            t.add_row(label, value, Text(mark, colour), ", ".join(f.cite))
        console.print(Panel(t, title=f"[bold]{i}. {_title(w)}[/]  [{GREY}]{w.path}:{w.line}[/]",
                            title_align="left", box=box.ROUNDED, border_style="grey35",
                            padding=(0, 1)))
    extra: list = []
    if inv.other_calls:
        extra.append(Text("Also found, not workloads", style="bold " + CYAN))
        extra += [Text(f"  {c.path}:{c.line}  {c.kind}  {c.provider.value} {c.api}", GREY)
                  for c in inv.other_calls]
    if inv.possible:
        extra.append(Text("Possible model calls", style="bold " + CYAN))
        extra += [Text(f"  {p.path}:{p.line}  {p.why}") for p in inv.possible]
    if inv.skipped:
        extra.append(Text("Not read", style="bold " + CYAN))
        extra += [Text(f"  {r}: {', '.join(ps)}", GREY) for r, ps in inv.skipped.items()]
    if inv.notes:
        extra.append(Text("Notes", style="bold " + CYAN))
        extra += [Text(f"  {n}") for n in inv.notes]
    for part in extra:
        console.print(part)
