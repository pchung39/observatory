"""Grade a request-trial answer against the case's `expect`.

Fixed rules, chosen by the shape of `expect`:
- "abstain"           -> the answer must say the documents don't contain it
- a JSON object/array -> the answer must parse to equal data
- anything else       -> the normalized answer must contain the normalized expect

Every grade carries a reason, so a reader can see why it passed or failed.
Reasoning (<think>...</think>) is stripped first and does not count as an answer.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from typing import Any, Literal

from observatory.trial import Case

Method = Literal["contains", "abstain", "json", "no_answer"]

_THINK_BLOCK = re.compile(r"<think>.*?</think>", re.DOTALL | re.IGNORECASE)
_STRAY_CLOSE = re.compile(r"^.*?</think>", re.DOTALL | re.IGNORECASE)
_FENCE = re.compile(r"^```(?:json)?\s*(.*?)\s*```$", re.DOTALL)

_ABSTAIN_PATTERNS = [
    r"\b(?:do|does|did)\s*(?:not|n't)\s+(?:contain|mention|say|specify|state|include|provide)",
    r"\bnot\s+(?:mentioned|specified|stated|provided|included|covered|available)",
    r"\b(?:no|not\s+enough)\s+information\b",
    r"\bi\s+(?:do\s*not|don't)\s+know\b",
    r"\b(?:cannot|can't|unable\s+to)\s+(?:determine|answer|find|tell)",
]
_ABSTAIN = re.compile("|".join(_ABSTAIN_PATTERNS), re.IGNORECASE)


@dataclass(frozen=True)
class Grade:
    passed: bool
    method: Method
    reason: str
    leaked_reasoning: bool = False


def strip_reasoning(text: str) -> tuple[str, bool]:
    """Remove <think> blocks and anything before a stray </think>. Return (answer, leaked)."""
    cleaned = _THINK_BLOCK.sub("", text)
    if "</think>" in cleaned.lower():
        cleaned = _STRAY_CLOSE.sub("", cleaned, count=1)
    return cleaned.strip(), cleaned != text


def _normalize(s: str) -> str:
    s = re.sub(r"[^\w\s]", " ", s.lower())
    return " ".join(s.split())


def _as_json(s: str) -> Any:
    """expect counts as JSON only if it is an object or array (not '42' or '"x"')."""
    try:
        v = json.loads(s)
    except json.JSONDecodeError:
        return None
    return v if isinstance(v, dict | list) else None


def grade(case: Case, text: str | None) -> Grade:
    return grade_answer(case.expect, text)


def grade_answer(expect: str, text: str | None) -> Grade:
    answer, leaked = strip_reasoning(text or "")
    if not answer:
        return Grade(False, "no_answer", "no visible answer", leaked)

    expect = expect.strip()

    if expect.lower() == "abstain":
        if _ABSTAIN.search(answer):
            return Grade(True, "abstain", "answer says the documents do not cover it", leaked)
        return Grade(False, "abstain", "did not abstain: answered when the documents don't "
                                       "support an answer", leaked)

    expected_json = _as_json(expect)
    if expected_json is not None:
        body = answer
        fence = _FENCE.match(body)
        if fence:
            body = fence.group(1)
        try:
            got = json.loads(body)
        except json.JSONDecodeError:
            return Grade(False, "json", "not valid JSON (extra text or malformed)", leaked)
        if got == expected_json:
            note = " (inside a code fence)" if fence else ""
            return Grade(True, "json", f"JSON matches{note}", leaked)
        return Grade(False, "json", f"JSON differs: got {json.dumps(got)[:80]}", leaked)

    if f" {_normalize(expect)} " in f" {_normalize(answer)} ":  # whole words only
        return Grade(True, "contains", f"answer contains {expect!r}", leaked)
    return Grade(False, "contains", f"answer does not contain {expect!r}", leaked)
