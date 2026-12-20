"""Deterministic grading of trials against confirmed cases (SPEC §5)."""

from .grade import GRADER_VERSION, CheckResult, Grade, grade, strip_reasoning

__all__ = ["GRADER_VERSION", "CheckResult", "Grade", "grade", "strip_reasoning"]
