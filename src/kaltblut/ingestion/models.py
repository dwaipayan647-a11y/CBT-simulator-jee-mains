"""Plain dataclass contracts passed between ingestion stages (JSON-serialisable)."""
from __future__ import annotations

from dataclasses import dataclass, field, asdict
from typing import Any


@dataclass(frozen=True)
class KeyScope:
    exam_year: int
    session: str          # e.g. "2"
    exam_date: str        # ISO yyyy-mm-dd
    shift: str            # "First" | "Second"
    center_type: str      # "India" | "Outside India"


@dataclass
class KeyEntry:
    question_id: str
    subject: str
    raw_answer: str       # exactly as printed in the key (whitespace-collapsed)


@dataclass
class KeyShift:
    scope: KeyScope
    page_number: int
    entries: list[KeyEntry] = field(default_factory=list)
    diagnostics: list[str] = field(default_factory=list)


@dataclass
class ParsedOption:
    option_id: str
    option_label: str     # "1".."4" by display order in the PDF
    display_order: int
    option_text: str = ""
    media_paths: list[str] = field(default_factory=list)


@dataclass
class ParsedQuestion:
    question_number: int
    question_id: str
    question_type: str    # "MCQ" | "SA"
    subject: str
    section_name: str
    section_id: str | None
    prompt_text: str = ""
    media_paths: list[str] = field(default_factory=list)
    options: list[ParsedOption] = field(default_factory=list)
    review_flag: bool = False
    review_notes: list[str] = field(default_factory=list)


@dataclass
class ParsedPaper:
    paper_name: str
    exam_date: str | None
    shift: str | None
    duration_minutes: int | None
    total_marks: int | None
    source_pdf: str
    questions: list[ParsedQuestion] = field(default_factory=list)
    diagnostics: list[str] = field(default_factory=list)


def to_dict(obj: Any) -> dict:
    return asdict(obj)
