"""The pretty view of `observatory candidates`, for a person at a terminal.

Same content as the plain view (selection.view), laid out like the run report: a header
card with the workload, a summary of the three picks, a card per pick, then what was
excluded and why.
"""

from datetime import datetime

from rich import box
from rich.console import Console, Group
from rich.panel import Panel
from rich.table import Table
from rich.text import Text

from observatory.report.pretty import CYAN, GREEN, GREY, RED, YELLOW
from observatory.selection.eligibility import Eligibility
from observatory.selection.picks import Pick, Selection
from observatory.selection.profile import Profile

ROLE = {
    "strongest": ("STRONGEST", "black on orchid", "orchid"),
    "best_value": ("BEST VALUE", "black on green3", GREEN),
    "cheapest": ("CHEAPEST", "black on cyan", CYAN),
}
TIER = {"own": ("own", GREEN), "independent": ("independent", CYAN),
        "self_reported": ("model card", YELLOW), "proxy": ("proxy", GREY)}
BAR = 24  # width of the longest exclusion bar


def _badge(role: str) -> Text:
    label, style, _ = ROLE[role]
    return Text(f" {label} ", style=style + " bold")


def _short(x) -> str:
    """The evidence in a few words, for the summary table."""
    if x.tier == "independent":
        return f"AA index {x.value:g}"
    if x.tier == "proxy":
        return f"{x.value:.0f}B params (proxy)"
    if x.tier == "own":
        return x.label.split(" (")[0].replace(" answers in ", " in ")
    return x.label


def _usd(v: float | None, places: int = 2) -> str:
    return "unknown" if v is None else f"${v:,.{places}f}"


def _ratio(prof: Profile, p: Pick) -> str:
    current, cost = prof.incumbent_cost_per_call, p.candidate.call_cost
    if not current or not cost:
        return ""
    r = current / cost
    return f"{r:,.0f}× cheaper" if r >= 1 else f"{1 / r:,.1f}× dearer"


def _header(prof: Profile, elig: Eligibility, current: str, fetched: datetime | None,
            warnings: list[str]) -> Panel:
    title = Text.assemble(
        ("◉ Observatory", "bold " + CYAN), ("  ·  ", GREY), "candidates", ("  ·  ", GREY),
        (prof.workload_id, "bold"), ("  ·  ", GREY), prof.task_type, ("  ·  ", GREY),
        f"{prof.confirmed_cases} confirmed cases")
    needs = "JSON matching a schema" if prof.needs_schema else (
        "JSON" if prof.needs_json else "free text")
    if prof.needs_tools:
        needs += ", tools"
    g = Table.grid(padding=(0, 2))
    g.add_column(style=GREY, no_wrap=True)
    g.add_column()
    g.add_row("needs", Text.assemble(
        needs, ("  ·  context ≥ ", GREY), f"{prof.context_needed:,} tokens",
        (f" (longest input {prof.input_tokens_max:,} × 1.25 + output cap {prof.output_cap})",
         GREY)))
    cost = Text.assemble((current, "bold"))
    if prof.incumbent_cost_per_call is not None:
        cost.append_text(Text.assemble(
            ("  ·  ", GREY), f"${prof.incumbent_cost_per_call:.5f}/call",
            (f" ({prof.incumbent_cost_source})", GREY)))
    if prof.monthly_cost is not None:
        cost.append_text(Text.assemble(
            ("  ·  ", GREY), (f"{_usd(prof.monthly_cost)}/month", "bold"),
            (f" at {prof.calls_per_day:,} calls/day", GREY)))
    g.add_row("current", cost)
    total = len(elig.eligible) + len(elig.excluded)
    catalog = Text.assemble((f"{len(elig.eligible):,}", "bold"),
                            f" of {total:,} endpoints eligible")
    if fetched is not None:
        catalog.append(f"  ·  synced {fetched:%Y-%m-%d %H:%M} UTC", GREY)
    g.add_row("catalog", catalog)
    if prof.failure_modes:
        g.add_row("seen before", ", ".join(
            f"{n} {k}" for k, n in sorted(prof.failure_modes.items())))
    parts: list[Text | Table] = [title, Text(""), g]
    parts += [Text(f"▲ {w}", YELLOW) for w in warnings]
    return Panel(Group(*parts), box=box.ROUNDED, border_style=CYAN, padding=(0, 1))


def _summary(prof: Profile, sel: Selection) -> Table:
    t = Table(box=box.SIMPLE_HEAD, header_style=GREY, pad_edge=False, padding=(0, 1),
              expand=True)
    t.add_column("", no_wrap=True, min_width=12)
    t.add_column("model", style="bold", no_wrap=True, overflow="ellipsis")
    t.add_column("host", no_wrap=True, overflow="ellipsis")
    t.add_column("best evidence", ratio=1, min_width=12, no_wrap=True, overflow="ellipsis")
    t.add_column("$/month", justify="right", no_wrap=True)
    t.add_column("saves", justify="right", no_wrap=True)
    for p in sel.picks:
        e = p.candidate.endpoint
        top = p.evidence[0] if p.evidence else None
        ev = Text(_short(top), TIER[top.tier][1]) if top else Text("none", GREY)
        t.add_row(_badge(p.role), p.model.name,
                  Text.assemble(e.provider, (f" {e.precision or '?'}", GREY)), ev,
                  _usd(p.monthly_cost), Text.assemble(
                      (_usd(p.monthly_savings), GREEN),
                      (f"  {_ratio(prof, p).replace(' cheaper', '')}", GREY)))
    return t


def _card(i: int, prof: Profile, p: Pick) -> Panel:
    e = p.candidate.endpoint
    _, _, colour = ROLE[p.role]
    head = Text.assemble(_badge(p.role), "  ", (p.model.name, "bold"), ("  " + p.model.id, GREY))
    g = Table.grid(padding=(0, 2))
    g.add_column(style=GREY, no_wrap=True, min_width=9)
    g.add_column(ratio=1)
    others = (f"  ·  {p.other_hosts} other host{'s' if p.other_hosts != 1 else ''}"
              if p.other_hosts else "  ·  only host")
    g.add_row("Host", Text.assemble((e.provider, "bold"), f" {e.precision or '?'}",
                                    (others, GREY)))
    price = Text.assemble(
        f"${e.input_per_mtok:g} in / ${e.output_per_mtok:g} out", (" per M tokens  ·  ", GREY),
        (f"{_usd(p.monthly_cost)}/month", "bold"))
    if p.monthly_savings is not None:
        price.append_text(Text.assemble(("  ·  saves ", GREY),
                                        (_usd(p.monthly_savings), GREEN + " bold"),
                                        (f" ({_ratio(prof, p)})", GREY)))
    g.add_row("Cost", price)
    g.add_row("Why", Text("\n".join(p.reasons)))
    ev = Text()
    for j, x in enumerate(p.evidence):
        name, style = TIER[x.tier]
        ev.append(("\n" if j else "") + f"{name:<12}", style + " bold")
        ev.append(x.label)
    g.add_row("Evidence", ev if p.evidence else Text("none", GREY))
    if p.risks:
        g.add_row("Risks", Text("\n".join(f"▲ {r}" for r in p.risks), YELLOW))
    g.add_row("Settings", Text("\n".join(f"• {s}" for s in p.settings), GREY))
    body = Group(head, Text(p.hypothesis, style=colour + " italic"), Text(""), g)
    return Panel(body, title=f"[bold]{i}[/]", title_align="left", box=box.ROUNDED,
                 border_style=colour, padding=(0, 2))


def _excluded(elig: Eligibility) -> Table:
    t = Table(box=box.SIMPLE_HEAD, header_style=GREY, pad_edge=False, padding=(0, 1),
              expand=True)
    t.add_column("rule", style="bold", no_wrap=True)
    t.add_column("endpoints", justify="right", no_wrap=True)
    t.add_column("", no_wrap=True, width=BAR + 1)
    t.add_column("for example", style=GREY, ratio=1, no_wrap=True, overflow="ellipsis")
    counts = elig.by_rule()
    top = max(counts.values(), default=1)
    for rule, n in counts.items():
        x = next(x for x in elig.excluded if x.rule == rule)
        bar = Text("█" * max(1, round(BAR * n / top)), RED)
        t.add_row(rule, str(n), bar, x.reason)
    return t


def render(prof: Profile, elig: Eligibility, sel: Selection, console: Console, *,
           current: str, fetched: datetime | None = None,
           warnings: list[str] | None = None) -> None:
    console.print(_header(prof, elig, current, fetched, warnings or []))
    if sel.picks:
        console.print(Text("  THE PICKS", style="bold " + CYAN))
        console.print(_summary(prof, sel))
        for i, p in enumerate(sel.picks, 1):
            console.print(_card(i, prof, p))
    if sel.shortfall:
        console.print(Panel(Text("\n".join(sel.shortfall), YELLOW),
                            title=f"[{YELLOW}]shortfall[/]", title_align="left",
                            box=box.ROUNDED, border_style=YELLOW, padding=(0, 1)))
    if sel.skipped:
        console.print(Text("  NOT PICKED AGAIN", style="bold " + CYAN))
        for s in sel.skipped:
            console.print(Text.assemble("  ", (s.model_id, "bold"), ("  " + s.reason, GREY)))
        console.print()
    if elig.excluded:
        console.print(Text("  EXCLUDED", style="bold " + CYAN)
                      + Text("  by the first rule each endpoint failed", GREY))
        console.print(_excluded(elig))
    nxt = Text.assemble(("→ next  ", "bold " + CYAN),
                        f"observatory candidates --workload {prof.workload_id} --add",
                        ("   then probe, then screen", GREY))
    console.print(Panel(nxt, box=box.ROUNDED, border_style="grey35", padding=(0, 1)))
    if not sel.picks:
        console.print(Text("  No picks: loosen the constraints in workloads.yaml.", RED))
