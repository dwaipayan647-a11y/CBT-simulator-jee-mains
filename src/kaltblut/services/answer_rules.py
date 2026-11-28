"""Structured answer rules: build from raw key text, never assume a single integer."""
from __future__ import annotations

import re
from decimal import Decimal, InvalidOperation

RULE_TYPES = ("single_option", "multi_option", "numeric_exact", "numeric_set", "dropped", "open_rule", "unresolved")


class AnswerRuleError(ValueError):
    pass


def _dec(s: str) -> Decimal:
    try:
        return Decimal(s.strip())
    except InvalidOperation as exc:
        raise AnswerRuleError(f"not a number: {s!r}") from exc


def normalize_number(s: str) -> str:
    """Canonical string for a numeric value ('120.0' -> '120')."""
    d = _dec(s)
    if d == d.to_integral_value():
        return str(int(d))
    return format(d.normalize(), "f")


def build_rule(raw: str, question_type: str, option_ids: list[str]) -> dict:
    raw_n = re.sub(r"\s+", " ", raw).strip()
    base = {"raw_key_value": raw_n}
    low = raw_n.lower()
    if low in ("dropped", "drop"):
        return {"rule_type": "dropped", "award_policy": "all_candidates", **base}
    if question_type == "MCQ":
        toks = [t.strip() for t in re.split(r"(?:,|\bor\b|&|/|\s)+", raw_n, flags=re.I) if t.strip()]
        if not toks or not all(t.isdigit() for t in toks):
            raise AnswerRuleError(f"MCQ key {raw_n!r} is not a list of option ids")
        missing = [t for t in toks if t not in option_ids]
        if missing:
            raise AnswerRuleError(f"MCQ key option id(s) {missing} not among question options {option_ids}")
        if len(set(toks)) != len(toks):
            raise AnswerRuleError(f"duplicate option ids in key {raw_n!r}")
        return {"rule_type": "single_option" if len(toks) == 1 else "multi_option", "option_ids": toks, **base}
    if question_type == "SA":
        if re.sub(r"[\s-]", "", low) == "anynonnegativeinteger":
            return {"rule_type": "open_rule", "condition": "non_negative_integer", **base}
        parts = re.split(r"\s+or\s+", raw_n, flags=re.I)
        try:
            vals = [normalize_number(p) for p in parts]
        except AnswerRuleError as exc:
            raise AnswerRuleError(f"unrecognised SA key {raw_n!r}") from exc
        rt = "numeric_exact" if len(vals) == 1 else "numeric_set"
        return {"rule_type": rt, "values": vals, "tolerance": 0.0, **base}
    raise AnswerRuleError(f"unsupported question type {question_type!r}")
