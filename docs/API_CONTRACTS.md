# API Contracts

_Owner: architect, with changes approved by the coordinator. Extracted from the code on 2026-12-15 by a delegated read-only agent, at HEAD `393063c`. Line references point at that commit. The code is the source of truth until an ADR changes the contract. Updated 2026-12-26 from the T-003 review (`docs/progress/reviews/api-risks.md`), which has the current line numbers; the ones below are old._

Base URL: `http://127.0.0.1:8500` (loopback by default; set `PQD_BIND_HOST` to expose on a network interface). Server environment settings: `PQD_EVENT_DB` (SQLite event database path, default `data/pq_events.db`) and `PQD_HOP_SAMPLES` (sliding-window hop in samples, integer `50..1000`, default `1000`; a small hop costs one full analysis per hop, and the live demo uses `500`). Responses are JSON unless noted. There is **no authentication** and no `Access-Control-Allow-Origin` header. When bound to loopback, requests with a `Host` header other than `localhost`, `127.0.0.1`, or `[::1]` (any port) are rejected with `403`.

All `POST` endpoints enforce (in order): `404` for unknown paths, `411` for missing `Content-Length`, `400` for non-numeric or negative `Content-Length`, `413` for payloads over 2 MiB, `415` if `Content-Type` is not `application/json`, and `400` for invalid UTF-8 JSON, non-finite numbers (`NaN`/`Infinity`/`-Infinity`), or non-object JSON values. Unexpected route errors return `500 {"error": "Internal server error"}` without tracebacks.

## HTTP endpoints
| Method | Path | Params / body | Success response | Errors | Consumers |
|---|---|---|---|---|---|
| GET | `/api/classes` | — | `{classes: str[8], status: "success"}` | — | none |
| GET | `/api/health` | — | `{status, model, three_phase_engine, acquisition_source, hardware_state, sampling_rate: float, nominal_frequency: float, device_id, events_persisted: int, timestamp: float}` (`model` is layer sizes from loaded weights or `"not loaded"`) | — | tests |
| GET | `/api/events` | All optional: `event_class: str`, `phase: L1\|L2\|L3`, `limit: int (1..500, default 50)`, `offset: int (0..1000000, default 0)`, `start_time_after: finite float`, `end_time_before: finite float`, `multi_phase_only: "true"\|"false"` | `{events: PQEvent[], count: int, total: int, limit: int, offset: int}` (`feature_version`, `model_version`, `is_active` are not stored) | 400 `{"error": ...}` for any out-of-range or invalid parameter | tests |
| GET | `/api/events/stats` | — | `{total_events: int, by_class: {cls: {count: int, avg_duration_ms: float}}, by_phase: {phase: int}}` | — | web |
| GET | `/api/events/{id}` | path `event_id` | `PQEvent` | 404 `{error: "Event not found"}` | none |
| GET | `/api/telemetry` | — | `Telemetry`. Before the first frame it holds placeholder phase values with `frames_processed: 0`. | — | web (app.js:949) |
| GET | `/api/stream/telemetry` | `iterations: int (1..1000)` (optional) | SSE `data: <Telemetry>\n\n` pushed immediately on each new frame (or every 0.5 s when idle). With `iterations=N`, sends N messages 50 ms apart, then closes. | 400 `{"error": ...}` if `iterations` is not an integer in 1..1000 | web (EventSource, app.js:918), tests |
| GET | `/api/weights` | — | `{classes, scaler_mean, scaler_scale, weights}` | 404 `{error: "Weights not found"}` | web |
| GET | `/api/weights/32` | — | contents of `model_weights_32.json` | 404 | tests |
| GET | any other path | — | static file from `web/` | defaults of the standard library's `SimpleHTTPRequestHandler` | web |
| POST | `/api/predict` | `{features: finite float[8]}` (booleans rejected) in the order rms_voltage, peak_voltage, crest_factor, thd, duration, dominant_freq, system_freq, snr | `{predicted_class, confidence: float, probabilities: {cls: float}, features_used: float[], is_uncertain: bool}`. `is_uncertain` is true when confidence < 0.60. | 400 if `features` is not a list of 8 finite numbers | none |
| POST | `/api/ingest` | `WaveformFrame` JSON (`phases` required: `L1`, `L2`, `L3`, equal length, 1+ finite samples, \|x\| <= 10 pu, `sampling_rate_hz > 0`; clipped hardware frames accepted) | `{status: "success", frame_sequence: int, events_detected: int, event_ids: str[]}` | 400 `{error: "Failed to process waveform frame: …"}` (N3 fixed) | tests |
| POST | `/api/ingest/chunk` | `channels: {L1, L2, L3}` or `{Va, Vb, Vc}` (required, equal length, 1–100000 finite samples, \|x\| <= 10 pu unless `is_raw_adc: true`, in which case \|x\| <= 10 pu applies after calibration), `is_raw_adc: bool = false` (must be JSON boolean; `true` requires `HardwareAdapter`), `timestamp_utc: float >= 0` (optional) | `{status: "success", samples_ingested: int, is_raw_adc_calibrated: bool, events_detected: int, event_ids: str[], telemetry: Telemetry}` | 400 on invalid fields, bad `is_raw_adc`, or non-hardware `is_raw_adc: true` (R5 `is_raw_adc` fixed) | tests |
| POST | `/api/ingest/simulink` | `channels: {L1, L2, L3}` or `{Va, Vb, Vc}` (required, equal length, 1–100000 finite samples, \|x\| <= 10 pu), `current_channels` (optional, finite, equal length, no 10 pu limit), `device_id: str` (1–64 printable chars), `sequence_number: int >= 0 \| null`, `timestamp_utc: float >= 0 \| null`, `sampling_rate_hz: float` (1000–100000, default 5000), `nominal_frequency_hz: float` (40–70, default 60) | `{status, source: "simulink", device_id, sequence_number, samples_ingested, nominal_frequency_hz, sampling_rate_hz, model_domain_status, events_detected, event_ids, telemetry}`. Validates all fields before switching source to `simulink` or mutating state. `/api/ingest/chunk` with `source: "simulink"` does the same. | 400 on any validation error (N1, N2 fixed), 500 otherwise | MATLAB (`integration/matlab/`, `IEEE_9bus/`), tests |
| POST | `/api/simulation/disturbance` | `phase: L1\|L2\|L3\|ALL`, `disturbance: str` (one of the 8 classes) | `{status: "updated", phase, disturbance, source}` (server does not generate signals itself, so injection does not change server telemetry) | 400 if the adapter cannot inject, or `phase`/`disturbance` is missing or unknown | web, tests |
| POST | `/api/adapter/source` | `source: simulation\|sim\|mock_hardware\|mock\|hardware\|simulink\|matlab` (required) | `{status: "source_switched", active_source, device_id}` | 400 if `source` is missing or unknown (lists allowed names) | web, tests |
| POST | any other path | — | — | 404 `{error: "Endpoint not found"}` | — |

The mobile app and the firmware do **not** use this HTTP API, and neither talks to Firebase yet (both are stubs/placeholders). See `## Firebase` below for what is actually implemented.

## Firebase

Only `FirebaseDBService` (`firebase/firebase_service.py`) writes to Firestore, using the Python `firebase-admin` SDK (`firebase/firebase_config.py`).

- **Credentials and mock mode:** `init_firebase` reads `FIREBASE_SERVICE_ACCOUNT_PATH` (defaulting to a Windows path from one machine). If the file does not exist, `init_firebase` returns `None` and `FirebaseDBService` runs in mock mode: it prints `[Firebase Mock Log] ...` and returns `True`, so callers cannot tell that nothing was stored.
- **Firmware:** `firmware/src/firebase_client.cpp` is a stub: `initFirebaseClient` never connects, `g_wifi_connected` is never set, `pushEventToFirebase` has no HTTP/REST request, and `firmware/src/main.cpp` includes `firebase_client.h` without calling any of its functions.
- **Mobile app:** `mobile_app/src/config/firebase.js` initializes the Firebase SDK with placeholder settings and exports `db`, but no screen or component reads or writes it. Values on `LiveMonitoringScreen.js` (including `"ESP32 Connected"`) are fixed or simulated.
- **Security rules:** There are no Firestore security rules in the repository.

### Collection `events`
Document ID is auto-generated by Firestore. `FirebaseDBService.log_disturbance_event` mutates and writes the caller's dict unchanged; nothing validates the fields.

| Field | Type | Set by | Note |
|---|---|---|---|
| `timestamp_server` | float | `FirebaseDBService` | Unix seconds (`time.time()`). |
| `true_state` | str | `validation/test_harness.py` (and `__main__` demo) | Ground-truth class from `telemetry_df` row. |
| `predicted_class` | str | `validation/test_harness.py` (and `__main__` demo) | Predicted class from `telemetry_df` row. |
| *(other `telemetry_df` columns)* | any | `validation/test_harness.py` | Passed through `row.to_dict()` without schema checks. |
| `timestamp`, `confidence`, `rms_voltage`, `thd` | number | `firebase/firebase_service.py` (`__main__` demo only) | Present only in the standalone demo at the end of `firebase_service.py`. |

### Collection `benchmarks`
Document ID is `rec.get('model', 'unknown')`. `FirebaseDBService.upload_benchmark_report` writes each record unchanged; nothing validates the fields. No caller in the repository currently invokes `upload_benchmark_report`.

| Field | Type | Set by | Note |
|---|---|---|---|
| `updated_at` | float | `FirebaseDBService` | Unix seconds (`time.time()`). |
| *(caller record fields)* | any | caller | Passed through unchanged; `model` is used as the document ID if present. |

### Who really uses it today
| Component | Status / Usage |
|---|---|
| Python service (`FirebaseDBService`) | Writes to `events` (called by `validation/test_harness.py`; imported but unused in `app_frontend.py`) and `benchmarks` (no callers). Falls back to mock mode returning `True` when credentials are missing. |
| Firmware (`firmware/src/firebase_client.cpp`) | Stub only; never connects or sends requests; not called by `main.cpp`. |
| Mobile app (`mobile_app/`) | Initializes SDK with placeholder config and exports `db`, but no screen reads or writes it; UI values are fixed/simulated. |
| Web dashboard (`web/`) | Does not use Firebase; uses the HTTP/SSE API. |
| `server.py` | Does not use Firebase; uses SQLite (`storage/event_store.py`). |

### Needed before this contract can be used
- Firestore security rules
- A checked event schema
- A real firmware or mobile app connection (with non-placeholder configuration)
- Explicit handling/reporting of mock mode vs. live persistence

## Shared schemas

### WaveformFrame
Defined in `dsp/waveform_frame.py:47-72`. `to_dict` is at :159 and `from_dict` at :183.

| Field | Type and meaning |
|---|---|
| `timestamp_utc` | float, Unix seconds |
| `sampling_rate_hz` | float, default 5000 |
| `nominal_frequency_hz` | float, default 50 |
| `source_type` | str. Defaults to `"network"` when ingested, `"simulation"` in the dataclass. |
| `device_id` | str, default `"DEV_REMOTE"` |
| `sequence_number` | int |
| `phases` | `{L1\|L2\|L3: float[]}` in per-unit. `validate()` and `process_frame()` reject values with \|x\| > 10 pu, NaN, Inf, missing/empty L1–L3, or unequal lengths (N3 fixed; clipped hardware frames still accepted). |
| `channels` | `{phase: ChannelMetadata}`. ChannelMetadata (:20) is `{channel_id, phase, unit, scale_factor, offset, nominal_value, is_saturated}`. |
| `dropped_samples_count` | int |
| `is_clipped` | bool |
| `calibration_id` | str |

`to_dict` also returns `num_samples`, `duration_seconds`, `available_phases`, `is_valid` and `validation_errors`. `from_dict` ignores these output-only fields.

### PQEvent
The dataclass is at `dsp/event_engine.py:52`. The serialized shape comes from `storage/event_store.py:215`.

| Field | Type and meaning |
|---|---|
| `event_id` | str, UUID |
| `start_time_utc` | float |
| `end_time_utc` | float |
| `duration_ms` | float |
| `event_class` | str |
| `overall_confidence` | float, 0–1 |
| `affected_phases` | str[] |
| `device_id` | str |
| `source_type` | str |
| `created_at` | str, SQLite UTC timestamp |
| `phase_metrics` | `{phase: PhaseMetric}` |

### PhaseMetric
Defined in `storage/event_store.py:60-71`.

| Field | Type and meaning |
|---|---|
| `rms_voltage` | float, pu |
| `min_rms` | float, pu |
| `max_rms` | float, pu |
| `thd_2_11` | float, % |
| `fundamental_frequency` | float, Hz |
| `peak_voltage` | float, pu |
| `crest_factor` | float |
| `harmonics` | `{h1..h11: float}` |
| `classification` | str |
| `confidence` | float |

### Telemetry
Defined in `pipeline/realtime_pipeline.py:108-121`.

| Field | Type and meaning |
|---|---|
| `timestamp` | float |
| `processed_at` | float, server Unix seconds when the snapshot was produced |
| `last_sequence_number` | int \| null, sequence number of the chunk that completed the window |
| `sampling_rate` | float |
| `device_id` | str |
| `source_type` | str |
| `hardware_state` | str |
| `frames_processed` | int |
| `events_detected` | int |
| `total_events` | int |
| `active_events` | str[] |
| `status` | `"ANOMALY"\|"NORMAL"` |
| `phases` | `{phase: {rms_voltage, peak_voltage, crest_factor, thd, frequency, classification, raw_model_prediction, confidence, physical_status: "NORMAL"\|"DISTURBED", harmonics, domain_status}}` |
| `sampling_rate_hz`, `nominal_frequency`, `nominal_frequency_hz` | float |
| `model_domain_status` | `"MODEL_COMPATIBLE"\|"MODEL_DOMAIN_MISMATCH"` (mismatch when the grid is not 50 Hz) |
| `physical_status` | `"ANOMALY"\|"NORMAL"` |
| `waveforms` | `{phase: float[]}`, after the first frame |
| `spectrum` | `{freqs: float[11], magnitudes: float[11]}`. `freqs` is h × the nominal frequency. Can be `{}`. |

## Known contract risks
Checked by `qa-reviewer` on 2026-12-25 (T-003). R1, R2 and R3 are confirmed, R4 and R5 partly; five more defects (N1 to N5) are in the review. Fixes are task T-008.

- **R1 — fixed (T-008 part 1).** `/api/events` validates `limit` (1..500), `offset` (0..1,000,000), finite float time filters, `multi_phase_only` (`true`/`false`), and `phase` (`L1`/`L2`/`L3`), returning 400 on invalid values.
- **R2 — fixed (T-008 part 1).** `server.py` binds `127.0.0.1` by default (override with `PQD_BIND_HOST`), enforces `Host` header on loopback, removes `Access-Control-Allow-Origin: *`, enforces 2 MiB max POST body, `Content-Type: application/json`, 15 s handler timeout, and returns 400/411/413/415 on malformed POSTs.
- **N4 — fixed (T-008 part 1).** `POST /api/predict` requires an object body and `features` as a list of 8 finite numbers (excluding booleans); non-object bodies and non-finite JSON constants return 400.
- **R3 — fixed (T-008 part 3).** `docs/INTEGRATION_REGRESSION_REPORT.md` (historical) still documents `/api/telemetry/stream`, but the code serves `/api/stream/telemetry`. The weights route is `/api/weights` only. `/api/health` `model` reports loaded weights' layer sizes or `"not loaded"`.
- **R4 — fixed (T-008 part 3).** `phase` filter validates `L1`/`L2`/`L3` and escapes SQLite `LIKE` wildcards at the store level. `feature_version`, `model_version` and `is_active` are not stored.
- **R4 — PQEvent persistence drift.** `feature_version`, `model_version` and `is_active` are not persisted. The `phase` filter is a LIKE match on JSON (event_store.py:121), and `multi_phase_only` matches on a comma (:130).
- **R5 — ingest semantics.**
  - `is_raw_adc: true` is ignored unless the active adapter is a `HardwareAdapter`.
  - The ring buffer is now reset when the source is switched. Old phase values and event state still carry over.
