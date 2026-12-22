"""Structured answer rules: build from raw key text, never assume a single integer."""
from __future__ import annotations

import re
from decimal import Decimal, InvalidOperation

RULE_TYPES = (
    "single_option", "multi_option", "numeric_exact", "numeric_set",
    "numeric_range", "dropped", "open_rule", "unresolved",
)


class AnswerRuleError(ValueError):
    pass


def _dec(s: str) -> Decimal:
    try:
        d = Decimal(s.strip())
    except InvalidOperation as exc:
        raise AnswerRuleError(f"not a number: {s!r}") from exc
    if not d.is_finite():  # NaN / Infinity would crash int()/comparisons downstream
        raise AnswerRuleError(f"not a finite number: {s!r}")
    return d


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
    if low in ("dropped", "drop", "bonus"):
        return {"rule_type": "dropped", "award_policy": "all_candidates", **base}
    if question_type == "MCQ":
        mcq_raw = re.sub(r"\([^)]*\)", " ", raw_n)  # drop remarks like "(for all medium)", "(also for Hindi)"
        toks = [t.strip().upper() for t in re.split(r"(?:,|\bor\b|\band\b|&|/|\s)+", mcq_raw, flags=re.I) if t.strip()]
        if not toks or not all(len(t) == 1 and t.isalpha() for t in toks):
            raise AnswerRuleError(f"MCQ key {raw_n!r} is not a list of option letters")
        missing = [t for t in toks if t not in option_ids]
        if missing:
            raise AnswerRuleError(f"MCQ key option id(s) {missing} not among question options {option_ids}")
        if len(set(toks)) != len(toks):
            raise AnswerRuleError(f"duplicate option ids in key {raw_n!r}")
        return {"rule_type": "single_option" if len(toks) == 1 else "multi_option", "option_ids": toks, **base}
    if question_type == "SA":
        sa_raw = re.sub(r"\([^)]*\)", " ", raw_n).strip()
        if re.sub(r"[\s-]", "", sa_raw.lower()) == "anynonnegativeinteger":
            return {"rule_type": "open_rule", "condition": "non_negative_integer", **base}
        m_rng = re.match(
            r"^\[?\s*([+-]?\d+(?:\.\d+)?)\s*(?:to|–|—|-)\s*([+-]?\d+(?:\.\d+)?)\s*\]?$",
            sa_raw,
            flags=re.I,
        )
        if m_rng:
            lo_d, hi_d = _dec(m_rng.group(1)), _dec(m_rng.group(2))
            if lo_d > hi_d:
                lo_d, hi_d = hi_d, lo_d
            return {
                "rule_type": "numeric_range",
                "min": normalize_number(str(lo_d)),
                "max": normalize_number(str(hi_d)),
                **base,
            }
        parts = [p.strip() for p in re.split(r"(?:\s+or\s+|\s+and\s+|,|&)+", sa_raw, flags=re.I) if p.strip()]
        if not parts:
            raise AnswerRuleError(f"unrecognised SA key {raw_n!r}")
        try:
            vals = list(dict.fromkeys(normalize_number(p) for p in parts))
        except AnswerRuleError as exc:
            raise AnswerRuleError(f"unrecognised SA key {raw_n!r}") from exc
        rt = "numeric_exact" if len(vals) == 1 else "numeric_set"
        return {"rule_type": rt, "values": vals, "tolerance": 0.0, **base}
    raise AnswerRuleError(f"unsupported question type {question_type!r}")
