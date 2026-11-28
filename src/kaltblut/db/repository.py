"""Query/repository functions. Parameterized SQL only."""
from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone


def now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%fZ")


def parse_iso(s: str) -> datetime:
    return datetime.strptime(s, "%Y-%m-%dT%H:%M:%fZ").replace(tzinfo=timezone.utc)


def list_papers(conn):
    return [dict(r) for r in conn.execute(
        "SELECT id, exam_year, session, exam_date, shift, center_type, paper_name, source_pdf, key_pdf,"
        " duration_minutes, total_marks, ingested_at FROM papers ORDER BY exam_date DESC, shift")]


def count_paper_attempts(conn, paper_id: int) -> int:
    return conn.execute("SELECT COUNT(*) FROM test_attempts WHERE paper_id = ?", (paper_id,)).fetchone()[0]


def get_paper_media_paths(conn, paper_id: int) -> list[str]:
    paths: set[str] = set()
    for (raw,) in conn.execute("SELECT media_paths_json FROM questions WHERE paper_id = ?", (paper_id,)):
        paths.update(json.loads(raw))
    for (raw,) in conn.execute(
        "SELECT o.media_paths_json FROM options o JOIN questions q ON q.id = o.question_pk WHERE q.paper_id = ?",
        (paper_id,),
    ):
        paths.update(json.loads(raw))
    return sorted(paths)


def get_other_papers_media_paths(conn, exclude_paper_id: int) -> set[str]:
    paths: set[str] = set()
    for (raw,) in conn.execute("SELECT media_paths_json FROM questions WHERE paper_id != ?", (exclude_paper_id,)):
        paths.update(json.loads(raw))
    for (raw,) in conn.execute(
        "SELECT o.media_paths_json FROM options o JOIN questions q ON q.id = o.question_pk WHERE q.paper_id != ?",
        (exclude_paper_id,),
    ):
        paths.update(json.loads(raw))
    return paths


def delete_paper(conn, paper_id: int, cascade: bool = False) -> tuple[bool, int, list[str]]:
    """Delete a paper. Returns (deleted, attempts_deleted, unreferenced_media_paths)."""
    if get_paper(conn, paper_id) is None:
        return False, 0, []
    attempts = count_paper_attempts(conn, paper_id)
    if attempts > 0 and not cascade:
        return False, attempts, []
    own_media = set(get_paper_media_paths(conn, paper_id))
    shared_media = get_other_papers_media_paths(conn, paper_id)
    removable_media = sorted(own_media - shared_media)
    with conn:
        if attempts > 0:
            conn.execute("DELETE FROM test_attempts WHERE paper_id = ?", (paper_id,))
        conn.execute("DELETE FROM papers WHERE id = ?", (paper_id,))
    return True, attempts, removable_media


def delete_attempt(conn, attempt_id: int) -> bool:
    with conn:
        cur = conn.execute("DELETE FROM test_attempts WHERE id = ?", (attempt_id,))
    return cur.rowcount > 0


def list_attempts_with_stats(conn):
    return [dict(r) for r in conn.execute(
        """
        SELECT a.*, p.paper_name, p.exam_year, p.session, p.exam_date, p.shift, p.center_type,
               p.duration_minutes, p.total_marks,
               COALESCE(SUM(CASE WHEN t.outcome IN ('correct','incorrect') THEN 1 ELSE 0 END), 0) AS attempted_count,
               COALESCE(SUM(CASE WHEN t.outcome = 'correct' THEN 1 ELSE 0 END), 0) AS correct_count,
               COALESCE(SUM(CASE WHEN t.outcome = 'incorrect' THEN 1 ELSE 0 END), 0) AS incorrect_count,
               COALESCE(SUM(CASE WHEN t.outcome = 'dropped' THEN 1 ELSE 0 END), 0) AS dropped_count,
               COALESCE(COUNT(t.id), 0) AS total_questions
        FROM test_attempts a
        JOIN papers p ON p.id = a.paper_id
        LEFT JOIN question_telemetry t ON t.attempt_id = a.id
        GROUP BY a.id
        ORDER BY a.id DESC
        """
    )]


def subject_performance_summary(conn):
    rows = conn.execute(
        """
        SELECT q.subject,
               COUNT(DISTINCT a.id) AS attempts_count,
               SUM(CASE WHEN t.outcome IN ('correct','incorrect') THEN 1 ELSE 0 END) AS attempted,
               SUM(CASE WHEN t.outcome = 'correct' THEN 1 ELSE 0 END) AS correct,
               SUM(CASE WHEN t.outcome = 'incorrect' THEN 1 ELSE 0 END) AS incorrect,
               SUM(COALESCE(t.marks_awarded, 0)) AS total_marks,
               SUM(q.marks_correct) AS max_marks,
               SUM(t.time_spent_seconds) AS total_time_seconds
        FROM question_telemetry t
        JOIN test_attempts a ON a.id = t.attempt_id
        JOIN questions q ON q.id = t.question_pk
        WHERE a.status = 'submitted'
        GROUP BY q.subject
        """
    ).fetchall()
    return [dict(r) for r in rows]


def get_paper(conn, paper_id: int):
    r = conn.execute("SELECT * FROM papers WHERE id = ?", (paper_id,)).fetchone()
    return dict(r) if r else None


def get_questions(conn, paper_id: int, include_answers: bool):
    """Ordered questions with options. Answer data is excluded unless include_answers."""
    qs = conn.execute("SELECT * FROM questions WHERE paper_id = ? ORDER BY question_number", (paper_id,)).fetchall()
    opts: dict[int, list] = {}
    for o in conn.execute("SELECT o.* FROM options o JOIN questions q ON q.id = o.question_pk"
                          " WHERE q.paper_id = ? ORDER BY o.question_pk, o.display_order", (paper_id,)):
        opts.setdefault(o["question_pk"], []).append(o)
    out = []
    for q in qs:
        d = {
            "pk": q["id"], "question_id": q["question_id"], "question_number": q["question_number"],
            "subject": q["subject"], "section_name": q["section_name"], "question_type": q["question_type"],
            "prompt_text": q["prompt_text"], "media_paths": json.loads(q["media_paths_json"]),
            "marks_correct": q["marks_correct"], "marks_incorrect": q["marks_incorrect"],
            "options": [{"option_id": o["option_id"], "option_label": o["option_label"],
                         "display_order": o["display_order"], "option_text": o["option_text"],
                         "media_paths": json.loads(o["media_paths_json"]),
                         **({"is_correct": bool(o["is_correct"])} if include_answers else {})}
                        for o in opts.get(q["id"], [])],
        }
        if include_answers:
            d["answer_rule"] = json.loads(q["answer_rule_json"])
            d["review_flag"] = bool(q["review_flag"])
        out.append(d)
    return out


def create_attempt(conn, paper_id: int) -> int:
    with conn:
        cur = conn.execute("INSERT INTO test_attempts (paper_id, started_at) VALUES (?, ?)", (paper_id, now_iso()))
        aid = cur.lastrowid
        conn.execute("INSERT INTO question_telemetry (attempt_id, question_pk, updated_at)"
                     " SELECT ?, id, ? FROM questions WHERE paper_id = ?", (aid, now_iso(), paper_id))
    return aid


def get_attempt(conn, attempt_id: int):
    r = conn.execute("SELECT * FROM test_attempts WHERE id = ?", (attempt_id,)).fetchone()
    return dict(r) if r else None


def list_attempts(conn):
    return [dict(r) for r in conn.execute(
        "SELECT a.*, p.paper_name, p.exam_date, p.shift, p.duration_minutes, p.total_marks"
        " FROM test_attempts a JOIN papers p ON p.id = a.paper_id ORDER BY a.id DESC")]


def get_telemetry(conn, attempt_id: int):
    return [dict(r) for r in conn.execute(
        "SELECT t.*, q.question_id, q.question_number FROM question_telemetry t"
        " JOIN questions q ON q.id = t.question_pk WHERE t.attempt_id = ? ORDER BY q.question_number",
        (attempt_id,))]


def question_pk_map(conn, paper_id: int):
    return {r["question_id"]: dict(r) for r in conn.execute(
        "SELECT id, question_id, question_type FROM questions WHERE paper_id = ?", (paper_id,))}


def option_ids_for(conn, question_pk: int) -> set[str]:
    return {r[0] for r in conn.execute("SELECT option_id FROM options WHERE question_pk = ?", (question_pk,))}


def upsert_telemetry(conn, attempt_id: int, question_pk: int, v: dict) -> None:
    conn.execute(
        "UPDATE question_telemetry SET status_state=?, user_response=?, time_spent_seconds=?, visit_count=?,"
        " option_change_count=?, marked_for_review=?, updated_at=? WHERE attempt_id=? AND question_pk=?",
        (v["status_state"], v["user_response"], v["time_spent_seconds"], v["visit_count"],
         v["option_change_count"], v["marked_for_review"], now_iso(), attempt_id, question_pk))


def update_attempt_progress(conn, attempt_id: int, elapsed: int, current_q: int) -> None:
    conn.execute("UPDATE test_attempts SET elapsed_seconds=?, current_q_number=? WHERE id=?",
                 (elapsed, current_q, attempt_id))


def finalize_attempt(conn, attempt_id: int, graded: list[dict], raw: float, max_score: float, elapsed: int) -> None:
    with conn:
        for g in graded:
            conn.execute("UPDATE question_telemetry SET outcome=?, is_correct=?, marks_awarded=?, updated_at=?"
                         " WHERE attempt_id=? AND question_pk=?",
                         (g["outcome"], None if g["is_correct"] is None else int(g["is_correct"]),
                          g["marks"], now_iso(), attempt_id, g["question_pk"]))
        conn.execute("UPDATE test_attempts SET status='submitted', submitted_at=?, elapsed_seconds=?,"
                     " raw_score=?, max_score=? WHERE id=?", (now_iso(), elapsed, raw, max_score, attempt_id))


def set_attempt_status(conn, attempt_id: int, status: str) -> None:
    with conn:
        conn.execute("UPDATE test_attempts SET status=? WHERE id=?", (status, attempt_id))
