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

_Q_HEADER = re.compile(r"Question Number\s*:\s*(\d+)\s+Question Id\s*:\s*(\d+)\s+Question Type\s*:\s*(\w+)", re.I)
_Q_NUM_PART = re.compile(r"Question Number\s*:\s*(\d+)", re.I)
_Q_ID_PART = re.compile(r"Question Id\s*:\s*(\d+)", re.I)
_Q_TYPE_PART = re.compile(r"Question Type\s*:\s*([A-Za-z]+)", re.I)
_OPT_ID = re.compile(r"^(\d{6,})\.\s*(.*)$")
_SECTION_NAME = re.compile(
    r"^(?:Section(?:\s+Name)?\s*[:\-]\s*|Subject\s*[:\-]\s*)?"
    r"(Mathematics|Physics|Chemistry)(?:\s*[-_:]?\s*Section\s*[-:]?\s*([A-Z0-9]+))?\s*$",
    re.I,
)
_MONTHS = {m: i + 1 for i, m in enumerate(
    ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"])}
_PAPER_NAME = re.compile(r"(\d{1,2})(?:st|nd|rd|th)?\s+(\w{3})\w*\s+(\d{4})\s+Shift\s*[-:]?\s*(\d|First|Second)", re.I)
_META_LINE = re.compile(
    r"^(?:Correct\s+Marks\b|Wrong\s+Marks\b|(?:Display\s+Question\s+)?Number\s*:\s*(?:Yes|No)\b|"
    r"Option\s+Shuffling\s*:|Display\s+Question\b|Is\s+Question\s+Mandatory\s*:|"
    r"Response\s+Type\s*:|Evaluation\s+Required\b|Show\s+Word\s+Count\s*:|"
    r"Answers?\s+Type\s*:|Text\s+Areas\s*:|Possible\s+Answers\b|"
    r"Sub-Section\b|Section\s+(?:Number|type|Marks)\s*:|Mandatory\s+or\s+Optional\s*:|"
    r"Number\s+of\s+Questions\b|Maximum\s+Instruction\s+Time\s*:|Question\s+Shuffling\b|"
    r"Page\s+\d+\b|\d+\s+of\s+\d+$)",
    re.I,
)

# Heuristic thresholds (PDF points) for flagging visual/layout review.
BIG_STEM_HEIGHT = 160
BIG_OPTION_HEIGHT = 60
BIG_OPTION_WIDTH = 300
_OVERLAP_TOL = 6.0  # PDF points tolerance for inline/bottom-aligned option labels


class QuestionPaperParseError(ValueError):
    pass


def _is_broken_placeholder(img_bytes: bytes) -> bool:
    """Detect tiny browser broken-image placeholder icons (e.g. 14x16 green-hill/blue-sky icon in NTA PDFs)."""
    try:
        px = pymupdf.Pixmap(img_bytes)
    except Exception:
        return False
    if px.width > 28 or px.height > 28 or px.n < 3:
        return False
    samples, n = px.samples, px.n
    has_green = has_blue = False
    for i in range(0, len(samples), n):
        r, g, b = samples[i], samples[i + 1], samples[i + 2]
        if g - r > 20 and g - b > 10:
            has_green = True
        elif b - r > 20 and b - g > 5:
            has_blue = True
        if has_green and has_blue:
            return True
    return False


def _events(doc: pymupdf.Document):
    """Yield (page_no, y0, y1, x0, kind, payload) in reading order without boundary-flipping y buckets."""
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
        if not items:
            continue
        items.sort(key=lambda i: (i[0], i[2]))
        rows: list[list[tuple]] = [[items[0]]]
        for it in items[1:]:
            if abs(it[0] - rows[-1][0][0]) <= 2.0:
                rows[-1].append(it)
            else:
                rows.append([it])
        for r in rows:
            r.sort(key=lambda i: i[2])
            for y0, y1, x0, kind, payload in r:
                yield pno, y0, y1, x0, kind, payload


def _lookup(lines: list[str], label: str) -> str | None:
    key = label.rstrip(":").strip()
    inline_re = re.compile(rf"^{re.escape(key)}\s*:\s*(.+)$", re.I)
    for i, ln in enumerate(lines):
        m = inline_re.match(ln)
        if m and m.group(1).strip():
            return m.group(1).strip()
        if ln.rstrip(":").strip().lower() == key.lower() and i + 1 < len(lines):
            return lines[i + 1]
    return None


def _match_opt_images_to_labels(
    opt_labels: list[tuple[int, float, float, str, str]],
    opt_images: list[tuple[int, float, float, dict]],
) -> tuple[list[list[dict]], int]:
    """Group option image blocks onto option labels by vertical overlap, then preceding label."""
    grouped: list[list[dict]] = [[] for _ in opt_labels]
    if not opt_labels:
        return grouped, len(opt_images)
    for ipno, iy0, iy1, blk in opt_images:
        target_idx: int | None = None
        best_dist = float("inf")
        for idx, (lpno, ly0, ly1, _, _) in enumerate(opt_labels):
            if lpno == ipno and ly1 >= iy0 - _OVERLAP_TOL and ly0 <= iy1 + _OVERLAP_TOL:
                dist = abs(((ly0 + ly1) / 2.0) - ((iy0 + iy1) / 2.0))
                if dist < best_dist:
                    best_dist = dist
                    target_idx = idx
        if target_idx is None:
            for idx, (lpno, ly0, _, _, _) in enumerate(opt_labels):
                if (lpno, ly0) <= (ipno, iy0 + _OVERLAP_TOL):
                    target_idx = idx
        if target_idx is None:
            target_idx = 0
        grouped[target_idx].append(blk)
    return grouped, 0


def _attach_option_images(
    opt_labels: list[tuple[int, float, float, str, str]],
    opt_images: list[tuple[int, float, float, dict]],
    save_image,
    img_dims: dict[str, tuple[float, float]],
) -> tuple[list[ParsedOption], int]:
    """Match option images to option IDs using vertical overlap, falling back to preceding label."""
    options = [
        ParsedOption(oid, str(i + 1), i + 1, option_text=otext)
        for i, (_, _, _, oid, otext) in enumerate(opt_labels)
    ]
    grouped, unmatched = _match_opt_images_to_labels(opt_labels, opt_images)
    for opt, blks in zip(options, grouped):
        for blk in blks:
            path = save_image(blk, f"opt_{opt.option_id}_{len(opt.media_paths)}")
            opt.media_paths.append(path)
            img_dims[path] = (blk["bbox"][2] - blk["bbox"][0], blk["bbox"][3] - blk["bbox"][1])
    return options, unmatched


def parse_question_paper(pdf_path: str | Path, media_root: str | Path, slug: str | None = None) -> ParsedPaper:
    pdf_path, media_root = Path(pdf_path), Path(media_root)
    with pymupdf.open(str(pdf_path)) as doc:
        ev = list(_events(doc))
        n_pages = len(doc)
    texts = [p for _, _, _, _, k, p in ev if k == "txt"]

    # Detect flattened / image-only scans where pages after cover have no selectable text layer
    if n_pages >= 2:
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
        if mon.lower() in _MONTHS:
            exam_date = f"{int(y):04d}-{_MONTHS[mon.lower()]:02d}-{int(d):02d}"
        shift = {"1": "First", "2": "Second", "first": "First", "second": "Second"}.get(sh.lower())
    if not (exam_date and shift):
        # Fail before writing any media so a bad PDF never leaves orphaned files behind.
        raise QuestionPaperParseError(f"could not derive exam date/shift from paper name {paper_name!r}")
    paper.exam_date, paper.shift = exam_date, shift
    dur, tot = _lookup(texts, "Duration :"), _lookup(texts, "Total Marks :")
    paper.duration_minutes = int(dur) if dur and dur.isdigit() else None
    paper.total_marks = int(tot) if tot and tot.isdigit() else None

    slug = slug or f"{exam_date}_{shift}"
    out_dir = media_root / slug
    created_out_dir = not out_dir.exists()
    out_dir.mkdir(parents=True, exist_ok=True)
    written_files: list[Path] = []
    broken_paths: set[str] = set()

    def save_image(block: dict, name: str) -> str:
        path = out_dir / f"{name}.{block.get('ext', 'png')}"
        path.write_bytes(block["image"])
        written_files.append(path)
        rel = f"{slug}/{path.name}"
        if _is_broken_placeholder(block["image"]):
            broken_paths.add(rel)
        return rel

    def cleanup_written() -> None:
        for f in written_files:
            f.unlink(missing_ok=True)
        if created_out_dir and out_dir.is_dir():
            try:
                out_dir.rmdir()
            except OSError:
                pass

    cur_section = cur_subject = cur_section_id = None
    cur: ParsedQuestion | None = None
    dup_target: ParsedQuestion | None = None
    phase = "none"  # none | stem | options | skip_dup | dup_stem | dup_options | pending_q
    opt_labels: list[tuple[int, float, float, str, str]] = []
    opt_images: list[tuple[int, float, float, dict]] = []
    stem_lines: list[str] = []
    pending_hdr: dict[str, str] = {}
    pending_hdr_key: str | None = None
    pending_stem_imgs: list[dict] = []
    stem_n = 0
    awaiting_section_id = False
    img_dims: dict[str, tuple[float, float]] = {}
    by_qid: dict[str, ParsedQuestion] = {}
    skipped_bilingual = 0
    recovered_broken = 0
    total_unmatched_opt_imgs = 0

    def finish():
        nonlocal cur, dup_target, opt_labels, opt_images, stem_lines, total_unmatched_opt_imgs, recovered_broken
        if dup_target is not None:
            if opt_labels and opt_images:
                grouped, _ = _match_opt_images_to_labels(opt_labels, opt_images)
                opt_by_id = {o.option_id: o for o in dup_target.options}
                for (_, _, _, oid, otext), blks in zip(opt_labels, grouped):
                    target_opt = opt_by_id.get(oid)
                    if target_opt is None:
                        continue
                    needs_fix = (not target_opt.media_paths and not target_opt.option_text) or any(
                        p in broken_paths for p in target_opt.media_paths
                    )
                    if not needs_fix:
                        continue
                    good_blks = [b for b in blks if not _is_broken_placeholder(b["image"])]
                    if good_blks:
                        for old_rel in target_opt.media_paths:
                            broken_paths.discard(old_rel)
                            img_dims.pop(old_rel, None)
                            (media_root / old_rel).unlink(missing_ok=True)
                        target_opt.media_paths.clear()
                        for blk in good_blks:
                            p = save_image(blk, f"opt_{target_opt.option_id}_{len(target_opt.media_paths)}")
                            target_opt.media_paths.append(p)
                            img_dims[p] = (blk["bbox"][2] - blk["bbox"][0], blk["bbox"][3] - blk["bbox"][1])
                        recovered_broken += 1
                    elif not target_opt.media_paths and not target_opt.option_text and otext:
                        target_opt.option_text = otext
            dup_target = None
            opt_labels, opt_images, stem_lines = [], [], []
            return

        if cur is None:
            opt_labels, opt_images, stem_lines = [], [], []
            return
        if stem_lines and not cur.prompt_text:
            cur.prompt_text = "\n".join(stem_lines).strip()
        if opt_labels or opt_images:
            cur.options, unmatched = _attach_option_images(opt_labels, opt_images, save_image, img_dims)
            total_unmatched_opt_imgs += unmatched
        opt_labels, opt_images, stem_lines = [], [], []
        paper.questions.append(cur)
        by_qid[cur.question_id] = cur
        cur = None

    def start_question(qn: str, qid: str, qt: str, pno: int):
        nonlocal cur, dup_target, phase, opt_labels, opt_images, stem_lines, stem_n, skipped_bilingual
        if cur_subject is None:
            raise QuestionPaperParseError(f"page {pno}: question before any section header")
        qt_u = qt.upper()
        if qid in by_qid:
            skipped_bilingual += 1
            prev_q = by_qid[qid]
            has_broken_or_missing_opt = any(
                (not o.media_paths and not o.option_text) or any(p in broken_paths for p in o.media_paths)
                for o in prev_q.options
            )
            if has_broken_or_missing_opt:
                dup_target = prev_q
                phase, opt_labels, opt_images = "dup_stem", [], []
            else:
                dup_target = None
                phase = "skip_dup"
            return
        if qt_u not in ("MCQ", "SA"):
            paper.diagnostics.append(f"question {qid}: unsupported type {qt!r}")
        cur = ParsedQuestion(int(qn), qid, qt_u, cur_subject, cur_section or "", cur_section_id)
        phase, opt_labels, opt_images, stem_lines, stem_n = "stem", [], [], [], 0
        for blk in pending_stem_imgs:
            p = save_image(blk, f"q_{cur.question_id}_stem_{stem_n}")
            img_dims[p] = (blk["bbox"][2] - blk["bbox"][0], blk["bbox"][3] - blk["bbox"][1])
            cur.media_paths.append(p)
            stem_n += 1
        pending_stem_imgs.clear()

    try:
        for pno, y0, y1, x0, kind, payload in ev:
            if kind == "txt":
                line = payload
                if awaiting_section_id:
                    awaiting_section_id = False
                    if line.isdigit():
                        cur_section_id = line
                        continue

                # Handle standalone split header cell values ("Question Number :" -> "11")
                if pending_hdr_key is not None:
                    k = pending_hdr_key
                    pending_hdr_key = None
                    if (k in ("qn", "qid") and line.isdigit()) or (k == "qt" and re.match(r"^[A-Za-z]+$", line)):
                        pending_hdr[k] = line
                        if {"qn", "qid", "qt"} <= pending_hdr.keys():
                            h = dict(pending_hdr)
                            pending_hdr.clear()
                            start_question(h["qn"], h["qid"], h["qt"], pno)
                        continue

                ms = _SECTION_NAME.match(line)
                if ms:
                    finish()
                    pending_hdr.clear()
                    pending_stem_imgs.clear()
                    phase = "none"
                    subj = ms.group(1).title()
                    sec_let = ms.group(2).upper() if ms.group(2) else ""
                    cur_subject = subj
                    cur_section = f"{subj} Section {sec_let}".strip() if sec_let else subj
                    continue

                if line.lower().startswith("section id"):
                    m_sid = re.match(r"^Section\s+Id\s*:\s*(\d+)$", line, re.I)
                    if m_sid:
                        cur_section_id = m_sid.group(1)
                    else:
                        awaiting_section_id = True
                    continue

                mq = _Q_HEADER.search(line)
                if mq:
                    finish()
                    pending_hdr.clear()
                    pending_stem_imgs.clear()
                    qn, qid, qt = mq.groups()
                    start_question(qn, qid, qt, pno)
                    continue

                # Multi-line / page-split question header support (e.g. Q11 split across a page break)
                m_qn = _Q_NUM_PART.search(line)
                m_qid = _Q_ID_PART.search(line)
                m_qt = _Q_TYPE_PART.search(line)
                if m_qn or m_qid or (m_qt and pending_hdr):
                    if "qn" not in pending_hdr and m_qn:
                        finish()
                        pending_stem_imgs.clear()
                        phase = "pending_q"
                    if m_qn:
                        pending_hdr["qn"] = m_qn.group(1)
                    if m_qid:
                        if not pending_hdr:
                            finish()
                            pending_stem_imgs.clear()
                            phase = "pending_q"
                        pending_hdr["qid"] = m_qid.group(1)
                    if m_qt:
                        pending_hdr["qt"] = m_qt.group(1)
                    if {"qn", "qid", "qt"} <= pending_hdr.keys():
                        h = dict(pending_hdr)
                        pending_hdr.clear()
                        start_question(h["qn"], h["qid"], h["qt"], pno)
                    continue
                if re.match(r"^Question\s+Number\s*:\s*$", line, re.I):
                    finish()
                    pending_hdr.clear()
                    pending_stem_imgs.clear()
                    phase = "pending_q"
                    pending_hdr_key = "qn"
                    continue
                if re.match(r"^Question\s+Id\s*:\s*$", line, re.I):
                    if not pending_hdr:
                        finish()
                        pending_stem_imgs.clear()
                        phase = "pending_q"
                    pending_hdr_key = "qid"
                    continue
                if pending_hdr and re.match(r"^Question\s+Type\s*:\s*$", line, re.I):
                    pending_hdr_key = "qt"
                    continue

                if phase == "dup_stem":
                    if line.startswith("Options :"):
                        phase = "dup_options"
                    continue
                if phase == "dup_options":
                    mo_dup = _OPT_ID.match(line)
                    if mo_dup:
                        opt_labels.append((pno, y0, y1, mo_dup.group(1), mo_dup.group(2).strip()))
                    elif opt_labels and not _META_LINE.match(line):
                        lp, ly0, ly1, loid, ltxt = opt_labels[-1]
                        opt_labels[-1] = (lp, ly0, ly1, loid, f"{ltxt} {line}".strip() if ltxt else line)
                    continue

                if cur is None or phase in ("skip_dup", "none", "pending_q"):
                    continue
                if line.startswith("Options :"):
                    phase = "options"
                    continue
                if line.startswith("Response Type :") or line.startswith("Possible Answers"):
                    phase = "none"  # SA template footer, ignored (answer comes from key)
                    continue
                mo = _OPT_ID.match(line)
                if mo and phase == "options":
                    opt_labels.append((pno, y0, y1, mo.group(1), mo.group(2).strip()))
                    continue
                if not _META_LINE.match(line):
                    if phase == "stem":
                        stem_lines.append(line)
                    elif phase == "options" and opt_labels:
                        lp, ly0, ly1, loid, ltxt = opt_labels[-1]
                        opt_labels[-1] = (lp, ly0, ly1, loid, f"{ltxt} {line}".strip() if ltxt else line)
            else:  # image
                if phase == "pending_q":
                    pending_stem_imgs.append(payload)
                    continue
                if phase == "dup_options":
                    opt_images.append((pno, y0, y1, payload))
                    continue
                if cur is None or phase in ("skip_dup", "dup_stem", "none"):
                    continue
                if phase == "stem":
                    p = save_image(payload, f"q_{cur.question_id}_stem_{stem_n}")
                    img_dims[p] = (payload["bbox"][2] - payload["bbox"][0], payload["bbox"][3] - payload["bbox"][1])
                    cur.media_paths.append(p)
                    stem_n += 1
                elif phase == "options":
                    opt_images.append((pno, y0, y1, payload))
        finish()

        if not paper.questions:
            raise QuestionPaperParseError("No valid NTA questions found in Question Paper PDF.")
    except Exception:
        cleanup_written()
        raise

    # Run quality & review flag checks after bilingual recovery has completed
    for q in paper.questions:
        if q.question_type == "MCQ" and len(q.options) != 4:
            q.review_flag = True
            q.review_notes.append(f"expected 4 options, found {len(q.options)}")
        if not q.media_paths and not q.prompt_text:
            q.review_flag = True
            q.review_notes.append("no stem image found")
        if any(p in broken_paths for p in q.media_paths):
            q.review_flag = True
            q.review_notes.append("stem has broken placeholder image in source PDF")
        for o in q.options:
            if not o.media_paths and not o.option_text:
                q.review_flag = True
                q.review_notes.append(f"option {o.option_id} has no image/text")
            elif any(p in broken_paths for p in o.media_paths):
                q.review_flag = True
                q.review_notes.append(f"option {o.option_id} has broken placeholder image in source PDF")
        for pth in q.media_paths:
            w, h = img_dims.get(pth, (0, 0))
            if h > BIG_STEM_HEIGHT or len(q.media_paths) > 1:
                q.review_flag = True
                q.review_notes.append("tall or multi-image stem (possible diagram/figure)")
                break
        for o in q.options:
            for pth in o.media_paths:
                w, h = img_dims.get(pth, (0, 0))
                if h > BIG_OPTION_HEIGHT or w > BIG_OPTION_WIDTH or len(o.media_paths) > 1:
                    q.review_flag = True
                    q.review_notes.append(f"option {o.option_id} large/multi image (possible figure)")
                    break

    if skipped_bilingual:
        log.info(
            "Skipped %d duplicate bilingual block(s) (recovered %d broken option image(s))",
            skipped_bilingual,
            recovered_broken,
        )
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
