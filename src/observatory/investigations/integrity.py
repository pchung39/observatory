"""Input integrity: did the right record reach the model, uncut? Reads a run's raw requests and
reported token counts. Sends nothing and costs nothing."""

import json
from collections import Counter
from typing import Literal

from pydantic import BaseModel, ConfigDict

from observatory.contracts import Project
from observatory.contracts.case import FieldEquals
from observatory.grading.grade import grade
from observatory.report.terminal import NEXT_TEST
from observatory.runner.estimate import CHARS_PER_TOKEN
from observatory.runner.run import latest_attempts
from observatory.runner.store import Store

from .plan import TESTS

CUT_SHARE = 0.5  # the server counted under half the tokens the text suggests: possibly cut


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class IntegrityCase(_Model):
    case_id: str
    outcome: str  # pass, fail or error
    expected_in_prompt: bool | None  # None: the answer is null, so there is no record to find
    server_input_tokens: int | None
    estimated_input_tokens: int
    output_tokens: int | None
    hit_output_cap: bool
    notes: list[str]


class IntegrityReport(_Model):
    version: Literal["1"] = "1"
    kind: Literal["input_integrity"] = "input_integrity"
    source_run: str
    deployment: str
    name: str
    cases: list[IntegrityCase]
    verdict: Literal["intact", "problems"]
    reading: str
    next: list[str]


def integrity_report(project: Project, run_id: str, deployment_id: str) -> IntegrityReport:
    store = Store(project.root / "runs" / "observatory.db")
    try:
        run = store.get_run(run_id)
        trials = [t for t in latest_attempts(store.trials(run_id)).values()
                  if t.deployment_id == deployment_id and t.intervention == "none"
                  and t.repetition == 0 and t.status != "sent"]
    finally:
        store.close()
    if deployment_id not in run.deployment_ids:
        raise KeyError(f"{deployment_id} is not in run {run_id}")
    cases = {c.id: c for c in project.cases[run.workload_id].cases}
    rows, failures = [], Counter()
    for t in sorted(trials, key=lambda t: run.case_ids.index(t.case_id)):
        c, gr = cases[t.case_id], grade(cases[t.case_id], t)
        if gr.outcome == "fail":
            failures[gr.category] += 1
        body = json.loads((project.root / t.raw_request_path).read_text()) \
            if t.raw_request_path else {}
        sent = "\n".join(m.get("content", "") for m in body.get("messages", [])
                         if isinstance(m.get("content"), str))
        expected = [x.value for x in c.expect if isinstance(x, FieldEquals)
                    and isinstance(x.value, str) and x.value]
        present = all(v in sent for v in expected) if expected else None
        estimated = len(sent) // CHARS_PER_TOKEN
        cap = t.output_tokens is not None and t.output_tokens >= run.max_output_tokens
        notes = []
        if present is False:
            notes.append("the expected value is not in the prompt that was sent")
        if t.input_tokens is not None and t.input_tokens < estimated * CUT_SHARE:
            notes.append(f"the server counted {t.input_tokens} input tokens, under half the "
                         f"about {estimated} the text suggests: the input may have been cut")
        if cap:
            notes.append(f"the answer reached the {run.max_output_tokens}-token output cap")
        rows.append(IntegrityCase(case_id=t.case_id, outcome=gr.outcome,
                                  expected_in_prompt=present,
                                  server_input_tokens=t.input_tokens,
                                  estimated_input_tokens=estimated,
                                  output_tokens=t.output_tokens, hit_output_cap=cap,
                                  notes=notes))
    bad = [r for r in rows if r.notes]
    names = {d.id: d.display_name for d in project.deployments}
    nxt = []
    if bad:
        reading = (f"{len(bad)} of {len(rows)} cases have an input problem ("
                   + "; ".join(f"{r.case_id}: {r.notes[0]}" for r in bad[:3])
                   + "). Fix what is sent before testing how the model reads it.")
    else:
        reading = ("The expected record reached the model in every case, uncut, and no "
                   "answer hit the output cap: the errors are in how it reads the input, not "
                   "in what it was sent.")
        if failures:
            top = sorted(failures.items(), key=lambda kv: (-kv[1], kv[0] or ""))[0][0]
            test = NEXT_TEST.get(top or "", ("", ""))[0]
            if test in TESTS:
                nxt.append(f"observatory investigate --run {run_id} --test {test} "
                           f"--deployment {deployment_id}")
    return IntegrityReport(source_run=run_id, deployment=deployment_id,
                           name=names.get(deployment_id, deployment_id), cases=rows,
                           verdict="problems" if bad else "intact", reading=reading, next=nxt)
