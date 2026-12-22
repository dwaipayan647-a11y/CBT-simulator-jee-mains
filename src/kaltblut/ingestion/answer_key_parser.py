"""Parse NTA final answer key PDFs across 2024/2025/2026 layouts into per-shift tables.

Supports both official NTA layouts:
1. 3-column page-per-shift tables (( MATHEMATICS ) | ( PHYSICS ) | ( CHEMISTRY )),
   using (x, y) coordinates so column assignment is immune to PDF stream ordering.
2. Row-wise multi-page tables (e.g. [Sno] | Subject | [Exam Date] | [Shift] | Question ID | Answer).
Also handles header variations across years ('SESSION - 2', '(Session 2)', 'Session II',
omitted session inferred from month, 'Shift 1' / 'First', 'Domestic' / 'For Centers in India',
'International' / 'Outside India', and cover/notice pages).
"""
from __future__ import annotations

import logging
import re
from collections import OrderedDict
from pathlib import Path

import pymupdf

from .models import KeyEntry, KeyScope, KeyShift

log = logging.getLogger(__name__)

_COL_SUBJECT_RE = re.compile(r"^\(?\s*(MATHEMATICS|PHYSICS|CHEMISTRY|APTITUDE(?:\s+TEST)?|PLANNING|DRAWING)\s*\)?$", re.I)
_ROW_SUBJECT_RE = re.compile(r"\b(Mathematics|Physics|Chemistry|Aptitude(?:\s+Test)?|Planning|Drawing)\b", re.I)
_LABELED_DATE_RE = re.compile(
    r"(?:Exam\s*Date|Date\s+of\s+Exam\w*)\s*[:\-]?\s*\b(\d{1,2})[./-](\d{1,2})[./-](\d{4})\b",
    re.I,
)
_DATE_RE = re.compile(
    r"(?:Exam\s*Date|Date(?:\s+of\s+Exam\w*)?)?\s*[:\-]?\s*\b(\d{1,2})[./-](\d{1,2})[./-](\d{4})\b",
    re.I,
)
_ISO_DATE_RE = re.compile(r"\b(20\d{2})-(\d{2})-(\d{2})\b")
_TEXT_DATE_RE = re.compile(
    r"\b(\d{1,2})(?:st|nd|rd|th)?\s+(Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)\w*[,.\s]+(20\d{2})\b",
    re.I,
)
_MDY_TEXT_DATE_RE = re.compile(
    r"\b(Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)\w*\.?\s+(\d{1,2})(?:st|nd|rd|th)?[,.\s]+(20\d{2})\b",
    re.I,
)
_MONTHS = {m.lower(): i + 1 for i, m in enumerate(
    ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"])}
_SHIFT_RE = re.compile(
    r"(?:Exam\s*Shift|Shift)\s*[:\-]?\s*(?:Shift\s*[-:]?\s*)?(First|Second|1st|2nd|Morning|Afternoon|Evening|II|I|1|2)\b",
    re.I,
)
_SESSION_RE = re.compile(r"Session\s*[-–:]?\s*(II|I|1|2)\b", re.I)
_QID_RE = re.compile(r"^\d{6,}$")
_MERGED_PAIR_RE = re.compile(r"^(\d{6,})\s+(\S.*)$")
_HEADER_NOISE_RE = re.compile(
    r"^(NATIONAL\s+TESTING|QUESTION\s+ID|CORRECT\s+OPTION|JEE\s*\(Main\)|FINAL\s+ANSWER|"
    r"Paper\s*[-:]?\s*1|B\.?\s*E\.?\s*/\s*B\.?\s*Tech|As\s+on\b|\(?\s*For\s+Centers|"
    r"\d+\s+of\s+\d+$|Page\s+\d+|Sr\.?\s*No|S\.?\s*No|Subject\b)",
    re.I,
)


class AnswerKeyParseError(ValueError):
    pass


def _norm(s: str) -> str:
    return re.sub(r"\s+", " ", s).strip()


def _canon_subject(raw: str) -> str:
    s = _norm(raw).strip("() ").lower()
    if s.startswith("math"):
        return "Mathematics"
    if s.startswith("phys"):
        return "Physics"
    if s.startswith("chem"):
        return "Chemistry"
    return s.title()


def _canon_shift(tok: str) -> str | None:
    t = tok.strip("().,:- ").lower()
    if t in ("first", "1", "1st", "i", "morning", "shift 1", "shift-1", "shift i"):
        return "First"
    if t in ("second", "2", "2nd", "ii", "afternoon", "evening", "shift 2", "shift-2", "shift ii"):
        return "Second"
    return None


def _extract_date(text: str, ignore_as_on: bool = True) -> str | None:
    cleaned = (
        re.sub(
            r"(?:as\s+on|dated)\s*[:\-]?\s*(?:\d{1,2}[./-]\d{1,2}[./-]\d{4}|\d{1,2}(?:st|nd|rd|th)?\s+[A-Za-z]+[,.\s]+\d{4})",
            " ",
            text,
            flags=re.I,
        )
        if ignore_as_on
        else text
    )
    m_lbl = _LABELED_DATE_RE.search(cleaned)
    if m_lbl:
        d, mth, y = m_lbl.groups()
        if 1 <= int(mth) <= 12 and 1 <= int(d) <= 31:
            return f"{int(y):04d}-{int(mth):02d}-{int(d):02d}"
    m = _ISO_DATE_RE.search(cleaned)
    if m:
        y, mth, d = m.groups()
        return f"{int(y):04d}-{int(mth):02d}-{int(d):02d}"
    m = _DATE_RE.search(cleaned)
    if m:
        d, mth, y = m.groups()
        if 1 <= int(mth) <= 12 and 1 <= int(d) <= 31:
            return f"{int(y):04d}-{int(mth):02d}-{int(d):02d}"
    m = _TEXT_DATE_RE.search(cleaned)
    if m:
        d, mon, y = m.groups()
        return f"{int(y):04d}-{_MONTHS[mon[:3].lower()]:02d}-{int(d):02d}"
    m = _MDY_TEXT_DATE_RE.search(cleaned)
    if m:
        mon, d, y = m.groups()
        return f"{int(y):04d}-{_MONTHS[mon[:3].lower()]:02d}-{int(d):02d}"
    return None


def _extract_shift(text: str) -> str | None:
    m = _SHIFT_RE.search(text)
    if m:
        return _canon_shift(m.group(1))
    m2 = re.search(r"\b(First|Second|1st|2nd|Morning|Afternoon|Evening)\s+Shift\b", text, re.I)
    if m2:
        return _canon_shift(m2.group(1))
    return None


def _extract_session(text: str, exam_date: str | None) -> str:
    m = _SESSION_RE.search(text)
    if m:
        val = m.group(1).upper()
        return "2" if val in ("2", "II") else "1"
    # Fallback when NTA header omits 'Session': Jan-Mar is Session 1, Apr-Dec is Session 2
    if exam_date:
        month = int(exam_date.split("-")[1])
        return "1" if month <= 3 else "2"
    return "2"


def _extract_center(text: str) -> str | None:
    if re.search(r"Outside\s+India|International|Foreign|Abroad", text, re.I):
        return "Outside India"
    if re.search(r"For\s+Centers\s+in\s+India|\bDomestic\b", text, re.I):
        return "India"
    return None


def _page_lines_with_coords(page: pymupdf.Page) -> list[tuple[float, float, float, float, str]]:
    """Return (x0, y0, x1, y1, text) for every non-empty text line on page."""
    out = []
    for b in page.get_text("dict")["blocks"]:
        if b["type"] != 0:
            continue
        for ln in b["lines"]:
            t = _norm("".join(s["text"] for s in ln["spans"]))
            if t:
                x0, y0, x1, y1 = ln["bbox"]
                out.append((x0, y0, x1, y1, t))
    return out


def _group_into_rows(items: list[tuple[float, float, float, float, str]], y_tol: float = 4.0) -> list[list[tuple[float, float, float, float, str]]]:
    if not items:
        return []
    sorted_items = sorted(items, key=lambda r: (r[1], r[0]))
    rows: list[list[tuple[float, float, float, float, str]]] = [[sorted_items[0]]]
    for it in sorted_items[1:]:
        prev_y = sum(x[1] for x in rows[-1]) / len(rows[-1])
        if abs(it[1] - prev_y) <= y_tol:
            rows[-1].append(it)
        else:
            rows.append([it])
    for r in rows:
        r.sort(key=lambda x: x[0])
    return rows


def _answer_is_open(ans: str) -> bool:
    """True when a key answer visibly continues on the next line ('a,' / 'a &' / 'a and')."""
    a = ans.rstrip().lower()
    return a.endswith((",", "&")) or a.endswith(" and") or a.endswith(" or")


def _parse_column_cells(cells: list[tuple[float, float, float, float, str]], subject: str, diagnostics: list[str]) -> list[KeyEntry]:
    entries: list[KeyEntry] = []
    rows = _group_into_rows(cells, y_tol=4.0)
    pending_qid: str | None = None

    for row in rows:
        row_text = _norm(" ".join(c[4] for c in row))
        if not row_text or _HEADER_NOISE_RE.search(row_text):
            continue
        is_remark_cont = bool(re.match(r"^(\d{6,}\s*)?\(", row_text))
        is_pair_row = (len(row) >= 2 and bool(_QID_RE.match(row[0][4]))) or (
            bool(_MERGED_PAIR_RE.match(row_text)) and not is_remark_cont
        )
        # Wrapped answer cell: continuation line of a multi-answer key (e.g. "A," / "B" or "A (for all) &" / "B (also ...)")
        if entries and pending_qid is None and not is_pair_row and (
            _answer_is_open(entries[-1].raw_answer) or is_remark_cont
        ):
            prev = entries[-1]
            entries[-1] = KeyEntry(prev.question_id, prev.subject, _norm(f"{prev.raw_answer} {row_text}"))
            continue
        if len(row) >= 2 and _QID_RE.match(row[0][4]):
            if pending_qid:
                diagnostics.append(f"question id {pending_qid} has no answer")
                pending_qid = None
            ans = _norm(" ".join(c[4] for c in row[1:]))
            entries.append(KeyEntry(row[0][4], subject, ans))
            continue
        mm = _MERGED_PAIR_RE.match(row_text)
        if mm and pending_qid is None:
            entries.append(KeyEntry(mm.group(1), subject, _norm(mm.group(2))))
        elif _QID_RE.match(row_text) and pending_qid is None:
            pending_qid = row_text
        elif pending_qid is not None:
            entries.append(KeyEntry(pending_qid, subject, row_text))
            pending_qid = None

    if pending_qid:
        diagnostics.append(f"trailing question id {pending_qid} without answer")
    return entries


def _extract_header_shift_from_coords(
    lines: list[tuple[float, float, float, float, str]],
    max_y: float,
) -> str | None:
    """Fallback when 'Shift' and its value ('1'/'First') sit in separate table header cells."""
    header_items = [it for it in lines if it[1] < max_y]
    for sx0, sy0, sx1, sy1, st in header_items:
        if re.match(r"^(?:Exam\s*)?Shift\s*[:\-]?$", st, re.I):
            sxc = (sx0 + sx1) / 2.0
            for x0, y0, x1, y1, t in header_items:
                if (x0, y0, t) == (sx0, sy0, st):
                    continue
                xc = (x0 + x1) / 2.0
                if (0 <= y0 - sy0 < 35.0 and abs(xc - sxc) < 60.0) or (abs(y0 - sy0) <= 4.0 and 0 < x0 - sx1 < 80.0):
                    cs = _canon_shift(t)
                    if cs:
                        return cs
    for _, _, _, _, t in header_items:
        cleaned = re.sub(r"\b(?:Session|Paper)\s*[-–:]?\s*\S+", " ", t, flags=re.I)
        m = re.search(r"\b(First|Second|1st|2nd|Morning|Afternoon|Evening)\b", cleaned, re.I)
        if m:
            return _canon_shift(m.group(1))
    return None


def _row_has_qid(row: list[tuple[float, float, float, float, str]]) -> bool:
    for _, _, _, _, t in row:
        for w in t.split():
            if _QID_RE.match(w.rstrip(",.")):
                return True
    return False


def _try_parse_column_page(
    lines: list[tuple[float, float, float, float, str]],
    full_text: str,
    page_number: int,
    doc_session_hint: str | None,
    prev_scope: KeyScope | None = None,
) -> KeyShift | None:
    """Parse a 3-column (or stacked-section) shift page if standalone subject headings are present."""
    page_rows = _group_into_rows(lines, y_tol=4.0)
    subj_headers = []
    for row in page_rows:
        if _row_has_qid(row):
            continue  # Subject name inside a data row -> handled by row-table parser
        for x0, y0, x1, y1, t in row:
            m = _COL_SUBJECT_RE.match(t)
            if m:
                subj_headers.append(((x0 + x1) / 2.0, y0, _canon_subject(m.group(1))))

    if not subj_headers:
        return None

    ys = [h[1] for h in subj_headers]
    exam_date = _extract_date(full_text)
    shift_name = _extract_shift(full_text) or _extract_header_shift_from_coords(lines, min(ys))
    if not (exam_date and shift_name) and prev_scope is not None:
        exam_date = exam_date or prev_scope.exam_date
        shift_name = shift_name or prev_scope.shift
    if not (exam_date and shift_name):
        preview = " | ".join(t for _, _, _, _, t in sorted(lines, key=lambda r: (r[1], r[0]))[:6])
        raise AnswerKeyParseError(
            f"page {page_number}: missing Exam Date or Shift in answer key header (found: {preview!r})"
        )
    year = int(exam_date[:4])
    session = (
        _extract_session(full_text, exam_date)
        if _SESSION_RE.search(full_text)
        else (doc_session_hint or (prev_scope.session if prev_scope else _extract_session(full_text, exam_date)))
    )
    center = _extract_center(full_text) or (prev_scope.center_type if prev_scope and exam_date == prev_scope.exam_date and shift_name == prev_scope.shift else "India")
    ks = KeyShift(scope=KeyScope(year, session, exam_date, shift_name, center), page_number=page_number)

    # Check whether subject headers are arranged side-by-side in columns (similar y)
    if len(subj_headers) >= 2 and (max(ys) - min(ys)) < 25.0:
        cols = sorted(subj_headers, key=lambda h: h[0])
        header_y = max(ys)
        buckets: list[list[tuple[float, float, float, float, str]]] = [[] for _ in cols]
        for item in lines:
            x0, y0, x1, y1, t = item
            if y0 <= header_y + 2.0 or _COL_SUBJECT_RE.match(t) or _HEADER_NOISE_RE.search(t):
                continue
            if _DATE_RE.search(t) and ("Exam" in t or "Date" in t):
                continue
            if _SHIFT_RE.search(t) and "Shift" in t:
                continue
            xc = (x0 + x1) / 2.0
            best_i = min(range(len(cols)), key=lambda i: abs(xc - cols[i][0]))
            buckets[best_i].append(item)
        for (_, _, subj), cells in zip(cols, buckets):
            ks.entries.extend(_parse_column_cells(cells, subj, ks.diagnostics))
    else:
        # Stacked vertical subject sections
        ordered = sorted(lines, key=lambda r: (r[1], r[0]))
        cur_subj: str | None = None
        cur_cells: list[tuple[float, float, float, float, str]] = []
        for item in ordered:
            m = _COL_SUBJECT_RE.match(item[4])
            if m:
                if cur_subj and cur_cells:
                    ks.entries.extend(_parse_column_cells(cur_cells, cur_subj, ks.diagnostics))
                cur_subj = _canon_subject(m.group(1))
                cur_cells = []
            elif cur_subj is not None:
                cur_cells.append(item)
        if cur_subj and cur_cells:
            ks.entries.extend(_parse_column_cells(cur_cells, cur_subj, ks.diagnostics))

    return ks if ks.entries else None


def _split_multi_up_row_text(joined: str) -> list[str]:
    """If two side-by-side Subject|QID|Answer tables share one y-line, split them cleanly."""
    matches = list(_ROW_SUBJECT_RE.finditer(joined))
    if len(matches) <= 1:
        return [joined]
    segments: list[str] = []
    starts = [0]
    for m in matches[1:]:
        # Include an optional serial number right before the next Subject token
        pre = joined[:m.start()]
        sno_m = re.search(r"(\b\d{1,3}\s+)$", pre)
        starts.append(sno_m.start(1) if sno_m else m.start())
    for i, st in enumerate(starts):
        end = starts[i + 1] if i + 1 < len(starts) else len(joined)
        segments.append(joined[st:end].strip())
    return segments


def _try_parse_row_table_doc(doc: pymupdf.Document, doc_text_head: str) -> list[KeyShift]:
    """Fallback parser for row-wise NTA Final Answer Key tables (1-up or 2-up) across pages."""
    grouped: OrderedDict[tuple[str, str, str], tuple[int, list[KeyEntry]]] = OrderedDict()
    cur_date: str | None = None
    cur_shift: str | None = None
    cur_center: str = _extract_center(doc_text_head) or "India"
    doc_session = _extract_session(doc_text_head, None) if _SESSION_RE.search(doc_text_head) else None

    for pno, page in enumerate(doc, start=1):
        rows = _group_into_rows(_page_lines_with_coords(page), y_tol=4.0)
        for row in rows:
            raw_joined = " ".join(c[4] for c in row)
            # Non-data header rows update running date/shift/center in top-to-bottom order
            if not _row_has_qid(row) or not _ROW_SUBJECT_RE.search(raw_joined):
                hd = _extract_date(raw_joined, ignore_as_on=True)
                hs = _extract_shift(raw_joined)
                hc = _extract_center(raw_joined)
                if hd:
                    cur_date = hd
                if hs:
                    cur_shift = hs
                if hc:
                    cur_center = hc
                continue

            for seg in _split_multi_up_row_text(raw_joined):
                ms = _ROW_SUBJECT_RE.search(seg)
                if not ms:
                    continue
                subj = _canon_subject(ms.group(1))
                flat_words = seg.split()
                qid_idx = next((i for i, w in enumerate(flat_words) if _QID_RE.match(w.rstrip(",."))), None)
                if qid_idx is None or qid_idx + 1 >= len(flat_words):
                    continue

                prefix_words = flat_words[:qid_idx]
                prefix_text = " ".join(prefix_words)
                row_date = _extract_date(prefix_text, ignore_as_on=True)
                row_shift = _extract_shift(prefix_text)
                if not row_shift:
                    for i, w in enumerate(prefix_words):
                        if _extract_date(w, ignore_as_on=True) and i + 1 < len(prefix_words):
                            row_shift = _canon_shift(prefix_words[i + 1])
                            if row_shift:
                                break
                if not row_shift:
                    for w in prefix_words:
                        if w.lower().strip("().,:-") in ("first", "second", "1st", "2nd", "morning", "afternoon", "evening"):
                            row_shift = _canon_shift(w)
                            break
                row_center = _extract_center(prefix_text)

                if row_date:
                    cur_date = row_date
                if row_shift:
                    cur_shift = row_shift
                if row_center:
                    cur_center = row_center

                r_date = row_date or cur_date
                r_shift = row_shift or cur_shift
                r_center = row_center or cur_center
                if not (r_date and r_shift):
                    continue

                qid = flat_words[qid_idx].rstrip(",.")
                ans = _norm(" ".join(flat_words[qid_idx + 1:]))
                key = (r_date, r_shift, r_center)
                if key not in grouped:
                    grouped[key] = (pno, [])
                grouped[key][1].append(KeyEntry(qid, subj, ans))

    shifts: list[KeyShift] = []
    for (exam_date, shift_name, center), (first_page, entries) in grouped.items():
        year = int(exam_date[:4])
        sess = doc_session or _extract_session("", exam_date)
        shifts.append(KeyShift(KeyScope(year, sess, exam_date, shift_name, center), first_page, entries))
    return shifts


def _disambiguate_scopes(shifts: list[KeyShift]) -> list[KeyShift]:
    """Merge multi-page continuations of the same shift, and disambiguate full Domestic vs Outside India shifts."""
    by_scope: dict[KeyScope, KeyShift] = {}
    out: list[KeyShift] = []
    btech_subjects = {"Mathematics", "Physics", "Chemistry"}

    for s in shifts:
        seen: set[str] = set()
        for e in s.entries:
            if e.question_id in seen:
                s.diagnostics.append(f"duplicate question id {e.question_id} in scope")
            seen.add(e.question_id)

        if s.scope in by_scope:
            prev = by_scope[s.scope]
            prev_ids = {e.question_id for e in prev.entries}
            if prev_ids.isdisjoint(seen):
                prev_subjs = {e.subject for e in prev.entries}
                # Continuation page of an incomplete shift (fewer than 75 entries or missing B.Tech subjects)
                if (10 <= len(prev.entries) < 75) or (
                    prev_subjs < btech_subjects and (prev_subjs | {e.subject for e in s.entries}) <= btech_subjects
                ):
                    prev.entries.extend(s.entries)
                    prev.diagnostics.extend(s.diagnostics)
                    continue
                if s.scope.center_type == "India":
                    alt = KeyScope(s.scope.exam_year, s.scope.session, s.scope.exam_date, s.scope.shift, "Outside India")
                    if alt not in by_scope:
                        s.scope = alt
                        by_scope[alt] = s
                        out.append(s)
                        continue
            raise AnswerKeyParseError(f"duplicate (year, session, date, shift, center) scope: {s.scope}")
        by_scope[s.scope] = s
        out.append(s)
    return out


def parse_answer_key(pdf_path: str | Path) -> list[KeyShift]:
    with pymupdf.open(str(pdf_path)) as doc:
        return _parse_answer_key_doc(doc)


def _parse_answer_key_doc(doc: pymupdf.Document) -> list[KeyShift]:
    if len(doc) == 0:
        raise AnswerKeyParseError("Answer Key PDF has 0 pages")

    total_chars = sum(len(p.get_text().strip()) for p in doc)
    if total_chars < 30:
        raise AnswerKeyParseError(
            "Answer Key PDF appears to be a scanned/image-only file with no selectable text layer."
        )

    head_text = "\n".join(doc[i].get_text() for i in range(min(3, len(doc))))
    if "Question Paper Name" in head_text and "Option Shuffling" in head_text:
        raise AnswerKeyParseError(
            "This file looks like a Question Paper PDF rather than an NTA Final Answer Key PDF."
        )

    doc_session_hint = _extract_session(head_text, None) if _SESSION_RE.search(head_text) else None

    shifts: list[KeyShift] = []
    prev_scope: KeyScope | None = None
    for i, page in enumerate(doc):
        lines = _page_lines_with_coords(page)
        if not lines:
            continue
        ptext = page.get_text()
        ks = _try_parse_column_page(lines, ptext, i + 1, doc_session_hint, prev_scope=prev_scope)
        if ks is not None:
            shifts.append(ks)
            prev_scope = ks.scope

    if not shifts:
        shifts = _try_parse_row_table_doc(doc, head_text)

    if not shifts:
        first_lines = " | ".join(
            _norm(ln) for ln in doc[0].get_text().splitlines() if _norm(ln)
        )[:180]
        raise AnswerKeyParseError(
            f"Could not find valid NTA Final Answer Key tables in PDF (page 1 starts with: {first_lines!r})"
        )

    shifts = _disambiguate_scopes(shifts)
    for s in shifts:
        if s.diagnostics:
            log.warning("key page %d: %s", s.page_number, s.diagnostics)
    return shifts
