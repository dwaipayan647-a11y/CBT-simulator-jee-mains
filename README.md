# JEE Main CBT Simulator & Telemetry Workbench (`kaltblut`)

> **Unofficial Practice Tool:** An independent open-source Computer-Based Test (CBT) simulator and analytics workbench modeled after the [JEE Main](https://jeemain.nta.nic.in/) exam interface. Not affiliated with or endorsed by the [National Testing Agency (NTA)](https://nta.ac.in/), **ExamGOAL**, or **ExamSIDE**.

A local Python + Flask + SQLite CBT simulator and analytics workbench for personal JEE (Main) exam practice.

## Supported PDF Format

Designed for single-language JEE Main (B.E./B.Tech.) question-paper PDFs that include an embedded answer key (such as the ExamGOAL / ExamSIDE PYQ PDF layout):
- A cover page containing the exam year, date, and shift (`Morning` / `Evening`).
- Questions headed with `Q<n>.` and type (`MCQ` or `Numerical`), with options labelled `(A)`–`(D)`.
- An `Answer Key` section at the end (entries without a printable answer, or marked `Bonus` / `Dropped`, are treated as dropped questions and credited per the marking scheme).
- Extracts question stems, options, and answer keys while ignoring non-question page chrome and margins.
- Question stems and options are rendered as images from page regions so math equations, chemical structures, and diagrams remain accurate without OCR distortion.

## Features
- **Single-PDF Ingestion Pipeline (`ingestion/`):**
  - Parses single-language question papers with embedded answer keys, including cross-page questions and out-of-syllabus tags.
  - Renders trimmed stem and option PNGs directly from PDF question regions.
  - Supports answer rule types: `single_option`, `multi_option`, `numeric_exact`, `numeric_set`, `numeric_range` (including `to`, `-`, `–`, `—`), `dropped` / `bonus`, and `open_rule`.
- **Rule Linking, Grading & Attempts (`services/`):**
  - Builds structured answer rules directly from each question's printed answer using the JEE Main marking scheme (`+4` / `-1` / `0`).
  - Tracks pause/resume-friendly `elapsed_seconds` across sessions with server-side response validation and all-or-nothing telemetry sync.
- **Normalized SQLite Storage (`db/`):**
  - Versioned schema migrations with foreign keys enforced (`PRAGMA foreign_keys = ON`) and WAL mode.
  - Clean separation between static question bank (`papers`, `questions`, `options`) and mutable attempt telemetry (`test_attempts`, `question_telemetry`).
- **Modern Dashboard & Analytics + Authentic CBT UI (`web/`):**
  - **Dashboard (`/`):** Accessible light/dark theme UI (`#themeToggle`, persisted with `prefers-color-scheme` support), KPI overview, subject mastery bars, intelligent grouping of papers & attempts, single-button batch/folder PDF upload with live progress, score progression chart, and paper/analytics deletion.
  - **CBT Exam Screen (`/attempts/<id>` & Start Test instructions modal):** Authentic NTA-style CBT interface (isolated from the dashboard theme), exact 5-state palette (*Not Visited*, *Not Answered*, *Answered*, *Marked for Review*, *Answered & Marked for Review*), collapsible palette, subject switching, virtual on-screen numeric keypad, `Question Paper` modal, auto-submit on timer zero, and `localStorage` + periodic server sync.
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

## License

The source code in this repository is licensed under the [MIT License](LICENSE). This license applies **only** to the software code in this repository and does not grant any rights to third-party question papers, PDFs, or trademarks.

## Disclaimer & Attribution

- This project is an independent, unofficial open-source practice tool and is not affiliated with, endorsed by, or sponsored by the [National Testing Agency (NTA)](https://nta.ac.in/), **ExamGOAL**, or **ExamSIDE**.
- **No question papers, answer keys, or third-party PDFs are included or distributed in this repository.** Users are solely responsible for obtaining PDFs legitimately and complying with the applicable copyright notices and terms of use of any files they import locally for personal study.
- **ExamGOAL** ([www.examgoal.com](https://www.examgoal.com/)) and **ExamSIDE** ([questions.examside.com](https://questions.examside.com/), including [JEE Main Past Years](https://questions.examside.com/past-years/year-wise/jee/jee-main#y-2026)) are the respective names/trademarks of their owners.
- [*JEE Main*](https://jeemain.nta.nic.in/) and *NTA* are names/trademarks of the [National Testing Agency (NTA)](https://nta.ac.in/), an autonomous organization under the Ministry of Education, [Government of India](https://india.gov.in/). All other trademarks belong to their respective owners.
