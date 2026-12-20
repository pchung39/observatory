"""The terminal report for one run: screen, paired results, failures, next tests.

Everything here is derived from stored trials by fixed rules, so the same run
always produces the same text.
"""

import statistics
from collections import Counter
from dataclasses import dataclass
from typing import Any, Literal

from observatory.contracts import Case, FieldEquals, Project, Trial
from observatory.decisions.paired import Paired, compare
from observatory.grading import Grade, grade
from observatory.runner.run import latest_attempts
from observatory.runner.store import Store

INCOMPLETE_ERROR_SHARE = 0.10  # more errored attempts than this: too few results to judge

Status = Literal["baseline", "rule_out", "incomplete", "retest", "advance"]

# Fixed mapping from a candidate's most common failure category to the next test.
NEXT_TEST: dict[str, tuple[str, str]] = {
    "wrong_environment": (
        "distractor",
        "replace the lookalike records with unrelated ones, holding length, position and "
        "question fixed. If accuracy recovers, the lookalikes cause the errors."),
    "wrong_service": (
        "distractor",
        "replace records from other services with unrelated ones, holding length and "
        "position fixed. If accuracy recovers, similar records cause the errors."),
    "bad_format": (
        "schema_mode",
        "compare prompt-only JSON with native schema enforcement. If the format failures "
        "disappear, the model knows the answer and only the output contract fails."),
    "missing_id": (
        "input_integrity",
        "check that the right record reached the model and was not truncated."),
    "wrong_value": (
        "input_integrity",
        "check that the right record reached the model and was not truncated."),
    "answered_ambiguous": (
        "prompt_review",
        "the model answers questions it should decline. Check how the prompt states "
        "the rule for ambiguous questions before testing further."),
}
RERUN = ("rerun", "rerun the errored cases. If errors persist, try another provider route.")


@dataclass(frozen=True)
class ScreenRow:
    deployment_id: str
    status: Status
    cases: int
    passed: int
    graded: int  # cases with an answer to grade
    errors: int
    p50_first_content_ms: float | None
    p50_total_ms: float | None
    cost_per_case: float | None
    cost_per_pass: float | None


@dataclass(frozen=True)
class RunView:
    project: Project
    run_id: str
    workload_id: str
    cases: dict[str, Case]
    trials: dict[str, list[Trial]]  # by deployment: the latest finished attempt per case
    grades: dict[str, list[Grade]]  # by deployment
    uncertain: int  # calls sent with no recorded result


def _load(project: Project, run_id: str) -> RunView:
    store = Store(project.root / "runs" / "observatory.db")
    try:
        run = store.get_run(run_id)
        trials = store.trials(run_id)
    finally:
        store.close()
    cases = {c.id: c for c in project.cases[run.workload_id].cases}
    by_dep: dict[str, list[Trial]] = {d: [] for d in run.deployment_ids}
    uncertain = 0
    for t in latest_attempts(trials).values():  # grade only each key's latest attempt
        if t.status == "sent":
            uncertain += 1
            continue
        by_dep[t.deployment_id].append(t)
    grades = {d: [grade(cases[t.case_id], t) for t in ts] for d, ts in by_dep.items()}
    return RunView(project, run_id, run.workload_id, cases, by_dep, grades, uncertain)


def _median(values: list[float | None]) -> float | None:
    present = [v for v in values if v is not None]
    return statistics.median(present) if present else None


def _row(view: RunView, dep_id: str) -> ScreenRow:
    trials, grades = view.trials[dep_id], view.grades[dep_id]
    errors = sum(g.outcome == "error" for g in grades)
    passed = sum(g.outcome == "pass" for g in grades)
    costs = [t.cost_usd for t in trials if t.cost_usd is not None]
    total_cost = sum(costs) if costs else None
    if dep_id == view.project.incumbent.id:
        status: Status = "baseline"
    elif trials and errors / len(trials) > INCOMPLETE_ERROR_SHARE:
        status = "incomplete"
    else:
        status = "advance"
    return ScreenRow(
        deployment_id=dep_id, status=status, cases=len(trials), passed=passed,
        graded=len(trials) - errors, errors=errors,
        p50_first_content_ms=_median([t.first_content_ms for t in trials]),
        p50_total_ms=_median([t.total_ms for t in trials]),
        cost_per_case=total_cost / len(costs) if costs and total_cost is not None else None,
        cost_per_pass=total_cost / passed if total_cost is not None and passed else None,
    )


def screen(project: Project, run_id: str) -> dict[str, ScreenRow]:
    view = _load(project, run_id)
    return {d: _row(view, d) for d in view.trials}


def _paired(view: RunView, dep_id: str) -> Paired:
    inc = view.project.incumbent.id
    w = view.project.workload(view.workload_id)
    critical_cases = {c.id for c in view.cases.values() if c.critical}
    return compare(view.grades[inc], view.grades[dep_id], critical_cases=critical_cases,
                   critical_errors=set(w.critical_errors))


def _v(value: Any) -> str:
    return "null" if value is None else repr(value)


def _fail_line(case: Case, g: Grade, trial: Trial) -> str:
    if g.outcome == "error":
        return f"{case.id}: {g.detail}"
    failed = next(r for r in g.checks if r.status in ("fail", "unknown"))
    check = case.expect[failed.index]
    if isinstance(check, FieldEquals) and isinstance(g.answer, dict):
        got = g.answer.get(check.field)
        return f"{case.id}: answered {_v(got)}, expected {_v(check.value)}"
    if g.category == "bad_format" and "expected value appears" in g.detail:
        excerpt = (trial.output_text or "")[:60]
        return f"{case.id}: right value in the wrong format: {excerpt!r}"
    return f"{case.id}: {g.detail}"


def _ms(v: float | None) -> str:
    return "—" if v is None else f"{v:,.0f} ms"


def _usd(v: float | None) -> str:
    return "unpriced" if v is None else f"${v:.5f}"


def build_report(project: Project, run_id: str) -> str:
    view = _load(project, run_id)
    store = Store(project.root / "runs" / "observatory.db")
    try:
        run = store.get_run(run_id)
    finally:
        store.close()
    rows = {d: _row(view, d) for d in view.trials}
    offline = all(d.provider == "offline" for d in project.deployments
                  if d.id in run.deployment_ids)
    out: list[str] = []
    add = out.append

    add(f"Observatory · {run.workload_id} · run {run.id}")
    add(f"{run.split} split · {len(run.case_ids)} confirmed cases"
        + (f" · {run.skipped_unconfirmed} unconfirmed skipped" if run.skipped_unconfirmed else ""))
    if offline:
        add("Offline example: answers and timings are scripted, not measured.")
    planned = len(run.case_ids) * len(run.deployment_ids) * run.repeats
    sent = len({(t.case_id, t.deployment_id, t.repetition)
                for ts in view.trials.values() for t in ts})
    if run.status == "paused_budget":
        budget = run.budget_usd or 0.0
        add(f"Paused: the budget (${budget:.4f}) could not cover the next call. "
            f"{sent} of {planned} requests sent.")
    if run.status == "interrupted":
        add(f"Interrupted: {sent} of {planned} requests sent. "
            f"Continue with: observatory resume {run.id}")
    if view.uncertain:
        n = view.uncertain
        add(f"Uncertain: {n} call{' was' if n == 1 else 's were'} sent but "
            f"{'has' if n == 1 else 'have'} no recorded result; "
            f"{'it' if n == 1 else 'they'} may have been billed. "
            "Resume with --retry-uncertain to send again.")
    add("")

    add("Screen")
    add(f"  {'deployment':<12} {'status':<11} {'passed':>7} {'errors':>7} "
        f"{'p50 first text':>15} {'p50 total':>10} {'cost/case':>10} {'cost/pass':>10}")
    for r in rows.values():
        add(f"  {r.deployment_id:<12} {r.status:<11} {f'{r.passed}/{r.cases}':>7} {r.errors:>7} "
            f"{_ms(r.p50_first_content_ms):>15} {_ms(r.p50_total_ms):>10} "
            f"{_usd(r.cost_per_case):>10} {_usd(r.cost_per_pass):>10}")
    add("")

    candidates = [d for d in view.trials if d != project.incumbent.id]
    has_incumbent = project.incumbent.id in view.trials
    pairs = {d: _paired(view, d) for d in candidates} if has_incumbent else {}
    add("Paired with the incumbent (same cases)")
    if not has_incumbent:
        add(f"  The incumbent ({project.incumbent.id}) was not in this run: nothing to pair with.")
    for d, p in pairs.items():
        net = f"{p.net:+d}" if p.net else "0"
        add(f"  {d} vs {p.incumbent_id}: fixed {p.fixed} · broken {p.broken} · net {net}"
            f" · {p.comparable} comparable · {p.incomplete} incomplete")
        if p.critical_failures:
            add(f"    critical: {', '.join(p.critical_failures)}")
    add("")

    add("What went wrong")
    for d in view.trials:
        trials = {t.case_id: t for t in view.trials[d]}
        failing = [g for g in view.grades[d] if g.outcome != "pass"]
        if not view.trials[d]:
            add(f"  {d}: no results")
            continue
        if not failing:
            add(f"  {d}: every case passed")
            continue
        add(f"  {d}")
        counts = Counter(g.category for g in failing)
        for category, n in sorted(counts.items(), key=lambda kv: (-kv[1], kv[0] or "")):
            suffix = " (not graded)" if category == "infrastructure_failure" else ""
            add(f"    {category} ×{n}{suffix}")
            for g in failing:
                if g.category == category:
                    add(f"      {_fail_line(view.cases[g.case_id], g, trials[g.case_id])}")
    add("")

    add("Next tests")
    for d in candidates:
        if not view.trials[d]:
            add(f"  {d}: no results yet")
            continue
        cats = Counter(g.category for g in view.grades[d] if g.outcome == "fail")
        steps: list[tuple[str, str]] = []
        if cats:
            top = sorted(cats.items(), key=lambda kv: (-kv[1], kv[0] or ""))[0][0]
            steps.append(NEXT_TEST.get(top or "", ("review", "inspect the failing cases.")))
        if rows[d].errors:
            steps.append(RERUN)
        if not steps:
            later = "; run the holdout before trusting that" if run.split == "dev" else ""
            add(f"  {d}: no failures on these {len(run.case_ids)} cases{later}.")
        for name, why in steps:
            add(f"  {d}: {name}: {why}")
    add("")

    add("Evidence limits")
    if run.split != "holdout":
        add(f"  This is the {run.split} split: use it to rank and investigate, not to decide.")
        add("  A switch needs a frozen finalist run against the incumbent on the holdout.")
    else:
        add("  Holdout results support a decision only for a finalist frozen before this run,")
        add("  judged against quality and latency limits agreed in advance.")
    add(f"  {len(run.case_ids)} cases cannot bound a quality difference; treat counts as signals.")
    return "\n".join(out) + "\n"
