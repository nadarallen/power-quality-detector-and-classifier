# Project Brief — PQD Detection & Classification System

_Owner: coordinator. Source digest produced by a delegated research agent on 2026-12-15 from README.md, RUNTHISPROJECT.md, docs/PROJECT_STATE.md, docs/ACQUISITION_REQUIREMENTS.md, docs/AUDIT_STATUS.md, doc/*.md._

## Purpose
The system detects power quality disturbances on three-phase supplies in real time and sorts them into 8 classes. It works on 5 kHz, 1000-sample (10-cycle at 50 Hz) windows, computes DSP features and runs a compact MLP on them. It targets an ESP32 edge device plus web and mobile dashboards.

## Stakeholders
- Academic team "Group 11" (major project, 4 people)
- Reviewers and graders, who read the report and paper
- Grid and lab operators, the intended end users

## Deliverables
- Dataset and locked splits
- DSP and ML pipeline
- REST server and CRT-style web dashboard
- ESP32 firmware
- Streamlit app and mobile app
- Firebase telemetry
- Paper draft (`docs/paper_draft.md`)
- Safety and hardware documentation

## Standards referenced
- IEEE 1159-2019 (and 1159.3 metadata)
- IEEE 519-2022
- IEEE 1453
- IEC 61000-4-30 Class A
- IEC 61000-4-15
- IEC 61010-1 / 61010-2-030 for the measurement front end

## Stack
| Component | Tech | Paths |
|---|---|---|
| DSP / ML | Python 3.12, numpy, scipy, pandas, scikit-learn, Keras/TFLite, torch | `dsp/`, `ml/`, `pipeline/`, `validation/`, `experiments/` |
| Server | `http.server`-based REST + SSE, SQLite event store | `server.py`, `storage/` |
| Web | Vanilla JS/HTML, client-side MLP | `web/` |
| Streamlit | Streamlit + Plotly | `app_frontend.py` |
| Mobile | Expo / React Native (scaffold) | `mobile_app/` |
| Firmware | C++ / PlatformIO, ESP32, Goertzel features, MLP forward pass | `firmware/` |
| Cloud | Firebase | `firebase/` |

## How to run
- Tests: `.venv/bin/python -m pytest -q`
- C++ parity harness: see `RUNTHISPROJECT.md`
- Server: `.venv/bin/python server.py` (port 8500)

## Scope boundaries
- All accuracy claims come from **synthetic** data.
- No physical measurement has been performed yet. Do not claim real-world validation until it has been.
