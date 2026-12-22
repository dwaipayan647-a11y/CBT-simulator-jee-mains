# JEE Main NTA CBT Simulator & Telemetry Workbench (`kaltblut`)

A local Python + Flask + SQLite **Computer-Based Test (CBT)** simulator and analytics workbench modeled after the official **NTA JEE (Main)** exam interface.

## Supported PDF Format

Single-language JEE Main (B.E./B.Tech.) PDFs in the ExamGOAL layout (with the question paper and answer key in one file):
- A cover page containing the exam year, date, and shift (`Morning` / `Evening`).
- Questions headed with `Q<n>.` and type (`MCQ` or `Numerical`), with options labelled `(A)`–`(D)`.
- An `Answer Key` section at the end (`Scan QR` or `Bonus` / `Dropped` entries are treated as dropped questions and credited per the marking scheme).
- QR codes, `"Open solution"` links, running headers/footers, and promo pages/banners are automatically filtered out.
- Question stems and options are rendered cleanly as images from page regions so math equations, chemical structures, and diagrams are preserved accurately without OCR errors.

## Features
- **Single-PDF Ingestion Pipeline (`ingestion/`):**
  - Parses single-language question papers with embedded answer keys, including cross-page questions and out-of-syllabus tags.
  - Renders trimmed stem and option PNGs directly from PDF regions, ignoring QR codes and promotional content.
  - Supports answer rule types: `single_option`, `multi_option`, `numeric_exact`, `numeric_set`, `numeric_range` (including `to`, `-`, `–`, `—`), `dropped` / `bonus`, and `open_rule`.
- **Rule Linking, Grading & Attempts (`services/`):**
  - Builds structured answer rules directly from each question's printed answer using the JEE Main marking scheme (`+4` / `-1` / `0`).
  - Tracks pause/resume-friendly `elapsed_seconds` across sessions with server-side response validation and all-or-nothing telemetry sync.
- **Normalized SQLite Storage (`db/`):**
  - Versioned schema migrations with foreign keys enforced (`PRAGMA foreign_keys = ON`) and WAL mode.
  - Clean separation between static question bank (`papers`, `questions`, `options`) and mutable attempt telemetry (`test_attempts`, `question_telemetry`).
- **Modern Dashboard & Analytics + Strict NTA CBT UI (`web/`):**
  - **Dashboard (`/`):** Accessible light/dark theme UI (`#themeToggle`, persisted with `prefers-color-scheme` support), KPI overview, subject mastery bars, intelligent grouping of papers & attempts, single-button batch/folder PDF upload with accurate live progress, score progression chart, and paper/analytics deletion.
  - **NTA CBT Exam Screen (`/attempts/<id>` & Start Test instructions modal):** Strictly authentic NTA CBT interface (untouched by the dashboard theme), exact 5-state palette (*Not Visited*, *Not Answered*, *Answered*, *Marked for Review*, *Answered & Marked for Review*), collapsible palette, subject switching, virtual on-screen numeric keypad, `Question Paper` modal, auto-submit on timer zero, and `localStorage` + periodic server sync.
  - **Post-Test Analytics (`/attempts/<id>/analytics`):** Modern light/dark theme, KPI cards, interactive SVG charts (Response Breakdown donut, Subject Scores with negative-score support, Time by Subject, and clickable Time & Outcome per Question timeline), subject-wise table, highest-time / high-revision highlights, and expandable question/option image review.

## Quick Start

```bash
# Install dependencies (requires uv and Python 3.12+)
uv sync

# Option A: Load a single PDF or a folder of PDFs via CLI
uv run python -m kaltblut.ingestion.load_db --paper path/to/paper.pdf
uv run python -m kaltblut.ingestion.load_db --paper-dir question-papers/

# Option B: Start the server and upload PDFs directly from the dashboard
uv run python -m kaltblut.web
```

Open **http://127.0.0.1:5000** in your browser.

## Running Tests

```bash
uv run pytest -v
```
