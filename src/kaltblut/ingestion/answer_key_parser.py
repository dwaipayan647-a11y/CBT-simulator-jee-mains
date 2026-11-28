"""Parse the NTA final answer key PDF into per-shift raw (question_id -> raw answer) tables.

The PDF text stream is a flat alternation of ``QUESTION ID`` / ``CORRECT OPTION ID``
lines, sometimes merged onto one line (``"<qid> <answer>"``). We walk it with a strict
alternating state machine and validate the result instead of guessing.
"""
from __future__ import annotations

import logging
import re
from pathlib import Path

import pymupdf

from .models import KeyEntry, KeyScope, KeyShift

log = logging.getLogger(__name__)

_SUBJECT_RE = re.compile(r"^\(\s*(MATHEMATICS|PHYSICS|CHEMISTRY)\s*\)$")
_DIGITS = re.compile(r"^\d+$")
_MERGED = re.compile(r"^(\d{6,})\s+(\S.*)$")
_SKIP_PREFIXES = ("NATIONAL TESTING", "QUESTION ID", "Exam Date", "Exam Shift", "JEE (Main)", "(For Centers")


class AnswerKeyParseError(ValueError):
    pass


def _norm(s: str) -> str:
    return re.sub(r"\s+", " ", s).strip()


def _parse_page(page: pymupdf.Page, page_number: int) -> KeyShift:
    text = page.get_text()
    m_date = re.search(r"Exam Date\s*:\s*(\d{2})\.(\d{2})\.(\d{4})", text)
    m_shift = re.search(r"Exam Shift\s*:\s*(\w+)", text)
    m_sess = re.search(r"SESSION\s*-\s*(\d+)", text)
    if not (m_date and m_shift and m_sess):
        raise AnswerKeyParseError(f"page {page_number}: missing date/shift/session header")
    if "For Centers in India" in text:
        center = "India"
    elif re.search(r"Outside\s+India", text):
        center = "Outside India"
    else:
        raise AnswerKeyParseError(f"page {page_number}: cannot determine center scope")
    d, mth, y = m_date.groups()
    scope = KeyScope(int(y), m_sess.group(1), f"{y}-{mth}-{d}", m_shift.group(1), center)
    shift = KeyShift(scope=scope, page_number=page_number)

    subject: str | None = None
    pending_qid: str | None = None
    for raw in text.splitlines():
        line = _norm(raw)
        if not line:
            continue
        ms = _SUBJECT_RE.match(line)
        if ms:
            if pending_qid:
                shift.diagnostics.append(f"question id {pending_qid} has no answer before subject change")
                pending_qid = None
            subject = ms.group(1).capitalize()
            if subject == "Mathematics":
                pass
            continue
        if line.startswith(_SKIP_PREFIXES) or re.fullmatch(r"\d+ of \d+", line):
            continue
        if subject is None:
            raise AnswerKeyParseError(f"page {page_number}: data line before subject heading: {line!r}")
        if pending_qid is None:
            mm = _MERGED.match(line)
            if mm:  # "<qid> <answer>" on one line
                shift.entries.append(KeyEntry(mm.group(1), subject, _norm(mm.group(2))))
            elif _DIGITS.match(line):
                pending_qid = line
            else:
                raise AnswerKeyParseError(f"page {page_number}: expected question id, got {line!r}")
        else:
            shift.entries.append(KeyEntry(pending_qid, subject, line))
            pending_qid = None
    if pending_qid:
        shift.diagnostics.append(f"trailing question id {pending_qid} without answer")

    seen: set[str] = set()
    for e in shift.entries:
        if e.question_id in seen:
            shift.diagnostics.append(f"duplicate question id {e.question_id} in scope")
        seen.add(e.question_id)
    return shift


def parse_answer_key(pdf_path: str | Path) -> list[KeyShift]:
    doc = pymupdf.open(str(pdf_path))
    shifts = [_parse_page(p, i + 1) for i, p in enumerate(doc)]
    scopes = [s.scope for s in shifts]
    if len(set(scopes)) != len(scopes):
        raise AnswerKeyParseError("duplicate (year, session, date, shift, center) scopes in key")
    for s in shifts:
        if s.diagnostics:
            log.warning("key page %d: %s", s.page_number, s.diagnostics)
    return shifts
