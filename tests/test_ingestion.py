from pathlib import Path

import pytest

from kaltblut.ingestion.answer_key_parser import parse_answer_key
from kaltblut.ingestion.question_paper_parser import parse_question_paper
from kaltblut.services.answer_rules import AnswerRuleError, build_rule
from kaltblut.services.grader import grade
from kaltblut.services.linker import LinkError, link, select_key_shift

ROOT = Path(__file__).resolve().parents[1]
KEY = ROOT / "data/raw/20260420409057044.pdf"
PAPER = ROOT / "data/raw/JEE-Main-2026-Question-Paper-B-Tech-2nd-Apr-Shift-2.pdf"
needs_pdfs = pytest.mark.skipif(not (KEY.exists() and PAPER.exists()), reason="sample PDFs not in data/raw")

OPTS = ["11", "12", "13", "14"]


# ---- answer rules -------------------------------------------------------
def test_rule_single_option():
    r = build_rule("13", "MCQ", OPTS)
    assert r["rule_type"] == "single_option" and r["option_ids"] == ["13"]


def test_rule_multi_option():
    assert build_rule("11, 14", "MCQ", OPTS)["rule_type"] == "multi_option"


def test_rule_mcq_option_not_in_question_is_error():
    with pytest.raises(AnswerRuleError):
        build_rule("99", "MCQ", OPTS)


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
    rule = build_rule("13", "MCQ", OPTS)
    assert grade(rule, "13", 4, -1).marks == 4
    assert grade(rule, "11", 4, -1).marks == -1
    assert grade(rule, None, 4, -1).outcome == "unattempted"
    assert grade(rule, "  ", 4, -1).marks == 0


def test_grade_multi_option_accepts_either():
    rule = build_rule("11, 14", "MCQ", OPTS)
    assert grade(rule, "11", 4, -1).is_correct and grade(rule, "14", 4, -1).is_correct
    assert not grade(rule, "12", 4, -1).is_correct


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
    assert grade(rule, None, 4, -1).marks == 4 and grade(rule, "11", 4, -1).outcome == "dropped"


# ---- real answer key ----------------------------------------------------
@pytest.fixture(scope="module")
def key_shifts():
    return parse_answer_key(KEY)


@needs_pdfs
def test_key_has_18_unique_scopes_each_75_entries(key_shifts):
    assert len(key_shifts) == 18
    assert len({s.scope for s in key_shifts}) == 18
    assert all(len(s.entries) == 75 and not s.diagnostics for s in key_shifts)


@needs_pdfs
def test_key_special_values_found(key_shifts):
    raw = {(s.scope.center_type, s.scope.exam_date, s.scope.shift, e.question_id): e.raw_answer
           for s in key_shifts for e in s.entries}
    assert raw[("India", "2026-04-02", "Second", "691121151")] == "691121514"
    assert raw[("India", "2026-04-02", "Second", "691121171")] == "120"
    vals = list(raw.values())
    assert "Dropped" in vals
    assert any(v.replace(" ", "") == "41or42" for v in vals)
    assert any("non -negative" in v for v in vals)
    assert any("," in v for v in vals)  # multi-option MCQ answers


@needs_pdfs
def test_same_question_id_never_collides_across_scopes(key_shifts):
    india = next(s for s in key_shifts if s.scope.center_type == "India" and s.scope.shift == "Second"
                 and s.scope.exam_date == "2026-04-02")
    outside = next(s for s in key_shifts if s.scope.center_type != "India" and s.scope.shift == "Second"
                   and s.scope.exam_date == "2026-04-02")
    assert {e.question_id for e in india.entries}.isdisjoint({e.question_id for e in outside.entries})


# ---- real paper + linking ----------------------------------------------
@pytest.fixture(scope="module")
def paper(tmp_path_factory):
    return parse_question_paper(PAPER, tmp_path_factory.mktemp("media"))


@needs_pdfs
def test_paper_structure(paper):
    assert (paper.exam_date, paper.shift, paper.duration_minutes, paper.total_marks) == ("2026-04-02", "Second", 180, 300)
    assert [q.question_number for q in paper.questions] == list(range(1, 76))
    assert paper.questions[0].question_id == "691121151" and paper.questions[-1].question_id == "691121225"
    for q in paper.questions:
        assert q.media_paths, q.question_id
        if q.question_type == "MCQ":
            assert len(q.options) == 4 and all(o.media_paths for o in q.options)
        else:
            assert q.options == []
    assert paper.questions[0].options[3].option_id == "691121514"


@needs_pdfs
def test_cross_page_question_gets_stem_from_next_page(paper):
    q8 = next(q for q in paper.questions if q.question_number == 8)  # header p4, stem+options p5
    assert len(q8.media_paths) == 1 and len(q8.options) == 4


@needs_pdfs
def test_link_infers_india_scope_and_resolves_all(paper, key_shifts):
    linked = link(paper, key_shifts)
    assert linked.scope["center_type"] == "India"
    assert all(q.answer_rule["rule_type"] != "unresolved" for q in linked.questions)
    q1 = linked.questions[0]
    assert q1.answer_rule["option_ids"] == ["691121514"]


@needs_pdfs
def test_link_fails_when_ids_do_not_match(paper, key_shifts):
    only_outside = [s for s in key_shifts if s.scope.center_type != "India"]
    with pytest.raises(LinkError):
        select_key_shift(paper, only_outside)


def test_rule_mcq_remarks_and_wrapped_multi_answers():
    raw = "11 (for all medium) & 12 (also for Hindi & Gujarati)"
    r = build_rule(raw, "MCQ", ["11", "12", "13", "14"])
    assert r["rule_type"] == "multi_option" and r["option_ids"] == ["11", "12"]


def test_grade_non_finite_numeric_response_is_incorrect_not_crash():
    rule = build_rule("5", "SA", [])
    for bad in ("Infinity", "NaN", "-Infinity"):
        assert grade(rule, bad, 4.0, -1.0).outcome == "incorrect"
    open_rule = build_rule("Any non-negative Integer", "SA", [])
    assert grade(open_rule, "NaN", 4.0, -1.0).outcome == "incorrect"


def test_sa_numeric_range_and_comma_sets_and_truncated_link_guard():
    from kaltblut.ingestion.models import KeyEntry, KeyScope, KeyShift, ParsedPaper, ParsedQuestion

    rng = build_rule("2.5 to 2.7", "SA", [])
    assert rng["rule_type"] == "numeric_range"
    assert grade(rng, "2.6", 4, -1).is_correct
    assert not grade(rng, "2.8", 4, -1).is_correct

    s_comma = build_rule("38, -38 (both accepted)", "SA", [])
    assert s_comma["rule_type"] == "numeric_set" and s_comma["values"] == ["38", "-38"]

    # Truncated paper (2 of 75 questions) is rejected rather than silently linked
    entries = [KeyEntry(str(1000 + i), "Mathematics", "1") for i in range(75)]
    ks = KeyShift(KeyScope(2025, "1", "2025-01-28", "First", "India"), 1, entries)
    trunc_paper = ParsedPaper(
        "Truncated", "2025-01-28", "First", 180, 300, "t.pdf",
        [ParsedQuestion(1, "1000", "SA", "Mathematics", "Mathematics Section A", "1"),
         ParsedQuestion(2, "1001", "SA", "Mathematics", "Mathematics Section A", "1")],
    )
    with pytest.raises(LinkError, match="truncated"):
        link(trunc_paper, [ks])

    # Unsupported B.Arch subject is rejected cleanly with LinkError
    barch_shift = KeyShift(
        KeyScope(2025, "1", "2025-01-30", "First", "India"), 1,
        [KeyEntry("2000", "Drawing", "1")],
    )
    barch_paper = ParsedPaper(
        "BArch", "2025-01-30", "First", 180, 400, "b.pdf",
        [ParsedQuestion(1, "2000", "SA", "Mathematics", "Mathematics", "1")],
    )
    with pytest.raises(LinkError, match="unsupported subject"):
        link(barch_paper, [barch_shift])
