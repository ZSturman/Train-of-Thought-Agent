# Release Roadmap

This file is the master plan for the **Release Track**. It runs in parallel with the existing 28-phase research roadmap in [`PROJECT_ROADMAP.md`](PROJECT_ROADMAP.md). v1.0 ships when **Research Phase 10 is accepted AND Release Phases R1–R12 are completed**. Research Phases 11–28 ship as post-1.0 minor releases.

## Goal

Take the project from a hand-run research scaffold to a free, open-source product with three public surfaces:

1. **CLI** distributed via PyPI (`pip install tot-agent`, `pipx install tot-agent`).
2. **Visual version**: one static page, local with `tot ui` and public as an in-browser demo.
3. **HTTP API** (FastAPI) that anyone can run. No hosted instance is planned before it is needed.

## Locked Decisions

- License: Apache-2.0
- PyPI name (target): `tot-agent`
- Python floor: 3.10
- Visual version: static files and the Python package, no web framework (revised 2026-12-31, see [`DECISIONS.md`](DECISIONS.md))
- Persistence: local first. The demo keeps its memory in the visitor's browser.
- Cost: free to run and free to host
- Article launch is independent of v1.0.

## Phase Index

| # | Phase | Status |
|---|---|---|
| R1 | Productization Foundation | Completed 2026-04-29 |
| R2 | Core SDK Extraction & Public API | Completed 2026-04-30 |
| R3 | HTTP API Service (FastAPI on Cloud Run) | Completed 2026-05-04 |
| R4 | Web App | Completed 2026-12-31 as a static page |
| R5 | UX, Onboarding & Accessibility | In progress |
| R6 | Real Sensor Integration | Pending |
| R7 | Reliability, Security & Data | Pending |
| R8 | Observability, Telemetry & Feedback | Pending |
| R9 | Documentation, Examples & Public Demo | In progress: guide, tested examples and public demo released in 0.8.0 |
| R10 | Performance, Scale & Cost | Pending |
| R11 | Beta & Release Hardening (gates on Research Phase 10) | Pending |
| R12 | Public v1.0 Launch | Pending |
| R13 | Post-launch & Steady-State | Pending |

## Critical Path

```
R1 → R2 → R3 → R4 ────────┐
              │   │       │
              │   ├── R5 ─┤
              │   └── R6 ─┤
              ├── R7 ─────┼── R11 ── R12 ── R13
              └── R8 ─────┤
            R9 (continuous from R1)
                  R10 ────┘
       Research 9 → 10 ───┘   (gates R12)
```

## Per-Phase Details

Open work for the active phase is in [`TODO.md`](TODO.md), and finished work is in [`CHANGELOG.md`](CHANGELOG.md).
