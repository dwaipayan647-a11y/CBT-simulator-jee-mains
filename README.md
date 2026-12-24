# JEE Main CBT Simulator & Telemetry Workbench (`kaltblut`)

> **Unofficial Practice Tool:** An independent open-source Computer-Based Test (CBT) simulator and analytics workbench modeled after the [JEE Main](https://jeemain.nta.nic.in/) exam interface. Not affiliated with or endorsed by the [National Testing Agency (NTA)](https://nta.ac.in/), **ExamGOAL**, or **ExamSIDE**.

A local **Python + Flask + SQLite** CBT simulator, question-bank manager, and post-test analytics workbench built for personal JEE (Main) exam practice.

> **Paper Compatibility:** Built for **JEE Main 2025 papers onwards** (until NTA changes the exam format). Using **2024 and earlier papers** can cause issues such as incorrect marks calculation and other format-related discrepancies.

---

## Quick Start

**Prerequisites:** Python `3.12+` and [`uv`](https://docs.astral.sh/uv/).

```bash
# 1. Install dependencies
uv sync

# 2. (Optional) Preload a single PDF or a folder of PDFs via CLI
uv run python -m kaltblut.ingestion.load_db --paper path/to/paper.pdf
uv run python -m kaltblut.ingestion.load_db --paper-dir question-papers/

# 3. Start the local web server
uv run python -m kaltblut.web
```

Open **http://127.0.0.1:5000** in your browser. You can also upload single PDFs or entire folders directly from the dashboard using **+ Add Question Paper**.

---

## Features

### 1. Dashboard & Question Bank (`/`)
- **Modern Light & Dark UI:** Accessible theme switcher (`#themeToggle`) with `prefers-color-scheme` detection and persistence.
- **Overview & Subject Mastery:** Global KPI cards, per-subject mastery progress bars (Mathematics, Physics, Chemistry), and an interactive score-progression chart across submitted attempts.
- **Fuzzy Finder Search:** Fast multi-token, boundary-aware fuzzy search across large paper libraries (30+ papers) and attempts, with typo tolerance, highlighted character matches, and a live match counter.
- **Collapsible Grouped Views:** Group papers by *Year & Session*, *Exam Date*, *Scope & Shift*, *Attempt Status*, or *Flat List* (and attempts by *Paper*, *Date*, *Status*, *Year & Session*, or *Chronological*). Groups start collapsed by default, remember their last expanded/collapsed state across reloads, and auto-expand while searching.
- **Batch Selection & Deletion:** Manage papers, entire paper groups, and attempts effortlessly using drag-select (marquee), row/group checkboxes, `Ctrl`/`Shift`-click, right-click context menus, a floating batch action bar, or the `Delete` key.
- **Batch PDF & Folder Upload:** Single-button modal supporting multi-file and folder ingestion with live progress and per-file status reporting.

#### Dashboard Keyboard & Selection Shortcuts

| Action | Shortcut / Gesture |
| --- | --- |
| Focus fuzzy search | `/` |
| Clear search / close menu or modal / clear selection | `Esc` |
| Drag-select multiple rows | Click & drag across rows (`Ctrl`/`Shift` + drag to add) |
| Range select / toggle single row | `Shift` + Click / `Ctrl` (`Cmd`) + Click |
| Select all visible rows | `Ctrl+A` (`Cmd+A`) |
| Context menu (rows, batches, or group headers) | Right-click |
| Delete selected papers or attempts | `Delete` or `Backspace` |

---

### 2. Authentic NTA CBT Exam Screen (`/attempts/<id>`)
- **Isolated NTA Styling:** Kept strictly authentic to the NTA CBT interface (unaffected by the dashboard dark theme), including the pre-test General Instructions modal.
- **5-State Question Palette:** Tracks *Not Visited*, *Not Answered*, *Answered*, *Marked for Review*, and *Answered & Marked for Review* inside a collapsible palette.
- **Exam Controls:** Subject tab switching, virtual on-screen numeric keypad for Numerical/SA questions, full `Question Paper` modal, and auto-submit when the server-backed timer reaches zero.
- **Resilient Progress Sync:** Pause/resume-friendly `elapsed_seconds` tracking with `localStorage` backup and all-or-nothing server-side telemetry validation.

---

### 3. Post-Test Analytics (`/attempts/<id>/analytics`)
- **KPI Summary:** Score, accuracy, attempted/unattempted counts, dropped questions, and time spent.
- **Interactive SVG Charts:**
  - *Response Breakdown* donut chart
  - *Subject Scores* bar chart (supports negative scores)
  - *Time by Subject* breakdown
  - Clickable *Time & Outcome per Question* timeline
- **Detailed Review:** Subject-wise stats table, highest-time and high-revision highlights, and expandable question/option image inspection with correct vs. selected answers.

---

### 4. Admin Console (`/admin/`)
Accessible from the warning-styled **Admin** button in the dashboard header (shows a once-per-session entry warning modal).

- **Authentication & Protection:**
  - Default local credentials: `admin` / `admin`.
  - Override via environment variables before exposing beyond localhost:
    ```bash
    export KALTBLUT_ADMIN_USER="your-user"
    export KALTBLUT_ADMIN_PASSWORD="your-strong-password"
    ```
  - Includes CSRF protection and brute-force login throttling (5 failed attempts lock out for 5 minutes).
- **Live Logs Tab:**
  - Auto-refreshing (2s) log viewer with level filtering (`DEBUG`, `INFO`, `WARNING`, `ERROR`), text/traceback search, inline stack traces, log buffer clearing, and full log file download (`data/logs/kaltblut.log`, rotating 5 MB × 3 backups).
- **Runtime Settings Tab:**
  - Tweak and persist settings immediately to `data/settings.json` (log level, HTTP request logging toggle, in-memory log buffer size, and max PDF upload size).
- **System Diagnostics Tab:**
  - Live counts of papers, questions, and attempts, SQLite/media/log disk usage, uptime, runtime versions, and data directory paths.

---

### 5. PDF Ingestion & Storage Architecture
- **Supported PDF Format:** Designed for **JEE Main 2025+ (B.E./B.Tech.)** single-language question-paper PDFs with an embedded answer key (e.g., ExamGOAL / ExamSIDE PYQ PDF layout); 2024 and earlier papers may cause issues (e.g., marks calculation):
  - Cover page containing exam year, date, and shift (`Morning` / `Evening`).
  - Questions headed with `Q<n>.` (`MCQ` or `Numerical`) and options `(A)`–`(D)`.
  - `Answer Key` section at the end (blank, `Bonus`, or `Dropped` entries are credited per the marking scheme).
- **Lossless Region Rendering (`ingestion/`):** Question stems and options are cropped and rendered as PNGs directly from PDF page regions so equations, diagrams, and chemical structures stay distortion-free (including cross-page questions and out-of-syllabus tags).
- **Grading Rules (`services/`):** Supports `single_option`, `multi_option`, `numeric_exact`, `numeric_set`, `numeric_range` (`to`, `-`, `–`, `—`), `dropped` / `bonus`, and `open_rule` under the JEE Main marking scheme (`+4` / `-1` / `0`).
- **Normalized SQLite Storage (`db/`):** Versioned migrations with `PRAGMA foreign_keys = ON` and WAL mode, separating static question bank tables (`papers`, `questions`, `options`) from attempt telemetry (`test_attempts`, `question_telemetry`).

---

## Running Tests

```bash
uv run pytest -v
```

> **Platform Note:** Developed and tested on **Linux** (Fedora Linux 45 bare-metal host with an Ubuntu 26.04 LTS Toolbox container). It has **not** been tested on **Windows** or **macOS**. For full hardware, kernel, and runtime details, see [TEST_BENCH.md](TEST_BENCH.md).

---

## License

The source code in this repository is licensed under the [MIT License](LICENSE). This license applies **only** to the software code in this repository and does not grant any rights to third-party question papers, PDFs, or trademarks.

## Disclaimer & Attribution

- This project is an independent, unofficial open-source practice tool and is not affiliated with, endorsed by, or sponsored by the [National Testing Agency (NTA)](https://nta.ac.in/), **ExamGOAL**, or **ExamSIDE**.
- **No question papers, answer keys, or third-party PDFs are included or distributed in this repository.** Users are solely responsible for obtaining PDFs legitimately and complying with the applicable copyright notices and terms of use of any files they import locally for personal study.
- **ExamGOAL** ([www.examgoal.com](https://www.examgoal.com/)) and **ExamSIDE** ([questions.examside.com](https://questions.examside.com/), including [JEE Main Past Years](https://questions.examside.com/past-years/year-wise/jee/jee-main#y-2026)) are the respective names/trademarks of their owners.
- [*JEE Main*](https://jeemain.nta.nic.in/) and *NTA* are names/trademarks of the [National Testing Agency (NTA)](https://nta.ac.in/), an autonomous organization under the Ministry of Education, [Government of India](https://india.gov.in/).
- **Operating System & Platform Trademarks:** *Windows* is a registered trademark of Microsoft Corporation; *macOS* is a trademark of Apple Inc.; *Linux* is the registered trademark of Linus Torvalds in the U.S. and other countries; *Fedora* is a trademark of Red Hat, Inc.; and *Ubuntu* is a registered trademark of Canonical Ltd. This project is an independent open-source effort and is not affiliated with, endorsed by, or sponsored by any of these organizations. All other trademarks belong to their respective owners.
