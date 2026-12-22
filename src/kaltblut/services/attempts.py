"""Attempt lifecycle: telemetry validation, server-authoritative timer, submission grading."""
from __future__ import annotations

import json
import math
import re
from datetime import datetime, timezone

from ..db import repository as repo
from .grader import grade

GRACE_SECONDS = 30          # telemetry accepted slightly after expiry so the last sync isn't lost
_NUM = re.compile(r"^-?\d+(\.\d+)?$")


class AttemptError(Exception):
    def __init__(self, message: str, status: int = 400, code: str = "bad_request"):
        super().__init__(message)
        self.status, self.code = status, code


def derive_state(visit_count: int, response: str | None, marked: bool) -> str:
    answered = response is not None and response != ""
    if marked:
        return "answered_and_marked" if answered else "marked_for_review"
    if answered:
        return "answered"
    return "not_answered" if visit_count > 0 else "not_visited"


def remaining_seconds(attempt: dict, duration_minutes: int) -> int:
    used = attempt.get("elapsed_seconds") or 0
    return max(0, int(duration_minutes * 60 - used))


def _require_in_progress(attempt):
    if attempt is None:
        raise AttemptError("attempt not found", 404, "not_found")
    if attempt["status"] != "in_progress":
        raise AttemptError(f"attempt is {attempt['status']}", 409, "not_in_progress")


def _clean_item(item: dict, qinfo: dict, conn) -> dict:
    def num(key, kind, default=0):
        v = item.get(key, default)
        if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v) or v < 0:
            raise AttemptError(f"{key} must be a non-negative number", 400, "invalid_field")
        return kind(v)

    resp = item.get("user_response")
    if resp is not None and not isinstance(resp, str):
        raise AttemptError("user_response must be a string or null", 400, "invalid_field")
    resp = (resp or "").strip() or None
    if resp is not None:
        if qinfo["question_type"] == "MCQ":
            if resp not in repo.option_ids_for(conn, qinfo["id"]):
                raise AttemptError(f"user_response {resp!r} is not an option of question {qinfo['question_id']}",
                                   400, "invalid_response")
        elif not _NUM.match(resp):
            raise AttemptError(f"SA response {resp!r} is not numeric", 400, "invalid_response")
    marked = item.get("marked_for_review", False)
    if not isinstance(marked, bool):
        raise AttemptError("marked_for_review must be boolean", 400, "invalid_field")
    visits = num("visit_count", int)
    return {"user_response": resp, "time_spent_seconds": num("time_spent_seconds", float), "visit_count": visits,
            "option_change_count": num("option_change_count", int), "marked_for_review": int(marked),
            # status is derived server-side from facts; any client-sent status_state is ignored
            "status_state": derive_state(visits, resp, marked)}


def sync_telemetry(conn, attempt_id: int, payload: dict) -> dict:
    attempt = repo.get_attempt(conn, attempt_id)
    _require_in_progress(attempt)
    paper = repo.get_paper(conn, attempt["paper_id"])
    elapsed = payload.get("elapsed_seconds", attempt["elapsed_seconds"])
    cur_q = payload.get("current_q_number", attempt["current_q_number"])
    if not all(isinstance(x, int) and not isinstance(x, bool) and x >= 0 for x in (elapsed, cur_q)):
        raise AttemptError("elapsed_seconds/current_q_number must be non-negative integers", 400, "invalid_field")
    if elapsed > paper["duration_minutes"] * 60 + GRACE_SECONDS:
        raise AttemptError("time expired; submit the attempt", 409, "time_expired")
    capped_elapsed = min(elapsed, paper["duration_minutes"] * 60)
    items = payload.get("questions", [])
    if not isinstance(items, list):
        raise AttemptError("questions must be a list", 400, "invalid_field")
    pk_map = repo.question_pk_map(conn, attempt["paper_id"])
    cleaned = []
    for it in items:
        if not isinstance(it, dict):
            raise AttemptError("each item in questions must be a JSON object", 400, "invalid_field")
        qid = str(it.get("question_id", ""))
        if qid not in pk_map:
            raise AttemptError(f"question_id {qid!r} is not part of this attempt's paper", 400, "unknown_question")
        cleaned.append((pk_map[qid]["id"], _clean_item(it, pk_map[qid], conn)))
    with conn:  # all-or-nothing batch
        for pk, v in cleaned:
            repo.upsert_telemetry(conn, attempt_id, pk, v)
        repo.update_attempt_progress(conn, attempt_id, capped_elapsed, cur_q)
    return {"saved": len(cleaned)}


def submit_attempt(conn, attempt_id: int) -> dict:
    attempt = repo.get_attempt(conn, attempt_id)
    _require_in_progress(attempt)
    paper = repo.get_paper(conn, attempt["paper_id"])
    questions = repo.get_questions(conn, attempt["paper_id"], include_answers=True)
    tele = {t["question_pk"]: t for t in repo.get_telemetry(conn, attempt_id)}
    graded, raw, max_score = [], 0.0, 0.0
    for q in questions:
        g = grade(q["answer_rule"], tele[q["pk"]]["user_response"], q["marks_correct"], q["marks_incorrect"])
        graded.append({"question_pk": q["pk"], "outcome": g.outcome, "is_correct": g.is_correct, "marks": g.marks})
        raw += g.marks
        max_score += q["marks_correct"]
    now = datetime.now(timezone.utc)
    sum_q_time = int(round(sum(t["time_spent_seconds"] for t in tele.values())))
    tracked = max(attempt["elapsed_seconds"] or 0, sum_q_time)
    wall = int((now - repo.parse_iso(attempt["started_at"])).total_seconds())
    used = tracked if tracked > 0 else max(0, wall)
    elapsed = min(used, paper["duration_minutes"] * 60)
    repo.finalize_attempt(conn, attempt_id, graded, raw, max_score, elapsed)
    return {"attempt_id": attempt_id, "raw_score": raw, "max_score": max_score, "elapsed_seconds": elapsed}
