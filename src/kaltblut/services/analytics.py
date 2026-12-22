"""Post-attempt analytics aggregation from graded telemetry."""
from __future__ import annotations

import json
from collections import defaultdict

from ..db import repository as repo

TOP_N = 5
HIGH_REVISION_VISITS = 3


def _answer_display(q: dict) -> str:
    rule = q["answer_rule"]
    if rule["rule_type"] in ("single_option", "multi_option"):
        labels = [
            o["option_label"] if o["option_label"] == o["option_id"] else f"{o['option_label']} ({o['option_id']})"
            for o in q["options"] if o["option_id"] in rule["option_ids"]
        ]
        return " or ".join(labels)
    return rule["raw_key_value"]


def build_analytics(conn, attempt_id: int, attempt: dict) -> dict:
    questions = {q["pk"]: q for q in repo.get_questions(conn, attempt["paper_id"], include_answers=True)}
    rows = repo.get_telemetry(conn, attempt_id)
    subj = defaultdict(lambda: {"total": 0, "attempted": 0, "correct": 0, "incorrect": 0,
                                "unattempted": 0, "dropped": 0, "ungraded": 0,
                                "score": 0.0, "max_score": 0.0, "time_seconds": 0.0})
    table = []
    for t in rows:
        q = questions[t["question_pk"]]
        s = subj[q["subject"]]
        s["total"] += 1
        s["max_score"] += q["marks_correct"]
        s["score"] += t["marks_awarded"] or 0.0
        s["time_seconds"] += t["time_spent_seconds"]
        o = t["outcome"]
        if o == "dropped":
            s["dropped"] += 1
        elif o == "ungraded":
            s["ungraded"] += 1
        elif o == "unattempted":
            s["unattempted"] += 1
        elif o in ("correct", "incorrect"):
            s["attempted"] += 1
            s[o] += 1
        table.append({"question_id": q["question_id"], "question_number": q["question_number"],
                      "subject": q["subject"], "question_type": q["question_type"], "outcome": o,
                      "marks_awarded": t["marks_awarded"], "time_spent_seconds": t["time_spent_seconds"],
                      "visit_count": t["visit_count"], "option_change_count": t["option_change_count"],
                      "marked_for_review": bool(t["marked_for_review"]), "user_response": t["user_response"],
                      "correct_answer": _answer_display(q)})
    for s in subj.values():
        s["accuracy_pct"] = round(100 * s["correct"] / s["attempted"], 1) if s["attempted"] else None
    counts = {k: sum(s[k] for s in subj.values()) for k in ("total", "attempted", "correct", "incorrect", "unattempted", "dropped", "ungraded")}
    timed = sorted((r for r in table if r["time_spent_seconds"] > 0), key=lambda r: -r["time_spent_seconds"])
    return {
        "attempt_id": attempt_id, "status": attempt["status"],
        "overall": {"raw_score": attempt["raw_score"], "max_score": attempt["max_score"],
                    "elapsed_seconds": attempt["elapsed_seconds"], **counts},
        "subjects": dict(subj),
        "questions": table,
        "highlights": {
            "high_time": timed[:TOP_N],
            "high_revision": sorted((r for r in table if r["visit_count"] >= HIGH_REVISION_VISITS or r["option_change_count"] >= HIGH_REVISION_VISITS),
                                    key=lambda r: -(r["visit_count"] + r["option_change_count"]))[:TOP_N],
            "wrong_answers": [r for r in table if r["outcome"] == "incorrect"],
        },
    }
