from pathlib import Path

import pytest

from kaltblut.ingestion.question_paper_parser import parse_question_paper
from kaltblut.services.answer_rules import AnswerRuleError, build_rule
from kaltblut.services.grader import grade
from kaltblut.services.linker import LinkError, link

ROOT = Path(__file__).resolve().parents[1]
PAPER = ROOT / "question-papers/JEE Main 2026 (Online) 6th April Evening Shift Question Paper with Answer Key.pdf"
PAPER_OOS = ROOT / "question-papers/JEE Main 2025 (Online) 22nd January Morning Shift Question Paper with Answer Key.pdf"
needs_pdfs = pytest.mark.skipif(not (PAPER.exists() and PAPER_OOS.exists()), reason="sample PDFs not in question-papers/")

OPTS = ["A", "B", "C", "D"]


# ---- answer rules -------------------------------------------------------
def test_rule_single_option():
    r = build_rule("C", "MCQ", OPTS)
    assert r["rule_type"] == "single_option" and r["option_ids"] == ["C"]


def test_rule_multi_option():
    assert build_rule("A, D", "MCQ", OPTS)["rule_type"] == "multi_option"


def test_rule_mcq_option_not_in_question_is_error():
    with pytest.raises(AnswerRuleError):
        build_rule("Z", "MCQ", OPTS)


def test_rule_numeric_variants():
    assert build_rule("120", "SA", [])["values"] == ["120"]
    r = build_rule("41   or 42", "SA", [])
    assert r["rule_type"] == "numeric_set" and r["values"] == ["41", "42"]


def test_rule_open_and_dropped_regardless_of_type():
    assert build_rule("Any non -negative Integer", "SA", [])["rule_type"] == "open_rule"
    assert build_rule("Dropped", "MCQ", OPTS)["rule_type"] == "dropped"
    assert build_rule("Dropped", "SA", [])["rule_type"] == "dropped"


def test_rule_garbage_sa_is_error():
    with pytest.raises(AnswerRuleError):
        build_rule("see note", "SA", [])


# ---- grading ------------------------------------------------------------
def test_grade_mcq():
    rule = build_rule("C", "MCQ", OPTS)
    assert grade(rule, "C", 4, -1).marks == 4
    assert grade(rule, "A", 4, -1).marks == -1
    assert grade(rule, None, 4, -1).outcome == "unattempted"
    assert grade(rule, "  ", 4, -1).marks == 0


def test_grade_multi_option_accepts_either():
    rule = build_rule("A, D", "MCQ", OPTS)
    assert grade(rule, "A", 4, -1).is_correct and grade(rule, "D", 4, -1).is_correct
    assert not grade(rule, "B", 4, -1).is_correct


def test_grade_numeric_normalisation():
    rule = build_rule("120", "SA", [])
    assert grade(rule, "120.0", 4, -1).is_correct
    assert grade(rule, "abc", 4, -1).outcome == "incorrect"
    s = build_rule("41 or 42", "SA", [])
    assert grade(s, "42", 4, -1).is_correct and not grade(s, "43", 4, -1).is_correct


def test_grade_open_rule():
    rule = build_rule("Any non -negative Integer", "SA", [])
    assert grade(rule, "0", 4, -1).is_correct
    assert not grade(rule, "-3", 4, -1).is_correct
    assert not grade(rule, "2.5", 4, -1).is_correct


def test_grade_dropped_awards_everyone():
    rule = build_rule("Dropped", "MCQ", OPTS)
    assert grade(rule, None, 4, -1).marks == 4 and grade(rule, "A", 4, -1).outcome == "dropped"


# ---- real paper (answer key embedded) ----------------------------------
@pytest.fixture(scope="module")
def paper(tmp_path_factory):
    return parse_question_paper(PAPER, tmp_path_factory.mktemp("media"))


@needs_pdfs
def test_paper_structure(paper):
    assert (paper.exam_year, paper.session, paper.exam_date, paper.shift) == (2026, "2", "2026-04-06", "Second")
    assert (paper.duration_minutes, paper.total_marks) == (180, 300)
    assert [q.question_number for q in paper.questions] == list(range(1, 76))
    assert [q.subject for q in paper.questions[::25]] == ["Chemistry", "Mathematics", "Physics"]
    for q in paper.questions:
        assert q.media_paths and q.raw_answer, q.question_id
        if q.question_type == "MCQ":
            assert [o.option_id for o in q.options] == list("ABCD") and all(o.media_paths for o in q.options)
            assert q.raw_answer in "ABCD"
        else:
            assert q.options == []
    assert not any(q.review_flag for q in paper.questions)


@needs_pdfs
def test_link_resolves_every_answer(paper):
    linked = link(paper)
    assert linked.scope["center_type"] == "India" and linked.scope["session"] == "2"
    assert all(q.answer_rule["rule_type"] != "unresolved" for q in linked.questions)
    assert linked.questions[0].answer_rule["option_ids"] == [paper.questions[0].raw_answer]


@needs_pdfs
def test_dropped_and_out_of_syllabus_questions(tmp_path):
    p = parse_question_paper(PAPER_OOS, tmp_path)
    assert len(p.questions) == 75
    by_n = {q.question_number: q for q in p.questions}
    assert by_n[44].raw_answer == "Dropped"           # "Scan QR" in the key
    assert link(p).questions[43].answer_rule["rule_type"] == "dropped"
    assert by_n[75].subject == "Chemistry" and by_n[75].question_type == "MCQ"  # out-of-syllabus question


def test_rule_mcq_remarks_and_wrapped_multi_answers():
    raw = "A (for all medium) & B (also for Hindi & Gujarati)"
    r = build_rule(raw, "MCQ", ["A", "B", "C", "D"])
    assert r["rule_type"] == "multi_option" and r["option_ids"] == ["A", "B"]


def test_grade_non_finite_numeric_response_is_incorrect_not_crash():
    rule = build_rule("5", "SA", [])
    for bad in ("Infinity", "NaN", "-Infinity"):
        assert grade(rule, bad, 4.0, -1.0).outcome == "incorrect"
    open_rule = build_rule("Any non-negative Integer", "SA", [])
    assert grade(open_rule, "NaN", 4.0, -1.0).outcome == "incorrect"


def test_sa_numeric_range_and_comma_sets_and_unsupported_subject():
    from kaltblut.ingestion.models import ParsedPaper, ParsedQuestion

    rng = build_rule("2.5 to 2.7", "SA", [])
    assert rng["rule_type"] == "numeric_range"
    assert grade(rng, "2.6", 4, -1).is_correct
    assert not grade(rng, "2.8", 4, -1).is_correct
    assert build_rule("2.5 - 2.7", "SA", [])["rule_type"] == "numeric_range"
    assert build_rule("-5", "SA", []) == {"rule_type": "numeric_exact", "values": ["-5"], "tolerance": 0.0, "raw_key_value": "-5"}
    assert build_rule("Bonus", "MCQ", OPTS)["rule_type"] == "dropped"

    s_comma = build_rule("38, -38 (both accepted)", "SA", [])
    assert s_comma["rule_type"] == "numeric_set" and s_comma["values"] == ["38", "-38"]

    bad = ParsedPaper("BArch", "2025-01-30", "First", 180, 400, "b.pdf",
                      [ParsedQuestion(1, "x-1", "SA", "Drawing", "Drawing", None, raw_answer="1")])
    with pytest.raises(LinkError, match="unsupported subject"):
        link(bad)
