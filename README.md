# JEE Main NTA CBT Simulator & Telemetry Workbench (`kaltblut`)

A local Python + Flask + SQLite **Computer-Based Test (CBT)** simulator and analytics workbench modeled strictly after the official **NTA JEE (Main)** exam interface.

## Supported PDF Formats (Official NTA Only)

> **Important:** This application is built specifically for **official NTA JEE (Main) Paper 1 (B.E./B.Tech.) Question Paper PDFs** paired with the matching **official NTA Final Answer Key PDF**.

- **Question Papers:** Must be official NTA-issued PDFs containing selectable `Question ID` and `Option ID` metadata (bilingual English + Hindi official NTA PDFs are supported — only the English version is extracted).
- **Answer Keys:** Official NTA Final Answer Key PDFs (supports 2024, 2025, and 2026 NTA header and table layouts).
- **Not Supported:** Scanned/flattened image-only PDFs with no selectable text layer, third-party re-typeset coaching PDFs missing NTA Question/Option IDs, and B.Arch / B.Planning papers.

## Features
- **Official NTA PDF Ingestion Pipeline (`ingestion/`):**
  - Parses multi-shift NTA Final Answer Key PDFs across India & Outside India scopes.
  - Parses NTA Question Paper PDFs, preserving cross-page questions and extracting embedded question stem & option images (diagrams, equations, circuits, chemical structures) cleanly without OCR distortion.
  - Supports all NTA answer rule types: `single_option`, `multi_option`, `numeric_exact`, `numeric_set`, `dropped`, and `open_rule` (e.g., `Any non-negative Integer`).
- **Scoped Linking & Grading (`services/`):**
  - Matches questions strictly by scoped identity `(exam_year, session, exam_date, shift, center_type, question_id)`—never by display number.
  - Server-authoritative timer, response validation, and JEE Main marking scheme (`+4` / `-1` / `0`).
- **Normalized SQLite Storage (`db/`):**
  - Versioned schema migrations with foreign keys enforced (`PRAGMA foreign_keys = ON`) and WAL mode.
  - Clean separation between static question bank (`papers`, `questions`, `options`) and mutable attempt telemetry (`test_attempts`, `question_telemetry`).
- **Dashboard & Strict NTA CBT UI (`web/`):**
  - **Dashboard (`/`):** KPI overview, subject mastery bars, intelligent grouping of papers & attempts, web PDF upload/ingestion (with stored answer key reuse), and paper/analytics deletion.
  - **NTA CBT Exam Screen (`/attempts/<id>`):** Exact 5-state palette (*Not Visited*, *Not Answered*, *Answered*, *Marked for Review*, *Answered & Marked for Review*), collapsible palette, subject switching, virtual on-screen numeric keypad, `Question Paper` modal, auto-submit on timer zero, and `localStorage` + periodic server sync.
  - **Post-Test Analytics (`/attempts/<id>/analytics`):** Score, subject-wise breakdown, highest-time / high-revision / wrong-answer highlights, and expandable question/option image review.

## Quick Start

```bash
# Install dependencies (requires uv and Python 3.12+)
uv sync

# Option A: Load a paper via CLI (place NTA PDFs in data/raw/)
uv run python -m kaltblut.ingestion.load_db \
  --key data/raw/<answer_key.pdf> \
  --paper data/raw/<question_paper.pdf>

# Option B: Start the server and upload PDFs directly from the dashboard
uv run python -m kaltblut.web
```

Open **http://127.0.0.1:5000** in your browser.

## Running Tests

```bash
uv run pytest -v
```
