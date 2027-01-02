"""The terminal report for one run: screen, paired results, failures, next tests.

Everything here is derived from stored trials by fixed rules, so the same run
always produces the same text.
"""

import statistics
from collections import Counter
from dataclasses import dataclass, replace
from typing import Any, Literal

from observatory.contracts import Case, CaseFile, Deployment, FieldEquals, Project, Run, Trial
from observatory.decisions.paired import Paired, compare
from observatory.grading import Grade, grade
from observatory.plan import PlanError, load_plan, settings_hash
from observatory.runner.run import latest_attempts
from observatory.runner.store import Store
from observatory.selection.tryout import Decision, Out, decide

INCOMPLETE_ERROR_SHARE = 0.10  # more errored attempts than this: too few results to judge

Status = Literal["baseline", "rule_out", "incomplete", "retest", "investigate"]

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
class CaseResult:
    """One case on one deployment, across its repeats."""

    grade: Grade  # the case's verdict: pass only if every repeat passed
    trial: Trial  # the trial behind that verdict
    passes: int
    graded: int  # repeats with an answer to grade
    reps: int

    @property
    def unstable(self) -> bool:
        return 0 < self.passes < self.graded


@dataclass(frozen=True)
class RunView:
    project: Project
    run_id: str
    workload_id: str
    cases: dict[str, Case]
    trials: dict[str, list[Trial]]  # by deployment: each key's latest finished attempt
    results: dict[str, dict[str, CaseResult]]  # by deployment, then case
    uncertain: int  # calls sent with no recorded result
    run_case_ids: list[str]  # the run's cases, in order
    kept_tests: bool = True  # False: an older run, graded against today's tests
    lost_tests: int = 0  # tests an older run used that are no longer in the project
    tryout: tuple[str, ...] = ()  # the tests every model took first
    finalists: tuple[str, ...] | None = None  # who went on, best first; None: no tryout, or not yet
    sizes: tuple[str, ...] = ()  # added later by the size check, so never in the tryout

    def went_out(self, dep_id: str) -> bool:
        """It took the tryout and no more."""
        return self.finalists is not None and dep_id not in (
            *self.finalists, self.project.incumbent.id)

    @property
    def grades(self) -> dict[str, list[Grade]]:
        """One verdict per case, by deployment."""
        return {d: [r.grade for r in rs.values()] for d, rs in self.results.items()}


def _case_result(pairs: list[tuple[Trial, Grade]]) -> CaseResult:
    """Pass only if every repeat passed; a failure wins over an error; errors stay errors."""
    graded = [(t, g) for t, g in pairs if g.outcome != "error"]
    passes = sum(g.outcome == "pass" for _, g in graded)
    failing = [(t, g) for t, g in graded if g.outcome == "fail"]
    errored = [(t, g) for t, g in pairs if g.outcome == "error"]
    if failing:
        t, g = failing[0]
    elif errored:
        t, g = errored[0]
    else:
        t, g = graded[0]
    return CaseResult(g, t, passes, len(graded), len(pairs))


def as_run(project: Project, run: Run) -> Project:
    """The project with the models, tests and request this run used, not the ones it has today."""
    tested = list(run.deployments) or _from_plan(project, run)
    if not any(d.role == "incumbent" for d in tested):
        tested.insert(0, project.incumbent)
    if run.workload is None:
        return replace(project, deployments=tested)
    return replace(
        project, deployments=tested,
        workloads=[run.workload, *(w for w in project.workloads if w.id != run.workload_id)],
        # not validated again: a kept test may name a control that this run left out
        cases=project.cases | {run.workload_id: CaseFile.model_construct(
            version=1, workload=run.workload_id, cases=run.cases)})


def _from_plan(project: Project, run: Run) -> list[Deployment]:
    """Models for a run saved before runs kept them. Its plan has each one's id and model, and a
    fingerprint that says whether today's entry is still the same one."""
    today = {d.id: d for d in project.deployments}
    try:
        planned = {p.id: p for p in
                   load_plan(project.root / "plans" / f"{run.plan_id}.yaml").deployments}
    except PlanError:
        planned = {}
    out = []
    for i in run.deployment_ids:
        d, p = today.get(i), planned.get(i)
        if d is not None and (p is None or settings_hash(d) == p.settings_hash
                              or d.model == p.model):
            out.append(d)
        elif p is not None:  # the rest of its settings are lost: leave them empty
            out.append(Deployment.model_construct(
                id=i, provider=p.provider, model=p.model,
                role="incumbent" if i == project.incumbent.id else "candidate"))
    return out


def _load(project: Project, run_id: str) -> RunView:
    store = Store(project.root / "runs" / "observatory.db")
    try:
        run = store.get_run(run_id)
        trials = store.trials(run_id)
    finally:
        store.close()
    project = as_run(project, run)
    cases = {c.id: c for c in project.cases[run.workload_id].cases}
    workload = project.workload(run.workload_id)
    parsing, tools = workload.parsing, workload.request.tools
    case_ids = [c for c in run.case_ids if c in cases]
    by_dep: dict[str, list[Trial]] = {d: [] for d in run.deployment_ids}
    uncertain = 0
    for t in latest_attempts(trials).values():  # grade only each key's latest attempt
        if t.case_id not in cases:
            continue  # an older run whose test was deleted; counted in lost_tests
        if t.status == "sent":
            uncertain += 1
            continue
        by_dep[t.deployment_id].append(t)
    results: dict[str, dict[str, CaseResult]] = {}
    for d, ts in by_dep.items():
        per_case: dict[str, list[tuple[Trial, Grade]]] = {}
        for t in sorted(ts, key=lambda t: t.repetition):
            per_case.setdefault(t.case_id, []).append(
                (t, grade(cases[t.case_id], t, parsing, tools)))
        results[d] = {cid: _case_result(per_case[cid]) for cid in case_ids if cid in per_case}
    return RunView(project, run_id, run.workload_id, cases, by_dep, results, uncertain,
                   case_ids, run.workload is not None, len(run.case_ids) - len(case_ids),
                   tuple(run.tryout), None if run.finalists is None else tuple(run.finalists),
                   tuple(run.sizes))


def tryout_of(project: Project, run_id: str) -> Decision:
    """Who goes on from a run's tryout, and why the others do not, from its graded answers."""
    view = _load(project, run_id)
    w = view.project.workload(view.workload_id)
    took = {d: r for d, r in view.results.items() if d not in view.sizes}
    return decide([view.cases[c] for c in view.tryout], set(w.critical_errors), took,
                  view.project.incumbent.id, w.priority,
                  {d.id: d.public_score for d in view.project.deployments
                   if d.public_score is not None})


LEFT_OUT = Out("You left it out of the final")


def why_out(project: Project, run_id: str) -> dict[str, Out]:
    """Every open model that took the tryout and no more, and why: by the rules, or because the
    user left it out. While a run waits for its finalists, only the rules have spoken."""
    view, by_rule = _load(project, run_id), tryout_of(project, run_id)
    on = by_rule.finalists if view.finalists is None else view.finalists
    return {d: by_rule.out.get(d, LEFT_OUT) for d in view.trials
            if d not in (*on, *view.sizes) and d != view.project.incumbent.id}


def _median(values: list[float | None]) -> float | None:
    present = [v for v in values if v is not None]
    return statistics.median(present) if present else None


def _row(view: RunView, dep_id: str, ruled_out: bool = False) -> ScreenRow:
    trials, results = view.trials[dep_id], view.results[dep_id]
    errors = sum(t.status == "error" for t in trials)
    passed = sum(r.grade.outcome == "pass" for r in results.values())
    costs = [t.cost_usd for t in trials if t.cost_usd is not None]
    total_cost = sum(costs) if costs else None
    if dep_id == view.project.incumbent.id:
        status: Status = "baseline"
    elif ruled_out:
        status = "rule_out"
    elif trials and errors / len(trials) > INCOMPLETE_ERROR_SHARE:
        status = "incomplete"
    elif any(r.unstable for r in results.values()):
        status = "retest"
    else:
        status = "investigate"
    return ScreenRow(
        deployment_id=dep_id, status=status, cases=len(results), passed=passed,
        graded=sum(r.grade.outcome != "error" for r in results.values()), errors=errors,
        p50_first_content_ms=_median([t.first_content_ms for t in trials]),
        p50_total_ms=_median([t.total_ms for t in trials]),
        cost_per_case=total_cost / len(costs) if costs and total_cost is not None else None,
        cost_per_pass=total_cost / passed if total_cost is not None and passed else None,
    )


def screen(project: Project, run_id: str) -> dict[str, ScreenRow]:
    view = _load(project, run_id)
    out: dict[str, list[str]] = {}
    return {d: _row(view, d, d in out) for d in view.trials}


def _paired(view: RunView, dep_id: str) -> Paired:
    inc = view.project.incumbent.id
    w = view.project.workload(view.workload_id)
    critical_cases = {c.id for c in view.cases.values() if c.critical}
    theirs = view.grades[inc]
    if view.went_out(dep_id):  # compared on the tests both took
        theirs = [g for g in theirs if g.case_id in view.results[dep_id]]
    return compare(theirs, view.grades[dep_id], critical_cases=critical_cases,
                   critical_errors=set(w.critical_errors))


load_view = _load  # public names for decisions.measures
paired_for = _paired


def _v(value: Any) -> str:
    return "null" if value is None else repr(value)


def _fail_line(case: Case, r: CaseResult) -> str:
    g, trial = r.grade, r.trial
    note = f" (passed {r.passes}/{r.reps})" if r.reps > 1 else ""
    if g.outcome == "error":
        tries = f" ({trial.attempt} attempts)" if trial.attempt > 1 else ""
        return f"{case.id}: {g.detail}{tries}{note}"
    failed = next(x for x in g.checks if x.status in ("fail", "unknown"))
    check = case.expect[failed.index] if failed.index >= 0 else None
    if isinstance(check, FieldEquals) and isinstance(g.answer, dict):
        got = g.answer.get(check.field)
        return f"{case.id}: answered {_v(got)}, expected {_v(check.value)}{note}"
    if g.category == "bad_format" and "expected value appears" in g.detail:
        excerpt = (trial.output_text or "")[:60]
        return f"{case.id}: right value in the wrong format: {excerpt!r}{note}"
    if g.category == "bad_format" and isinstance(g.embedded, dict):
        check = next((c for c in case.expect if isinstance(c, FieldEquals)), None)
        if check is not None and check.field in g.embedded:
            return (f"{case.id}: wrong format, and answered {_v(g.embedded[check.field])}, "
                    f"expected {_v(check.value)}{note}")
    return f"{case.id}: {g.detail}{note}"


def _ms(v: float | None) -> str:
    return "—" if v is None else f"{v:,.0f} ms"


def _usd(v: float | None) -> str:
    return "unpriced" if v is None else f"${v:.5f}"


def _status_label(status: str) -> str:
    return "current" if status == "baseline" else status


def _screen_lines(rows: list[ScreenRow]) -> list[str]:
    """The screen table: a header line, then one line per deployment."""
    w = max([12, *(len(r.deployment_id) for r in rows)])
    lines = [f"  {'model':<{w}}  {'status':<11} {'passed':>7} {'errors':>7} "
             f"{'p50 first text':>15} {'p50 total':>10} {'cost/case':>10} {'cost/pass':>10}"]
    for r in rows:
        # Priced but nothing passed: there is no cost per pass, but it is not unpriced.
        per_pass = "—" if r.passed == 0 and r.cost_per_case is not None else _usd(
            r.cost_per_pass)
        lines.append(
            f"  {r.deployment_id:<{w}}  {_status_label(r.status):<11} "
            f"{f'{r.passed}/{r.cases}':>7} "
            f"{r.errors:>7} {_ms(r.p50_first_content_ms):>15} {_ms(r.p50_total_ms):>10} "
            f"{_usd(r.cost_per_case):>10} {per_pass:>10}")
    return lines


Kind = Literal["pass", "format", "wrong", "error"]


def cell_kind(r: CaseResult) -> Kind:
    """One symbol's worth of a case result: pass, right value in the wrong format, wrong, or
    no answer."""
    g = r.grade
    if g.outcome == "pass":
        return "pass"
    if g.outcome == "error":
        return "error"
    if g.category == "bad_format" and "expected value appears" in g.detail:
        return "format"
    return "wrong"


def display_names(project: Project, deployment_ids: list[str]) -> dict[str, str]:
    """The names reports show. Two deployments with the same name get their id added."""
    by_id = {d.id: d for d in project.deployments}
    base = {d: by_id[d].display_name if d in by_id else d for d in deployment_ids}
    counts = Counter(base.values())
    return {d: n if counts[n] == 1 else f"{n} ({d})" for d, n in base.items()}


def _plural(n: int, word: str) -> str:
    return f"{n} {word}{'' if n == 1 else 's'}"


@dataclass(frozen=True)
class Report:
    """Everything a report shows, computed once by fixed rules. Views only lay it out."""

    project: Project
    run: Run
    view: RunView
    rows: dict[str, ScreenRow]
    names: dict[str, str]
    offline: bool
    planned: int  # requests the run means to send
    sent: int  # requests with a finished result
    spent_usd: float
    incumbent: str
    candidates: list[str]
    pairs: dict[str, Paired]  # empty when the incumbent was not in the run
    takeaways: dict[str, str]
    next_steps: dict[str, list[tuple[str, str]]]

    @property
    def has_incumbent(self) -> bool:
        return self.incumbent in self.view.trials

    def kinds(self, dep_id: str) -> list[Kind]:
        return [cell_kind(r) for r in self.view.results[dep_id].values()]

    def format_only_fixes(self, dep_id: str) -> int:
        """Fixed cases where the current model had the right value in the wrong format."""
        p = self.pairs.get(dep_id)
        if p is None:
            return 0
        base = self.view.results[self.incumbent]
        return sum(1 for c in p.cases if c.change == "fixed"
                   and c.case_id in base and cell_kind(base[c.case_id]) == "format")

    def format_only(self, dep_id: str) -> int:
        """Broken cases where the candidate had the right value in the wrong format."""
        p = self.pairs.get(dep_id)
        if p is None:
            return 0
        return sum(1 for c in p.cases if c.change == "broken"
                   and cell_kind(self.view.results[dep_id][c.case_id]) == "format")


def _takeaway(view: RunView, row: ScreenRow, pair: Paired | None, split: str, dep: str,
              probe_problems: list[str] | None = None) -> str:
    if not view.trials[dep]:
        return "No results yet."
    if row.status == "rule_out":
        return "Ruled out by its probe: " + "; ".join(probe_problems or ["see the probe run"]) + "."
    if row.status == "incomplete":
        return "Too many calls failed to judge it. Rerun before reading anything into this."
    if row.status == "retest":
        return "Results changed between repeats. Rerun before trusting them."
    kinds = [cell_kind(r) for r in view.results[dep].values()]
    fmt, wrong, errors = kinds.count("format"), kinds.count("wrong"), kinds.count("error")
    if not fmt and not wrong:
        if errors:
            return f"Passed every case it answered; {_plural(errors, 'call')} got no answer."
        later = " Confirm on the holdout before trusting that." if split == "dev" else ""
        return "Passed every case." + later
    if fmt >= wrong:
        return (f"Knows the answers but breaks the output format "
                f"({_plural(wrong, 'wrong answer')}). Fix the format before judging quality.")
    crit = len(pair.critical_failures + pair.shared_critical) if pair else 0
    return (f"Gives wrong answers on {_plural(wrong, 'case')}"
            + (f", {crit} of them critical" if crit else "")
            + ". Find out why before going further.")


def _next_steps(view: RunView, row: ScreenRow, dep: str) -> list[tuple[str, str]]:
    cats = Counter(g.category for g in view.grades[dep] if g.outcome == "fail")
    steps: list[tuple[str, str]] = []
    if cats:
        top = sorted(cats.items(), key=lambda kv: (-kv[1], kv[0] or ""))[0][0]
        steps.append(NEXT_TEST.get(top or "", ("review", "inspect the failing cases.")))
    if row.errors:
        steps.append(RERUN)
    return steps


def _whole(view: RunView) -> RunView:
    """Without the sizes that have not taken every test yet: half the answers are not a result.
    The size check says which those are."""
    half = {d for d in view.sizes if len(view.results.get(d, {})) < len(view.run_case_ids)}
    return replace(view, trials={d: t for d, t in view.trials.items() if d not in half},
                   results={d: r for d, r in view.results.items() if d not in half})


def build(project: Project, run_id: str) -> Report:
    view = _whole(_load(project, run_id))
    project = view.project
    store = Store(project.root / "runs" / "observatory.db")
    try:
        run = store.get_run(run_id)
        spent = store.spent(run_id)
    finally:
        store.close()
    probe_failures: dict[str, list[str]] = {}
    rows = {d: _row(view, d, d in probe_failures) for d in view.trials}
    offline = all(d.provider == "offline" for d in project.deployments
                  if d.id in run.deployment_ids)
    inc = project.incumbent.id
    candidates = [d for d in view.trials if d != inc]
    pairs = {d: _paired(view, d) for d in candidates} if inc in view.trials else {}
    return Report(
        project=project, run=run, view=view, rows=rows,
        names=display_names(project, list(dict.fromkeys([inc, *view.trials]))),
        offline=offline, planned=len(run.case_ids) * len(run.deployment_ids) * run.repeats,
        sent=len({(t.case_id, t.deployment_id, t.repetition)
                  for ts in view.trials.values() for t in ts}),
        spent_usd=0.0 if offline else spent, incumbent=inc, candidates=candidates, pairs=pairs,
        takeaways={d: _takeaway(view, rows[d], pairs.get(d), run.split, d,
                                probe_failures.get(d)) for d in candidates},
        next_steps={d: _next_steps(view, rows[d], d) for d in candidates})


def notices(rep: Report) -> list[str]:
    """Warnings about the run itself: paused, interrupted, calls with unknown results, and
    calls served by a host other than the one a deployment is pinned to."""
    run, out = rep.run, []
    pinned = {d.id: d.host for d in rep.project.deployments if d.host}
    for dep_id, trials in rep.view.trials.items():
        host = pinned.get(dep_id)
        others = Counter(t.served_provider for t in trials
                         if host and t.served_provider and t.served_provider != host)
        if others:
            n = sum(others.values())
            hosts = ", ".join(h for h, _ in others.most_common())
            out.append(f"{rep.names[dep_id]}: pinned to {host}, but {n} call"
                       f"{'s were' if n != 1 else ' was'} served by {hosts}. "
                       "Results describe those hosts, not the pinned one.")
    if run.status == "paused_budget":
        out.append(f"Paused: the budget (${run.budget_usd or 0.0:.4f}) could not cover the next "
                   f"call. {rep.sent} of {rep.planned} requests sent.")
    if run.status == "interrupted":
        out.append(f"Interrupted: {rep.sent} of {rep.planned} requests sent. "
                   f"Continue with: observatory resume {run.id}")
    if rep.view.uncertain:
        n = rep.view.uncertain
        out.append(f"Uncertain: {n} call{' was' if n == 1 else 's were'} sent but "
                   f"{'has' if n == 1 else 'have'} no recorded result; "
                   f"{'it' if n == 1 else 'they'} may have been billed. "
                   "Resume with --retry-uncertain to send again.")
    return out


def evidence_limits(rep: Report) -> list[str]:
    run = rep.run
    if run.split != "holdout":
        out = [f"This is the {run.split} split: use it to rank and investigate, not to decide.",
               "A switch needs a frozen finalist run against the current model on the holdout."]
    else:
        out = ["Holdout results support a decision only for a finalist frozen before this run,",
               "judged against quality and latency limits agreed in advance."]
    out.append(f"{len(run.case_ids)} cases cannot bound a quality difference; "
               "treat counts as signals.")
    return out


def build_report(project: Project, run_id: str) -> str:
    """The plain view: stable text for agents, files and tests."""
    rep = build(project, run_id)
    run, view, names = rep.run, rep.view, rep.names
    inc_name = names[rep.incumbent]
    out: list[str] = []
    add = out.append

    add(f"Observatory · {run.workload_id} · run {run.id}")
    add(f"{run.split} split · {len(run.case_ids)} confirmed cases"
        + (f" · {run.skipped_unconfirmed} unconfirmed skipped" if run.skipped_unconfirmed else ""))
    add("models: " + ", ".join(names[d] + (" (current)" if d == rep.incumbent else "")
                               for d in view.trials))
    if rep.offline:
        add("Offline example: answers and timings are scripted, not measured.")
    out.extend(notices(rep))
    add("")

    if rep.candidates:
        add("Bottom line")
        for d in rep.candidates:
            add(f"  {names[d]}: {rep.takeaways[d]}")
        add("")

    add("Screen")
    shown = [replace(r, deployment_id=names[d]) for d, r in rep.rows.items()]
    for line in _screen_lines(shown):
        add(line)
    if run.repeats > 1:
        add(f"  {run.repeats} repeats per case; a case passes only if it passed every time.")
    for d, rs in view.results.items():
        unstable = [cid for cid, r in rs.items() if r.unstable]
        if unstable:
            add(f"  Unstable: {names[d]}: {', '.join(unstable)}")
    add("")

    add(f"Against the current model ({inc_name}, same cases)")
    if not rep.has_incumbent:
        add(f"  The current model ({inc_name}) was not in this run: nothing to compare with.")
    for d, p in rep.pairs.items():
        net = f"{p.net:+d}" if p.net else "0"
        fmt, fmt_fixed = rep.format_only(d), rep.format_only_fixes(d)
        add(f"  {names[d]} vs {inc_name}: fixed {p.fixed}"
            + (f" ({fmt_fixed} format only)" if fmt_fixed else "")
            + f" · broken {p.broken}"
            + (f" ({fmt} format only)" if fmt else "")
            + f" · net {net} · {p.comparable} comparable · {p.incomplete} incomplete")
        if p.critical_failures:
            add(f"    critical: {', '.join(p.critical_failures)}")
        if p.shared_critical:
            add(f"    critical, and both miss: {', '.join(p.shared_critical)}")
    add("")

    add("What went wrong")
    for d in view.trials:
        failing = [g for g in view.grades[d] if g.outcome != "pass"]
        if not view.trials[d]:
            add(f"  {names[d]}: no results")
            continue
        if not failing:
            add(f"  {names[d]}: every case passed")
            continue
        add(f"  {names[d]}")
        counts = Counter(g.category for g in failing)
        for category, n in sorted(counts.items(), key=lambda kv: (-kv[1], kv[0] or "")):
            suffix = " (not graded)" if category == "infrastructure_failure" else ""
            add(f"    {category} ×{n}{suffix}")
            for g in failing:
                if g.category == category:
                    r = view.results[d][g.case_id]
                    add(f"      {_fail_line(view.cases[g.case_id], r)}")
    add("")

    add("Next tests")
    for d in rep.candidates:
        if not view.trials[d]:
            add(f"  {names[d]}: no results yet")
            continue
        if not rep.next_steps[d]:
            later = "; run the holdout before trusting that" if run.split == "dev" else ""
            add(f"  {names[d]}: no failures on these {len(run.case_ids)} cases{later}.")
        for name, why in rep.next_steps[d]:
            add(f"  {names[d]}: {name}: {why}")
    add("")

    add("Evidence limits")
    for line in evidence_limits(rep):
        add(f"  {line}")
    return "\n".join(out) + "\n"
