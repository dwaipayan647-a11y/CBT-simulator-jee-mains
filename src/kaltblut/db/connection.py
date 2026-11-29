"""SQLite connection helper and versioned migrations."""
from __future__ import annotations

import sqlite3
from pathlib import Path

MIGRATIONS: list[tuple[int, str, str]] = [
    (1, "initial schema", """
CREATE TABLE papers (
    id               INTEGER PRIMARY KEY AUTOINCREMENT,
    exam_year        INTEGER NOT NULL,
    session          TEXT    NOT NULL,
    exam_date        TEXT    NOT NULL,
    shift            TEXT    NOT NULL CHECK (shift IN ('First', 'Second')),
    center_type      TEXT    NOT NULL CHECK (center_type IN ('India', 'Outside India')),
    paper_name       TEXT    NOT NULL,
    source_pdf       TEXT    NOT NULL,
    key_pdf          TEXT    NOT NULL,
    duration_minutes INTEGER NOT NULL,
    total_marks      INTEGER NOT NULL,
    ingested_at      TEXT    NOT NULL,
    UNIQUE (exam_year, session, exam_date, shift, center_type)
);

CREATE TABLE questions (
    id               INTEGER PRIMARY KEY AUTOINCREMENT,
    paper_id         INTEGER NOT NULL REFERENCES papers(id) ON DELETE CASCADE,
    question_id      TEXT    NOT NULL,
    subject          TEXT    NOT NULL CHECK (subject IN ('Mathematics', 'Physics', 'Chemistry')),
    section_name     TEXT    NOT NULL,
    section_id       TEXT,
    question_number  INTEGER NOT NULL,
    question_type    TEXT    NOT NULL CHECK (question_type IN ('MCQ', 'SA')),
    prompt_text      TEXT    NOT NULL DEFAULT '',
    media_paths_json TEXT    NOT NULL DEFAULT '[]',
    answer_rule_json TEXT    NOT NULL,
    marks_correct    REAL    NOT NULL,
    marks_incorrect  REAL    NOT NULL,
    review_flag      INTEGER NOT NULL DEFAULT 0 CHECK (review_flag IN (0, 1)),
    review_notes     TEXT,
    UNIQUE (paper_id, question_id),
    UNIQUE (paper_id, question_number)
);

CREATE TABLE options (
    id               INTEGER PRIMARY KEY AUTOINCREMENT,
    question_pk      INTEGER NOT NULL REFERENCES questions(id) ON DELETE CASCADE,
    option_id        TEXT    NOT NULL,
    option_label     TEXT    NOT NULL,
    display_order    INTEGER NOT NULL,
    option_text      TEXT    NOT NULL DEFAULT '',
    media_paths_json TEXT    NOT NULL DEFAULT '[]',
    is_correct       INTEGER NOT NULL DEFAULT 0 CHECK (is_correct IN (0, 1)),
    UNIQUE (question_pk, option_id),
    UNIQUE (question_pk, display_order)
);

CREATE TABLE test_attempts (
    id               INTEGER PRIMARY KEY AUTOINCREMENT,
    paper_id         INTEGER NOT NULL REFERENCES papers(id) ON DELETE RESTRICT,
    started_at       TEXT    NOT NULL,
    submitted_at     TEXT,
    status           TEXT    NOT NULL DEFAULT 'in_progress'
                             CHECK (status IN ('in_progress', 'submitted', 'abandoned')),
    elapsed_seconds  INTEGER NOT NULL DEFAULT 0,
    current_q_number INTEGER NOT NULL DEFAULT 1,
    raw_score        REAL,
    max_score        REAL
);

CREATE TABLE question_telemetry (
    id                  INTEGER PRIMARY KEY AUTOINCREMENT,
    attempt_id          INTEGER NOT NULL REFERENCES test_attempts(id) ON DELETE CASCADE,
    question_pk         INTEGER NOT NULL REFERENCES questions(id) ON DELETE RESTRICT,
    status_state        TEXT    NOT NULL DEFAULT 'not_visited'
                        CHECK (status_state IN ('not_visited','not_answered','answered',
                                                'marked_for_review','answered_and_marked')),
    user_response       TEXT,
    time_spent_seconds  REAL    NOT NULL DEFAULT 0 CHECK (time_spent_seconds >= 0),
    visit_count         INTEGER NOT NULL DEFAULT 0 CHECK (visit_count >= 0),
    option_change_count INTEGER NOT NULL DEFAULT 0 CHECK (option_change_count >= 0),
    marked_for_review   INTEGER NOT NULL DEFAULT 0 CHECK (marked_for_review IN (0, 1)),
    outcome             TEXT,
    is_correct          INTEGER CHECK (is_correct IN (0, 1)),
    marks_awarded       REAL,
    updated_at          TEXT    NOT NULL,
    UNIQUE (attempt_id, question_pk)
);

CREATE INDEX idx_questions_paper_subject ON questions(paper_id, subject);
CREATE INDEX idx_options_question_pk     ON options(question_pk);
CREATE INDEX idx_telemetry_attempt       ON question_telemetry(attempt_id);
"""),
]


def connect(db_path: str | Path) -> sqlite3.Connection:
    conn = sqlite3.connect(str(db_path))
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA journal_mode = WAL")
    conn.execute("PRAGMA busy_timeout = 5000")
    return conn


def migrate(conn: sqlite3.Connection) -> list[int]:
    """Apply pending migrations in order; returns the versions applied."""
    conn.execute("CREATE TABLE IF NOT EXISTS schema_migrations ("
                 "version INTEGER PRIMARY KEY, description TEXT NOT NULL, applied_at TEXT NOT NULL)")
    done = {r[0] for r in conn.execute("SELECT version FROM schema_migrations")}
    applied = []
    for version, desc, sql in MIGRATIONS:
        if version in done:
            continue
        with conn:  # one transaction per migration
            for stmt in [s for s in sql.split(";\n") if s.strip()]:
                conn.execute(stmt)
            conn.execute("INSERT INTO schema_migrations VALUES (?, ?, strftime('%Y-%m-%dT%H:%M:%fZ','now'))",
                         (version, desc))
        applied.append(version)
    return applied
