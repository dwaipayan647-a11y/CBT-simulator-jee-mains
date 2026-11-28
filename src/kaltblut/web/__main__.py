"""Run the local Flask development server: uv run python -m kaltblut.web"""
from __future__ import annotations

import argparse

from .app import create_app


def main() -> None:
    ap = argparse.ArgumentParser(description="Run local JEE Main CBT server")
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=5000)
    ap.add_argument("--debug", action="store_true")
    a = ap.parse_args()
    app = create_app()
    app.run(host=a.host, port=a.port, debug=a.debug)


if __name__ == "__main__":
    main()
