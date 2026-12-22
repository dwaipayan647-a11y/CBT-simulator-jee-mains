"""Grading rule evaluator. Marking scheme is explicit configuration, not hidden constants."""
from __future__ import annotations

from dataclasses import dataclass

from .answer_rules import AnswerRuleError, normalize_number, _dec


@dataclass(frozen=True)
class GradeResult:
    outcome: str            # correct | incorrect | unattempted | dropped | ungraded
    is_correct: bool | None
    marks: float


def _is_blank(resp: str | None) -> bool:
    return resp is None or str(resp).strip() == ""


def grade(rule: dict, response: str | None, marks_correct: float, marks_incorrect: float) -> GradeResult:
    rt = rule["rule_type"]
    if rt == "dropped":
        # Assumption (configurable via award_policy): dropped item credited to every candidate.
        return GradeResult("dropped", True, marks_correct)
    if rt == "unresolved":
        return GradeResult("ungraded", None, 0.0)
    if _is_blank(response):
        return GradeResult("unattempted", None, 0.0)
    resp = str(response).strip()

    if rt in ("single_option", "multi_option"):
        ok = resp in rule["option_ids"]
    elif rt in ("numeric_exact", "numeric_set"):
        try:
            ok = normalize_number(resp) in rule["values"]
        except AnswerRuleError:
            ok = False
    elif rt == "numeric_range":
        try:
            d = _dec(resp)
            ok = _dec(rule["min"]) <= d <= _dec(rule["max"])
        except AnswerRuleError:
            ok = False
    elif rt == "open_rule":
        if rule.get("condition") != "non_negative_integer":
            raise AnswerRuleError(f"unknown open_rule condition {rule.get('condition')!r}")
        try:
            d = _dec(resp)
            ok = d == d.to_integral_value() and d >= 0
        except AnswerRuleError:
            ok = False
    else:
        raise AnswerRuleError(f"unknown rule_type {rt!r}")
    return GradeResult("correct", True, marks_correct) if ok else GradeResult("incorrect", False, marks_incorrect)
