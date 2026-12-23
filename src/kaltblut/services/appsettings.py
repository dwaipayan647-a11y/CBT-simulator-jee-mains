"""Runtime-tweakable settings persisted to a JSON file next to the database."""
from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path

DEFAULTS: dict = {
    "log_level": "INFO",
    "request_logging": True,
    "log_buffer_size": 2000,
    "max_upload_mb": 64,
}

# key -> (label, description) used by the admin UI
META: dict[str, tuple[str, str]] = {
    "log_level": ("Log level", "Minimum severity recorded by the application (DEBUG is very verbose)."),
    "request_logging": ("Log HTTP requests", "Record one line per request (method, path, status, duration)."),
    "log_buffer_size": ("In-memory log buffer", "Number of recent log lines kept for the live viewer (200-20000)."),
    "max_upload_mb": ("Max PDF upload size (MB)", "Rejects question-paper uploads larger than this (1-512)."),
}

_LEVELS = ("DEBUG", "INFO", "WARNING", "ERROR")


def validate(patch: dict) -> tuple[dict, dict[str, str]]:
    """Return (clean_values, errors). Unknown keys are errors."""
    clean: dict = {}
    errors: dict[str, str] = {}
    for key, val in patch.items():
        if key not in DEFAULTS:
            errors[key] = "unknown setting"
        elif key == "log_level":
            if isinstance(val, str) and val.upper() in _LEVELS:
                clean[key] = val.upper()
            else:
                errors[key] = f"must be one of {', '.join(_LEVELS)}"
        elif key == "request_logging":
            if isinstance(val, bool):
                clean[key] = val
            else:
                errors[key] = "must be true or false"
        elif key in ("log_buffer_size", "max_upload_mb"):
            lo, hi = (200, 20000) if key == "log_buffer_size" else (1, 512)
            if isinstance(val, int) and not isinstance(val, bool) and lo <= val <= hi:
                clean[key] = val
            else:
                errors[key] = f"must be an integer between {lo} and {hi}"
    return clean, errors


def load(path: str | Path) -> dict:
    settings = dict(DEFAULTS)
    try:
        raw = json.loads(Path(path).read_text(encoding="utf-8"))
        if isinstance(raw, dict):
            clean, _ = validate(raw)
            settings.update(clean)
    except (OSError, ValueError):
        pass
    return settings


def save(path: str | Path, settings: dict) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".settings-", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(settings, f, indent=2, sort_keys=True)
        os.replace(tmp, path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


def apply(app, settings: dict) -> None:
    """Push settings into the live app (log level, buffer size, upload cap)."""
    from . import applog

    app.config["APP_SETTINGS"] = dict(settings)
    app.config["MAX_CONTENT_LENGTH"] = int(settings["max_upload_mb"]) * 1024 * 1024
    applog.set_level(settings["log_level"])
    ring = app.extensions.get("kaltblut_logs")
    if ring is not None and ring.capacity != settings["log_buffer_size"]:
        ring.resize(int(settings["log_buffer_size"]))
