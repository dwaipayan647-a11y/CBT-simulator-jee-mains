# Test Bench & Environment

This document records the hardware and software environment on which `kaltblut` has been developed and verified. Personal identifiers (hostname, username, local paths) are omitted.

## Hardware

| Component | Specification |
| --- | --- |
| **Architecture** | `x86_64` |
| **CPU** | 11th Gen Intel Core i5-1135G7 (4 cores / 8 threads, 2.40 GHz base, up to 4.20 GHz) |
| **GPU (iGPU)** | Intel TigerLake-LP GT2 (Iris Xe Graphics) |
| **Memory (RAM)** | 16 GB (15 GiB usable) |

## Operating System

| Property | Value |
| --- | --- |
| **OS / Distribution** | Ubuntu 26.04.1 LTS (Resolute Raccoon) |
| **Kernel** | `Linux 7.3.10-300.fc45.x86_64` |
| **Desktop / Session** | GNOME (Wayland) |

## Runtime & Toolchain

| Tool / Library | Version |
| --- | --- |
| **Python (project `.venv`)** | `3.12.16` |
| **uv** | `0.14.0` |
| **Flask** | `3.1.3` |
| **PyMuPDF** | `2.2` (MuPDF `1.28.6`) |
| **SQLite** | `3.55.0` |
| **pytest** | `9.2.0` |

## Notes
- The application is CPU-only and runs locally with no dedicated GPU required.
- PDF region rendering via PyMuPDF and SQLite WAL-mode persistence run comfortably on modest laptop hardware (tested with 30+ ingested question papers).
- Automated test suite (`uv run pytest -v`) passes on this bench (`42 passed`, with `4 skipped` when optional local sample PDFs are not present in `question-papers/`).
