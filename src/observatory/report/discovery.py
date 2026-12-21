"""The discovery inventory for people: plain text for files and agents, pretty for terminals.

The skill reads the JSON; these views show the same facts with their status and citations.
"""

import textwrap
from pathlib import Path

from rich import box
from rich.console import Console, Group
from rich.panel import Panel
from rich.table import Table
from rich.text import Text

from observatory.discovery.inventory import CallSite, Fact, Inventory, Profile, Workload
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


# --- the harness profile -------------------------------------------------------------------

def profile_rows(p: Profile) -> list[tuple[str, Fact]]:
    out: list[tuple[str, Fact]] = [("called by", p.upstream)]
    for c in p.callers:
        who = c.function or "(module level)"
        out.append((f"  {who}", Fact(value=f"passes {c.passes.value}; then {c.uses.value}",
                                     status=c.uses.status,
                                     cite=list(dict.fromkeys([*c.passes.cite, *c.uses.cite])))))
    return out + [("schema", p.schema_), ("null answer", p.null_handling),
                  ("bad output", p.on_bad_output), ("fallback", p.fallback),
                  ("retries", p.retries), ("side effects", p.side_effects)]


def _lines(facts: list[tuple[str, Fact]]) -> list[str]:
    """One fact per row; a long value wraps under itself, status and citations on its first
    line."""
    width = min(max(len(f.value) for _, f in facts), 64)
    out = []
    for label, f in facts:
        parts = textwrap.wrap(f.value, width) or [""]
        out.append(f"   {label:<13}{parts[0]:<{width + 2}}{f.status:<10}{', '.join(f.cite)}")
        out += [f"   {'':<13}{more}" for more in parts[1:]]
        if f.note:
            out.append(f"   {'':<13}↳ {f.note}")
    return out


def profile_text(p: Profile) -> str:
    w = p.workload
    out = [f"Observatory · profile · {p.root}",
           "read-only: nothing was run, sent or written", "",
           f"{_title(w)}  {w.path}:{w.line}", "", " The call"]
    out += _lines(rows(w.call)[:5])
    out += ["", " Around it"] + _lines(profile_rows(p))
    out += ["", " Unknown (the repo cannot answer these)"] + [f"   · {u}" for u in p.unknowns]
    return "\n".join(out) + "\n"


def _table(facts: list[tuple[str, Fact]]) -> Table:
    t = Table(box=box.SIMPLE_HEAD, header_style=GREY, pad_edge=False, padding=(0, 1),
              expand=True)
    t.add_column("", style="bold", no_wrap=True)
    t.add_column("what the code shows", ratio=3)
    t.add_column("status", no_wrap=True)
    t.add_column("where", ratio=1, style=GREY)
    for label, f in facts:
        mark, colour = MARK[f.status]
        value = Text(f.value)
        if f.note:
            value.append(f"\n{f.note}", style=GREY)
        t.add_row(label, value, Text(mark, colour), ", ".join(f.cite))
    return t


def render_profile(p: Profile, console: Console) -> None:
    w = p.workload
    head = Text.assemble(("◉ Observatory", "bold " + CYAN), ("  ·  ", GREY), "profile",
                         ("  ·  ", GREY), (Path(p.root).name, "bold"))
    console.print(Panel(Group(head, Text(""), Text("read-only: nothing was run, sent or written",
                                                   style=GREEN)),
                        box=box.ROUNDED, border_style=CYAN, padding=(0, 1)))
    title = f"[bold]{_title(w)}[/]  [{GREY}]{w.path}:{w.line}[/]"
    for name, facts in (("the call", rows(w.call)[:5]), ("around it", profile_rows(p))):
        console.print(Panel(_table(facts), title=f"{title}  [{GREY}]{name}[/]",
                            title_align="left", box=box.ROUNDED, border_style="grey35",
                            padding=(0, 1)))
    console.print(Text("Unknown (the repo cannot answer these)", style="bold " + CYAN))
    for u in p.unknowns:
        console.print(Text(f"  · {u}"))
