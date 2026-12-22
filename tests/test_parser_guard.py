import pymupdf
import pytest

from kaltblut.ingestion.question_paper_parser import QuestionPaperParseError, parse_question_paper


def _pdf(tmp_path, pages: list[str], name="x.pdf"):
    doc = pymupdf.open()
    for t in pages:
        doc.new_page().insert_text((72, 72), t)
    path = tmp_path / name
    doc.save(str(path))
    return path


def test_unrecognised_paper_fails_without_writing_media(tmp_path):
    pdf = _pdf(tmp_path, ["Something unrelated", "b", "c"])
    media = tmp_path / "media"
    with pytest.raises(QuestionPaperParseError, match="cover page"):
        parse_question_paper(pdf, media)
    assert not media.exists() or not any(media.rglob("*"))


def test_missing_answer_key_page_is_rejected(tmp_path):
    pdf = _pdf(tmp_path, ["JEE Main 2026 (Online) 6th April Evening Shift", "page", "page"])
    with pytest.raises(QuestionPaperParseError, match="Answer Key"):
        parse_question_paper(pdf, tmp_path / "media")


def test_not_a_pdf_is_a_parse_error(tmp_path):
    bad = tmp_path / "bad.pdf"
    bad.write_bytes(b"not a pdf")
    with pytest.raises(QuestionPaperParseError):
        parse_question_paper(bad, tmp_path / "media")
