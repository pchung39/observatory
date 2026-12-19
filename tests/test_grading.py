import pytest

from observatory.grading import grade, strip_reasoning
from observatory.trial import Case


def case(expect: str) -> Case:
    return Case(id="c", prompt="p", expect=expect)


@pytest.mark.parametrize("text", ["Canberra", "canberra.", "The capital is **Canberra**."])
def test_contains_passes(text: str) -> None:
    g = grade(case("Canberra"), text)
    assert g.passed and g.method == "contains"


def test_contains_fails_with_reason() -> None:
    g = grade(case("Canberra"), "Sydney")
    assert not g.passed
    assert "Canberra" in g.reason


def test_contains_ignores_punctuation_and_spacing() -> None:
    assert grade(case("24 hours"), "Export links expire after 24\nhours.").passed


@pytest.mark.parametrize("text", [
    "The provided documents do not contain information about file retention.",
    "I don't know based on the context.",
    "The documents don't say how long files are kept.",
    "That is not mentioned in the provided text.",
])
def test_abstain_passes(text: str) -> None:
    g = grade(case("abstain"), text)
    assert g.passed and g.method == "abstain"


def test_abstain_fails_when_model_guesses() -> None:
    g = grade(case("abstain"), "Exported files are kept for 24 hours.")
    assert not g.passed
    assert "did not abstain" in g.reason


@pytest.mark.parametrize(
    "text", ['{"ok": true}', '{ "ok" : true }\n', '```json\n{"ok": true}\n```']
)
def test_json_compared_as_data(text: str) -> None:
    g = grade(case('{"ok": true}'), text)
    assert g.passed and g.method == "json"


def test_json_wrong_value_or_extra_text_fails() -> None:
    assert not grade(case('{"ok": true}'), '{"ok": false}').passed
    g = grade(case('{"ok": true}'), 'Sure! {"ok": true}')
    assert not g.passed and "not valid JSON" in g.reason


def test_contains_matches_whole_words_only() -> None:
    assert not grade(case("24 hours"), "Links expire after 124 hours.").passed
    assert not grade(case("cat"), "concatenate").passed


def test_plain_number_expect_is_not_json_mode() -> None:
    assert grade(case("42"), "The answer is 42.").method == "contains"


def test_empty_answer_fails() -> None:
    g = grade(case("Canberra"), "")
    assert not g.passed and g.method == "no_answer"
    assert not grade(case("Canberra"), None).passed


def test_leaked_reasoning_is_stripped_and_flagged() -> None:
    g = grade(case("Canberra"), "<think>Sydney? No.</think>Canberra")
    assert g.passed and g.leaked_reasoning
    g2 = grade(case("Canberra"), "hmm Sydney maybe\n</think>\nCanberra")
    assert g2.passed and g2.leaked_reasoning
    assert not grade(case("Canberra"), "Canberra").leaked_reasoning


def test_reasoning_does_not_count_as_answer() -> None:
    g = grade(case("Canberra"), "<think>It is Canberra.</think>")
    assert not g.passed and g.method == "no_answer"


def test_strip_reasoning() -> None:
    assert strip_reasoning("<think>a</think> b") == ("b", True)
    assert strip_reasoning("b") == ("b", False)
