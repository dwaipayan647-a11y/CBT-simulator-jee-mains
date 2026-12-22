"""End-to-end HTML route & CBT flow tests."""
from pathlib import Path

import pytest

from kaltblut.db.connection import connect
from kaltblut.db.loader import load_paper
from kaltblut.web.app import create_app
from tests.test_db_api import synthetic


@pytest.fixture()
def client(tmp_path):
    app = create_app(tmp_path / "ui.db", tmp_path / "media")
    conn = connect(app.config["DB_PATH"])
    paper, linked = synthetic()
    load_paper(conn, paper, linked, "k.pdf")
    conn.close()
    return app.test_client()


def test_home_exam_and_analytics_html_flow(client):
    home = client.get("/")
    assert home.status_code == 200
    assert b"Synthetic" in home.data
    assert b"Start Test" in home.data

    aid = client.post("/api/attempts", json={"paper_id": 1}).get_json()["attempt_id"]

    # Exam page renders strict NTA CBT controls (no modern dashboard theme override)
    exam = client.get(f"/attempts/{aid}")
    assert exam.status_code == 200
    for token in (b"Save &amp; Next", b"Save &amp; Mark For Review", b"Clear Response",
                  b"Mark For Review &amp; Next", b"Remaining Time", b"Question Paper"):
        assert token in exam.data
    assert b"modern.css" not in exam.data
    assert b"themeToggle" not in exam.data

    # Analytics page redirects back to exam while in progress
    pre_analytics = client.get(f"/attempts/{aid}/analytics")
    assert pre_analytics.status_code == 302
    assert f"/attempts/{aid}" in pre_analytics.headers["Location"]

    # Sync a response and submit
    sync = client.patch(f"/api/attempts/{aid}/telemetry", json={
        "elapsed_seconds": 45,
        "current_q_number": 1,
        "questions": [{"question_id": "100", "user_response": "102", "visit_count": 1,
                       "time_spent_seconds": 15.0, "option_change_count": 0, "marked_for_review": False}]
    })
    assert sync.status_code == 200

    sub = client.post(f"/api/attempts/{aid}/submit")
    assert sub.status_code == 200
    assert sub.get_json()["analytics_page_url"] == f"/attempts/{aid}/analytics"

    # After submit, /attempts/<id> redirects to analytics and analytics page renders
    post_exam = client.get(f"/attempts/{aid}")
    assert post_exam.status_code == 302
    assert f"/attempts/{aid}/analytics" in post_exam.headers["Location"]

    analytics = client.get(f"/attempts/{aid}/analytics")
    assert analytics.status_code == 200
    assert b"Post-Test Telemetry" in analytics.data
    assert b"Subject-Wise Breakdown" in analytics.data
    assert b"themeToggle" in analytics.data
    assert b"chartOutcomeDonut" in analytics.data
    assert b"chartQuestionTimeline" in analytics.data
