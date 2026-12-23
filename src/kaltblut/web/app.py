"""Flask app factory: JSON API + media serving (HTML pages arrive in Step 4)."""
from __future__ import annotations

import logging
import secrets
import sqlite3
import time
from pathlib import Path

from flask import Flask, g, jsonify, send_from_directory

from ..db.connection import connect, migrate
from ..services import applog, appsettings
from .admin import admin_bp
from .api import api_bp
from .views import views_bp

log = logging.getLogger(__name__)
ROOT = Path(__file__).resolve().parents[3]


def create_app(
    db_path: str | Path | None = None,
    media_root: str | Path | None = None,
    raw_root: str | Path | None = None,
) -> Flask:
    app = Flask(__name__)
    app.config["DB_PATH"] = str(db_path or ROOT / "data" / "kaltblut.db")
    app.config["MEDIA_ROOT"] = str(media_root or ROOT / "data" / "media")
    app.config["RAW_ROOT"] = str(raw_root or ROOT / "data" / "raw")
    app.config["MAX_CONTENT_LENGTH"] = 64 * 1024 * 1024  # 64 MB PDF upload cap
    Path(app.config["DB_PATH"]).parent.mkdir(parents=True, exist_ok=True)
    Path(app.config["MEDIA_ROOT"]).mkdir(parents=True, exist_ok=True)
    Path(app.config["RAW_ROOT"]).mkdir(parents=True, exist_ok=True)
    boot = connect(app.config["DB_PATH"])
    migrate(boot)
    boot.close()

    # Admin console infrastructure: persisted settings, logging, session secret
    data_dir = Path(app.config["DB_PATH"]).parent
    app.config["SETTINGS_PATH"] = str(data_dir / "settings.json")
    app.config["LOG_DIR"] = str(data_dir / "logs")
    app.config["STARTED_AT"] = time.time()
    settings = appsettings.load(app.config["SETTINGS_PATH"])
    app.extensions["kaltblut_logs"] = applog.install(
        app.config["LOG_DIR"], settings["log_level"], settings["log_buffer_size"]
    )
    appsettings.apply(app, settings)
    app.secret_key = _load_secret_key(data_dir / ".secret_key")
    app.config.update(SESSION_COOKIE_HTTPONLY=True, SESSION_COOKIE_SAMESITE="Lax")
    applog.register_request_logging(app)
    log.info("application started (db=%s)", app.config["DB_PATH"])

    def get_db() -> sqlite3.Connection:
        if "db" not in g:
            g.db = connect(app.config["DB_PATH"])
        return g.db

    app.get_db = get_db  # type: ignore[attr-defined]

    @app.teardown_appcontext
    def _close(_exc):
        db = g.pop("db", None)
        if db is not None:
            db.close()

    @app.get("/media/<path:filename>")
    def media(filename):
        return send_from_directory(app.config["MEDIA_ROOT"], filename)  # rejects path traversal

    @app.errorhandler(404)
    def _404(_e):
        return jsonify(error="not_found", message="resource not found"), 404

    @app.errorhandler(Exception)
    def _500(exc):
        from werkzeug.exceptions import HTTPException
        if isinstance(exc, HTTPException):
            return jsonify(error=exc.name.lower().replace(" ", "_"), message=exc.description), exc.code
        log.exception("unhandled error")
        return jsonify(error="internal_error", message=str(exc)), 500

    app.register_blueprint(api_bp)
    app.register_blueprint(admin_bp)
    app.register_blueprint(views_bp)
    return app


def _load_secret_key(path: Path) -> str:
    try:
        key = path.read_text(encoding="utf-8").strip()
        if len(key) >= 32:
            return key
    except OSError:
        pass
    key = secrets.token_hex(32)
    path.write_text(key, encoding="utf-8")
    try:
        path.chmod(0o600)
    except OSError:
        pass
    return key
