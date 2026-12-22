"""Build answer rules and marking scheme for a parsed paper (answers come from the paper itself)."""
from __future__ import annotations

from dataclasses import dataclass, field

from ..ingestion.models import ParsedPaper
from .answer_rules import AnswerRuleError, build_rule

# Explicit marking assumption (see README / Step 1 questions); change here, not in code paths.
MARKS_CORRECT = 4.0
MARKS_INCORRECT = -1.0
SUPPORTED_SUBJECTS = {"Mathematics", "Physics", "Chemistry"}


class LinkError(ValueError):
    pass


@dataclass
class LinkedQuestion:
    question_number: int
    question_id: str
    subject: str
    question_type: str
    answer_rule: dict
    marks_correct: float
    marks_incorrect: float
    review_flag: bool
    notes: list[str] = field(default_factory=list)


@dataclass
class LinkedPaper:
    scope: dict
    questions: list[LinkedQuestion]
    diagnostics: list[str]


def link(paper: ParsedPaper) -> LinkedPaper:
    """Turn each question's printed answer into a structured answer rule."""
    if not paper.questions:
        raise LinkError("parsed paper contains 0 questions")
    diags: list[str] = []
    out: list[LinkedQuestion] = []
    for q in paper.questions:
        if q.subject not in SUPPORTED_SUBJECTS:
            raise LinkError(f"unsupported subject {q.subject!r} for Q{q.question_number}")
        notes: list[str] = []
        flag = q.review_flag
        try:
            rule = build_rule(q.raw_answer, q.question_type, [o.option_id for o in q.options])
        except AnswerRuleError as exc:
            rule = {"rule_type": "unresolved", "raw_key_value": q.raw_answer, "error": str(exc)}
            notes.append(str(exc))
            flag = True
        if notes:
            diags.extend(f"Q{q.question_number}: {n}" for n in notes)
        out.append(LinkedQuestion(q.question_number, q.question_id, q.subject, q.question_type, rule,
                                  MARKS_CORRECT, MARKS_INCORRECT, flag, notes))
    scope = {"exam_year": paper.exam_year, "session": paper.session, "exam_date": paper.exam_date,
             "shift": paper.shift, "center_type": "India"}
    return LinkedPaper(scope, out, diags)
