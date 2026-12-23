"""Application logging: in-memory ring buffer (for the admin log viewer), rotating log file,
and lightweight per-request logging."""
from __future__ import annotations

import logging
import logging.handlers
import threading
import time
from collections import deque
from datetime import datetime
from pathlib import Path

LEVELS = {"DEBUG": logging.DEBUG, "INFO": logging.INFO, "WARNING": logging.WARNING, "ERROR": logging.ERROR}
LOG_FILE_NAME = "kaltblut.log"
_TAG = "_kaltblut_managed"
_QUIET_PATH_PREFIXES = ("/static/", "/admin/api/logs", "/admin/api/system", "/media/")


class RingBufferHandler(logging.Handler):
    """Keeps the most recent log records in memory with monotonically increasing ids."""

    def __init__(self, capacity: int = 2000) -> None:
        super().__init__(logging.DEBUG)
        self._buf: deque[dict] = deque(maxlen=capacity)
        self._seq = 0
        self._guard = threading.Lock()
        setattr(self, _TAG, True)

    def emit(self, record: logging.LogRecord) -> None:
        try:
            exc = ""
            if record.exc_info:
                exc = logging.Formatter().formatException(record.exc_info)
            entry = {
                "ts": record.created,
                "time": datetime.fromtimestamp(record.created).strftime("%Y-%m-%d %H:%M:%S.%f")[:-3],
                "level": record.levelname,
                "levelno": record.levelno,
                "logger": record.name,
                "message": record.getMessage(),
                "exc": exc,
            }
        except Exception:  # never let logging break the app
            self.handleError(record)
            return
        with self._guard:
            self._seq += 1
            entry["id"] = self._seq
            self._buf.append(entry)

    @property
    def capacity(self) -> int:
        return self._buf.maxlen or 0

    @property
    def latest_id(self) -> int:
        return self._seq

    def __len__(self) -> int:
        return len(self._buf)

    def resize(self, capacity: int) -> None:
        with self._guard:
            self._buf = deque(self._buf, maxlen=capacity)

    def clear(self) -> None:
        with self._guard:
            self._buf.clear()

    def query(self, since_id: int = 0, min_level: str = "DEBUG", text: str = "", limit: int = 500) -> list[dict]:
        floor = LEVELS.get(min_level.upper(), logging.DEBUG)
        needle = text.strip().lower()
        with self._guard:
            snapshot = list(self._buf)
        out = []
        for e in snapshot:
            if e["id"] <= since_id or e["levelno"] < floor:
                continue
            if needle and needle not in f"{e['logger']} {e['message']} {e['exc']}".lower():
                continue
            out.append(e)
        return out[-limit:]


def install(log_dir: str | Path, level: str, buffer_size: int) -> RingBufferHandler:
    """(Re)install managed handlers on the root logger. Safe to call repeatedly."""
    root = logging.getLogger()
    for h in list(root.handlers):
        if getattr(h, _TAG, False):
            root.removeHandler(h)
            h.close()

    ring = RingBufferHandler(buffer_size)
    root.addHandler(ring)

    log_dir = Path(log_dir)
    log_dir.mkdir(parents=True, exist_ok=True)
    fh = logging.handlers.RotatingFileHandler(
        log_dir / LOG_FILE_NAME, maxBytes=5 * 1024 * 1024, backupCount=3, encoding="utf-8"
    )
    fh.setFormatter(logging.Formatter("%(asctime)s %(levelname)-7s %(name)s: %(message)s"))
    setattr(fh, _TAG, True)
    root.addHandler(fh)

    set_level(level)
    logging.getLogger("werkzeug").setLevel(logging.WARNING)  # request logging is done by us
    return ring


def set_level(level: str) -> None:
    logging.getLogger().setLevel(LEVELS.get(level.upper(), logging.INFO))


def register_request_logging(app) -> None:
    from flask import g, request

    req_log = logging.getLogger("kaltblut.request")

    @app.before_request
    def _start_timer():
        g._req_started = time.perf_counter()

    @app.after_request
    def _log_request(resp):
        if not app.config.get("APP_SETTINGS", {}).get("request_logging", True):
            return resp
        if request.path.startswith(_QUIET_PATH_PREFIXES):
            return resp
        started = getattr(g, "_req_started", None)
        ms = (time.perf_counter() - started) * 1000 if started else 0.0
        msg = f"{request.method} {request.path} -> {resp.status_code} ({ms:.1f} ms)"
        if resp.status_code >= 500:
            req_log.error(msg)
        elif resp.status_code >= 400:
            req_log.warning(msg)
        elif request.method == "PATCH" and request.path.endswith("/telemetry"):
            req_log.debug(msg)  # exam autosave fires every few seconds; keep it out of INFO
        else:
            req_log.info(msg)
        return resp
