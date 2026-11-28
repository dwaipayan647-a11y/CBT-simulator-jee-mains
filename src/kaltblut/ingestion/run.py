"""CLI: parse key + paper, link, and dump reviewable JSON to data/parsed/.

    uv run python -m kaltblut.ingestion.run
"""
from __future__ import annotations

import argparse
import json
import logging
from dataclasses import asdict
from pathlib import Path

from ..services.linker import link
from .answer_key_parser import parse_answer_key
from .models import to_dict
from .question_paper_parser import parse_question_paper

DEFAULT_KEY = "data/raw/20260420409057044.pdf"
DEFAULT_PAPER = "data/raw/JEE-Main-2026-Question-Paper-B-Tech-2nd-Apr-Shift-2.pdf"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--key", default=DEFAULT_KEY)
    ap.add_argument("--paper", default=DEFAULT_PAPER)
    ap.add_argument("--media", default="data/media")
    ap.add_argument("--out", default="data/parsed")
    a = ap.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")

    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    shifts = parse_answer_key(a.key)
    paper = parse_question_paper(a.paper, a.media)
    linked = link(paper, shifts)

    (out / "answer_key.json").write_text(json.dumps([to_dict(s) for s in shifts], indent=1))
    (out / "paper.json").write_text(json.dumps(to_dict(paper), indent=1))
    (out / "linked.json").write_text(json.dumps(asdict(linked), indent=1))

    print(f"key shifts: {len(shifts)} | paper questions: {len(paper.questions)} | scope: {linked.scope}")
    print(f"paper diagnostics: {len(paper.diagnostics)} | link diagnostics: {len(linked.diagnostics)}")
    for d in paper.diagnostics + linked.diagnostics:
        print("  -", d)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
