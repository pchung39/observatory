"""Plain text for `observatory candidates`: the profile, the picks and what was excluded."""

from observatory.selection.eligibility import Eligibility
from observatory.selection.picks import Selection
from observatory.selection.profile import Profile

ROLE = {"strongest": "Strongest", "best_value": "Best value", "cheapest": "Cheapest"}
EXAMPLES_PER_RULE = 2


def _money(v: float | None) -> str:
    return "unknown" if v is None else f"${v:,.2f}"


def describe_selection(prof: Profile, elig: Eligibility, sel: Selection,
                       warnings: list[str]) -> str:
    out = [f"Workload {prof.workload_id} · {prof.task_type} · "
           f"{prof.confirmed_cases} confirmed cases"]
    needs = ["JSON matching a schema" if prof.needs_schema else
             "JSON" if prof.needs_json else "free text"]
    if prof.needs_tools:
        needs.append("tools")
    out.append(f"  Needs: {', '.join(needs)}; context ≥ {prof.context_needed:,} tokens "
               f"(longest input {prof.input_tokens_max:,} × 1.25 + output cap {prof.output_cap})")
    cost = (f"${prof.incumbent_cost_per_call:.5f} per call ({prof.incumbent_cost_source})"
            if prof.incumbent_cost_per_call is not None else "cost unknown")
    out.append(f"  Current: {prof.incumbent_model or 'none'}, {cost}"
               + (f", {_money(prof.monthly_cost)}/month at {prof.calls_per_day:,} calls/day"
                  if prof.monthly_cost is not None else ""))
    if prof.failure_modes:
        out.append("  Seen in earlier runs: " + ", ".join(
            f"{n} {k}" for k, n in sorted(prof.failure_modes.items())))
    out += [f"Warning: {w}" for w in warnings]
    out.append(f"\n{len(elig.eligible)} eligible endpoints, {len(elig.excluded)} excluded.")

    for i, p in enumerate(sel.picks, 1):
        e = p.candidate.endpoint
        hosts = f", {p.other_hosts} other host{'s' if p.other_hosts != 1 else ''}" \
            if p.other_hosts else ""
        out.append(f"\n{i}. {ROLE[p.role]}: {p.model.name} ({p.model.id})")
        out.append(f"   {e.provider} {e.precision or 'unknown precision'}{hosts} · "
                   f"${e.input_per_mtok:g} in / ${e.output_per_mtok:g} out per M tokens · "
                   f"{_money(p.monthly_cost)}/month"
                   + (f", saves {_money(p.monthly_savings)}"
                      if p.monthly_savings is not None else ""))
        out.append(f"   Hypothesis: {p.hypothesis}")
        out += [f"   Why: {r}" for r in p.reasons]
        out.append("   Evidence: " + ("; ".join(f"[{x.tier}] {x.label}" for x in p.evidence)
                                      or "none"))
        if p.risks:
            out.append("   Risks: " + "; ".join(p.risks))
        out.append("   Settings: " + "; ".join(p.settings))

    if sel.skipped:
        out.append("\nNot picked again:")
        out += [f"  {s.model_id}: {s.reason}" for s in sel.skipped]
    if sel.shortfall:
        out.append("\nShortfall:")
        out += [f"  {s}" for s in sel.shortfall]

    if elig.excluded:
        out.append("\nExcluded, by the first rule each endpoint failed:")
        for rule, n in elig.by_rule().items():
            examples = [x for x in elig.excluded if x.rule == rule][:EXAMPLES_PER_RULE]
            out.append(f"  {rule} ({n}): " + "; ".join(
                f"{x.model_id} @ {x.tag}: {x.reason}" for x in examples))
    out.append(f"\nTo add these as pinned deployments: observatory candidates --workload "
               f"{prof.workload_id} --add")
    return "\n".join(out) + "\n"
