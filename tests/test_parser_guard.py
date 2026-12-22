import pymupdf
import pytest

from kaltblut.ingestion.question_paper_parser import QuestionPaperParseError, parse_question_paper


def _png_bytes(w: int = 20, h: int = 12, color: tuple[int, int, int] = (200, 50, 50)) -> bytes:
    pix = pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, w, h), False)
    pix.set_rect(pix.irect, color)
    return pix.tobytes("png")


def test_unrecognised_paper_fails_without_writing_media(tmp_path):
    pdf = tmp_path / "bad.pdf"
    doc = pymupdf.open()
    doc.new_page().insert_text((72, 72), "Question Paper Name :\nSomething Unrelated")
    doc.save(str(pdf))
    media = tmp_path / "media"
    with pytest.raises(QuestionPaperParseError):
        parse_question_paper(pdf, media)
    assert not media.exists() or not any(media.rglob("*"))


def test_scanned_image_only_pdf_gives_clear_error(tmp_path):
    pdf = tmp_path / "scan.pdf"
    doc = pymupdf.open()
    doc.new_page().insert_text((72, 72), "Cover page")
    p2 = doc.new_page()
    p2.insert_image(pymupdf.Rect(10, 10, 200, 200), stream=_png_bytes(100, 100))
    doc.save(str(pdf))
    with pytest.raises(QuestionPaperParseError, match="no selectable text layer"):
        parse_question_paper(pdf, tmp_path / "media")


def test_bilingual_pdf_keeps_only_english_and_handles_stacked_options(tmp_path):
    """Simulates a bilingual NTA PDF where each Question Id appears twice (English, then Hindi)
    and an option image sits directly below its Option Id label (like Q52 in 2025 Apr 3 Shift 1)."""
    pdf = tmp_path / "bilingual.pdf"
    doc = pymupdf.open()
    p = doc.new_page()
    p.insert_text((40, 40), "Question Paper Name :\nB Tech 3rd Apr 2025 Shift 1 Domestic")
    p.insert_text((40, 75), "Duration :\n180\nTotal Marks :\n300")
    p.insert_text((40, 130), "Mathematics Section A")
    p.insert_text((40, 148), "Section Id :\n34757743")

    # English Q1 (stacked option image below label for option 1, inline for option 2..4)
    p.insert_text((40, 185), "Question Number : 1 Question Id : 347577526 Question Type : MCQ")
    en_stem = _png_bytes(60, 20, (10, 10, 200))
    p.insert_image(pymupdf.Rect(40, 195, 200, 220), stream=en_stem)
    p.insert_text((40, 235), "Options :")
    p.insert_text((40, 252), "3475771786.")
    p.insert_image(pymupdf.Rect(40, 260, 180, 280), stream=_png_bytes(40, 12, (0, 128, 0)))  # below label
    p.insert_text((40, 300), "3475771787.")
    p.insert_image(pymupdf.Rect(120, 290, 160, 305), stream=_png_bytes(40, 12, (0, 128, 0)))  # inline
    p.insert_text((40, 325), "3475771788.")
    p.insert_image(pymupdf.Rect(120, 315, 160, 330), stream=_png_bytes(40, 12, (0, 128, 0)))
    p.insert_text((40, 350), "3475771789.")
    p.insert_image(pymupdf.Rect(120, 340, 160, 355), stream=_png_bytes(40, 12, (0, 128, 0)))

    # Hindi duplicate of Q1 (same Question Id — must be completely skipped)
    p.insert_text((40, 400), "Question Number : 1 Question Id : 347577526 Question Type : MCQ")
    hi_stem = _png_bytes(60, 20, (200, 0, 0))
    p.insert_image(pymupdf.Rect(40, 410, 200, 435), stream=hi_stem)
    p.insert_text((40, 450), "Options :")
    p.insert_text((40, 470), "3475771786.")
    p.insert_image(pymupdf.Rect(120, 460, 160, 475), stream=hi_stem)
    doc.save(str(pdf))

    media = tmp_path / "media"
    parsed = parse_question_paper(pdf, media)
    assert parsed.exam_date == "2025-04-03" and parsed.shift == "First"
    assert len(parsed.questions) == 1
    q1 = parsed.questions[0]
    assert q1.question_id == "347577526"
    assert len(q1.media_paths) == 1
    assert len(q1.options) == 4
    assert all(len(o.media_paths) == 1 for o in q1.options)
    # Verify English stem was saved, not overwritten by Hindi
    assert (media / q1.media_paths[0]).read_bytes() == en_stem


def test_answer_key_2025_header_variants_and_interleaved_columns(tmp_path):
    """Verifies '(Session 2)', 'As on 18.04.2025', 'Shift : 1', 'Domestic', and row-interleaved 3-col streams."""
    from kaltblut.ingestion.answer_key_parser import parse_answer_key
    from kaltblut.services.answer_rules import build_rule

    pdf = tmp_path / "key_2025.pdf"
    doc = pymupdf.open()

    # Page 1: Cover / Public Notice (should be skipped cleanly)
    doc.new_page().insert_text((72, 72), "NATIONAL TESTING AGENCY\nPUBLIC NOTICE\nFinal Answer Keys for JEE (Main) - 2025 (Session 2)")

    # Page 2: 3-column key with '(Session 2)', 'As on 18.04.2025', 'Shift : 1', no 'For Centers in India'
    p = doc.new_page()
    p.insert_text((60, 30), "Joint Entrance Examination (JEE) Main – 2025 (Session 2)")
    p.insert_text((180, 46), "FINAL ANSWER KEY (As on 18.04.2025)")
    p.insert_text((100, 64), "Exam Date : 03-04-2025")
    p.insert_text((320, 64), "Shift : Shift 1")
    # 3 subject headers at same y=90
    p.insert_text((30, 90), "( MATHEMATICS )")
    p.insert_text((220, 90), "( PHYSICS )")
    p.insert_text((410, 90), "( CHEMISTRY )")
    # Insert row-by-row across columns (interleaved stream order!)
    p.insert_text((20, 115), "347577526")
    p.insert_text((85, 115), "3475771788")
    p.insert_text((210, 115), "347577551")
    p.insert_text((275, 115), "3475771871 & 3475771872")
    p.insert_text((400, 115), "347577576")
    p.insert_text((465, 115), "Drop")

    # Page 3: Same date & shift, disjoint QIDs, no explicit center label -> auto-disambiguated as Outside India
    p3 = doc.new_page()
    p3.insert_text((100, 50), "Exam Date : 03.04.2025   Shift : First")
    p3.insert_text((30, 90), "( MATHEMATICS )")
    p3.insert_text((20, 115), "999999001   999999101")
    doc.save(str(pdf))

    shifts = parse_answer_key(pdf)
    assert len(shifts) == 2
    s_in, s_out = shifts
    assert (s_in.scope.exam_year, s_in.scope.session, s_in.scope.exam_date, s_in.scope.shift, s_in.scope.center_type) == (
        2025, "2", "2025-04-03", "First", "India"
    )
    by_qid = {e.question_id: e for e in s_in.entries}
    assert by_qid["347577526"].subject == "Mathematics" and by_qid["347577526"].raw_answer == "3475771788"
    assert by_qid["347577551"].subject == "Physics"
    assert by_qid["347577576"].subject == "Chemistry"
    assert build_rule(by_qid["347577551"].raw_answer, "MCQ", ["3475771871", "3475771872", "3475771873"])["rule_type"] == "multi_option"
    assert build_rule(by_qid["347577576"].raw_answer, "MCQ", ["1", "2"])["rule_type"] == "dropped"
    assert s_out.scope.center_type == "Outside India"


def test_answer_key_row_table_layout(tmp_path):
    """Verifies row-wise NTA Answer Key tables (both single-span rows, multi-cell rows, and 2-up side-by-side rows)."""
    from kaltblut.ingestion.answer_key_parser import AnswerKeyParseError, parse_answer_key

    pdf = tmp_path / "row_key.pdf"
    doc = pymupdf.open()
    p = doc.new_page()
    p.insert_text((50, 40), "JEE (Main) - 2025 Session 2 Final Answer Key")
    p.insert_text((40, 70), "Sno  Subject  Exam Date  Shift  Question ID  Correct Option ID")
    # Single-span row
    p.insert_text((40, 95), "1  Mathematics  03.04.2025  1  347577526  3475771788")
    # Separate cell spans on one row (must NOT confuse 'Physics' cell with a stacked-column heading)
    p.insert_text((40, 115), "2")
    p.insert_text((65, 115), "Physics")
    p.insert_text((130, 115), "03.04.2025")
    p.insert_text((210, 115), "1")
    p.insert_text((240, 115), "347577551")
    p.insert_text((320, 115), "3475771872")
    # Second shift row + 2-up side-by-side row
    p.insert_text((40, 140), "1  Chemistry  03.04.2025  2  347577900  42   2  Mathematics  03.04.2025  2  347577901  7")
    doc.save(str(pdf))

    shifts = parse_answer_key(pdf)
    assert len(shifts) == 2
    assert shifts[0].scope.exam_date == "2025-04-03" and shifts[0].scope.shift == "First"
    assert len(shifts[0].entries) == 2
    assert shifts[1].scope.shift == "Second"
    assert [(e.question_id, e.raw_answer) for e in shifts[1].entries] == [("347577900", "42"), ("347577901", "7")]

    # Guard: uploading a Question Paper PDF in place of an Answer Key gives a clear error
    qp_pdf = tmp_path / "wrong_slot.pdf"
    doc2 = pymupdf.open()
    doc2.new_page().insert_text((40, 40), "Question Paper Name : B Tech\nOption Shuffling : Yes")
    doc2.save(str(qp_pdf))
    with pytest.raises(AnswerKeyParseError, match="looks like a Question Paper PDF"):
        parse_answer_key(qp_pdf)


def _broken_icon_bytes() -> bytes:
    """14x16 icon with green hill + blue sky matching Chromium's broken-image placeholder."""
    pix = pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, 14, 16), False)
    pix.set_rect(pymupdf.IRect(0, 0, 14, 8), (60, 130, 220))   # blue sky
    pix.set_rect(pymupdf.IRect(0, 8, 14, 16), (40, 170, 60))   # green hill
    return pix.tobytes("png")


def test_split_headers_text_stems_and_bilingual_broken_icon_recovery(tmp_path):
    """Verifies split Question headers across page breaks, prefixed Section headers,
    plain-text stems/options, and broken-placeholder recovery from bilingual duplicates."""
    pdf = tmp_path / "split_and_broken.pdf"
    doc = pymupdf.open()

    p1 = doc.new_page()
    p1.insert_text((40, 40), "Question Paper Name : B Tech 23rd Jan 2025 Shift 2")
    p1.insert_text((40, 60), "Duration : 180\nTotal Marks : 300")
    p1.insert_text((40, 90), "Section : Chemistry Section A")
    p1.insert_text((40, 110), "Section Id : 991")

    # Q1: English option 2 has a broken placeholder icon; Hindi duplicate has the real option image
    p1.insert_text((40, 140), "Question Number : 1 Question Id : 656445427 Question Type : MCQ")
    p1.insert_image(pymupdf.Rect(40, 150, 160, 170), stream=_png_bytes(50, 15, (20, 20, 20)))
    p1.insert_text((40, 185), "Options :")
    p1.insert_text((40, 200), "6564451450.")
    p1.insert_image(pymupdf.Rect(120, 190, 160, 205), stream=_png_bytes(30, 12, (30, 30, 30)))
    p1.insert_text((40, 220), "6564451451.")
    p1.insert_image(pymupdf.Rect(120, 210, 134, 226), stream=_broken_icon_bytes())
    p1.insert_text((40, 240), "6564451452. Inline option text")
    p1.insert_text((40, 260), "6564451453.")
    p1.insert_image(pymupdf.Rect(120, 250, 160, 265), stream=_png_bytes(30, 12, (30, 30, 30)))

    # Hindi repeat of Q1 with intact image on option 6564451451
    real_opt2 = _png_bytes(45, 14, (10, 80, 10))
    p1.insert_text((40, 300), "Question Number : 1 Question Id : 656445427 Question Type : MCQ")
    p1.insert_image(pymupdf.Rect(40, 310, 160, 330), stream=_png_bytes(50, 15, (180, 0, 0)))
    p1.insert_text((40, 345), "Options :")
    p1.insert_text((40, 365), "6564451451.")
    p1.insert_image(pymupdf.Rect(120, 355, 165, 370), stream=real_opt2)

    # Bottom of page 1: Q2 header split across page break!
    p1.insert_text((40, 760), "Question Number : 2 Question Id : 656445428")

    p2 = doc.new_page()
    p2.insert_text((40, 40), "Question Type : SA Display Question Number : Yes")
    p2.insert_text((40, 60), "Correct Marks : 4 Wrong Marks : 1")
    p2.insert_text((40, 80), "Find the molarity of the given solution.")
    p2.insert_text((40, 100), "Response Type : Numeric\nPossible Answers :\n1")
    doc.save(str(pdf))

    media = tmp_path / "media"
    parsed = parse_question_paper(pdf, media)
    assert len(parsed.questions) == 2
    q1, q2 = parsed.questions
    assert q1.subject == "Chemistry" and q1.section_id == "991"
    assert len(q1.options) == 4
    assert (media / q1.options[1].media_paths[0]).read_bytes() == real_opt2
    assert q1.options[2].option_text == "Inline option text"
    assert not q1.review_flag

    assert q2.question_number == 2 and q2.question_id == "656445428" and q2.question_type == "SA"
    assert q2.prompt_text == "Find the molarity of the given solution."
    assert not q2.review_flag


def test_answer_key_as_on_colon_and_zero_question_paper_cleanup(tmp_path):
    from kaltblut.ingestion.answer_key_parser import parse_answer_key

    # 1. 'As on : 18.04.2025' with colon must not shadow 'Exam Date : 04.04.2025'
    kpdf = tmp_path / "as_on_colon.pdf"
    kdoc = pymupdf.open()
    kp = kdoc.new_page()
    kp.insert_text((50, 30), "FINAL ANSWER KEYS AS ON : 18.04.2025")
    kp.insert_text((50, 55), "Exam Date : 04.04.2025   Shift : First")
    kp.insert_text((40, 85), "Mathematics")
    kp.insert_text((40, 110), "347577151   347577512")
    kdoc.save(str(kpdf))
    shifts = parse_answer_key(kpdf)
    assert shifts[0].scope.exam_date == "2025-04-04"

    # 2. Paper with valid title/date but 0 questions fails cleanly and leaves no media directory
    ppdf = tmp_path / "empty_qs.pdf"
    pdoc = pymupdf.open()
    pdoc.new_page().insert_text((40, 40), "Question Paper Name : B Tech 4th Apr 2025 Shift 1")
    pdoc.new_page().insert_text((40, 40), "Mathematics Section A\nJust instructions, no question blocks at all here.")
    pdoc.save(str(ppdf))
    media = tmp_path / "media_clean"
    with pytest.raises(QuestionPaperParseError, match="No valid NTA questions"):
        parse_question_paper(ppdf, media)
    assert not media.exists() or not any(media.iterdir())
