"""Parse an NTA CBT question-paper PDF (text anchors + embedded images).

Stems and options are raster images; only metadata is text. We build a (page, y)-ordered
event stream of text lines and image blocks and run a small state machine over it, which
naturally handles questions that straddle page boundaries and bilingual (English + Hindi)
papers where each Question Id appears twice (English first, Hindi second).
"""
from __future__ import annotations

import logging
import re
from pathlib import Path

import pymupdf

from .models import ParsedOption, ParsedPaper, ParsedQuestion

log = logging.getLogger(__name__)

_Q_HEADER = re.compile(r"Question Number\s*:\s*(\d+)\s+Question Id\s*:\s*(\d+)\s+Question Type\s*:\s*(\w+)")
_OPT_ID = re.compile(r"^(\d{6,})\.\s*$")
_SECTION_NAME = re.compile(r"^(Mathematics|Physics|Chemistry) Section ([A-Z])$")
_MONTHS = {m: i + 1 for i, m in enumerate(
    ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"])}
_PAPER_NAME = re.compile(r"(\d{1,2})(?:st|nd|rd|th)\s+(\w{3})\w*\s+(\d{4})\s+Shift\s+(\d)")

# Heuristic thresholds (PDF points) for flagging visual/layout review.
BIG_STEM_HEIGHT = 160
BIG_OPTION_HEIGHT = 60
BIG_OPTION_WIDTH = 300
_OVERLAP_TOL = 6.0  # PDF points tolerance for inline/bottom-aligned option labels


class QuestionPaperParseError(ValueError):
    pass


def _events(doc: pymupdf.Document):
    """Yield (page_no, y0, y1, x0, kind, payload) in reading order."""
    for pno, page in enumerate(doc, start=1):
        items = []
        for b in page.get_text("dict")["blocks"]:
            if b["type"] == 1:
                items.append((b["bbox"][1], b["bbox"][3], b["bbox"][0], "img", b))
            else:
                for ln in b["lines"]:
                    t = "".join(s["text"] for s in ln["spans"]).strip()
                    if t:
                        items.append((ln["bbox"][1], ln["bbox"][3], ln["bbox"][0], "txt", t))
        items.sort(key=lambda i: (round(i[0], 1), i[2]))
        for y0, y1, x0, kind, payload in items:
            yield pno, y0, y1, x0, kind, payload


def _lookup(lines: list[str], label: str) -> str | None:
    for i, ln in enumerate(lines):
        if ln.rstrip(":").strip() == label.rstrip(":").strip() and i + 1 < len(lines):
            return lines[i + 1]
    return None


def _attach_option_images(
    opt_labels: list[tuple[int, float, float, str]],
    opt_images: list[tuple[int, float, float, dict]],
    save_image,
    img_dims: dict[str, tuple[float, float]],
) -> tuple[list[ParsedOption], int]:
    """Match option images to option IDs using vertical overlap, falling back to preceding label."""
    options = [ParsedOption(oid, str(i + 1), i + 1) for i, (_, _, _, oid) in enumerate(opt_labels)]
    unmatched = 0
    if not options:
        return options, len(opt_images)

    for ipno, iy0, iy1, blk in opt_images:
        target_idx: int | None = None
        # 1. Prefer an option label on the same page whose vertical span overlaps this image
        best_dist = float("inf")
        for idx, (lpno, ly0, ly1, _) in enumerate(opt_labels):
            if lpno == ipno and ly1 >= iy0 - _OVERLAP_TOL and ly0 <= iy1 + _OVERLAP_TOL:
                dist = abs(((ly0 + ly1) / 2.0) - ((iy0 + iy1) / 2.0))
                if dist < best_dist:
                    best_dist = dist
                    target_idx = idx
        # 2. Otherwise (e.g. option image stacked below its label, or wrapped onto next page),
        #    attach to the most recent preceding option label in reading order.
        if target_idx is None:
            for idx, (lpno, ly0, ly1, _) in enumerate(opt_labels):
                if (lpno, ly0) <= (ipno, iy0 + _OVERLAP_TOL):
                    target_idx = idx
        # 3. Last resort: attach to the first label that follows (image appeared just above label)
        if target_idx is None:
            target_idx = 0

        if target_idx is None:
            unmatched += 1
            continue
        opt = options[target_idx]
        path = save_image(blk, f"opt_{opt.option_id}_{len(opt.media_paths)}")
        opt.media_paths.append(path)
        img_dims[path] = (blk["bbox"][2] - blk["bbox"][0], blk["bbox"][3] - blk["bbox"][1])

    return options, unmatched


def parse_question_paper(pdf_path: str | Path, media_root: str | Path, slug: str | None = None) -> ParsedPaper:
    pdf_path, media_root = Path(pdf_path), Path(media_root)
    doc = pymupdf.open(str(pdf_path))
    ev = list(_events(doc))
    texts = [p for _, _, _, _, k, p in ev if k == "txt"]

    # Detect flattened / image-only scans where pages after cover have no selectable text layer
    if len(doc) >= 2:
        body_chars = sum(len(p) for pno, _, _, _, k, p in ev if k == "txt" and pno >= 2)
        if body_chars < 50:
            raise QuestionPaperParseError(
                "This PDF appears to be a scanned/image-only file with no selectable text layer "
                "(Question IDs and Option IDs cannot be extracted without OCR). "
                "Please upload an official text-layered NTA PDF."
            )

    paper_name = _lookup(texts, "Question Paper Name :") or ""
    exam_date = shift = None
    mn = _PAPER_NAME.search(paper_name)
    paper = ParsedPaper(paper_name=paper_name, exam_date=None, shift=None, duration_minutes=None,
                        total_marks=None, source_pdf=str(pdf_path))
    if mn:
        d, mon, y, sh = mn.groups()
        if mon in _MONTHS:
            exam_date = f"{int(y):04d}-{_MONTHS[mon]:02d}-{int(d):02d}"
        shift = {"1": "First", "2": "Second"}.get(sh)
    if not (exam_date and shift):
        # Fail before writing any media so a bad PDF never leaves orphaned files behind.
        raise QuestionPaperParseError(f"could not derive exam date/shift from paper name {paper_name!r}")
    paper.exam_date, paper.shift = exam_date, shift
    dur, tot = _lookup(texts, "Duration :"), _lookup(texts, "Total Marks :")
    paper.duration_minutes = int(dur) if dur and dur.isdigit() else None
    paper.total_marks = int(tot) if tot and tot.isdigit() else None

    slug = slug or f"{exam_date}_{shift}"
    out_dir = media_root / slug
    out_dir.mkdir(parents=True, exist_ok=True)

    def save_image(block: dict, name: str) -> str:
        path = out_dir / f"{name}.{block.get('ext', 'png')}"
        path.write_bytes(block["image"])
        return f"{slug}/{path.name}"

    cur_section = cur_subject = cur_section_id = None
    cur: ParsedQuestion | None = None
    phase = "none"  # none | stem | options | skip_dup
    opt_labels: list[tuple[int, float, float, str]] = []
    opt_images: list[tuple[int, float, float, dict]] = []
    stem_n = 0
    awaiting_section_id = False
    img_dims: dict[str, tuple[float, float]] = {}
    seen_qids: set[str] = set()
    skipped_bilingual = 0
    total_unmatched_opt_imgs = 0

    def finish():
        nonlocal cur, opt_labels, opt_images, total_unmatched_opt_imgs
        if cur is None:
            opt_labels, opt_images = [], []
            return
        if opt_labels or opt_images:
            cur.options, unmatched = _attach_option_images(opt_labels, opt_images, save_image, img_dims)
            total_unmatched_opt_imgs += unmatched
            opt_labels, opt_images = [], []
        if cur.question_type == "MCQ" and len(cur.options) != 4:
            cur.review_flag = True
            cur.review_notes.append(f"expected 4 options, found {len(cur.options)}")
        if not cur.media_paths:
            cur.review_flag = True
            cur.review_notes.append("no stem image found")
        for o in cur.options:
            if not o.media_paths and not o.option_text:
                cur.review_flag = True
                cur.review_notes.append(f"option {o.option_id} has no image/text")
        for pth in cur.media_paths:
            w, h = img_dims.get(pth, (0, 0))
            if h > BIG_STEM_HEIGHT or len(cur.media_paths) > 1:
                cur.review_flag = True
                cur.review_notes.append("tall or multi-image stem (possible diagram/figure)")
                break
        for o in cur.options:
            for pth in o.media_paths:
                w, h = img_dims.get(pth, (0, 0))
                if h > BIG_OPTION_HEIGHT or w > BIG_OPTION_WIDTH or len(o.media_paths) > 1:
                    cur.review_flag = True
                    cur.review_notes.append(f"option {o.option_id} large/multi image (possible figure)")
                    break
        paper.questions.append(cur)
        cur = None

    for pno, y0, y1, x0, kind, payload in ev:
        if kind == "txt":
            line = payload
            if awaiting_section_id and line.isdigit():
                cur_section_id = line
                awaiting_section_id = False
                continue
            ms = _SECTION_NAME.match(line)
            if ms:
                finish()
                phase = "none"
                cur_subject, cur_section = ms.group(1), line
                continue
            if line == "Section Id :":
                awaiting_section_id = True
                continue
            mq = _Q_HEADER.search(line)
            if mq:
                finish()
                if cur_subject is None:
                    raise QuestionPaperParseError(f"page {pno}: question before any section header")
                qn, qid, qt = mq.groups()
                if qid in seen_qids:
                    # Bilingual NTA PDF: keep the first (English) occurrence and skip Hindi/regional repeat
                    skipped_bilingual += 1
                    phase = "skip_dup"
                    continue
                seen_qids.add(qid)
                if qt not in ("MCQ", "SA"):
                    paper.diagnostics.append(f"question {qid}: unsupported type {qt!r}")
                cur = ParsedQuestion(int(qn), qid, qt, cur_subject, cur_section or "", cur_section_id)
                phase, opt_labels, opt_images, stem_n = "stem", [], [], 0
                continue
            if cur is None or phase == "skip_dup":
                continue
            if line.startswith("Options :"):
                phase = "options"
                continue
            mo = _OPT_ID.match(line)
            if mo and phase == "options":
                opt_labels.append((pno, y0, y1, mo.group(1)))
                continue
            if line.startswith("Possible Answers"):
                phase = "none"   # SA template placeholder, ignored (answer comes from key)
        else:  # image
            if cur is None or phase == "skip_dup":
                continue
            if phase == "stem":
                p = save_image(payload, f"q_{cur.question_id}_stem_{stem_n}")
                img_dims[p] = (payload["bbox"][2] - payload["bbox"][0], payload["bbox"][3] - payload["bbox"][1])
                cur.media_paths.append(p)
                stem_n += 1
            elif phase == "options":
                opt_images.append((pno, y0, y1, payload))
    finish()

    if skipped_bilingual:
        log.info("Skipped %d duplicate bilingual question block(s) (kept English only)", skipped_bilingual)
    if total_unmatched_opt_imgs:
        paper.diagnostics.append(f"{total_unmatched_opt_imgs} option image(s) not attached to any option label")
    ids = [q.question_id for q in paper.questions]
    nums = [q.question_number for q in paper.questions]
    if len(set(ids)) != len(ids):
        paper.diagnostics.append("duplicate question ids in paper")
    if len(set(nums)) != len(nums):
        paper.diagnostics.append("duplicate question numbers in paper")
    for q in paper.questions:
        if q.review_flag:
            paper.diagnostics.append(f"Q{q.question_number} ({q.question_id}) flagged: {'; '.join(dict.fromkeys(q.review_notes))}")
    return paper
