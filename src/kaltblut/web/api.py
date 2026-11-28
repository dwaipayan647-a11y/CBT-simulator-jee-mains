"""JSON API routes."""
from __future__ import annotations

from pathlib import Path
import time

from flask import Blueprint, current_app, jsonify, request
from werkzeug.utils import secure_filename

from ..db import repository as repo
from ..db.loader import PaperAlreadyIngested, load_paper
from ..ingestion.answer_key_parser import AnswerKeyParseError, parse_answer_key
from ..ingestion.question_paper_parser import QuestionPaperParseError, parse_question_paper
from ..services import attempts as svc
from ..services.analytics import build_analytics
from ..services.dashboard import build_dashboard, cleanup_media_files, discover_answer_keys
from ..services.linker import LinkError, link

api_bp = Blueprint("api", __name__, url_prefix="/api")


def _db():
    return current_app.get_db()  # type: ignore[attr-defined]


def _media_url(path: str) -> str:
    return f"/media/{path}"


@api_bp.errorhandler(svc.AttemptError)
def _attempt_error(e: svc.AttemptError):
    return jsonify(error=e.code, message=str(e)), e.status


def _json_body() -> dict:
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        raise svc.AttemptError("JSON object body required", 400, "invalid_json")
    return data


@api_bp.get("/papers")
def papers():
    return jsonify(papers=repo.list_papers(_db()))


@api_bp.get("/dashboard")
def dashboard():
    return jsonify(build_dashboard(_db(), current_app.config["RAW_ROOT"]))


@api_bp.get("/answer-keys")
def answer_keys():
    return jsonify(keys=discover_answer_keys(_db(), current_app.config["RAW_ROOT"]))


def _save_upload(file_storage, dest_dir: Path, prefix: str) -> Path:
    name = secure_filename(file_storage.filename or "")
    if not name.lower().endswith(".pdf"):
        raise svc.AttemptError("Only .pdf files are supported", 400, "invalid_file")
    dest_dir.mkdir(parents=True, exist_ok=True)
    target = dest_dir / name
    if target.exists():
        stem = target.stem
        target = dest_dir / f"{stem}_{int(time.time())}.pdf"
    file_storage.save(str(target))
    return target


@api_bp.post("/papers/ingest")
def ingest_paper():
    paper_file = request.files.get("paper_pdf")
    if not paper_file or not paper_file.filename:
        raise svc.AttemptError("Question Paper PDF file (paper_pdf) is required", 400, "missing_paper_pdf")

    raw_root = Path(current_app.config["RAW_ROOT"]).resolve()
    media_root = Path(current_app.config["MEDIA_ROOT"]).resolve()

    key_file = request.files.get("key_pdf")
    existing_key_name = (request.form.get("existing_key") or "").strip()

    saved_paper_path: Path | None = None
    saved_key_path: Path | None = None
    extracted_paths: list[str] = []

    try:
        if key_file and key_file.filename:
            saved_key_path = _save_upload(key_file, raw_root, "key")
            key_path = saved_key_path
        elif existing_key_name:
            candidate = (raw_root / Path(existing_key_name).name).resolve()
            try:
                candidate.relative_to(raw_root)
            except ValueError as exc:
                raise svc.AttemptError("Invalid existing answer key selection", 400, "invalid_key") from exc
            if not candidate.is_file():
                raise svc.AttemptError(f"Stored answer key {existing_key_name!r} not found", 400, "missing_key_pdf")
            key_path = candidate
        else:
            raise svc.AttemptError(
                "Provide an Answer Key PDF (key_pdf) or choose an existing stored key (existing_key)",
                400,
                "missing_key_pdf",
            )

        saved_paper_path = _save_upload(paper_file, raw_root, "paper")
        shifts = parse_answer_key(key_path)
        unique_slug = f"paper_{int(time.time() * 1000)}"
        parsed = parse_question_paper(saved_paper_path, media_root, slug=unique_slug)
        for q in parsed.questions:
            extracted_paths.extend(q.media_paths)
            for o in q.options:
                extracted_paths.extend(o.media_paths)
        linked = link(parsed, shifts)
        paper_id = load_paper(_db(), parsed, linked, str(key_path))
        paper_row = repo.get_paper(_db(), paper_id)
        return jsonify(
            paper=paper_row,
            question_count=len(parsed.questions),
            option_count=sum(len(q.options) for q in parsed.questions),
            paper_diagnostics=parsed.diagnostics,
            link_diagnostics=linked.diagnostics,
        ), 201
    except PaperAlreadyIngested as exc:
        cleanup_media_files(media_root, extracted_paths)
        if saved_paper_path and saved_paper_path.exists():
            saved_paper_path.unlink(missing_ok=True)
        raise svc.AttemptError(str(exc), 409, "paper_already_exists") from exc
    except (AnswerKeyParseError, QuestionPaperParseError, LinkError, ValueError, RuntimeError) as exc:
        cleanup_media_files(media_root, extracted_paths)
        if saved_paper_path and saved_paper_path.exists():
            saved_paper_path.unlink(missing_ok=True)
        if saved_key_path and saved_key_path.exists():
            saved_key_path.unlink(missing_ok=True)
        raise svc.AttemptError(str(exc), 400, "ingestion_failed") from exc


@api_bp.delete("/papers/<int:paper_id>")
def remove_paper(paper_id: int):
    cascade = request.args.get("cascade", "").lower() in ("1", "true", "yes")
    db = _db()
    if repo.get_paper(db, paper_id) is None:
        raise svc.AttemptError("paper not found", 404, "not_found")
    deleted, attempts_count, removable_media = repo.delete_paper(db, paper_id, cascade=cascade)
    if not deleted:
        return jsonify(
            error="paper_has_attempts",
            attempt_count=attempts_count,
            message=f"Paper has {attempts_count} attempt(s). Confirm cascade deletion to delete both paper and analytics.",
        ), 409
    removed_files = cleanup_media_files(current_app.config["MEDIA_ROOT"], removable_media)
    return jsonify(deleted=True, paper_id=paper_id, deleted_attempts=attempts_count, removed_media_files=removed_files)


@api_bp.delete("/attempts/<int:attempt_id>")
def remove_attempt(attempt_id: int):
    if not repo.delete_attempt(_db(), attempt_id):
        raise svc.AttemptError("attempt not found", 404, "not_found")
    return jsonify(deleted=True, attempt_id=attempt_id)


@api_bp.post("/attempts")
def create_attempt():
    pid = _json_body().get("paper_id")
    if not isinstance(pid, int) or isinstance(pid, bool) or repo.get_paper(_db(), pid) is None:
        raise svc.AttemptError("valid paper_id required", 400, "invalid_paper")
    aid = repo.create_attempt(_db(), pid)
    return jsonify(attempt_id=aid), 201


@api_bp.get("/attempts/<int:attempt_id>")
def get_attempt(attempt_id: int):
    db = _db()
    attempt = repo.get_attempt(db, attempt_id)
    if attempt is None:
        raise svc.AttemptError("attempt not found", 404, "not_found")
    paper = repo.get_paper(db, attempt["paper_id"])
    live = attempt["status"] == "in_progress"
    questions = repo.get_questions(db, attempt["paper_id"], include_answers=not live)
    for q in questions:  # never expose answer data to a running attempt
        q["media_urls"] = [_media_url(p) for p in q["media_paths"]]
        for o in q["options"]:
            o["media_urls"] = [_media_url(p) for p in o["media_paths"]]
    tele = [{k: t[k] for k in ("question_id", "status_state", "user_response", "time_spent_seconds", "visit_count",
                                "option_change_count", "marked_for_review")} for t in repo.get_telemetry(db, attempt_id)]
    for t in tele:
        t["marked_for_review"] = bool(t["marked_for_review"])
    return jsonify(
        attempt={k: attempt[k] for k in ("id", "status", "started_at", "submitted_at", "elapsed_seconds",
                                         "current_q_number", "raw_score", "max_score")},
        paper={k: paper[k] for k in ("id", "paper_name", "exam_date", "shift", "duration_minutes", "total_marks")},
        remaining_seconds=svc.remaining_seconds(attempt, paper["duration_minutes"]) if live else 0,
        questions=questions, telemetry=tele)


@api_bp.patch("/attempts/<int:attempt_id>/telemetry")
def sync(attempt_id: int):
    return jsonify(svc.sync_telemetry(_db(), attempt_id, _json_body()))


@api_bp.post("/attempts/<int:attempt_id>/submit")
def submit(attempt_id: int):
    result = svc.submit_attempt(_db(), attempt_id)
    result["analytics_url"] = f"/api/attempts/{attempt_id}/analytics"
    result["analytics_page_url"] = f"/attempts/{attempt_id}/analytics"
    return jsonify(result)


@api_bp.post("/attempts/<int:attempt_id>/abandon")
def abandon(attempt_id: int):
    attempt = repo.get_attempt(_db(), attempt_id)
    if attempt is None:
        raise svc.AttemptError("attempt not found", 404, "not_found")
    if attempt["status"] != "in_progress":
        raise svc.AttemptError(f"attempt is {attempt['status']}", 409, "not_in_progress")
    repo.set_attempt_status(_db(), attempt_id, "abandoned")
    return jsonify(status="abandoned")


@api_bp.get("/attempts/<int:attempt_id>/analytics")
def analytics(attempt_id: int):
    attempt = repo.get_attempt(_db(), attempt_id)
    if attempt is None:
        raise svc.AttemptError("attempt not found", 404, "not_found")
    if attempt["status"] != "submitted":
        raise svc.AttemptError("analytics available only after submission", 409, "not_submitted")
    return jsonify(build_analytics(_db(), attempt_id, attempt))
