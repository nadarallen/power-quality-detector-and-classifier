# Independent Review: T-003 (API Contract) & T-004 (Documentation)

Verdict: APPROVE WITH FIXES

## Part 1: HTTP Routes Checked (`server.py` vs `docs/API_CONTRACTS.md`)

| Method | Path | Match / Mismatch | Evidence (`file:line`) |
|---|---|---|---|
| GET | `/api/classes` | Match (stale line ref in doc: `:136` vs `:155`) | `server.py:155-156` |
| GET | `/api/health` | Match (stale line ref `:138` vs `:157`) | `server.py:157-169` |
| GET | `/api/events` | Match (stale line ref `:150-158` vs `:170-198`) | `server.py:170-198` |
| GET | `/api/events/stats` | Match | `server.py:199-201`, `event_store.py:194` |
| GET | `/api/events/{id}` | Match | `server.py:234-240`, `event_store.py:105` |
| GET | `/api/telemetry` | Match | `server.py:202-204` |
| GET | `/api/stream/telemetry` | Match (stale line ref `:189-217` vs `:205-233`) | `server.py:205-233` |
| GET | `/api/weights` / `*model_weights.json` | Match | `server.py:251-261` |
| GET | `/api/weights/32` | Match | `server.py:241-250` |
| GET | static fallback | Match | `server.py:262-263` |
| POST | `/api/predict` | Match (stale line ref `:88-94` vs `:88-94` in `run_python_ml_inference`, handler `:275-280`) | `server.py:275-280` |
| POST | `/api/ingest` | Match (stale line ref `:272` vs `:281-293`) | `server.py:281-293` |
| POST | `/api/ingest/chunk` | Match (stale line ref `:302` vs `:294-389`) | `server.py:294-389` |
| POST | `/api/ingest/simulink` | Match | `server.py:294-366` |
| POST | `/api/simulation/disturbance` | Match (stale line ref `:319` vs `:390-409`) | `server.py:390-409` |
| POST | `/api/adapter/source` | Match (stale line ref `:334` vs `:410-421`) | `server.py:410-421` |
| POST | fallback 404 | Match | `server.py:422-423` |

## Part 1: Risks & Defects (`docs/progress/reviews/api-risks.md`)

| ID | Verdict | Evidence (`file:line`) |
|---|---|---|
| R1 | Confirmed by code | `server.py:173-176` (`int()`/`float()` without `try`), `event_store.py:167-192` (no `limit` cap) |
| R2 | Confirmed by code | `server.py:428` (`Access-Control-Allow-Origin: *`), `:434` (binds `''`), `:267-273` (no body cap, `int()` on `Content-Length`, bad JSON -> `{}`) |
| R3 | Confirmed by code | `docs/INTEGRATION_REGRESSION_REPORT.md:62` (`/api/telemetry/stream`), `server.py:251` (`endswith('model_weights.json')`), `:160` (literal `model`) |
| R4 | Confirmed by code (for `phase` LIKE & missing fields); comma match is fragile | `event_store.py:124-126` (`LIKE '%"L1"%'`), `:133-137` (`LIKE '%,%'`) |
| R5 | Confirmed by code (`is_raw_adc` & ring buffer reset) | `server.py:368-378` (`is_raw_adc` echoed even when not `HardwareAdapter`), `:121-139` (ring buffer rebuilt on switch) |
| N1 | Confirmed by code | `acquisition_adapter.py:648-652` (stores non-int `sequence_number`, then `+= 1` fails on next chunk) |
| N2 | Confirmed by code | `server.py:315-336` (mutates `ACTIVE_ADAPTER` and `SHARED_PIPELINE` before `ingest_chunk` validates channels) |
| N3 | Confirmed by code | `realtime_pipeline.py:96` (`frame.validate()` return value ignored) |
| N4 | Confirmed by code | `server.py:276-277` (`len(features)` on non-list), `:64` (`np.array(..., dtype=np.float32)`), `:276,392,412` (`.get()` on non-dict) |
| N5 | Confirmed by code | `acquisition_adapter.py:97-105,524-532,623-633` (validates `phase`, not `disturbance_class`) |

## Part 2: Documentation Figures & Sources (`0ddcab8`)

- **Class count & order (8 classes):** `['Flicker', 'Harmonics', 'Interruption', 'Normal', 'Notch', 'Sag', 'Swell', 'Transient']` — matches `server.py:34` and `ml/models/model_weights.json:1`.
- **Feature count (8 features):** `STANDARD_FEATURES` in `server.py:20-23` — matches `docs/API_CONTRACTS.md`.
- **Model string (`Compact MLP 8.4KB Int8`):** `docs/LIVE_OPERATION.md:52` — matches literal string in `server.py:160`.
- **Test counts (`323 passed, 1 skipped` / `324` total):** `README.md:7,209,282-283`, `RUNTHISPROJECT.md:45` — `tests/` has 38 files and 306 `def test_` functions (parametrized tests account for the 324 total; runtime count not re-run here).

## What Was Fixed

- `docs/API_CONTRACTS.md:111`: updated R3 note so it no longer falsely claims `docs/LIVE_OPERATION.md` documents `/api/telemetry/stream` (fixed in `0ddcab8`), pointing instead to the historical `docs/INTEGRATION_REGRESSION_REPORT.md:62`.
- `docs/progress/TASKS.md`: added one-line pointer to this review under `## Handoff`.

## What Stays Open

- `docs/API_CONTRACTS.md` still has `server.py` line references from `393063c` (already noted in its header).
- `docs/INTEGRATION_REGRESSION_REPORT.md:62` still mentions `/api/telemetry/stream` (left untouched as a historical report).
- R1–R5 and N1–N5 remain open for T-008.

## What Could Not Be Verified

- `git show --stat 0ddcab8` failed in this sandbox (`.git` is not a valid gitfile).
- `pytest` and live HTTP requests were not run (no Python/test execution in this review).
