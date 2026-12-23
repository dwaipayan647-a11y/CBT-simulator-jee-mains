"""Tests for dashboard grouping, paper PDF ingestion API, and paper/analytics deletion."""
import io
from pathlib import Path

import pytest

from kaltblut.db.connection import connect
from kaltblut.db.loader import load_paper
from kaltblut.web.app import create_app
from tests.test_db_api import item, synthetic

ROOT = Path(__file__).resolve().parents[1]
PAPER_PDF = ROOT / "question-papers/JEE Main 2026 (Online) 6th April Evening Shift Question Paper with Answer Key.pdf"
needs_pdfs = pytest.mark.skipif(not PAPER_PDF.exists(), reason="sample PDF not in question-papers/")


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
def test_ingest_real_pdf_via_api(tmp_path):
    media, raw = tmp_path / "media", tmp_path / "raw"
    app = create_app(tmp_path / "ingest.db", media, raw)
    client = app.test_client()

    bad = client.post("/api/papers/ingest", data={"paper_pdf": (io.BytesIO(b"not a pdf"), "bad.pdf")},
                      content_type="multipart/form-data")
    assert bad.status_code == 400 and bad.get_json()["error"] == "ingestion_failed"

    with PAPER_PDF.open("rb") as pf:
        res = client.post("/api/papers/ingest", data={"paper_pdf": (pf, PAPER_PDF.name)},
                          content_type="multipart/form-data")
    assert res.status_code == 201
    data = res.get_json()
    assert data["question_count"] == 75 and data["option_count"] == 240
    assert data["paper"]["exam_date"] == "2026-04-06"
    pid = data["paper"]["id"]
    assert list(raw.glob("*.pdf")) == []  # temp upload never left behind

    with PAPER_PDF.open("rb") as pf:
        dup = client.post("/api/papers/ingest", data={"paper_pdf": (pf, "copy.pdf")},
                          content_type="multipart/form-data")
    assert dup.status_code == 409

    assert client.delete(f"/api/papers/{pid}").status_code == 200
    assert not any(media.rglob("*.png"))


def test_dashboard_html_has_folder_picker_and_no_separate_key_inputs(app_ctx):
    _, client, _, _ = app_ctx
    html = client.get("/").data.decode("utf-8")
    assert 'id="paperModeFolder"' in html
    assert 'id="paperFolderInput"' in html
    assert "webkitdirectory" in html
    assert 'id="paperPdfInput"' in html and "multiple" in html
    assert 'id="keyPdfInput"' not in html
    assert 'id="existingKeySelect"' not in html
    assert 'id="btnOpenIngest"' in html
    assert 'id="btnAddPaperInline"' not in html
    assert 'id="themeToggle"' in html
    assert 'id="ingestReset"' in html


def test_api_ingest_batch_errors_and_duplicates(tmp_path, monkeypatch):
    from kaltblut.ingestion.question_paper_parser import QuestionPaperParseError
    from kaltblut.web import api as api_mod

    media, raw = tmp_path / "media", tmp_path / "raw"
    app = create_app(tmp_path / "batch.db", media, raw)
    client = app.test_client()
    dates = {b"PAPER1": "2026-04-02", b"PAPER2": "2026-04-03"}

    def fake_parse_paper(path, media_root, slug=None):
        content = Path(path).read_bytes()
        if content == b"CORRUPT":
            raise QuestionPaperParseError("corrupt paper")
        paper, _ = synthetic()
        paper.exam_date = dates[content]
        paper.paper_name = f"Paper {paper.exam_date}"
        return paper

    def fake_link(paper):
        _, linked = synthetic()
        linked.scope = dict(linked.scope, exam_date=paper.exam_date)
        return linked

    monkeypatch.setattr(api_mod, "parse_question_paper", fake_parse_paper)
    monkeypatch.setattr(api_mod, "link", fake_link)

    def post(content, name):
        return client.post("/api/papers/ingest", data={"paper_pdf": (io.BytesIO(content), name)},
                           content_type="multipart/form-data")

    assert post(b"CORRUPT", "bad.pdf").status_code == 400
    assert post(b"PAPER1", "p1.pdf").status_code == 201
    assert post(b"PAPER2", "p2.pdf").status_code == 201
    assert post(b"PAPER1", "p1_copy.pdf").status_code == 409
    assert len(client.get("/api/papers").get_json()["papers"]) == 2
    assert list(raw.glob("*.pdf")) == []


def test_cli_load_db_folder_ingestion(tmp_path, monkeypatch, capsys):
    from kaltblut.ingestion import load_db as cli_mod
    from kaltblut.ingestion.question_paper_parser import QuestionPaperParseError

    folder = tmp_path / "papers"
    nested = folder / "day2"
    nested.mkdir(parents=True)
    (folder / "notes.txt").write_text("ignore me")
    (folder / "p1.pdf").write_bytes(b"PAPER1")
    (folder / "p1_dup.pdf").write_bytes(b"PAPER1")
    (folder / "corrupt.pdf").write_bytes(b"CORRUPT")
    (nested / "p2.pdf").write_bytes(b"PAPER2")

    def fake_parse_paper(path, media_root, slug=None):
        raw = Path(path).read_bytes()
        if raw == b"CORRUPT":
            raise QuestionPaperParseError("unreadable")
        paper, _ = synthetic()
        paper.exam_date = "2026-04-02" if raw == b"PAPER1" else "2026-04-03"
        paper.paper_name = f"Paper {paper.exam_date}"
        return paper

    def fake_link(paper):
        _, linked = synthetic()
        linked.scope = dict(linked.scope, exam_date=paper.exam_date)
        return linked

    monkeypatch.setattr(cli_mod, "parse_question_paper", fake_parse_paper)
    monkeypatch.setattr(cli_mod, "link", fake_link)

    db_path = tmp_path / "cli.db"
    media_dir = tmp_path / "media"
    rc = cli_mod.main([
        "--paper-dir", str(folder),
        "--media", str(media_dir),
        "--db", str(db_path),
    ])
    assert rc == 0
    out = capsys.readouterr().out
    assert "2 loaded, 1 skipped, 1 failed (out of 4 PDFs)" in out

    conn = connect(db_path)
    count = conn.execute("SELECT COUNT(*) FROM papers").fetchone()[0]
    conn.close()
    assert count == 2


def test_delete_paper_preserves_unrelated_raw_answer_keys(tmp_path):
    media, raw = tmp_path / "media", tmp_path / "raw"
    raw.mkdir(parents=True)
    own_key = raw / "2026_s2_key.pdf"
    unrelated_key = raw / "2025_s1_key.pdf"
    own_key.write_bytes(b"%PDF-own")
    unrelated_key.write_bytes(b"%PDF-keep")

    app = create_app(tmp_path / "preserve.db", media, raw)
    conn = connect(app.config["DB_PATH"])
    paper, linked = synthetic()
    pid = load_paper(conn, paper, linked, str(own_key))
    conn.close()

    client = app.test_client()
    res = client.delete(f"/api/papers/{pid}")
    assert res.status_code == 200
    assert res.get_json()["removed_raw_files"] == 1
    assert not own_key.exists()
    assert unrelated_key.exists()


def test_batch_delete_papers_and_attempts(tmp_path):
    media, raw = tmp_path / "media", tmp_path / "raw"
    (media / "s").mkdir(parents=True, exist_ok=True)
    for name in ("100.png", "101.png", "102.png", "103.png", "104.png"):
        (media / "s" / name).write_bytes(b"png")

    app = create_app(tmp_path / "batch_del.db", media, raw)
    conn = connect(app.config["DB_PATH"])
    pids = []
    for day in ("2026-04-02", "2026-04-03", "2026-04-04"):
        paper, linked = synthetic()
        paper.exam_date = day
        paper.paper_name = f"JEE Main 2026 {day}"
        linked.scope = dict(linked.scope, exam_date=day)
        pids.append(load_paper(conn, paper, linked, "k.pdf"))
    conn.close()

    client = app.test_client()

    # Create 3 attempts across first two papers
    a1 = client.post("/api/attempts", json={"paper_id": pids[0]}).get_json()["attempt_id"]
    a2 = client.post("/api/attempts", json={"paper_id": pids[0]}).get_json()["attempt_id"]
    a3 = client.post("/api/attempts", json={"paper_id": pids[1]}).get_json()["attempt_id"]

    # Validation checks
    assert client.post("/api/attempts/batch-delete", json={"attempt_ids": []}).status_code == 400
    assert client.post("/api/attempts/batch-delete", json={"attempt_ids": ["bad"]}).status_code == 400
    assert client.post("/api/papers/batch-delete", json={"paper_ids": []}).status_code == 400

    # Batch delete 2 attempts
    res_att = client.post("/api/attempts/batch-delete", json={"attempt_ids": [a1, a2]})
    assert res_att.status_code == 200
    body_att = res_att.get_json()
    assert body_att["deleted_count"] == 2
    assert set(body_att["deleted_ids"]) == {a1, a2}
    assert client.get(f"/api/attempts/{a1}").status_code == 404
    assert client.get(f"/api/attempts/{a3}").status_code == 200

    # Batch delete papers while pids[1] still has a3 without cascade -> 409
    blocked = client.post("/api/papers/batch-delete", json={"paper_ids": [pids[0], pids[1]], "cascade": False})
    assert blocked.status_code == 409
    assert blocked.get_json()["attempt_count"] == 1

    # Batch delete with cascade=True deletes both papers and a3
    ok = client.post("/api/papers/batch-delete", json={"paper_ids": [pids[0], pids[1]], "cascade": True})
    assert ok.status_code == 200
    body = ok.get_json()
    assert body["deleted_count"] == 2
    assert body["deleted_attempts"] == 1
    assert client.get(f"/api/attempts/{a3}").status_code == 404
    remaining = client.get("/api/papers").get_json()["papers"]
    assert [p["id"] for p in remaining] == [pids[2]]

    # Deleting non-existent IDs returns 404
    assert client.post("/api/papers/batch-delete", json={"paper_ids": [9999]}).status_code == 404
    assert client.post("/api/attempts/batch-delete", json={"attempt_ids": [9999]}).status_code == 404


def test_dashboard_html_has_fuzzy_search_and_batch_selection_ui(app_ctx):
    _, client, _, _ = app_ctx
    html = client.get("/").data.decode("utf-8")
    assert "js/fuzzy.js" in html
    assert 'id="paperSearchCount"' in html
    assert 'id="attemptSearchCount"' in html
    assert 'id="batchActionBar"' in html
    assert 'id="batchDeleteBtn"' in html
    assert 'id="contextMenu"' in html
    assert 'id="dragSelectBox"' in html
