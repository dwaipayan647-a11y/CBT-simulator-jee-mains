import pymupdf
import pytest

from kaltblut.ingestion.question_paper_parser import QuestionPaperParseError, parse_question_paper


def test_unrecognised_paper_fails_without_writing_media(tmp_path):
    pdf = tmp_path / "bad.pdf"
    doc = pymupdf.open()
    doc.new_page().insert_text((72, 72), "Question Paper Name :\nSomething Unrelated")
    doc.save(str(pdf))
    media = tmp_path / "media"
    with pytest.raises(QuestionPaperParseError):
        parse_question_paper(pdf, media)
    assert not media.exists() or not any(media.rglob("*"))
