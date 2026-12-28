"""What a workload needs, measured from its confirmed dev cases and earlier runs. Holdout cases
are counted but never read: anything learned from them would shape the picks they later check.

Token counts are estimates (characters ÷ 4) and are labelled so wherever they are shown.
"""

import json
import math
import statistics
from collections import Counter
from dataclasses import dataclass, field

from observatory.contracts import JsonSchemaCheck, Project, Run
from observatory.report.terminal import build, cell_kind
from observatory.runner.render import messages_for
from observatory.runner.store import Store
from observatory.selection.history import why_not

DEFAULT_OUTPUT_CAP = 512
TYPICAL_OUTPUT = DEFAULT_OUTPUT_CAP // 2  # guessed length of an answer nobody has measured yet
CONTEXT_MARGIN = 1.25  # room above the longest input


@dataclass(frozen=True)
class Finding:
    """What one candidate model did in the latest run that included it."""

    model: str
    deployment_id: str
    run_id: str
    split: str
    cases: int
    passed: int
    errors: int
    categories: dict[str, int]  # failure category → count
    format_only: int = 0  # right value in the wrong format
    current_passed: int | None = None  # the current model's passes in the same run
    critical_failures: list[str] = field(default_factory=list)  # as the Assessment names them


@dataclass(frozen=True)
class Profile:
    workload_id: str
    task_type: str
    confirmed_cases: int
    dev_cases: int
    holdout_cases: int
    input_tokens_p95: int  # estimated
    input_tokens_max: int  # estimated
    output_cap: int
    needs_json: bool
    needs_schema: bool
    needs_tools: bool
    min_context: int | None
    calls_per_day: int | None
    incumbent_id: str
    incumbent_model: str
    incumbent_cost_per_call: float | None
    incumbent_cost_source: str | None  # "measured" (from runs) or "estimated" (from price)
    critical_errors: list[str]
    findings: list[Finding] = field(default_factory=list)
    input_tokens_mean: int = 0  # estimated
    history: str | None = None  # why the last run's results are not used, when they are not
    needs_one_call: bool = False  # the app allows only one tool call at a time
    output_tokens_typical: int = 0  # measured from the current model's answers, when known

    def call_cost(self, input_per_mtok: float, output_per_mtok: float) -> float:
        """What one typical call would cost at these prices."""
        tokens_in = self.input_tokens_mean or self.input_tokens_p95
        return (tokens_in * input_per_mtok + self.typical_output * output_per_mtok) / 1e6

    @property
    def typical_output(self) -> int:
        """Tokens in a usual answer: measured when known, else a guess."""
        return self.output_tokens_typical or min(self.output_cap // 2, TYPICAL_OUTPUT)

    @property
    def context_needed(self) -> int:
        need = math.ceil(self.input_tokens_max * CONTEXT_MARGIN) + self.output_cap
        return max(need, self.min_context or 0)

    @property
    def monthly_cost(self) -> float | None:
        if self.incumbent_cost_per_call is None or not self.calls_per_day:
            return None
        return self.incumbent_cost_per_call * self.calls_per_day * 30

    @property
    def failure_modes(self) -> dict[str, int]:
        total: Counter[str] = Counter()
        for f in self.findings:
            total.update(f.categories)
        return dict(total)

    @property
    def screened_models(self) -> set[str]:
        return {f.model for f in self.findings}


def _p95(values: list[int]) -> int:
    if len(values) < 2:
        return values[0] if values else 0
    return math.ceil(statistics.quantiles(values, n=20, method="inclusive")[-1])


def _findings(project: Project, run: Run) -> dict[str, Finding]:
    """What each open model did in a run, by model, on the tests that run used."""
    rep = build(project, run.id)
    deployments = {d.id: d for d in rep.project.deployments}
    current = rep.view.results.get(rep.incumbent)
    out = {}
    for dep_id, results in rep.view.results.items():
        if dep_id == rep.incumbent:
            continue
        kinds = [cell_kind(r) for r in results.values()]
        cats = Counter(r.grade.category for r in results.values()
                       if r.grade.outcome == "fail" and r.grade.category)
        model = deployments[dep_id].model
        pair = rep.pairs.get(dep_id)
        out[model] = Finding(
            model=model, deployment_id=dep_id, run_id=run.id, split=run.split,
            cases=len(results), passed=kinds.count("pass"), errors=kinds.count("error"),
            categories=dict(cats), format_only=kinds.count("format"),
            # on the same tests: a model that went out in the tryout did not take them all
            current_passed=sum(cell_kind(r) == "pass" for i, r in current.items() if i in results)
            if current else None,
            critical_failures=list(pair.critical_failures) if pair else [])
    return out


def profile(project: Project, workload_id: str, output_cap: int | None = None) -> Profile:
    """`output_cap` is the limit the next run will use. Without it, the last run's stands."""
    w = project.workload(workload_id)
    confirmed = [c for c in project.cases[workload_id].cases if c.confirmed]
    cases = [c for c in confirmed if c.split == "dev"]
    tools = len(json.dumps(w.request.tools)) if w.request.tools else 0
    tokens = [(tools + sum(len(m["content"]) for m in messages_for(w, c, project.repo))) // 4
              for c in cases]
    inc = project.incumbent
    findings_by_model: dict[str, Finding] = {}
    inc_costs = inc_out = history = None
    last_cap = DEFAULT_OUTPUT_CAP
    runs: list[Run] = []
    db = project.root / "runs" / "observatory.db"
    if db.exists():
        store = Store(db)
        try:
            runs = [r for r in store.list_runs()
                    if r.workload_id == workload_id and r.kind == "screen"
                    and r.split == "dev"]  # holdout results must not shape the picks
            spent = {r.id: store.trials(r.id) for r in runs}
        finally:
            store.close()
    for run in runs:  # oldest first, so the latest run per model wins
        last_cap = run.max_output_tokens or last_cap
        # What the current model costs stays worth knowing when the tests change.
        then = next((d for d in run.deployments if d.role == "incumbent"), inc)
        if then.model == inc.model:
            mine = [t for t in spent[run.id] if t.deployment_id == then.id]
            if costs := [t.cost_usd for t in mine if t.cost_usd is not None]:
                inc_costs = statistics.fmean(costs)
            if outs := [t.output_tokens for t in mine if t.output_tokens is not None]:
                inc_out = statistics.fmean(outs)
        history = why_not(project, run, output_cap)
        if history is None:
            findings_by_model |= _findings(project, run)

    output_cap = output_cap or last_cap
    if inc_costs is not None:
        cost, source = inc_costs, "measured"
    elif inc.price is not None and tokens:
        mean_in = statistics.fmean(tokens)
        cost = (mean_in * inc.price.input_per_mtok
                + min(output_cap / 2, TYPICAL_OUTPUT) * inc.price.output_per_mtok) / 1e6
        source = "estimated"
    else:
        cost, source = None, None

    return Profile(
        workload_id=workload_id, task_type=w.task_type,
        confirmed_cases=len(confirmed), dev_cases=len(cases),
        holdout_cases=sum(c.split == "holdout" for c in confirmed),
        input_tokens_p95=_p95(tokens), input_tokens_max=max(tokens, default=0),
        output_cap=output_cap,
        needs_json=w.required.json_output or any(
            isinstance(x, JsonSchemaCheck) or x.type == "json_object"
            for c in cases for x in c.expect),
        needs_schema=any(isinstance(x, JsonSchemaCheck) for c in cases for x in c.expect),
        needs_tools=w.required.tools,
        history=history,
        needs_one_call=w.request.settings.get("parallel_tool_calls") is False,
        min_context=w.required.min_context,
        calls_per_day=w.traffic.calls_per_day if w.traffic else None,
        incumbent_id=inc.id, incumbent_model=inc.model,
        incumbent_cost_per_call=cost, incumbent_cost_source=source,
        critical_errors=list(w.critical_errors),
        findings=sorted(findings_by_model.values(), key=lambda f: f.model),
        input_tokens_mean=round(statistics.fmean(tokens)) if tokens else 0,
        output_tokens_typical=round(inc_out) if inc_out is not None else 0,
    )
