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
