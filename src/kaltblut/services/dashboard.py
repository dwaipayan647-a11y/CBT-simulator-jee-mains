"""Dashboard aggregation, intelligent grouping of papers & analytics, and media/key helpers."""
from __future__ import annotations

import logging
from collections import defaultdict
from pathlib import Path

from ..db import repository as repo
from ..ingestion.answer_key_parser import AnswerKeyParseError, parse_answer_key

log = logging.getLogger(__name__)


def discover_answer_keys(conn, raw_root: str | Path) -> list[dict]:
    """List valid NTA answer key PDFs available in raw_root or referenced by papers."""
    raw_dir = Path(raw_root)
    candidates: dict[Path, None] = {}
    if raw_dir.exists():
        for p in sorted(raw_dir.glob("*.pdf")):
            candidates[p.resolve()] = None
    for row in conn.execute("SELECT DISTINCT key_pdf FROM papers"):
        p = Path(row[0])
        if p.exists():
            candidates[p.resolve()] = None

    keys = []
    for path in candidates:
        try:
            shifts = parse_answer_key(path)
        except AnswerKeyParseError:
            continue  # expected: question-paper PDFs in the same folder are not answer keys
        except Exception:
            log.exception("unexpected error while probing %s as an answer key", path)
            continue
        if not shifts:
            continue
        years = sorted({s.scope.exam_year for s in shifts})
        sessions = sorted({s.scope.session for s in shifts})
        dates = sorted({s.scope.exam_date for s in shifts})
        keys.append({
            "filename": path.name,
            "path": str(path),
            "shift_count": len(shifts),
            "years": years,
            "sessions": sessions,
            "date_range": f"{dates[0]} to {dates[-1]}" if len(dates) > 1 else dates[0],
        })
    return keys


def cleanup_media_files(media_root: str | Path, rel_paths: list[str]) -> int:
    """Safely remove unreferenced extracted media files and prune empty parent dirs."""
    root = Path(media_root).resolve()
    removed = 0
    parents: set[Path] = set()
    for rel in rel_paths:
        target = (root / rel).resolve()
        try:
            target.relative_to(root)
        except ValueError:
            continue
        if target.is_file():
            target.unlink(missing_ok=True)
            removed += 1
            parents.add(target.parent)
    for d in sorted(parents, key=lambda p: len(p.parts), reverse=True):
        if d != root and d.is_dir():
            try:
                d.rmdir()
            except OSError:
                pass
    return removed


def cleanup_unreferenced_raw_files(
    conn,
    raw_root: str | Path,
    candidates: list[str] | None = None,
) -> int:
    """Remove candidate PDFs in raw_root that are no longer referenced by any paper in SQLite."""
    root = Path(raw_root).resolve()
    if not root.exists():
        return 0
    referenced: set[Path] = set()
    for src, key in conn.execute("SELECT source_pdf, key_pdf FROM papers"):
        for raw in (src, key):
            if raw:
                referenced.add(Path(raw).resolve())
    if candidates is not None:
        targets: list[Path] = []
        for c in candidates:
            if not c:
                continue
            p = Path(c).resolve()
            try:
                p.relative_to(root)
            except ValueError:
                p = (root / Path(c).name).resolve()
                try:
                    p.relative_to(root)
                except ValueError:
                    continue
            if p.is_file() and p.suffix.lower() == ".pdf" and p not in targets:
                targets.append(p)
    else:
        targets = [p.resolve() for p in root.glob("*.pdf")]
    removed = 0
    for pdf in targets:
        if pdf not in referenced:
            pdf.unlink(missing_ok=True)
            removed += 1
    return removed


def build_dashboard(conn, raw_root: str | Path) -> dict:
    papers = repo.list_papers(conn)
    attempts = repo.list_attempts_with_stats(conn)

    # Enrich attempts with accuracy & percentage
    attempts_by_paper: dict[int, list[dict]] = defaultdict(list)
    for a in attempts:
        att = a["attempted_count"] or 0
        cor = a["correct_count"] or 0
        a["accuracy_pct"] = round(100.0 * cor / att, 1) if (a["status"] == "submitted" and att > 0) else None
        a["score_pct"] = (
            round(100.0 * a["raw_score"] / a["max_score"], 1)
            if (a["raw_score"] is not None and a["max_score"])
            else None
        )
        a["attempt_date"] = a["started_at"][:10]
        attempts_by_paper[a["paper_id"]].append(a)

    # Enrich papers with inline attempt analytics
    for p in papers:
        pa = attempts_by_paper.get(p["id"], [])
        submitted = [x for x in pa if x["status"] == "submitted" and x["raw_score"] is not None]
        in_prog = [x for x in pa if x["status"] == "in_progress"]
        scores = [x["raw_score"] for x in submitted]
        p["attempt_count"] = len(pa)
        p["submitted_count"] = len(submitted)
        p["in_progress_attempt_id"] = in_prog[0]["id"] if in_prog else None
        p["best_score"] = max(scores) if scores else None
        p["latest_score"] = submitted[0]["raw_score"] if submitted else None
        p["avg_score"] = round(sum(scores) / len(scores), 1) if scores else None
        p["score_delta"] = (
            round(submitted[0]["raw_score"] - submitted[1]["raw_score"], 1)
            if len(submitted) >= 2
            else None
        )
        p["group_key"] = f"{p['exam_year']}-S{p['session']}"
        p["group_label"] = f"JEE Main {p['exam_year']} · Session {p['session']}"

    # Global KPIs
    submitted_all = [a for a in attempts if a["status"] == "submitted" and a["raw_score"] is not None]
    in_progress_all = [a for a in attempts if a["status"] == "in_progress"]
    tot_attempted = sum(a["attempted_count"] for a in submitted_all)
    tot_correct = sum(a["correct_count"] for a in submitted_all)
    overall = {
        "total_papers": len(papers),
        "attempted_papers": sum(1 for p in papers if p["submitted_count"] > 0),
        "total_attempts": len(attempts),
        "submitted_attempts": len(submitted_all),
        "in_progress_attempts": len(in_progress_all),
        "best_score": max((a["raw_score"] for a in submitted_all), default=None),
        "avg_score": round(sum(a["raw_score"] for a in submitted_all) / len(submitted_all), 1)
        if submitted_all
        else None,
        "overall_accuracy_pct": round(100.0 * tot_correct / tot_attempted, 1) if tot_attempted else None,
        "total_practice_seconds": sum(a["elapsed_seconds"] or 0 for a in submitted_all),
    }

    # Subject mastery across submitted attempts
    subj_map = {r["subject"]: r for r in repo.subject_performance_summary(conn)}
    subject_summary = []
    for subj in ("Mathematics", "Physics", "Chemistry"):
        r = subj_map.get(subj)
        if r:
            att = r["attempted"] or 0
            acc = round(100.0 * (r["correct"] or 0) / att, 1) if att else None
            avg_score = round((r["total_marks"] or 0.0) / r["attempts_count"], 1) if r["attempts_count"] else 0.0
            max_per = round(r["max_marks"] / r["attempts_count"], 1) if (r["attempts_count"] and r["max_marks"]) else 100.0
            subject_summary.append({
                "subject": subj,
                "attempts_count": r["attempts_count"],
                "avg_score": avg_score,
                "max_per_paper": max_per,
                "accuracy_pct": acc,
                "correct": r["correct"] or 0,
                "incorrect": r["incorrect"] or 0,
                "total_time_seconds": round(r["total_time_seconds"] or 0.0, 1),
            })
        else:
            subject_summary.append({
                "subject": subj, "attempts_count": 0, "avg_score": None, "max_per_paper": 100.0,
                "accuracy_pct": None, "correct": 0, "incorrect": 0, "total_time_seconds": 0.0,
            })

    # Intelligent Paper Groups (default: Year & Session)
    paper_groups_map: dict[str, dict] = {}
    for p in papers:
        gk = p["group_key"]
        if gk not in paper_groups_map:
            paper_groups_map[gk] = {
                "group_key": gk,
                "label": p["group_label"],
                "exam_year": p["exam_year"],
                "session": p["session"],
                "papers": [],
            }
        paper_groups_map[gk]["papers"].append(p)
    paper_groups = []
    for g in paper_groups_map.values():
        g_scores = [p["best_score"] for p in g["papers"] if p["best_score"] is not None]
        g["paper_count"] = len(g["papers"])
        g["attempted_count"] = len(g_scores)
        g["best_score"] = max(g_scores) if g_scores else None
        g["avg_best_score"] = round(sum(g_scores) / len(g_scores), 1) if g_scores else None
        paper_groups.append(g)

    # Intelligent Analytics Groups (by Paper, showing attempt progression)
    analytics_by_paper = []
    for p in papers:
        pa = attempts_by_paper.get(p["id"], [])
        if not pa:
            continue
        analytics_by_paper.append({
            "paper_id": p["id"],
            "paper_name": p["paper_name"],
            "exam_date": p["exam_date"],
            "shift": p["shift"],
            "center_type": p["center_type"],
            "group_label": p["group_label"],
            "total_marks": p["total_marks"],
            "attempt_count": len(pa),
            "submitted_count": p["submitted_count"],
            "best_score": p["best_score"],
            "latest_score": p["latest_score"],
            "avg_score": p["avg_score"],
            "score_delta": p["score_delta"],
            "attempts": pa,
        })

    return {
        "overall": overall,
        "subject_summary": subject_summary,
        "papers": papers,
        "paper_groups": paper_groups,
        "attempts": attempts,
        "analytics_by_paper": analytics_by_paper,
        "available_keys": discover_answer_keys(conn, raw_root),
    }
