"""What a workload's cases cover, and which are still drafts. Read-only.

Coverage is counted by split, origin, tag and group, because each answers a different question:
splits keep tuning apart from verification, origins say whether the evidence is real or drafted,
tags show which situations are tested, and groups are what the statistics count as independent.
"""

import json
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from observatory.cases.confirm import status
from observatory.contracts import Project
from observatory.contracts.case import Case, Check

VERSION = "1"
FEW_HOLDOUT_GROUPS = 5  # below this, group-based intervals are wide
INPUT_LIMIT = 200


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class Count(_Model):
    total: int = 0
    confirmed: int = 0

    def plus(self, case: Case) -> "Count":
        return Count(total=self.total + 1, confirmed=self.confirmed + case.confirmed)


class GroupRow(_Model):
    group: str
    split: Literal["dev", "holdout"]
    cases: int
    confirmed: int
    origins: list[str]


class Draft(_Model):
    """An unconfirmed case, in words a developer can check."""
    id: str
    group: str
    split: Literal["dev", "holdout"]
    origin: str
    tags: list[str]
    critical: bool
    input: dict[str, str]  # long values shortened
    files: dict[str, str]
    checks: list[str]
    known_wrong: list[str]


class Review(_Model):
    version: Literal["1"] = VERSION
    workload: str
    cases: Count
    by_split: dict[str, Count]
    by_origin: dict[str, Count]
    by_tag: dict[str, Count]
    critical: Count
    groups: list[GroupRow]
    unconfirmed: list[Draft]
    warnings: list[str] = Field(default_factory=list)


def describe(check: Check) -> str:
    c: Any = check
    match c.type:
        case "json_object":
            return "valid JSON"
        case "json_schema":
            return "matches the JSON schema"
        case "field_equals":
            return f"{c.field} is null" if c.value is None else f"{c.field} = {json.dumps(c.value)}"
        case "field_in":
            return f"{c.field} is one of {json.dumps(c.values)}"
        case "exact_text":
            return f"the text is exactly {json.dumps(c.value)}"
        case "contains":
            return f"the text contains {json.dumps(c.value)}"
        case "regex":
            return f"the text matches /{c.pattern}/"
        case "max_output_tokens":
            return f"at most {c.max} output tokens"
    return str(c.type)


def _short(text: str) -> str:
    return text if len(text) <= INPUT_LIMIT else text[: INPUT_LIMIT - 1] + "…"


def draft(case: Case) -> Draft:
    return Draft(id=case.id, group=case.group, split=case.split, origin=case.origin,
                 tags=list(case.tags), critical=case.critical,
                 input={k: _short(v) for k, v in case.input.items()}, files=dict(case.files),
                 checks=[describe(c) for c in case.expect],
                 known_wrong=[f"{k.field} = {json.dumps(k.value)} means {k.category}"
                              for k in case.known_wrong])


def review(project: Project, workload_id: str) -> Review:
    w = project.workload(workload_id)
    cases = project.cases[workload_id].cases if workload_id in project.cases else []
    total = Count()
    by_split: dict[str, Count] = {}
    by_origin: dict[str, Count] = {}
    by_tag: dict[str, Count] = {}
    critical = Count()
    groups: dict[str, list[Case]] = {}
    for c in cases:
        total = total.plus(c)
        by_split[c.split] = by_split.get(c.split, Count()).plus(c)
        by_origin[c.origin] = by_origin.get(c.origin, Count()).plus(c)
        for t in c.tags:
            by_tag[t] = by_tag.get(t, Count()).plus(c)
        if c.critical:
            critical = critical.plus(c)
        groups.setdefault(c.group, []).append(c)
    rows = [GroupRow(group=g, split=cs[0].split, cases=len(cs),
                     confirmed=sum(c.confirmed for c in cs),
                     origins=sorted({c.origin for c in cs})) for g, cs in groups.items()]
    return Review(workload=workload_id, cases=total, by_split=by_split, by_origin=by_origin,
                  by_tag=dict(sorted(by_tag.items())), critical=critical, groups=rows,
                  unconfirmed=[draft(c) for c in cases if not c.confirmed],
                  warnings=warnings(cases, rows, w.critical_errors)
                  + record_warnings(project, workload_id))


def record_warnings(project: Project, workload_id: str) -> list[str]:
    st = status(project, workload_id)
    out = []
    changed = [i for i, s in st.items() if s == "changed"]
    if changed:
        out.append(f"changed after it was confirmed: {', '.join(changed)}; these are not sent "
                   "until confirmed again")
    by_hand = sum(s == "by hand" for s in st.values())
    if by_hand:
        out.append(f"{by_hand} confirmed case{'s have' if by_hand != 1 else ' has'} no "
                   "confirmation record: confirmed: true was set by editing the file, not with "
                   "observatory cases confirm")
    return out


def warnings(cases: list[Case], rows: list[GroupRow], critical_errors: list[str]) -> list[str]:
    out: list[str] = []
    if not cases:
        return ["no cases yet: draft some from the app's tests, examples or logs"]
    unconfirmed = sum(not c.confirmed for c in cases)
    if unconfirmed:
        out.append(f"{unconfirmed} case{'s are' if unconfirmed != 1 else ' is'} not confirmed: "
                   "only confirmed cases are sent or counted")
    if all(c.origin == "generated" for c in cases):
        out.append("every case is generated: there is no fixture or production evidence, so "
                   "results show behaviour on drafted inputs only (a diagnostic screen)")
    holdout = [r for r in rows if r.split == "holdout"]
    if not holdout:
        out.append("no holdout cases: verification needs groups set aside and never tuned on")
    elif len(holdout) < FEW_HOLDOUT_GROUPS:
        n = len(holdout)
        out.append(f"{n} holdout group{'s' if n != 1 else ''}: intervals count groups, not "
                   f"cases, so fewer than {FEW_HOLDOUT_GROUPS} give wide intervals")
    if not any(r.split == "dev" for r in rows):
        out.append("no dev cases: screening and investigation need cases that are safe to see")
    detectable = {k.category for c in cases for k in c.known_wrong}
    for e in critical_errors:
        if e not in detectable:
            out.append(f"critical error {e}: no case has a known wrong answer in that category, "
                       "so a screen cannot detect it")
    holdout_tags = {t for c in cases if c.split == "holdout" for t in c.tags}
    for t in sorted({t for c in cases if c.split == "dev" for t in c.tags} - holdout_tags):
        out.append(f"tag {t} has no holdout cases: verification will not test it")
    return out
