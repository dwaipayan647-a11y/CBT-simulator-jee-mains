"""Parse an ExamGOAL-style JEE Main question-paper PDF (question paper + answer key in one file).

Layout assumptions (single-language papers only):
  * page 1 is a cover carrying "JEE Main <year> (Online)" and "<day> <Month> <Morning|Evening> Shift";
  * every question starts with a "Q<n>." line followed by its type ("MCQ ..." / "Numerical");
  * maths/chemistry is vector/Type3 glyphs, so question stems and options are *rendered* from page
    regions (never extracted as text);
  * options are labelled "(A)".."(D)" and may sit inline, in a 2x2 grid or one per line;
  * a QR code + "Open solution" link sits right of each question (ignored by clipping on x);
  * promo banners, headers, footers and the last promo page are ignored;
  * the answer key ("Answer Key" page) lists "<n>. <answer>"; "Scan QR" means the question was dropped.
"""
from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field
from pathlib import Path

import pymupdf

from .models import ParsedOption, ParsedPaper, ParsedQuestion

log = logging.getLogger(__name__)

SUBJECTS = ("Mathematics", "Physics", "Chemistry")
DURATION_MINUTES = 180
MARKS_PER_QUESTION = 4

_MONTHS = {m: i + 1 for i, m in enumerate(
    ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"])}
_COVER = re.compile(
    r"JEE Main\s+(\d{4})\s+\(Online\)\s+(\d{1,2})(?:st|nd|rd|th)?\s+([A-Za-z]+)\s+(Morning|Evening)\s+Shift", re.I)
_Q_HEADER = re.compile(r"^Q(\d+)\.$")
_SECTION_COUNT = re.compile(r"^\d+\s+questions?$", re.I)
_KEY_LINE = re.compile(r"^(\d+)\.\s+(\S.*)$")
_OPT_WORD = re.compile(r"^\(([A-D])\)$")

# Geometry (PDF points, A4 page 595x842). The right-hand column (x>=510) holds QR + "Open solution".
CLIP_X0, CLIP_X1 = 30.0, 508.0
PAGE_TOP = 60.0            # below the running ExamGOAL header
FOOTER_MARGIN = 10.0       # gap kept above the "Keep practising" banner
RULE_GAP = 12.0            # gap kept above the next header (separator rule sits ~17pt above it)
MIN_SEGMENT_HEIGHT = 8.0
RENDER_ZOOM = 2.5
INK_THRESHOLD = 170        # pixel channel value below which a pixel counts as ink (watermark is lighter)
CROP_PAD_PX = 6


class QuestionPaperParseError(ValueError):
    pass


@dataclass
class _Line:
    page: int
    x0: float
    y0: float
    x1: float
    y1: float
    text: str


@dataclass
class _Q:
    number: int
    qtype: str
    subject: str
    segments: list[tuple[int, float, float]] = field(default_factory=list)  # (page index, y0, y1)


def _lines(page: pymupdf.Page, pno: int) -> list[_Line]:
    out = []
    for b in page.get_text("dict", flags=pymupdf.TEXTFLAGS_TEXT)["blocks"]:
        if b["type"] != 0:
            continue
        for ln in b["lines"]:
            t = "".join(s["text"] for s in ln["spans"]).strip()
            if t:
                x0, y0, x1, y1 = ln["bbox"]
                out.append(_Line(pno, x0, y0, x1, y1, t))
    out.sort(key=lambda l: (l.y0, l.x0))
    return out


def _parse_cover(text: str) -> tuple[int, str, str, str, str]:
    m = _COVER.search(text)
    if not m:
        raise QuestionPaperParseError(
            "cover page not recognised (expected 'JEE Main <year> (Online) <day> <Month> <Morning|Evening> Shift')")
    year, day, month, part = m.groups()
    mon = _MONTHS.get(month[:3].lower())
    if not mon:
        raise QuestionPaperParseError(f"unknown month {month!r} on cover page")
    exam_date = f"{int(year):04d}-{mon:02d}-{int(day):02d}"
    shift = "First" if part.lower() == "morning" else "Second"
    session = "1" if mon <= 3 else "2"
    name = f"JEE Main {year} (Online) {m.group(2)} {month} {part.title()} Shift"
    return int(year), session, exam_date, shift, name


def _parse_answer_key(pages: list[pymupdf.Page]) -> dict[int, str]:
    """Collect '<n>. <answer>' lines from the answer-key page(s). 'Scan QR' (no answer) -> 'Dropped'."""
    key: dict[int, str] = {}
    for page in pages:
        text = page.get_text()
        if "Your Exam. Our Responsibility." in text:
            break
        for raw in text.splitlines():
            line = raw.strip()
            if line.lower().startswith("for numerical answers"):
                break
            m = _KEY_LINE.match(line)
            if not m:
                continue
            n, ans = int(m.group(1)), re.sub(r"\s+", " ", m.group(2)).strip()
            if re.fullmatch(r"scan\s*qr", ans, re.I):
                ans = "Dropped"
            if n in key:
                raise QuestionPaperParseError(f"answer key lists question {n} twice")
            key[n] = ans
    return key


def _collect_questions(doc: pymupdf.Document, first: int, last: int) -> list[_Q]:
    """Walk question pages in reading order and compute the page regions each question occupies."""
    questions: list[_Q] = []
    cur: _Q | None = None
    subject: str | None = None
    for pno in range(first, last + 1):
        page = doc[pno]
        lines = _lines(page, pno)
        foot = next((l.y0 for l in lines if l.text.startswith("Keep practising")), page.rect.height - 70)
        bottom = foot - FOOTER_MARGIN
        events: list[tuple[float, str, object]] = []   # (y0, kind, payload) kind: head|bound
        for i, l in enumerate(lines):
            m = _Q_HEADER.match(l.text)
            if m and l.x0 < 60:
                row = [r for r in lines if abs(r.y0 - l.y0) <= 8 and r is not l and r.x0 > l.x1]
                row_text = " ".join(r.text for r in sorted(row, key=lambda r: r.x0))
                if re.search(r"\bNumerical\b", row_text, re.I):
                    qtype = "SA"
                elif re.search(r"\bMCQ\b", row_text, re.I):
                    qtype = "MCQ"
                else:
                    raise QuestionPaperParseError(f"page {pno + 1}: Q{m.group(1)} has unknown type {row_text!r}")
                tag = next((s for s in SUBJECTS if re.search(rf"\b{s}\b", row_text)), None)
                hdr_bottom = max([l.y1] + [r.y1 for r in row])
                events.append((l.y0, "head", (int(m.group(1)), qtype, tag, hdr_bottom)))
            elif l.x0 < 60 and not l.text[0].isdigit() and l.text.lower() != "answer key" \
                    and any(_SECTION_COUNT.match(o.text) and abs(o.y0 - l.y0) < 40 for o in lines[i + 1:i + 4]):
                events.append((l.y0, "bound", l.text.title()))
        events.sort(key=lambda e: e[0])

        # a question continuing from the previous page occupies the page top until the first event
        if cur is not None:
            end = events[0][0] - RULE_GAP if events else bottom
            if end - PAGE_TOP >= MIN_SEGMENT_HEIGHT:
                cur.segments.append((pno, PAGE_TOP, min(end, bottom)))
        for idx, (y0, kind, payload) in enumerate(events):
            nxt = events[idx + 1][0] - RULE_GAP if idx + 1 < len(events) else bottom
            if kind == "bound":
                cur = None
                if payload in SUBJECTS:
                    subject = payload
                continue
            number, qtype, tag, hdr_bottom = payload  # type: ignore[misc]
            q_subject = tag or subject
            if q_subject is None:
                raise QuestionPaperParseError(f"page {pno + 1}: Q{number} appears before any subject section")
            cur = _Q(number, qtype, q_subject)
            questions.append(cur)
            if nxt - (hdr_bottom + 3) >= MIN_SEGMENT_HEIGHT:
                cur.segments.append((pno, hdr_bottom + 3, min(nxt, bottom)))
    return questions


def _find_options(doc: pymupdf.Document, q: _Q) -> list[tuple[int, int, float, float, float]]:
    """Locate the last (A)(B)(C)(D) label run: [(segment idx, letter idx, x0, x1, y0)]."""
    labels = []
    for si, (pno, y0, y1) in enumerate(q.segments):
        clip = pymupdf.Rect(CLIP_X0, y0 - 1, CLIP_X1, y1 + 1)
        page = doc[pno]
        # a real option label begins its own text line; "(A)" inside option text (e.g. "(A) and (R)") does not
        starts = [ln["bbox"] for b in page.get_text("dict", clip=clip, flags=pymupdf.TEXTFLAGS_TEXT)["blocks"]
                  for ln in b.get("lines", ())]
        for w in sorted(page.get_text("words", clip=clip), key=lambda w: (round(w[1]), w[0])):
            m = _OPT_WORD.match(w[4])
            if m and any(abs(b[0] - w[0]) < 1.5 and abs(b[1] - w[1]) < 4 for b in starts):
                labels.append((si, m.group(1), w[0], w[2], w[1]))
    for i in range(len(labels) - 3, -1, -1):
        if "".join(l[1] for l in labels[i:i + 4]) == "ABCD":
            return [(l[0], "ABCD".index(l[1]), l[2], l[3], l[4]) for l in labels[i:i + 4]]
    return []


def _render(doc: pymupdf.Document, pno: int, rect: pymupdf.Rect, out: Path) -> bool:
    """Render a page region to PNG, trimming blank rows top/bottom. Returns False if nothing visible."""
    pix = doc[pno].get_pixmap(matrix=pymupdf.Matrix(RENDER_ZOOM, RENDER_ZOOM), clip=rect, alpha=False)
    stride, n, data = pix.stride, pix.n, pix.samples
    ink = [min(data[r * stride:r * stride + pix.width * n]) < INK_THRESHOLD for r in range(pix.height)]
    if not any(ink):
        return False
    top = max(ink.index(True) - CROP_PAD_PX, 0)
    bot = min(pix.height - ink[::-1].index(True) + CROP_PAD_PX, pix.height)
    # re-render only the inked band (cropping in PDF space keeps the pixmap origin trivial)
    tight = pymupdf.Rect(rect.x0, rect.y0 + top / RENDER_ZOOM, rect.x1, rect.y0 + bot / RENDER_ZOOM)
    doc[pno].get_pixmap(matrix=pymupdf.Matrix(RENDER_ZOOM, RENDER_ZOOM), clip=tight, alpha=False).save(str(out))
    return True


def parse_question_paper(pdf_path: str | Path, media_root: str | Path, slug: str | None = None) -> ParsedPaper:
    pdf_path, media_root = Path(pdf_path), Path(media_root)
    try:
        doc = pymupdf.open(str(pdf_path))
    except Exception as exc:  # corrupt / not a PDF
        raise QuestionPaperParseError(f"cannot open PDF: {exc}") from exc
    with doc:
        if len(doc) < 3:
            raise QuestionPaperParseError("PDF is too short to be a question paper with answer key")
        year, session, exam_date, shift, name = _parse_cover(doc[0].get_text())

        key_page = next((i for i, p in enumerate(doc)
                         if any(t.strip() == "Answer Key" for t in p.get_text().splitlines())), None)
        if key_page is None:
            raise QuestionPaperParseError("no 'Answer Key' page found")
        key = _parse_answer_key([doc[i] for i in range(key_page, len(doc))])

        questions = _collect_questions(doc, 1, key_page - 1)
        if not questions:
            raise QuestionPaperParseError("no questions found")
        numbers = [q.number for q in questions]
        if sorted(numbers) != list(range(1, len(numbers) + 1)):
            raise QuestionPaperParseError(f"question numbers are not a contiguous 1..N run: {sorted(numbers)}")
        missing = [q.number for q in questions if q.number not in key]
        if missing:
            raise QuestionPaperParseError(f"answer key has no entry for question(s) {missing}")

        paper = ParsedPaper(paper_name=name, exam_date=exam_date, shift=shift, duration_minutes=DURATION_MINUTES,
                            total_marks=MARKS_PER_QUESTION * len(questions), source_pdf=str(pdf_path),
                            exam_year=year, session=session)
        slug = slug or f"{exam_date}_{shift}"
        out_dir = media_root / slug
        created_dir = not out_dir.exists()
        out_dir.mkdir(parents=True, exist_ok=True)
        written: list[Path] = []

        def save(pno: int, y0: float, y1: float, x0: float, x1: float, fname: str) -> str | None:
            if y1 - y0 < 1 or x1 - x0 < 1:
                return None
            path = out_dir / fname
            if _render(doc, pno, pymupdf.Rect(x0, y0, x1, y1), path):
                written.append(path)
                return f"{slug}/{fname}"
            return None

        try:
            shift_no = "1" if shift == "First" else "2"
            for q in sorted(questions, key=lambda q: q.number):
                qid = f"{exam_date}-{shift_no}-{q.number}"
                sec = "A" if q.qtype == "MCQ" else "B"
                pq = ParsedQuestion(q.number, qid, q.qtype, q.subject, f"{q.subject} Section {sec}", None,
                                    raw_answer=key[q.number])
                labels = _find_options(doc, q) if q.qtype == "MCQ" else []
                if q.qtype == "MCQ" and not labels:
                    raise QuestionPaperParseError(f"Q{q.number}: could not find options (A)-(D)")

                # group labels into visual rows (same segment, same baseline)
                rows: list[list[tuple]] = []
                for lab in labels:
                    if rows and rows[-1][0][0] == lab[0] and abs(rows[-1][0][4] - lab[4]) < 4:
                        rows[-1].append(lab)
                    else:
                        rows.append([lab])
                first_seg, first_y = (rows[0][0][0], rows[0][0][4] - 3) if rows else (None, None)

                n_stem = 0
                for si, (pno, y0, y1) in enumerate(q.segments):
                    if first_seg is not None and si > first_seg:
                        break
                    end = first_y if si == first_seg else y1
                    p = save(pno, y0, end, CLIP_X0, CLIP_X1, f"q_{qid}_stem_{n_stem}.png")
                    if p:
                        pq.media_paths.append(p)
                        n_stem += 1
                if not pq.media_paths:
                    pq.review_flag = True
                    pq.review_notes.append("no visible question content extracted")

                opts = [ParsedOption(L, L, i + 1) for i, L in enumerate("ABCD")] if labels else []
                for ri, row in enumerate(rows):
                    si = row[0][0]
                    pno, _, seg_y1 = q.segments[si]
                    top = row[0][4] - 3
                    nxt_row = rows[ri + 1] if ri + 1 < len(rows) else None
                    bot = nxt_row[0][4] - 3 if nxt_row and nxt_row[0][0] == si else seg_y1
                    for ci, lab in enumerate(row):
                        right = row[ci + 1][2] - 2 if ci + 1 < len(row) else CLIP_X1
                        o = opts[lab[1]]
                        p = save(pno, top, bot, lab[3] + 1.5, right, f"opt_{qid}_{o.option_id}_0.png")
                        if p:
                            o.media_paths.append(p)
                    # option content spilling onto following pages
                    if nxt_row is None:
                        last = opts[row[-1][1]]
                        for sj in range(si + 1, len(q.segments)):
                            spno, sy0, sy1 = q.segments[sj]
                            p = save(spno, sy0, sy1, CLIP_X0, CLIP_X1,
                                     f"opt_{qid}_{last.option_id}_{len(last.media_paths)}.png")
                            if p:
                                last.media_paths.append(p)
                for o in opts:
                    if not o.media_paths:
                        pq.review_flag = True
                        pq.review_notes.append(f"option {o.option_label} has no visible content")
                pq.options = opts
                paper.questions.append(pq)
        except Exception:
            # Never leave orphaned media behind for a paper that failed to parse.
            for f in written:
                f.unlink(missing_ok=True)
            if created_dir:
                try:
                    out_dir.rmdir()
                except OSError:
                    pass
            raise

    dropped = [q.question_number for q in paper.questions if q.raw_answer == "Dropped"]
    if dropped:
        paper.diagnostics.append(f"dropped question(s) (no answer in key): {dropped}")
    return paper
