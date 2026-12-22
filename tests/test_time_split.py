"""Where a model's time went: waiting, thinking and writing."""

import json
from pathlib import Path

import pytest

from observatory.contracts import Trial
from observatory.web.timing import cost_per_right, split_time, thinking, writing_speed


def trial(total: float | None = 1000, think: float | None = None, first: float | None = 400,
          **kw: object) -> Trial:
    base = {"run_id": "r", "case_id": "c", "deployment_id": "d", "status": "ok",
            "output_text": "x", "total_ms": total, "first_reasoning_ms": think,
            "first_content_ms": first}
    return Trial.model_validate(base | kw)


def test_a_trial_saved_before_thinking_was_timed_still_loads() -> None:
    old = trial().model_dump(exclude={"first_reasoning_ms"})
    assert Trial.model_validate_json(json.dumps(old)).first_reasoning_ms is None


def test_without_thinking_the_time_is_waiting_then_writing() -> None:
    assert split_time([trial()], 1000) == {
        "waiting_ms": 400, "thinking_ms": 0, "writing_ms": 600, "hidden": False}


def test_thinking_runs_from_the_first_thought_to_the_first_word() -> None:
    assert split_time([trial(think=100)], 1000) == {
        "waiting_ms": 100, "thinking_ms": 300, "writing_ms": 600, "hidden": False}


def test_the_parts_add_up_to_the_typical_time() -> None:
    ts = [trial(1000, 100, 400), trial(5000, 300, 4400), trial(800, None, 700)]
    s = split_time(ts, 1000)
    assert s["waiting_ms"] + s["thinking_ms"] + s["writing_ms"] == pytest.approx(1000)
    assert s["thinking_ms"] == pytest.approx(1000 * 4400 / 6800)


def test_cut_off_while_thinking_has_no_writing() -> None:
    s = split_time([trial(think=200, first=None, output_text="", finish_reason="length")], 1000)
    assert (s["waiting_ms"], s["thinking_ms"], s["writing_ms"]) == (200, 800, 0)


def test_thinking_that_was_not_seen_is_joined_to_waiting() -> None:
    s = split_time([trial(reasoning_tokens=50), trial(think=100)], 1000)
    assert s == {"waiting_ms": 400, "thinking_ms": None, "writing_ms": 600, "hidden": True}


def test_errors_and_unfinished_calls_are_left_out() -> None:
    bad = trial(9000, status="error", output_text=None)
    assert split_time([trial(), bad, trial(None)], 1000) == split_time([trial()], 1000)
    assert split_time([bad], None) is None


def test_thinking_written_inside_the_answer_cannot_be_split() -> None:
    assert split_time([trial(output_text="<think>hm</think>yes")], 1000) is None


@pytest.mark.parametrize(("sent", "expected"), [
    ({"reasoning": {"effort": "none"}}, "off"), ({"reasoning": {"enabled": False}}, "off"),
    ({"thinking": {"type": "disabled"}}, "off"), ({"reasoning": {"effort": "low"}}, "on"),
    ({"reasoning_effort": "high"}, "on"), ({"thinking": {"type": "enabled"}}, "on"),
    ({"temperature": 0}, None), (None, None)])
def test_thinking_follows_the_request(sent: dict | None, expected: str | None) -> None:
    assert thinking(sent, [trial(reasoning_tokens=0)]) == expected


@pytest.mark.parametrize("proof", [{"reasoning_tokens": 9}, {"think": 100},
                                   {"output_text": "<think>hm</think>yes"}])
def test_a_model_that_thought_anyway_is_on(proof: dict) -> None:
    assert thinking({"reasoning": {"effort": "none"}}, [trial(**proof)]) == "on"


def test_writing_speed_counts_only_the_answer() -> None:
    t = trial(3000, 100, 1000, output_tokens=700, reasoning_tokens=300)
    assert writing_speed([t, t]) == pytest.approx(200)


@pytest.mark.parametrize("t", [
    trial(output_tokens=20),  # too short to mean anything
    trial(output_tokens=None),
    trial(think=100, output_tokens=900),  # thinking tokens are in there, but not how many
    trial(1000, None, 990, output_tokens=900),  # sent in one piece, not as it was written
])
def test_no_writing_speed_when_it_would_mislead(t: Trial) -> None:
    assert writing_speed([t]) is None


def test_cost_per_right_answer_pays_for_the_wrong_ones_too() -> None:
    ts = [trial(cost_usd=0.01), trial(cost_usd=0.03)]
    assert cost_per_right(ts, 1) == pytest.approx(0.04)
    assert cost_per_right(ts, 0) is None
    assert cost_per_right([*ts, trial()], 1) is None  # one cost unknown: do not understate it


def test_the_assessment_reads_what_was_really_sent(tmp_path: Path) -> None:
    from observatory.web.timing import sent_request
    (tmp_path / "a.json").write_text('{"reasoning": {"effort": "none"}}')
    t = trial(raw_request_path="a.json")
    assert sent_request(tmp_path, [t]) == {"reasoning": {"effort": "none"}}
    assert sent_request(tmp_path, [trial(raw_request_path="gone.json"), trial()]) is None


def test_every_model_in_an_assessment_explains_its_time_and_cost(tmp_path: Path) -> None:
    import shutil

    from observatory.contracts import load_project
    from observatory.runner.run import run_workload
    from observatory.web.assess import assess
    example = Path(__file__).parents[1] / "examples" / "support-logs"
    shutil.copytree(example, tmp_path / "app", ignore=shutil.ignore_patterns("runs"))
    p = load_project(tmp_path / "app" / ".observatory")
    a = assess(p, run_workload(p, "deployment-lookup"))
    for m in a["models"]:
        t = m["time"]
        assert t["waiting_ms"] + t["thinking_ms"] + t["writing_ms"] == pytest.approx(
            m["median_ms"])
        assert m["thinking"] is None  # nothing asked, nothing reported
        assert m["cost_per_right"] >= m["cost_per_call"]
        assert "writing_speed" in m


def _model(name: str, w: float, t: float | None, a: float, hidden: bool = False) -> dict:
    return {"name": name, "median_ms": w + (t or 0) + a,
            "time": {"waiting_ms": w, "thinking_ms": t, "writing_ms": a, "hidden": hidden}}


@pytest.mark.parametrize(("best", "expected"), [
    (_model("Open", 700, 0, 1700),
     "Open answers 1.6 s sooner than Yours, mostly from less thinking."),
    (_model("Open", 4800, 1800, 1400),
     "Open answers 4.0 s later than Yours, mostly from more waiting."),
    (_model("Open", 400, 1200, 1000), "Open answers 1.4 s sooner than Yours."),  # no main cause
    (_model("Open", 800, 1800, 1450), None),  # about the same
    (_model("Open", 700, None, 1300, True), "Open answers 2.0 s sooner than Yours."),
    ({"name": "Open", "median_ms": 5, "time": None}, None)])
def test_the_main_reason_for_a_speed_difference(best: dict, expected: str | None) -> None:
    from observatory.web.timing import why_faster
    assert why_faster(best, _model("Yours", 800, 1800, 1400)) == expected
