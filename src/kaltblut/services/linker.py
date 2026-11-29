"""Link a parsed paper to its answer key using scoped identity, never display number."""
from __future__ import annotations

from dataclasses import dataclass, field

from ..ingestion.models import KeyShift, ParsedPaper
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


def select_key_shift(paper: ParsedPaper, shifts: list[KeyShift]) -> KeyShift:
    """Pick the key shift matching date+shift whose question-id set equals the paper's.

    The paper PDF does not state India vs Outside India, so center scope is inferred from
    exact id-set equality (ids differ between scopes) and must be unique.
    """
    cands = [s for s in shifts if s.scope.exam_date == paper.exam_date and s.scope.shift == paper.shift]
    if not cands:
        avail = ", ".join(sorted({f"{s.scope.exam_date} ({s.scope.shift})" for s in shifts}))
        raise LinkError(
            f"no key shift for date={paper.exam_date} shift={paper.shift} (available in key: {avail or 'none'})"
        )
    if not paper.questions:
        raise LinkError("parsed paper contains 0 questions")
    paper_ids = {q.question_id for q in paper.questions}
    exact = [s for s in cands if {e.question_id for e in s.entries} == paper_ids]
    if len(exact) == 1:
        return exact[0]
    superset = [s for s in cands if paper_ids and paper_ids.issubset({e.question_id for e in s.entries})]
    if len(superset) == 1:
        ks = superset[0]
        if len(ks.entries) >= 50 and len(paper_ids) < int(0.8 * len(ks.entries)):
            raise LinkError(
                f"paper appears truncated or incomplete: extracted only {len(paper_ids)} "
                f"of {len(ks.entries)} questions in shift key"
            )
        return ks
    overlap = {f"{s.scope.center_type}": len(paper_ids & {e.question_id for e in s.entries}) for s in cands}
    raise LinkError(f"expected exactly one key scope with identical question ids; overlaps={overlap}")


def link(paper: ParsedPaper, shifts: list[KeyShift]) -> LinkedPaper:
    ks = select_key_shift(paper, shifts)
    diags: list[str] = list(ks.diagnostics)
    key = {}
    for e in ks.entries:
        if e.question_id in key:
            raise LinkError(f"duplicate key entry {e.question_id}")
        key[e.question_id] = e
    paper_id_set = {q.question_id for q in paper.questions}
    missing_in_paper = [e.question_id for e in ks.entries if e.question_id not in paper_id_set]
    if missing_in_paper:
        diags.append(
            f"paper is missing {len(missing_in_paper)} question(s) from answer key: {', '.join(missing_in_paper)}"
        )
    out: list[LinkedQuestion] = []
    for q in paper.questions:
        e = key[q.question_id]
        if e.subject not in SUPPORTED_SUBJECTS:
            raise LinkError(
                f"unsupported subject {e.subject!r} for {q.question_id} "
                f"(only B.E./B.Tech Mathematics, Physics, Chemistry papers are supported)"
            )
        notes: list[str] = []
        flag = q.review_flag
        if e.subject != q.subject:
            # The key is authoritative for scoped question ids; trust it but surface the discrepancy.
            notes.append(f"subject mismatch: paper={q.subject} key={e.subject}; using key subject")
            q.subject = e.subject
            flag = True
        try:
            rule = build_rule(e.raw_answer, q.question_type, [o.option_id for o in q.options])
        except AnswerRuleError as exc:
            rule = {"rule_type": "unresolved", "raw_key_value": e.raw_answer, "error": str(exc)}
            notes.append(str(exc)); flag = True
        if rule["rule_type"] in ("dropped", "multi_option", "open_rule", "numeric_set", "numeric_range"):
            notes.append(f"special key: {rule['rule_type']} ({rule['raw_key_value']})")
        if notes:
            diags.extend(f"Q{q.question_number} ({q.question_id}): {n}" for n in notes)
        out.append(LinkedQuestion(q.question_number, q.question_id, q.subject, q.question_type, rule,
                                  MARKS_CORRECT, MARKS_INCORRECT, flag, notes))
    s = ks.scope
    scope = {"exam_year": s.exam_year, "session": s.session, "exam_date": s.exam_date,
             "shift": s.shift, "center_type": s.center_type}
    return LinkedPaper(scope, out, diags)
