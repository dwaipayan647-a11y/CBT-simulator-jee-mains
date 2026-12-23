# Test Bench & Environment

This document records the hardware and software environment on which `kaltblut` has been developed and verified. Personal and machine-specific identifiers (hostname, username, machine IDs, SKUs, local paths) are omitted.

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
| **Host OS** | Fedora Linux 45 (Bare Metal) |
| **Container Environment** | Ubuntu 26.04.1 LTS (Toolbox container) |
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

## Platform & Testing Notes
- **Untested Platforms:** This application has **not** been tested on **Windows** or **macOS**. While the Python, Flask, PyMuPDF, and SQLite stack is cross-platform in principle, behavior on Windows and macOS is unverified.
- **CPU-only:** Runs locally with no dedicated GPU required.
- **Performance:** PDF region rendering via PyMuPDF and SQLite WAL-mode persistence run comfortably on modest hardware (tested with 30+ ingested question papers).
- **Test Suite:** `uv run pytest -v` passes on this bench (`42 passed`, with `4 skipped` when optional local sample PDFs are not present in `question-papers/`).
