"""CLI: parse + link + load one paper (or a folder of papers) into SQLite.

    uv run python -m kaltblut.ingestion.load_db --key <key.pdf> --paper <paper.pdf>
    uv run python -m kaltblut.ingestion.load_db --key <key.pdf> --paper-dir <folder/>
"""
from __future__ import annotations

import argparse
import logging
from pathlib import Path
import time
import uuid

from ..db.connection import connect, migrate
from ..db.loader import PaperAlreadyIngested, load_paper
from ..services.dashboard import cleanup_media_files
from ..services.linker import LinkError, link
from .answer_key_parser import parse_answer_key
from .question_paper_parser import QuestionPaperParseError, parse_question_paper
from .run import DEFAULT_KEY, DEFAULT_PAPER


def _collect_paper_pdfs(paper_arg: str, paper_dir: str | None, key_path: Path) -> tuple[list[Path], bool]:
    target = Path(paper_dir) if paper_dir else Path(paper_arg)
    if target.is_dir():
        key_resolved = key_path.resolve()
        pdfs = [
            p for p in sorted(target.rglob("*.pdf"))
            if p.is_file() and p.resolve() != key_resolved
        ]
        return pdfs, True
    return [target], False


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--key", default=DEFAULT_KEY, help="Official NTA Final Answer Key PDF")
    ap.add_argument("--paper", default=DEFAULT_PAPER, help="Question Paper PDF or folder of PDFs")
    ap.add_argument("--paper-dir", default=None, help="Folder containing Question Paper PDFs")
    ap.add_argument("--media", default="data/media")
    ap.add_argument("--db", default="data/kaltblut.db")
    a = ap.parse_args(argv)
    logging.basicConfig(level=logging.INFO)

    key_path = Path(a.key)
    pdfs, is_batch = _collect_paper_pdfs(a.paper, a.paper_dir, key_path)
    if not pdfs:
        print(f"No question paper PDFs found in {a.paper_dir or a.paper}")
        return 1

    shifts = parse_answer_key(key_path)
    conn = connect(a.db)
    migrate(conn)

    loaded = skipped = failed = 0
    try:
        for pdf in pdfs:
            extracted_paths: list[str] = []
            try:
                slug = f"paper_{int(time.time() * 1000)}_{uuid.uuid4().hex[:6]}" if is_batch else None
                paper = parse_question_paper(pdf, a.media, slug=slug)
                for q in paper.questions:
                    extracted_paths.extend(q.media_paths)
                    for o in q.options:
                        extracted_paths.extend(o.media_paths)
                linked = link(paper, shifts)
                pid = load_paper(conn, paper, linked, str(key_path))
                n_q = conn.execute("SELECT COUNT(*) FROM questions WHERE paper_id=?", (pid,)).fetchone()[0]
                n_o = conn.execute(
                    "SELECT COUNT(*) FROM options o JOIN questions q ON q.id=o.question_pk WHERE q.paper_id=?",
                    (pid,),
                ).fetchone()[0]
                n_c = conn.execute(
                    "SELECT COUNT(*) FROM options o JOIN questions q ON q.id=o.question_pk "
                    "WHERE q.paper_id=? AND o.is_correct=1",
                    (pid,),
                ).fetchone()[0]
                print(
                    f"loaded paper_id={pid} file={pdf.name} scope={linked.scope}: "
                    f"{n_q} questions, {n_o} options, {n_c} correct options"
                )
                loaded += 1
            except PaperAlreadyIngested as exc:
                cleanup_media_files(a.media, extracted_paths)
                if not is_batch:
                    raise
                print(f"skipped file={pdf.name}: {exc}")
                skipped += 1
            except (QuestionPaperParseError, LinkError, ValueError, RuntimeError) as exc:
                cleanup_media_files(a.media, extracted_paths)
                if not is_batch:
                    raise
                print(f"failed file={pdf.name}: {exc}")
                failed += 1
    finally:
        conn.close()

    if is_batch:
        print(f"summary: {loaded} loaded, {skipped} skipped, {failed} failed (out of {len(pdfs)} PDFs)")
        return 0 if (loaded > 0 or (skipped > 0 and failed == 0)) else 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
