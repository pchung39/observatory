"""Investigation transforms: one change to a case's inputs, said exactly, or why it cannot."""

from observatory.contracts.case import Case
from observatory.investigations.interventions import (
    Change,
    NotApplicable,
    distractor,
    position,
    retrieval,
    schema_mode,
)
from observatory.selection.deploy import schema_format

LOG = """t1 service=payments msg="health ok"
t2 service=payments env=production deploy=dep-good
t3 service=ledger msg="settled"
t4 service=payments env=staging deploy=dep-bad
t5 service=payments msg="retry"
"""
SCHEMA = {"type": "object", "required": ["id"], "properties": {"id": {"type": ["string", "null"]}}}


def case(expected: object = "dep-good", wrong: object = "dep-bad", **kw) -> Case:
    data = {"id": "c1", "group": "g", "split": "dev", "origin": "fixture",
            "input": {"service": "payments", "question": "prod id?"},
            "files": {"logs": "logs/x.log"},
            "expect": [{"type": "json_object"},
                       {"type": "json_schema", "schema": SCHEMA},
                       {"type": "field_equals", "field": "id", "value": expected}],
            "known_wrong": [{"field": "id", "value": wrong, "category": "wrong_environment"}],
            "confirmed": True} | kw
    return Case.model_validate(data)


def inputs(text: str = LOG) -> dict[str, str]:
    return {"service": "payments", "question": "prod id?", "logs": text}


def lines(c: Change) -> list[str]:
    return c.inputs["logs"].splitlines()


def test_position_moves_only_the_target_record() -> None:
    out = position(case(), inputs())
    assert isinstance(out, list)
    assert [c.intervention for c in out] == [f"position:{d}" for d in (0, 25, 50, 75, 100)]
    for c, at in zip(out, (0, 1, 2, 3, 4), strict=True):
        assert lines(c)[at] == "t2 service=payments env=production deploy=dep-good"
        rest = [x for x in lines(c) if "dep-good" not in x]
        assert rest == [x for x in LOG.splitlines() if "dep-good" not in x]
        assert c.inputs["logs"].endswith("\n") and c.inputs["question"] == "prod id?"
    assert out[0].what == "moved the record holding the expected value from line 2 to line 1 of 5"


def test_position_needs_one_target_record() -> None:
    assert position(case(expected=None), inputs()) == NotApplicable(
        "c1", "the expected answer is null, so there is no target record to move")
    twice = LOG + "t6 deploy=dep-good\n"
    assert "2 records" in position(case(), inputs(twice)).reason
    assert "no file input" in position(case(expected="dep-zzz"), inputs()).reason


def test_distractor_swaps_lookalikes_for_unrelated_records_in_place() -> None:
    (c,) = distractor(case(), inputs())
    assert c.intervention == "distractor"
    assert lines(c)[3] == 't1 service=payments msg="health ok"'
    assert [x for i, x in enumerate(lines(c)) if i != 3] == [
        x for i, x in enumerate(LOG.splitlines()) if i != 3]
    assert "dep-bad" not in c.inputs["logs"]
    assert c.what.startswith("replaced 1 record holding a known wrong value (line 4) with "
                             "an unrelated record from the same file (line 1)")
    assert "characters" in c.what


def test_distractor_works_when_the_answer_is_null() -> None:
    (c,) = distractor(case(expected=None), inputs())
    assert "dep-bad" not in c.inputs["logs"]


def test_distractor_needs_a_lookalike_and_a_neutral_record() -> None:
    assert "no record holds a known wrong value" in distractor(
        case(wrong="dep-none"), inputs()).reason
    only = "a deploy=dep-good\nb deploy=dep-bad\n"
    assert "no unrelated record" in distractor(case(), inputs(only)).reason


def test_retrieval_keeps_records_matching_a_request_field() -> None:
    (c,) = retrieval(case(), inputs(), "service")
    assert c.intervention == "retrieval:service"
    assert lines(c) == [x for x in LOG.splitlines() if "payments" in x]
    assert c.what == "kept 4 of 5 records containing 'payments' (the case's service)"
    assert c.target_dropped is False


def test_retrieval_flags_a_dropped_target_and_needs_the_field() -> None:
    c2 = case(input={"service": "ledger", "question": "prod id?"})
    (c,) = retrieval(c2, inputs() | {"service": "ledger"}, "service")
    assert c.target_dropped is True and "dep-good" not in c.inputs["logs"]
    assert retrieval(case(), inputs(), "region") == NotApplicable(
        "c1", "the case has no input field 'region'")
    everything = "a service=payments x\nb service=payments y\n"
    assert "keeps every record" in retrieval(case(), inputs(everything), "service").reason


def test_schema_mode_adds_native_enforcement_and_keeps_the_prompt() -> None:
    (c,) = schema_mode(case(), inputs())
    assert c.intervention == "schema_mode" and c.inputs == inputs()
    assert c.params == {"response_format": schema_format(SCHEMA)}
    no_schema = case(expect=[{"type": "json_object"}])
    assert "no JSON schema" in schema_mode(no_schema, inputs()).reason
