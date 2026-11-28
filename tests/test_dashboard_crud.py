"""Tests for dashboard grouping, paper PDF ingestion API, and paper/analytics deletion."""
import io
from pathlib import Path

import pytest

from kaltblut.db.connection import connect
from kaltblut.db.loader import load_paper
from kaltblut.web.app import create_app
from tests.test_db_api import item, synthetic

ROOT = Path(__file__).resolve().parents[1]
KEY_PDF = ROOT / "data/raw/20260420409057044.pdf"
PAPER_PDF = ROOT / "data/raw/JEE-Main-2026-Question-Paper-B-Tech-2nd-Apr-Shift-2.pdf"
needs_pdfs = pytest.mark.skipif(not (KEY_PDF.exists() and PAPER_PDF.exists()), reason="sample PDFs not in data/raw")


@pytest.fixture()
def app_ctx(tmp_path):
    media = tmp_path / "media"
    raw = tmp_path / "raw"
    app = create_app(tmp_path / "dash.db", media, raw)
    # Create dummy media files for the synthetic paper so we can verify cleanup
    (media / "s").mkdir(parents=True, exist_ok=True)
    for name in ("100.png", "101.png", "102.png", "103.png", "104.png", "keep_other.png"):
        (media / "s" / name).write_bytes(b"png")
    conn = connect(app.config["DB_PATH"])
    paper, linked = synthetic()
    load_paper(conn, paper, linked, "k.pdf")
    conn.close()
    return app, app.test_client(), media, raw


def test_dashboard_grouping_and_progression(app_ctx):
    _, client, _, _ = app_ctx
    # Attempt 1: score 8 (Q1 +4, Q5 dropped +4)
    a1 = client.post("/api/attempts", json={"paper_id": 1}).get_json()["attempt_id"]
    client.patch(f"/api/attempts/{a1}/telemetry", json={"questions": [item("100", "102", t=20)]})
    client.post(f"/api/attempts/{a1}/submit")

    # Attempt 2: score 12 (Q1 +4, Q3 +4, Q5 dropped +4) -> delta +4
    a2 = client.post("/api/attempts", json={"paper_id": 1}).get_json()["attempt_id"]
    client.patch(f"/api/attempts/{a2}/telemetry", json={"questions": [item("100", "102", t=15), item("300", "42", t=25)]})
    client.post(f"/api/attempts/{a2}/submit")

    d = client.get("/api/dashboard").get_json()
    assert d["overall"]["total_papers"] == 1
    assert d["overall"]["submitted_attempts"] == 2
    assert d["overall"]["best_score"] == 12.0
    assert d["overall"]["avg_score"] == 10.0
    assert d["paper_groups"][0]["label"] == "JEE Main 2026 · Session 2"
    p = d["paper_groups"][0]["papers"][0]
    assert p["best_score"] == 12.0 and p["latest_score"] == 12.0 and p["score_delta"] == 4.0
    assert len(d["analytics_by_paper"]) == 1
    assert d["analytics_by_paper"][0]["attempt_count"] == 2
    math_stat = next(s for s in d["subject_summary"] if s["subject"] == "Mathematics")
    assert math_stat["correct"] == 2 and math_stat["accuracy_pct"] == 100.0


def test_delete_attempt_and_cascade_delete_paper(app_ctx):
    app, client, media, _ = app_ctx
    a1 = client.post("/api/attempts", json={"paper_id": 1}).get_json()["attempt_id"]
    a2 = client.post("/api/attempts", json={"paper_id": 1}).get_json()["attempt_id"]
    client.post(f"/api/attempts/{a1}/submit")

    # Delete one attempt (analytics)
    r = client.delete(f"/api/attempts/{a1}")
    assert r.status_code == 200 and r.get_json()["deleted"] is True
    assert client.get(f"/api/attempts/{a1}").status_code == 404
    assert client.delete(f"/api/attempts/{a1}").status_code == 404

    # Deleting paper while a2 exists without cascade -> 409
    blocked = client.delete("/api/papers/1")
    assert blocked.status_code == 409
    assert blocked.get_json()["attempt_count"] == 1

    # Deleting paper with cascade=true succeeds and cleans only paper's media
    ok = client.delete("/api/papers/1?cascade=true")
    assert ok.status_code == 200
    body = ok.get_json()
    assert body["deleted"] is True and body["deleted_attempts"] == 1
    assert not (media / "s" / "100.png").exists()
    assert (media / "s" / "keep_other.png").exists()
    assert client.get(f"/api/attempts/{a2}").status_code == 404
    assert client.get("/api/papers").get_json()["papers"] == []


@needs_pdfs
def test_ingest_real_pdfs_via_api_and_reuse_stored_key(tmp_path):
    media, raw = tmp_path / "media", tmp_path / "raw"
    app = create_app(tmp_path / "ingest.db", media, raw)
    client = app.test_client()

    # 1. Invalid file rejected cleanly
    bad = client.post(
        "/api/papers/ingest",
        data={"paper_pdf": (io.BytesIO(b"not a pdf"), "bad.pdf"), "key_pdf": (io.BytesIO(b"nope"), "k.pdf")},
        content_type="multipart/form-data",
    )
    assert bad.status_code == 400

    # 2. Valid upload of paper + key succeeds
    with PAPER_PDF.open("rb") as pf, KEY_PDF.open("rb") as kf:
        res = client.post(
            "/api/papers/ingest",
            data={"paper_pdf": (pf, PAPER_PDF.name), "key_pdf": (kf, KEY_PDF.name)},
            content_type="multipart/form-data",
        )
    assert res.status_code == 201
    data = res.get_json()
    assert data["question_count"] == 75 and data["option_count"] == 240
    assert data["paper"]["exam_date"] == "2026-04-02"
    pid = data["paper"]["id"]

    # Stored key is now discoverable, and no raw paper PDF was left behind in raw/
    keys = client.get("/api/answer-keys").get_json()["keys"]
    assert len(keys) == 1 and keys[0]["shift_count"] == 18
    assert [p.name for p in raw.glob("*.pdf")] == [KEY_PDF.name]

    # 3. Duplicate upload with same key PDF -> 409 conflict AND key is deduplicated (still 1 PDF in raw/)
    with PAPER_PDF.open("rb") as pf, KEY_PDF.open("rb") as kf:
        dup = client.post(
            "/api/papers/ingest",
            data={"paper_pdf": (pf, "dup_paper.pdf"), "key_pdf": (kf, "copy_key.pdf")},
            content_type="multipart/form-data",
        )
    assert dup.status_code == 409
    assert [p.name for p in raw.glob("*.pdf")] == [KEY_PDF.name]

    # 4. Delete the only paper -> orphaned answer key PDF is also removed from raw/
    del_res = client.delete(f"/api/papers/{pid}")
    assert del_res.status_code == 200
    assert del_res.get_json()["removed_raw_files"] == 1
    assert list(raw.glob("*.pdf")) == []

    # 5. Re-ingest cleanly -> 201!
    with PAPER_PDF.open("rb") as pf, KEY_PDF.open("rb") as kf:
        re = client.post(
            "/api/papers/ingest",
            data={"paper_pdf": (pf, "reupload.pdf"), "key_pdf": (kf, KEY_PDF.name)},
            content_type="multipart/form-data",
        )
    assert re.status_code == 201
    assert re.get_json()["question_count"] == 75
