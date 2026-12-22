"""Plain dataclass contracts passed between ingestion stages (JSON-serialisable)."""
from __future__ import annotations

from dataclasses import dataclass, field, asdict
from typing import Any


@dataclass
class ParsedOption:
    option_id: str        # same as the label: "A".."D"
    option_label: str     # "A".."D" as printed in the PDF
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
    raw_answer: str = ""   # answer as printed in the paper's answer key ("Dropped" if none)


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
    exam_year: int = 0
    session: str = ""


def to_dict(obj: Any) -> dict:
    return asdict(obj)
