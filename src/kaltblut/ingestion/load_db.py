"""CLI: parse + link + load one paper into SQLite.

    uv run python -m kaltblut.ingestion.load_db
"""
from __future__ import annotations

import argparse
import logging

from ..db.connection import connect, migrate
from ..db.loader import load_paper
from ..services.linker import link
from .answer_key_parser import parse_answer_key
from .question_paper_parser import parse_question_paper
from .run import DEFAULT_KEY, DEFAULT_PAPER


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--key", default=DEFAULT_KEY)
    ap.add_argument("--paper", default=DEFAULT_PAPER)
    ap.add_argument("--media", default="data/media")
    ap.add_argument("--db", default="data/kaltblut.db")
    a = ap.parse_args()
    logging.basicConfig(level=logging.INFO)
    paper = parse_question_paper(a.paper, a.media)
    linked = link(paper, parse_answer_key(a.key))
    conn = connect(a.db)
    migrate(conn)
    pid = load_paper(conn, paper, linked, a.key)
    n_q = conn.execute("SELECT COUNT(*) FROM questions WHERE paper_id=?", (pid,)).fetchone()[0]
    n_o = conn.execute("SELECT COUNT(*) FROM options o JOIN questions q ON q.id=o.question_pk WHERE q.paper_id=?", (pid,)).fetchone()[0]
    n_c = conn.execute("SELECT COUNT(*) FROM options o JOIN questions q ON q.id=o.question_pk WHERE q.paper_id=? AND o.is_correct=1", (pid,)).fetchone()[0]
    print(f"loaded paper_id={pid} scope={linked.scope}: {n_q} questions, {n_o} options, {n_c} correct options")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
