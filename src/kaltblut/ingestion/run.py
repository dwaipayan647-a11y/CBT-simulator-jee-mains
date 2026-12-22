"""CLI: parse a paper (answer key included), link, and dump reviewable JSON to data/parsed/.

    uv run python -m kaltblut.ingestion.run
"""
from __future__ import annotations

import argparse
import json
import logging
from dataclasses import asdict
from pathlib import Path

from ..services.linker import link
from .models import to_dict
from .question_paper_parser import parse_question_paper

DEFAULT_PAPER = "question-papers/JEE Main 2026 (Online) 6th April Evening Shift Question Paper with Answer Key.pdf"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--paper", default=DEFAULT_PAPER)
    ap.add_argument("--media", default="data/media")
    ap.add_argument("--out", default="data/parsed")
    a = ap.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")

    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    paper = parse_question_paper(a.paper, a.media)
    linked = link(paper)

    (out / "paper.json").write_text(json.dumps(to_dict(paper), indent=1))
    (out / "linked.json").write_text(json.dumps(asdict(linked), indent=1))

    print(f"paper questions: {len(paper.questions)} | scope: {linked.scope}")
    print(f"paper diagnostics: {len(paper.diagnostics)} | link diagnostics: {len(linked.diagnostics)}")
    for d in paper.diagnostics + linked.diagnostics:
        print("  -", d)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
