"""Admin console: session login, live application logs, runtime settings, system info.

Credentials default to admin / admin (local-only tool). Override with the environment variables
KALTBLUT_ADMIN_USER and KALTBLUT_ADMIN_PASSWORD.
"""
from __future__ import annotations

import hmac
import logging
import os
import platform
import secrets
import sys
import time
from functools import wraps
from importlib.metadata import version as pkg_version
from pathlib import Path

from flask import Blueprint, abort, current_app, jsonify, redirect, render_template, request, send_file, session, url_for

from ..services import applog, appsettings

log = logging.getLogger("kaltblut.admin")
admin_bp = Blueprint("admin", __name__, url_prefix="/admin")

MAX_FAILS = 5
FAIL_WINDOW_S = 300


# ---------------------------------------------------------------- auth helpers
def _credentials() -> tuple[str, str]:
    return os.environ.get("KALTBLUT_ADMIN_USER", "admin"), os.environ.get("KALTBLUT_ADMIN_PASSWORD", "admin")


def _using_default_credentials() -> bool:
    return _credentials() == ("admin", "admin")


def _csrf_token() -> str:
    tok = session.get("csrf")
    if not tok:
        tok = secrets.token_hex(16)
        session["csrf"] = tok
    return tok


def _csrf_ok(supplied: str | None) -> bool:
    expected = session.get("csrf")
    return bool(expected and supplied and hmac.compare_digest(expected, supplied))


def _fail_log() -> dict[str, list[float]]:
    return current_app.extensions.setdefault("kaltblut_login_fails", {})


def _recent_fails(ip: str) -> list[float]:
    now = time.time()
    fails = [t for t in _fail_log().get(ip, []) if now - t < FAIL_WINDOW_S]
    _fail_log()[ip] = fails
    return fails


def login_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        if not session.get("admin"):
            if request.path.startswith("/admin/api/"):
                return jsonify(error="unauthorized", message="Admin login required"), 401
            return redirect(url_for("admin.login"))
        if request.method not in ("GET", "HEAD", "OPTIONS") and not _csrf_ok(request.headers.get("X-CSRF-Token")):
            return jsonify(error="csrf", message="Missing or invalid CSRF token"), 403
        return view(*args, **kwargs)

    return wrapped


@admin_bp.after_request
def _no_store(resp):
    resp.headers["Cache-Control"] = "no-store"
    return resp


# ------------------------------------------------------------------- pages
@admin_bp.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "GET":
        if session.get("admin"):
            return redirect(url_for("admin.console"))
        return render_template("admin_login.html", csrf=_csrf_token(), error=None, default_creds=_using_default_credentials())

    ip = request.remote_addr or "unknown"
    if not _csrf_ok(request.form.get("csrf_token")):
        abort(400, "Invalid form token; reload the login page.")
    if len(_recent_fails(ip)) >= MAX_FAILS:
        log.warning("admin login blocked (too many failures) from %s", ip)
        return render_template("admin_login.html", csrf=_csrf_token(), default_creds=False,
                               error="Too many failed attempts. Try again in a few minutes."), 429

    user, pw = _credentials()
    ok_user = hmac.compare_digest(request.form.get("username", ""), user)
    ok_pw = hmac.compare_digest(request.form.get("password", ""), pw)
    if ok_user and ok_pw:
        session.clear()
        session["admin"] = True
        _csrf_token()
        _fail_log().pop(ip, None)
        log.info("admin login ok from %s", ip)
        return redirect(url_for("admin.console"))

    _fail_log().setdefault(ip, []).append(time.time())
    log.warning("admin login failed from %s", ip)
    return render_template("admin_login.html", csrf=_csrf_token(), default_creds=_using_default_credentials(),
                           error="Invalid username or password."), 401


@admin_bp.post("/logout")
def logout():
    if session.get("admin") and _csrf_ok(request.form.get("csrf_token")):
        log.info("admin logout")
        session.clear()
    return redirect(url_for("admin.login"))


@admin_bp.get("/")
@login_required
def console():
    return render_template(
        "admin.html",
        csrf=_csrf_token(),
        default_creds=_using_default_credentials(),
        level_names=list(applog.LEVELS),
    )


# --------------------------------------------------------------------- API
def _ring() -> applog.RingBufferHandler:
    return current_app.extensions["kaltblut_logs"]


@admin_bp.get("/api/logs")
@login_required
def api_logs():
    ring = _ring()
    since = request.args.get("since", default=0, type=int) or 0
    limit = min(max(request.args.get("limit", default=500, type=int) or 500, 1), 2000)
    level = request.args.get("level", "DEBUG").upper()
    if level not in applog.LEVELS:
        level = "DEBUG"
    entries = ring.query(since_id=since, min_level=level, text=request.args.get("q", ""), limit=limit)
    return jsonify(entries=entries, latest_id=ring.latest_id, buffered=len(ring), capacity=ring.capacity)


@admin_bp.post("/api/logs/clear")
@login_required
def api_logs_clear():
    _ring().clear()
    log.info("in-memory log buffer cleared by admin")
    return jsonify(cleared=True, latest_id=_ring().latest_id)


@admin_bp.get("/logs/download")
@login_required
def logs_download():
    path = Path(current_app.config["LOG_DIR"]) / applog.LOG_FILE_NAME
    if not path.is_file():
        abort(404)
    for h in logging.getLogger().handlers:
        h.flush()
    return send_file(path, mimetype="text/plain", as_attachment=True, download_name=applog.LOG_FILE_NAME)


@admin_bp.get("/api/settings")
@login_required
def api_settings_get():
    return jsonify(
        settings=current_app.config["APP_SETTINGS"],
        defaults=appsettings.DEFAULTS,
        meta={k: {"label": v[0], "description": v[1]} for k, v in appsettings.META.items()},
    )


@admin_bp.post("/api/settings")
@login_required
def api_settings_post():
    body = request.get_json(silent=True)
    if not isinstance(body, dict) or not body:
        return jsonify(error="invalid_json", message="JSON object body required"), 400
    clean, errors = appsettings.validate(body)
    if errors:
        return jsonify(error="invalid_settings", errors=errors, message="; ".join(f"{k}: {m}" for k, m in errors.items())), 400
    merged = {**current_app.config["APP_SETTINGS"], **clean}
    appsettings.save(current_app.config["SETTINGS_PATH"], merged)
    appsettings.apply(current_app, merged)
    log.info("settings updated by admin: %s", clean)
    return jsonify(settings=merged, saved=True)


def _dir_stats(path: Path) -> tuple[int, int]:
    files = size = 0
    for p in path.rglob("*"):
        if p.is_file():
            files += 1
            size += p.stat().st_size
    return files, size


@admin_bp.get("/api/system")
@login_required
def api_system():
    db = current_app.get_db()  # type: ignore[attr-defined]
    one = lambda sql: db.execute(sql).fetchone()[0]  # noqa: E731
    attempts = {r[0]: r[1] for r in db.execute("SELECT status, COUNT(*) FROM test_attempts GROUP BY status")}
    db_path = Path(current_app.config["DB_PATH"])
    media_files, media_bytes = _dir_stats(Path(current_app.config["MEDIA_ROOT"]))
    log_file = Path(current_app.config["LOG_DIR"]) / applog.LOG_FILE_NAME
    ring = _ring()
    return jsonify(
        runtime={
            "python": sys.version.split()[0],
            "flask": pkg_version("flask"),
            "platform": platform.platform(),
            "pid": os.getpid(),
            "uptime_seconds": round(time.time() - current_app.config["STARTED_AT"]),
        },
        data={
            "papers": one("SELECT COUNT(*) FROM papers"),
            "questions": one("SELECT COUNT(*) FROM questions"),
            "attempts_total": sum(attempts.values()),
            "attempts_by_status": attempts,
            "db_bytes": db_path.stat().st_size if db_path.exists() else 0,
            "media_files": media_files,
            "media_bytes": media_bytes,
        },
        logging={
            "buffered": len(ring),
            "capacity": ring.capacity,
            "log_file_bytes": log_file.stat().st_size if log_file.exists() else 0,
        },
        paths={
            "database": str(db_path),
            "media": current_app.config["MEDIA_ROOT"],
            "raw": current_app.config["RAW_ROOT"],
            "logs": current_app.config["LOG_DIR"],
            "settings": current_app.config["SETTINGS_PATH"],
        },
        security={"default_credentials": _using_default_credentials()},
    )
