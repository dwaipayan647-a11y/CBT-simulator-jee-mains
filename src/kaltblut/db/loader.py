"""Write a parsed+linked paper into the static question bank (one transaction)."""
from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone

from ..ingestion.models import ParsedPaper
from ..services.linker import LinkedPaper


class PaperAlreadyIngested(RuntimeError):
    pass


def load_paper(conn: sqlite3.Connection, paper: ParsedPaper, linked: LinkedPaper, key_pdf: str | None = None) -> int:
    key_pdf = key_pdf or paper.source_pdf  # answer key is embedded in the paper PDF
    s = linked.scope
    if paper.duration_minutes is None or paper.total_marks is None:
        raise ValueError("paper is missing duration/total marks; refusing to invent them")
    by_id = {q.question_id: q for q in linked.questions}
    if set(by_id) != {q.question_id for q in paper.questions}:
        raise ValueError("linked paper and parsed paper question ids differ")
    now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%fZ")
    try:
        with conn:
            cur = conn.execute(
                "INSERT INTO papers (exam_year, session, exam_date, shift, center_type, paper_name, source_pdf,"
                " key_pdf, duration_minutes, total_marks, ingested_at) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                (s["exam_year"], s["session"], s["exam_date"], s["shift"], s["center_type"], paper.paper_name,
                 paper.source_pdf, key_pdf, paper.duration_minutes, paper.total_marks, now))
            paper_id = cur.lastrowid
            for q in paper.questions:
                lq = by_id[q.question_id]
                correct_ids = set(lq.answer_rule.get("option_ids", []))
                qc = conn.execute(
                    "INSERT INTO questions (paper_id, question_id, subject, section_name, section_id,"
                    " question_number, question_type, prompt_text, media_paths_json, answer_rule_json,"
                    " marks_correct, marks_incorrect, review_flag, review_notes) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                    (paper_id, q.question_id, q.subject, q.section_name, q.section_id, q.question_number,
                     q.question_type, q.prompt_text, json.dumps(q.media_paths), json.dumps(lq.answer_rule),
                     lq.marks_correct, lq.marks_incorrect, int(lq.review_flag),
                     "; ".join(dict.fromkeys(q.review_notes + lq.notes)) or None))
                for o in q.options:
                    conn.execute(
                        "INSERT INTO options (question_pk, option_id, option_label, display_order, option_text,"
                        " media_paths_json, is_correct) VALUES (?,?,?,?,?,?,?)",
                        (qc.lastrowid, o.option_id, o.option_label, o.display_order, o.option_text,
                         json.dumps(o.media_paths), int(o.option_id in correct_ids)))
    except sqlite3.IntegrityError as exc:
        if "UNIQUE constraint failed: papers." in str(exc):
            raise PaperAlreadyIngested(f"paper scope {s} is already ingested: {exc}") from exc
        raise ValueError(f"paper data violates database constraints: {exc}") from exc
    return paper_id
