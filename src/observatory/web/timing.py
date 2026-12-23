"""Where a model's time and money went, from its stored trials.

Only client stamps are used (SPEC §7). What the client cannot see is not guessed:
- "waiting" is everything before the first thought or word: network, queueing and reading the
  prompt arrive as one silence, and cannot be told apart
- thinking the host reports but does not show is joined to waiting, and marked hidden
"""

import json
from pathlib import Path

from observatory.contracts import Trial
from observatory.grading import strip_reasoning

LONG_ANSWER = 100  # tokens: below this, a writing speed is mostly noise
ONE_PIECE = 0.95  # an answer starting later than this share of the call was not streamed


def _finished(trials: list[Trial]) -> list[Trial]:
    return [t for t in trials if t.status == "ok" and t.total_ms is not None]


def _thinks_aloud(t: Trial) -> bool:
    """Thinking written into the answer itself, as <think> tags."""
    return "</think>" in (t.output_text or "").lower() and strip_reasoning(t.output_text or "")[1]


def split_time(trials: list[Trial], median_ms: float | None) -> dict | None:
    """The typical answer time, split into waiting, thinking and writing.

    The parts are each one's share of all the time spent, applied to the median, so they add up
    to it. A median of each part would not."""
    done = _finished(trials)
    if not done or median_ms is None or any(_thinks_aloud(t) for t in done):
        return None
    waiting = thought = writing = 0.0
    hidden = False
    for t in done:
        total = t.total_ms or 0.0
        first_word = t.first_content_ms if t.first_content_ms is not None else total
        start = t.first_reasoning_ms
        if start is None:
            hidden |= bool(t.reasoning_tokens)
            start = first_word
        start = min(start, first_word)
        waiting += start
        thought += first_word - start
        writing += total - first_word
    whole = waiting + thought + writing
    if whole <= 0:
        return None
    scale = median_ms / whole
    if hidden:
        return {"waiting_ms": (waiting + thought) * scale, "thinking_ms": None,
                "writing_ms": writing * scale, "hidden": True}
    return {"waiting_ms": waiting * scale, "thinking_ms": thought * scale,
            "writing_ms": writing * scale, "hidden": False}


def sent_request(root: Path, trials: list[Trial]) -> dict | None:
    """The body really sent for the first trial whose raw file is still there."""
    for t in trials:
        try:
            body = json.loads((root / (t.raw_request_path or "")).read_text())
        except (OSError, ValueError):
            continue
        if isinstance(body, dict):
            return body
    return None


def thinking(sent: dict | None, trials: list[Trial]) -> str | None:
    """Whether the model thought first: "on", "off", or None when nothing says.

    What came back wins over what was asked: a host can ignore the setting."""
    if any(t.reasoning_tokens or t.first_reasoning_ms is not None or _thinks_aloud(t)
           for t in trials):
        return "on"
    body = sent or {}
    ask = body.get("reasoning") if isinstance(body.get("reasoning"), dict) else {}
    kind = body.get("thinking") if isinstance(body.get("thinking"), dict) else {}
    effort = ask.get("effort") or body.get("reasoning_effort")
    if effort == "none" or ask.get("enabled") is False or kind.get("type") == "disabled":
        return "off"
    if effort or ask.get("enabled") or ask.get("max_tokens") \
            or kind.get("type") in ("enabled", "adaptive"):
        return "on"
    return None


def writing_speed(trials: list[Trial]) -> float | None:
    """Answer tokens per second once writing starts. None when it would mislead: short answers,
    answers sent in one piece, or thinking tokens that cannot be taken out."""
    tokens = ms = 0.0
    for t in _finished(trials):
        if t.output_tokens is None or t.first_content_ms is None or _thinks_aloud(t):
            continue
        if t.first_reasoning_ms is not None and t.reasoning_tokens is None:
            continue
        answer = t.output_tokens - (t.reasoning_tokens or 0)
        if answer < LONG_ANSWER or t.first_content_ms >= ONE_PIECE * (t.total_ms or 0):
            continue
        tokens += answer
        ms += (t.total_ms or 0) - t.first_content_ms
    return tokens / ms * 1000 if ms else None


def cost_per_right(trials: list[Trial], passed: int) -> float | None:
    """Everything spent on the tests, divided by the ones it got right. None when a finished call
    has no known cost, so it is never understated."""
    costs = [t.cost_usd for t in trials if t.status == "ok"]
    if not passed or not costs or any(c is None for c in costs):
        return None
    return sum(c for c in costs if c is not None) / passed


def why_faster(best: dict, current: dict) -> str | None:
    """One sentence on the speed difference, naming a cause only when one part explains most of
    it. None when there is no real difference or nothing to split."""
    a, b = best["time"], current["time"]
    if a is None or b is None:
        return None
    diff = best["median_ms"] - current["median_ms"]
    if abs(diff) < max(100, 0.05 * current["median_ms"]):
        return None
    line = (f"{best['name']} answers {abs(diff) / 1000:.1f} s "
            f"{'sooner' if diff < 0 else 'later'} than {current['name']}")
    if a["hidden"] or b["hidden"]:  # waiting and thinking cannot be compared one by one
        return line + "."
    parts = {k: a[f"{k}_ms"] - b[f"{k}_ms"] for k in ("waiting", "thinking", "writing")}
    main = max(parts, key=lambda k: parts[k] / diff)
    others = max(v / diff for k, v in parts.items() if k != main)
    if parts[main] / diff <= 0.5 or others > 0.5:
        return line + "."
    return line + f", mostly from {'less' if diff < 0 else 'more'} {main}."
