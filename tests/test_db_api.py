"""DB + API tests. Uses a small synthetic paper (no PDFs needed) so every rule type is exercised."""
import json
import sqlite3

import pytest

from kaltblut.db.connection import connect, migrate
from kaltblut.db.loader import PaperAlreadyIngested, load_paper
from kaltblut.ingestion.models import ParsedOption, ParsedPaper, ParsedQuestion
from kaltblut.services.linker import LinkedPaper, LinkedQuestion
from kaltblut.web.app import create_app


def _q(num, qid, qtype, subject, opts=()):
    return ParsedQuestion(num, qid, qtype, subject, f"{subject} Section", "1",
                          media_paths=[f"s/{qid}.png"],
                          options=[ParsedOption(o, str(i + 1), i + 1, media_paths=[f"s/{o}.png"]) for i, o in enumerate(opts)])


def _lq(num, qid, qtype, subject, rule):
    return LinkedQuestion(num, qid, subject, qtype, rule, 4.0, -1.0, False)


def synthetic():
    qs = [_q(1, "100", "MCQ", "Mathematics", ["101", "102", "103", "104"]),
          _q(2, "200", "MCQ", "Physics", ["201", "202", "203", "204"]),
          _q(3, "300", "SA", "Physics"), _q(4, "400", "SA", "Chemistry"),
          _q(5, "500", "MCQ", "Chemistry", ["501", "502", "503", "504"])]
    rules = [{"rule_type": "single_option", "option_ids": ["102"], "raw_key_value": "102"},
             {"rule_type": "multi_option", "option_ids": ["201", "204"], "raw_key_value": "201, 204"},
             {"rule_type": "numeric_set", "values": ["41", "42"], "tolerance": 0.0, "raw_key_value": "41 or 42"},
             {"rule_type": "open_rule", "condition": "non_negative_integer", "raw_key_value": "Any non -negative Integer"},
             {"rule_type": "dropped", "award_policy": "all_candidates", "raw_key_value": "Dropped"}]
    paper = ParsedPaper("Synthetic", "2026-04-02", "Second", 180, 20, "p.pdf", qs)
    linked = LinkedPaper({"exam_year": 2026, "session": "2", "exam_date": "2026-04-02", "shift": "Second",
                          "center_type": "India"},
                         [_lq(q.question_number, q.question_id, q.question_type, q.subject, r) for q, r in zip(qs, rules)], [])
    return paper, linked


@pytest.fixture()
def client(tmp_path):
    app = create_app(tmp_path / "t.db", tmp_path / "media")
    conn = connect(app.config["DB_PATH"])
    paper, linked = synthetic()
    load_paper(conn, paper, linked, "k.pdf")
    conn.close()
    return app.test_client()


def start(c):
    return c.post("/api/attempts", json={"paper_id": 1}).get_json()["attempt_id"]


def item(qid, resp=None, visits=1, marked=False, t=10.0, changes=0):
    return {"question_id": qid, "user_response": resp, "visit_count": visits, "marked_for_review": marked,
            "time_spent_seconds": t, "option_change_count": changes}


def test_schema_enforces_foreign_keys_and_scope_uniqueness(tmp_path):
    conn = connect(tmp_path / "x.db"); migrate(conn)
    assert conn.execute("PRAGMA foreign_keys").fetchone()[0] == 1
    assert migrate(conn) == []  # idempotent
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute("INSERT INTO questions (paper_id, question_id, subject, section_name, question_number,"
                     " question_type, answer_rule_json, marks_correct, marks_incorrect)"
                     " VALUES (999,'1','Physics','s',1,'MCQ','{}',4,-1)")
    paper, linked = synthetic()
    load_paper(conn, paper, linked, "k.pdf")
    with pytest.raises(PaperAlreadyIngested):
        load_paper(conn, paper, linked, "k.pdf")
    assert conn.execute("SELECT COUNT(*) FROM papers").fetchone()[0] == 1  # failed load rolled back
    assert conn.execute("SELECT COUNT(*) FROM options WHERE is_correct=1").fetchone()[0] == 3  # 102, 201, 204


def test_running_attempt_hides_answers_and_seeds_telemetry(client):
    aid = start(client)
    body = client.get(f"/api/attempts/{aid}").get_json()
    assert len(body["telemetry"]) == 5 and all(t["status_state"] == "not_visited" for t in body["telemetry"])
    assert "answer_rule" not in json.dumps(body) and "is_correct" not in json.dumps(body)
    assert body["questions"][0]["media_urls"] == ["/media/s/100.png"]
    assert 0 < body["remaining_seconds"] <= 180 * 60


def test_sync_derives_status_and_validates(client):
    aid = start(client)
    url = f"/api/attempts/{aid}/telemetry"
    r = client.patch(url, json={"elapsed_seconds": 50, "current_q_number": 2, "questions": [
        item("100", "102", marked=True), item("200", None, visits=2), item("300", "42")]})
    assert r.status_code == 200 and r.get_json()["saved"] == 3
    st = {t["question_id"]: t["status_state"] for t in client.get(f"/api/attempts/{aid}").get_json()["telemetry"]}
    assert st["100"] == "answered_and_marked" and st["200"] == "not_answered" and st["300"] == "answered"
    assert st["400"] == "not_visited"
    assert client.patch(url, json={"questions": [item("100", "999")]}).status_code == 400   # not an option
    assert client.patch(url, json={"questions": [item("300", "abc")]}).status_code == 400   # non-numeric SA
    assert client.patch(url, json={"questions": [item("777")]}).status_code == 400          # foreign question id
    assert client.patch(url, json={"questions": [item("100", t=-5)]}).status_code == 400
    # a rejected batch must not partially apply
    bad = client.patch(url, json={"questions": [item("400", "7"), item("100", "999")]})
    assert bad.status_code == 400
    st = {t["question_id"]: t["user_response"] for t in client.get(f"/api/attempts/{aid}").get_json()["telemetry"]}
    assert st["400"] is None


def test_submit_grades_all_rule_types_and_locks(client):
    aid = start(client)
    client.patch(f"/api/attempts/{aid}/telemetry", json={"questions": [
        item("100", "102", t=30, visits=4),    # correct +4
        item("200", "202", t=90),              # wrong -1 (multi-option key 201/204)
        item("300", "42"),                     # correct (numeric_set)
        item("400", "-3", changes=3),          # open_rule violated -> -1
        # 500: dropped -> +4 for everyone, even unattempted
    ]})
    r = client.post(f"/api/attempts/{aid}/submit")
    assert r.status_code == 200 and r.get_json()["raw_score"] == 4 - 1 + 4 - 1 + 4 and r.get_json()["max_score"] == 20
    assert client.post(f"/api/attempts/{aid}/submit").status_code == 409
    assert client.patch(f"/api/attempts/{aid}/telemetry", json={"questions": []}).status_code == 409
    a = client.get(f"/api/attempts/{aid}/analytics").get_json()
    assert a["overall"]["correct"] == 2 and a["overall"]["incorrect"] == 2 and a["overall"]["dropped"] == 1
    assert a["subjects"]["Physics"]["accuracy_pct"] == 50.0
    assert a["highlights"]["high_time"][0]["question_id"] == "200"
    assert {r["question_id"] for r in a["highlights"]["wrong_answers"]} == {"200", "400"}
    assert a["highlights"]["high_revision"][0]["question_id"] == "100"
    q200 = next(r for r in a["questions"] if r["question_id"] == "200")
    assert q200["correct_answer"] == "1 (201) or 4 (204)"
    revealed = client.get(f"/api/attempts/{aid}").get_json()
    assert "answer_rule" in revealed["questions"][0]  # answers visible only after submission


def test_analytics_blocked_before_submit_and_abandon(client):
    aid = start(client)
    assert client.get(f"/api/attempts/{aid}/analytics").status_code == 409
    assert client.post(f"/api/attempts/{aid}/abandon").status_code == 200
    assert client.post(f"/api/attempts/{aid}/submit").status_code == 409


def test_resume_timer_uses_tracked_elapsed_seconds(client):
    aid = start(client)
    client.patch(f"/api/attempts/{aid}/telemetry", json={"elapsed_seconds": 1200, "questions": []})
    resumed = client.get(f"/api/attempts/{aid}").get_json()
    assert resumed["remaining_seconds"] == 180 * 60 - 1200
    # Exceeding duration + grace triggers time_expired 409
    expired = client.patch(f"/api/attempts/{aid}/telemetry", json={"elapsed_seconds": 180 * 60 + 60, "questions": []})
    assert expired.status_code == 409 and expired.get_json()["error"] == "time_expired"
    sub = client.post(f"/api/attempts/{aid}/submit").get_json()
    assert sub["elapsed_seconds"] == 1200


def test_bad_requests(client, tmp_path):
    assert client.post("/api/attempts", json={"paper_id": 99}).status_code == 400
    assert client.post("/api/attempts", data="x").status_code == 400
    assert client.get("/api/attempts/999").status_code == 404
    assert client.get("/media/../kaltblut.db").status_code == 404

    # Non-finite telemetry floats & non-dict question items return 400 instead of 500
    aid = start(client)
    url = f"/api/attempts/{aid}/telemetry"
    assert client.patch(
        url, data='{"questions":[{"question_id":"100","visit_count":NaN}]}', content_type="application/json"
    ).status_code == 400
    assert client.patch(
        url, data='{"questions":[{"question_id":"100","visit_count":Infinity}]}', content_type="application/json"
    ).status_code == 400
    assert client.patch(url, json={"questions": ["not_an_object"]}).status_code == 400

    # Schema constraint errors other than paper scope uniqueness raise ValueError, not PaperAlreadyIngested
    conn = connect(tmp_path / "constraint.db")
    migrate(conn)
    bad_paper, bad_linked = synthetic()
    bad_paper.questions[1].question_number = 1  # duplicate question_number=1
    with pytest.raises(ValueError, match="violates database constraints"):
        load_paper(conn, bad_paper, bad_linked, "k.pdf")
    conn.close()
