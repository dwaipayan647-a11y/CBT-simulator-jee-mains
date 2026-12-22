"""HTML page routes for Home, NTA-style CBT Exam, and Post-Attempt Analytics."""
from __future__ import annotations

from flask import Blueprint, abort, current_app, redirect, render_template, url_for

from ..db import repository as repo

views_bp = Blueprint("views", __name__)


def _db():
    return current_app.get_db()  # type: ignore[attr-defined]


@views_bp.get("/")
def index():
    db = _db()
    return render_template(
        "index.html",
        papers=repo.list_papers(db),
        attempts=repo.list_attempts(db),
    )


@views_bp.get("/attempts/<int:attempt_id>")
def exam(attempt_id: int):
    db = _db()
    attempt = repo.get_attempt(db, attempt_id)
    if attempt is None:
        abort(404)
    if attempt["status"] == "submitted":
        return redirect(url_for("views.analytics_page", attempt_id=attempt_id))
    if attempt["status"] == "abandoned":
        return redirect(url_for("views.index"))
    paper = repo.get_paper(db, attempt["paper_id"])
    return render_template("exam.html", attempt=attempt, paper=paper)


@views_bp.get("/attempts/<int:attempt_id>/analytics")
def analytics_page(attempt_id: int):
    db = _db()
    attempt = repo.get_attempt(db, attempt_id)
    if attempt is None:
        abort(404)
    if attempt["status"] != "submitted":
        return redirect(url_for("views.exam", attempt_id=attempt_id))
    paper = repo.get_paper(db, attempt["paper_id"])
    return render_template("analytics.html", attempt=attempt, paper=paper)
