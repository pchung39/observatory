"""One controlled change to a case's inputs or request settings (SPEC §8).

Each transform returns the changed inputs and a sentence saying exactly what changed, or why
it cannot change this case. Records are the lines of a file input. To find the record to move
or replace, a transform looks for the confirmed expected value or a confirmed known wrong
value: the answer key builds the stimulus, but never ranks or chooses anything.
"""

from dataclasses import dataclass, field
from typing import Any

from observatory.contracts.case import Case, FieldEquals, JsonSchemaCheck

DEPTHS = (0, 25, 50, 75, 100)


@dataclass(frozen=True)
class Change:
    intervention: str  # e.g. distractor, position:50, retrieval:service, schema_mode
    case_id: str
    inputs: dict[str, str]  # every template value, changed or not
    what: str
    params: dict[str, Any] = field(default_factory=dict)  # merged into the request body
    target_dropped: bool = False  # retrieval only: the filter removed the expected record


@dataclass(frozen=True)
class NotApplicable:
    case_id: str
    reason: str


Result = list[Change] | NotApplicable


def _expected(case: Case) -> list[str]:
    return [c.value for c in case.expect if isinstance(c, FieldEquals)
            and isinstance(c.value, str) and c.value]


def _wrong(case: Case) -> list[str]:
    return [w.value for w in case.known_wrong if isinstance(w.value, str) and w.value]


def _join(lines: list[str], like: str) -> str:
    return "\n".join(lines) + ("\n" if like.endswith("\n") else "")


def position(case: Case, inputs: dict[str, str]) -> Result:
    expected = _expected(case)
    if not expected:
        return NotApplicable(case.id, "the expected answer is null, so there is no target "
                                      "record to move")
    hits = [(name, i) for name in case.files for i, line in
            enumerate(inputs[name].splitlines()) if any(v in line for v in expected)]
    if not hits:
        return NotApplicable(case.id, "no file input holds the expected value")
    if len(hits) > 1:
        return NotApplicable(case.id, f"the expected value appears in {len(hits)} records; "
                                      "moving one would not move the answer")
    name, at = hits[0]
    lines = inputs[name].splitlines()
    target, rest = lines[at], lines[:at] + lines[at + 1:]
    out = []
    for depth in DEPTHS:
        to = round(depth / 100 * (len(lines) - 1))
        moved = rest[:to] + [target] + rest[to:]
        out.append(Change(f"position:{depth}", case.id,
                          inputs | {name: _join(moved, inputs[name])},
                          f"moved the record holding the expected value from line {at + 1} "
                          f"to line {to + 1} of {len(lines)}"))
    return out


def distractor(case: Case, inputs: dict[str, str]) -> Result:
    wrong, expected = _wrong(case), _expected(case)
    if not wrong:
        return NotApplicable(case.id, "the case has no known wrong value to remove")
    changed = dict(inputs)
    swaps: list[tuple[int, int]] = []
    before = after = 0
    for name in case.files:
        lines = inputs[name].splitlines()
        bad = [i for i, x in enumerate(lines) if any(v in x for v in wrong)
               and not any(v in x for v in expected)]
        if not bad:
            continue
        neutral = [i for i, x in enumerate(lines) if not any(v in x for v in wrong + expected)]
        if not neutral:
            return NotApplicable(case.id, "no unrelated record in the file to put in place of "
                                          "the lookalikes")
        new = list(lines)
        for k, i in enumerate(bad):
            j = neutral[k % len(neutral)]
            new[i] = lines[j]
            swaps.append((i, j))
        changed[name] = _join(new, inputs[name])
        before += len(inputs[name])
        after += len(changed[name])
    if not swaps:
        return NotApplicable(case.id, "no record holds a known wrong value")
    where = ", ".join(f"line {i + 1}" for i, _ in swaps)
    src = ", ".join(f"line {j + 1}" for _, j in swaps)
    n = len(swaps)
    return [Change("distractor", case.id, changed,
                   f"replaced {n} record{'s' * (n > 1)} holding a known wrong value ({where}) "
                   f"with {'an unrelated record' if n == 1 else 'unrelated records'} from the "
                   f"same file ({src}); characters {before} → {after}")]


def retrieval(case: Case, inputs: dict[str, str], field_name: str) -> Result:
    if field_name not in case.input:
        return NotApplicable(case.id, f"the case has no input field '{field_name}'")
    value = case.input[field_name]
    expected = _expected(case)
    changed = dict(inputs)
    kept = total = 0
    had_target = has_target = False
    for name in case.files:
        lines = inputs[name].splitlines()
        keep = [x for x in lines if value.lower() in x.lower()]
        kept, total = kept + len(keep), total + len(lines)
        had_target |= any(v in x for v in expected for x in lines)
        has_target |= any(v in x for v in expected for x in keep)
        changed[name] = _join(keep, inputs[name])
    if kept == total:
        return NotApplicable(case.id, f"filtering on '{value}' keeps every record")
    return [Change(f"retrieval:{field_name}", case.id, changed,
                   f"kept {kept} of {total} records containing '{value}' (the case's "
                   f"{field_name})", target_dropped=had_target and not has_target)]


def schema_mode(case: Case, inputs: dict[str, str]) -> Result:
    from observatory.selection.deploy import schema_format
    schema = next((c.json_schema for c in case.expect if isinstance(c, JsonSchemaCheck)), None)
    if schema is None:
        return NotApplicable(case.id, "the case has no JSON schema check to enforce")
    return [Change("schema_mode", case.id, dict(inputs),
                   "sent the case's JSON schema as native response_format; prompt unchanged",
                   params={"response_format": schema_format(schema)})]
