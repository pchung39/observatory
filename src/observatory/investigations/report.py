"""What an investigation found, by fixed rules: per case fixed, broken or unchanged against the
unchanged baseline from the same run, a reading chosen from a table, and the next step."""

from collections import defaultdict
from dataclasses import replace
from typing import Literal

from pydantic import BaseModel, ConfigDict

from observatory.contracts import Project
from observatory.decisions.paired import compare
from observatory.grading.grade import Grade, grade
from observatory.plan import Plan, load_plan
from observatory.report.machine import RunInfo, _run_info
from observatory.report.terminal import CaseResult, _case_result, _fail_line
from observatory.runner.run import latest_attempts
from observatory.runner.store import Store

from .plan import ACTIONABLE

VERSION = "1"
Verdict = Literal["supports", "mixed", "worse", "no_effect", "inconclusive"]

CHANGED = {
    "position": "moved the record holding the expected value through five depths",
    "distractor": "replaced the records holding a known wrong value with unrelated records "
                  "from the same file",
    "retrieval": "kept only the records that contain the request's {field}",
    "schema_mode": "sent the case's JSON schema as native response_format",
}
KEY_USE = {
    "position": "to find the record to move",
    "distractor": "to find the records to replace",
    "retrieval": "only to flag a filter that dropped the expected record",
    "schema_mode": None,
}
READING = {
    ("distractor", "supports"): "Without the lookalike records it fixed {fixed} of {failing} "
                                "failing cases and broke none: this points to the lookalikes "
                                "as the cause of these errors.",
    ("distractor", "no_effect"): "Removing the lookalike records did not change any result: "
                                 "the lookalikes do not explain these errors.",
    ("retrieval", "supports"): "Keeping only the records that match the request's {field} "
                               "fixed {fixed} of {failing} failing cases and broke none: a "
                               "filter like this in the app is worth verifying.",
    ("retrieval", "no_effect"): "Filtering on the request's {field} did not change any result.",
    ("schema_mode", "supports"): "With native schema enforcement it fixed {fixed} of {failing} "
                                 "failing cases and broke none: those failures were the output "
                                 "format, not the answers.",
    ("schema_mode", "no_effect"): "Native schema enforcement did not change any result.",
    ("position", "supports"): "Placement changes recall. Pass rate by depth: {rates}.",
    ("position", "no_effect"): "Moving the record through five depths did not change any "
                               "result: placement does not explain these errors.",
}
GENERIC = {
    "mixed": "It fixed {fixed} and broke {broken} of {n} cases: the change helps some cases and "
             "hurts others. Look at each one before going further.",
    "worse": "It broke {broken} of {n} cases and fixed none: the change makes it worse.",
    "inconclusive": "{incomplete} of {n} cases got no answer: too few results to read.",
}


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class CaseOut(_Model):
    case_id: str
    change: str  # fixed, broken, both_pass, both_fail or incomplete
    critical: bool
    what: str  # exactly what changed in this case
    before: str
    after: str


class ArmOut(_Model):
    intervention: str
    cases_n: int
    baseline_passed: int
    changed_passed: int
    fixed: int
    broken: int
    still_passing: int
    still_failing: int
    incomplete: int
    critical_fixed: list[str]
    critical_broken: list[str]
    target_dropped: list[str]  # retrieval: the filter removed the expected record
    cases: list[CaseOut]


class InvestigationReport(_Model):
    version: Literal["1"] = VERSION
    kind: Literal["investigation"] = "investigation"
    run: RunInfo
    test: str
    deployment: str
    name: str
    source_run: str
    field: str | None
    arms: list[ArmOut]
    not_applicable: dict[str, str]
    verdict: Verdict
    reading: str
    method: str
    limits: list[str]
    next: list[str]


def _results(project: Project, run_id: str, plan: Plan):
    store = Store(project.root / "runs" / "observatory.db")
    try:
        run = store.get_run(run_id)
        trials = store.trials(run_id)
        spent = store.spent(run_id)
    finally:
        store.close()
    cases = {c.id: c for c in project.cases[run.workload_id].cases}
    per: dict[tuple[str, str], list] = defaultdict(list)
    for t in latest_attempts(trials).values():
        if t.status != "sent":
            per[(t.intervention, t.case_id)].append((t, grade(cases[t.case_id], t)))
    results = {k: _case_result(sorted(v, key=lambda x: x[0].repetition))
               for k, v in per.items()}
    return run, cases, results, spent, len(per)


def _detail(case, r: CaseResult | None) -> str:
    if r is None:
        return "no result"
    return "passed" if r.grade.outcome == "pass" else _fail_line(case, r)


def _verdict(arm: ArmOut) -> Verdict:
    if arm.incomplete * 2 > arm.cases_n:
        return "inconclusive"
    if arm.fixed and arm.broken:
        return "mixed"
    if arm.fixed:
        return "supports"
    if arm.broken:
        return "worse"
    return "no_effect"


def investigation_report(project: Project, run_id: str) -> InvestigationReport:
    store = Store(project.root / "runs" / "observatory.db")
    try:
        plan_id = store.get_run(run_id).plan_id
    finally:
        store.close()
    plan = load_plan(project.root / "plans" / f"{plan_id}.yaml")
    inv = plan.investigation
    assert inv is not None, f"run {run_id} is not an investigation"
    run, cases, results, spent, sent = _results(project, run_id, plan)
    w = project.workload(run.workload_id)
    critical_errors = set(w.critical_errors)
    dep = inv.deployment
    missing = Grade(case_id="", deployment_id=dep, outcome="error",
                    category="infrastructure_failure", detail="no result")

    def g(iv: str, cid: str) -> Grade:
        r = results.get((iv, cid))
        return r.grade if r else replace(missing, case_id=cid)

    def is_critical(cid: str, gr: Grade) -> bool:
        return gr.outcome == "fail" and (cases[cid].critical or gr.category in critical_errors)

    arms = []
    for arm in inv.arms:
        if arm.intervention == "none":
            continue
        ids = arm.case_ids
        p = compare([g("none", c) for c in ids], [g(arm.intervention, c) for c in ids])
        by = {pc.case_id: pc for pc in p.cases}
        count = {k: sum(pc.change == k for pc in p.cases)
                 for k in ("fixed", "broken", "both_pass", "both_fail", "incomplete")}
        arms.append(ArmOut(
            intervention=arm.intervention, cases_n=len(ids),
            baseline_passed=sum(g("none", c).outcome == "pass" for c in ids),
            changed_passed=sum(g(arm.intervention, c).outcome == "pass" for c in ids),
            fixed=count["fixed"], broken=count["broken"], still_passing=count["both_pass"],
            still_failing=count["both_fail"], incomplete=count["incomplete"],
            critical_fixed=[c for c in ids if by[c].change == "fixed"
                            and is_critical(c, g("none", c))],
            critical_broken=[c for c in ids if by[c].change == "broken"
                             and is_critical(c, g(arm.intervention, c))],
            target_dropped=inv.target_dropped.get(arm.intervention, []),
            cases=[CaseOut(case_id=c, change=by[c].change, critical=cases[c].critical,
                           what=inv.what[arm.intervention][c],
                           before=_detail(cases[c], results.get(("none", c))),
                           after=_detail(cases[c], results.get((arm.intervention, c))))
                   for c in ids]))

    verdicts = [_verdict(a) for a in arms]
    if inv.test == "position":
        verdict: Verdict = ("inconclusive" if "inconclusive" in verdicts else
                            "no_effect" if all(v == "no_effect" for v in verdicts)
                            else "supports")
        lead = arms[0]
    else:
        verdict, lead = verdicts[0], arms[0]
    failing = lead.cases_n - lead.baseline_passed - lead.incomplete
    values = {"fixed": lead.fixed, "broken": lead.broken, "n": lead.cases_n,
              "incomplete": lead.incomplete, "failing": max(failing, lead.fixed),
              "field": inv.field or "",
              "rates": ", ".join(f"{a.intervention.split(':')[1]}% {a.changed_passed}/"
                                 f"{a.cases_n}" for a in arms)
              if inv.test == "position" else ""}
    template = READING.get((inv.test, verdict)) or GENERIC.get(verdict) or GENERIC["mixed"]
    reading = template.format(**values)
    if lead.target_dropped:
        reading += (f" The filter dropped the expected record in {len(lead.target_dropped)} "
                    f"case(s), which count as failures: {', '.join(lead.target_dropped)}.")

    key = KEY_USE[inv.test]
    method = (f"Changed one thing: {CHANGED[inv.test].format(field=inv.field)}. Held fixed: the "
              "model and its settings, the cases, the question and the grader. The unchanged "
              "baseline ran in the same run, on the same cases."
              + (f" The confirmed answer key was used {key}, never to rank or choose."
                 if key else " The answer key was not used to build the change."))
    n = lead.cases_n
    limits = [f"{n} dev case{'s' * (n != 1)}: counts are signals, not measurements.",
              "Dev cases only: a change must be verified on the holdout before it is relied on."]

    src, nxt = inv.source_run, []
    if verdict == "inconclusive":
        nxt.append(f"observatory resume {run_id}  (finish the calls that got no answer; if "
                   "errors persist, try another host)")
    elif inv.test in ACTIONABLE and verdict in ("supports", "mixed"):
        nxt.append(f"observatory verify --run {src} --finalist {dep} --variant "
                   f"{lead.intervention}  (run the change against the current model on the "
                   "holdout)")
    elif inv.test in ("distractor", "position") and verdict == "supports":
        nxt.append(f"observatory investigate --run {src} --test retrieval --field FIELD "
                   f"--deployment {dep}  (try a filter the app could apply, on a request field "
                   "that identifies the right records)")
    elif verdict == "no_effect":
        nxt.append(f"observatory investigate --run {src} --test input_integrity --deployment "
                   f"{dep}  (check that the right records reached the model), or test the "
                   "screen report's next most common failure")

    names = {d.id: d.display_name for d in project.deployments}
    offline = all(d.provider == "offline" for d in project.deployments
                  if d.id in run.deployment_ids)
    return InvestigationReport(
        run=_run_info(project, run, planned=plan.requests, sent=sent,
                      spent=0.0 if offline else spent, offline=offline),
        test=inv.test, deployment=dep, name=names.get(dep, dep), source_run=src,
        field=inv.field, arms=arms, not_applicable=inv.not_applicable, verdict=verdict,
        reading=reading, method=method, limits=limits, next=nxt)
