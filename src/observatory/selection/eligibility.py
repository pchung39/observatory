"""Which endpoints may be candidates, and why each of the others may not.

Rules run in a fixed order; an excluded endpoint is reported with the first rule it fails,
as a sentence a developer can act on.
"""

from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta

from observatory.catalog.merge import Resolved
from observatory.contracts.catalog import CatalogModel, Endpoint, LicenseRule, LicensesFile
from observatory.contracts.workload import Constraints
from observatory.selection.profile import Profile

REASONING_MIN_CAP = 2048  # below this, mandatory hidden reasoning can exhaust the output cap
EXPIRY_NOTICE = timedelta(days=30)


@dataclass(frozen=True)
class Candidate:
    model: CatalogModel
    endpoint: Endpoint
    license_rule: LicenseRule | None
    call_cost: float  # a typical call at this endpoint's prices


@dataclass(frozen=True)
class Exclusion:
    model_id: str
    variant: str | None
    tag: str
    rule: str
    reason: str


@dataclass(frozen=True)
class Eligibility:
    eligible: list[Candidate]
    excluded: list[Exclusion]

    def by_rule(self) -> dict[str, int]:
        return dict(Counter(x.rule for x in self.excluded).most_common())


Check = Callable[[CatalogModel, Endpoint], str | None]


def eligible(resolved: Resolved, prof: Profile, c: Constraints, licenses: LicensesFile,
             *, now: datetime) -> Eligibility:
    models = {m.id: m for m in resolved.catalog.models}
    current = prof.incumbent_cost_per_call

    def variant(m: CatalogModel, e: Endpoint) -> str | None:
        if e.variant and e.variant not in c.variants:
            return f"the :{e.variant} route is not for live traffic (allow it in variants)"
        return None

    def service_tier(m: CatalogModel, e: Endpoint) -> str | None:
        tier = e.service_tier or "standard"
        if tier not in c.service_tiers:
            return f"service tier '{tier}' is not allowed (allowed: {', '.join(c.service_tiers)})"
        return None

    def provider(m: CatalogModel, e: Endpoint) -> str | None:
        if e.provider in c.exclude_providers:
            return f"host {e.provider} is excluded by your constraints"
        if c.providers is not None and e.provider not in c.providers:
            return f"host {e.provider} is not in your allowed hosts"
        return None

    def status(m: CatalogModel, e: Endpoint) -> str | None:
        return f"host {e.provider} reported this endpoint down" if e.status_ok is False else None

    def uptime(m: CatalogModel, e: Endpoint) -> str | None:
        if e.uptime_1d is not None and e.uptime_1d < c.min_uptime:
            return f"uptime {e.uptime_1d:.1f}% over the last day < {c.min_uptime:g}%"
        return None

    def license_(m: CatalogModel, e: Endpoint) -> str | None:
        if c.licenses is not None:
            ok = m.license is not None and m.license.lower() in {x.lower() for x in c.licenses}
            return None if ok else f"license {m.license or 'unknown'} is not in your allow list"
        if not c.commercial_use:
            return None
        if m.license is None:
            return "license not published; verify it and add an override"
        rule = licenses.lookup(m.license)
        if rule is None:
            return (f"license '{m.license}' is not classified: add it to the licenses table "
                    "or to constraints.licenses")
        if rule.commercial == "not_allowed":
            return f"license {m.license} does not allow commercial use"
        if rule.commercial == "restricted" and not c.allow_restricted_licenses:
            return f"license {m.license} restricts commercial use ({rule.note or 'see terms'})"
        return None

    def gated(m: CatalogModel, e: Endpoint) -> str | None:
        return "weights are gated" if m.gated and not c.allow_gated else None

    def expiring(m: CatalogModel, e: Endpoint) -> str | None:
        if m.expires and m.expires <= (now + EXPIRY_NOTICE).date():
            return f"the model is retired on {m.expires.isoformat()}"
        return None

    def precision(m: CatalogModel, e: Endpoint) -> str | None:
        if not e.precision or e.precision == "unknown":
            if "unknown" in c.precisions:
                return None
            return "precision not published by the host (allow 'unknown' to include it)"
        if e.precision not in c.precisions:
            return f"precision {e.precision} is below what you allow ({', '.join(c.precisions)})"
        return None

    def structured(m: CatalogModel, e: Endpoint) -> str | None:
        if prof.needs_schema and not e.structured_outputs:
            return "no schema-enforced JSON (structured outputs); your cases check a JSON schema"
        if prof.needs_json and not (e.structured_outputs or e.response_format):
            return "no JSON output mode"
        return None

    def tools(m: CatalogModel, e: Endpoint) -> str | None:
        if prof.needs_tools and not e.tools:
            return "no tool calling; the workload uses tools"
        if prof.needs_one_call and e.one_call is False:
            return "cannot be limited to one tool call at a time, as your app asks"
        return None

    def context(m: CatalogModel, e: Endpoint) -> str | None:
        ctx = e.context or m.context
        need = prof.context_needed
        if ctx is None:
            return "context length not published"
        if ctx < need:
            return (f"context {ctx:,} tokens < {need:,} the workload needs "
                    f"(longest input × 1.25 + output cap)")
        return None

    def max_output(m: CatalogModel, e: Endpoint) -> str | None:
        if e.max_output is not None and e.max_output < prof.output_cap:
            return f"max output {e.max_output:,} tokens < your output cap {prof.output_cap:,}"
        return None

    def reasoning(m: CatalogModel, e: Endpoint) -> str | None:
        if m.reasoning == "mandatory" and not c.allow_mandatory_reasoning \
                and prof.output_cap < REASONING_MIN_CAP:
            return (f"reasoning cannot be turned off; hidden reasoning tokens would use up the "
                    f"{prof.output_cap}-token output cap")
        return None

    def price(m: CatalogModel, e: Endpoint) -> str | None:
        if e.input_per_mtok is None or e.output_per_mtok is None:
            return "no price: the budget could not be enforced"
        return None

    def price_ceiling(m: CatalogModel, e: Endpoint) -> str | None:
        assert e.input_per_mtok is not None and e.output_per_mtok is not None
        if c.max_output_per_mtok is not None and e.output_per_mtok > c.max_output_per_mtok:
            return (f"output price ${e.output_per_mtok:g}/M tokens > your ceiling "
                    f"${c.max_output_per_mtok:g}/M")
        if c.max_input_per_mtok is not None and e.input_per_mtok > c.max_input_per_mtok:
            return (f"input price ${e.input_per_mtok:g}/M tokens > your ceiling "
                    f"${c.max_input_per_mtok:g}/M")
        return None

    def cost_vs_current(m: CatalogModel, e: Endpoint) -> str | None:
        assert e.input_per_mtok is not None and e.output_per_mtok is not None
        if current is None:
            return None
        cost = prof.call_cost(e.input_per_mtok, e.output_per_mtok)
        if cost >= current:
            return f"a typical call costs ${cost:.5f}, not less than the current ${current:.5f}"
        return None

    def region(m: CatalogModel, e: Endpoint) -> str | None:
        if c.regions is None:
            return None
        if e.region is None:
            return "region not published; your constraints require one of " + ", ".join(c.regions)
        return None if e.region in c.regions else f"region {e.region} is not allowed"

    rules: list[tuple[str, Check]] = [
        ("variant", variant), ("service_tier", service_tier), ("provider", provider),
        ("status", status), ("uptime", uptime), ("license", license_), ("gated", gated),
        ("expiring", expiring), ("region", region), ("precision", precision),
        ("structured_outputs", structured), ("tools", tools), ("context", context),
        ("max_output", max_output), ("reasoning", reasoning), ("price", price),
        ("price_ceiling", price_ceiling), ("cost_vs_current", cost_vs_current),
    ]
    ok: list[Candidate] = []
    excluded: list[Exclusion] = []
    for e in resolved.catalog.endpoints:
        m = models[e.model_id]
        failed = next(((name, why) for name, check in rules if (why := check(m, e))), None)
        if failed:
            excluded.append(Exclusion(e.model_id, e.variant, e.tag, failed[0], failed[1]))
            continue
        assert e.input_per_mtok is not None and e.output_per_mtok is not None
        rule = licenses.lookup(m.license) if m.license else None
        ok.append(Candidate(m, e, rule, prof.call_cost(e.input_per_mtok, e.output_per_mtok)))
    return Eligibility(ok, excluded)
