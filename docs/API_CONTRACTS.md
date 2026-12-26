# API Contracts

_Owner: architect, with changes approved by the coordinator. Extracted from the code on 2026-12-15 by a delegated read-only agent, at HEAD `393063c`. Line references point at that commit. The code is the source of truth until an ADR changes the contract. Updated 2026-12-26 from the T-003 review (`docs/progress/reviews/api-risks.md`), which has the current line numbers; the ones below are old._

Base URL: `http://<host>:8500`. Responses are JSON unless noted. There is **no authentication**, and `Access-Control-Allow-Origin` is `*`.

## HTTP endpoints
| Method | Path | Params / body | Success response | Errors | Consumers |
|---|---|---|---|---|---|
| GET | `/api/classes` | — | `{classes: str[8], status: "success"}` (server.py:136) | — | none |
| GET | `/api/health` | — | `{status, model, three_phase_engine, acquisition_source, hardware_state, sampling_rate: float, nominal_frequency: float, device_id, events_persisted: int, timestamp: float}` (:138) | — | tests |
| GET | `/api/events` | All optional: `event_class: str`, `phase: L1\|L2\|L3`, `limit: int = 50`, `offset: int = 0`, `start_time_after: float`, `end_time_before: float`, `multi_phase_only: "true"\|"false"` (:150-158) | `{events: PQEvent[], count: int, total: int, limit: int, offset: int}` (:176) | None defined. Non-numeric values raise an uncaught error (see R1). | tests |
| GET | `/api/events/stats` | — | `{total_events: int, by_class: {cls: {count: int, avg_duration_ms: float}}, by_phase: {phase: int}}` (event_store.py:213) | — | web (app.js:942) |
| GET | `/api/events/{id}` | path `event_id` | `PQEvent` | 404 `{error: "Event not found"}` | none |
| GET | `/api/telemetry` | — | `Telemetry`. Before the first frame it holds placeholder phase values with `frames_processed: 0`. | — | web (app.js:949) |
| GET | `/api/stream/telemetry` | `iterations: int` (optional) | SSE `data: <Telemetry>\n\n` every 0.5 s. With `iterations=N`, sends N messages 50 ms apart, then closes. (:189-217) | — | web (EventSource, app.js:918), tests |
| GET | `/api/weights` (or any path ending `model_weights.json`) | — | `{classes, scaler_mean, scaler_scale, weights}` | 404 `{error: "Weights not found"}` | web (app.js:92) |
| GET | `/api/weights/32` | — | contents of `model_weights_32.json` | 404 | tests |
| GET | any other path | — | static file from `web/` | defaults of the standard library's `SimpleHTTPRequestHandler` | web |
| POST | `/api/predict` | `{features: float[8]}` in the order rms_voltage, peak_voltage, crest_factor, thd, duration, dominant_freq, system_freq, snr | `{predicted_class, confidence: float, probabilities: {cls: float}, features_used: float[], is_uncertain: bool}`. `is_uncertain` is true when confidence < 0.60. (:88-94) | 400 if the array length is not 8 | none |
| POST | `/api/ingest` | `WaveformFrame` JSON (`phases` required) | `{status: "success", frame_sequence: int, events_detected: int, event_ids: str[]}` (:272) | 400 `{error: "Failed to process waveform frame: …"}` | tests |
| POST | `/api/ingest/chunk` | `channels: {L1, L2, L3: number[]}` (required, non-empty), `is_raw_adc: bool = false`, `timestamp_utc: float` (optional) | `{status: "success", samples_ingested: int, is_raw_adc_calibrated: bool, events_detected: int, event_ids: str[], telemetry: Telemetry}` (:302) | 400 if `channels` is missing, a channel is missing, or lengths do not match | tests |
| POST | `/api/ingest/simulink` | `channels: {L1, L2, L3}` or `{Va, Vb, Vc}` (required), `current_channels`, `device_id: str`, `sequence_number: int`, `timestamp_utc: float`, `sampling_rate_hz: float = 5000`, `nominal_frequency_hz: float = 60` | `{status, source: "simulink", device_id, sequence_number, samples_ingested, nominal_frequency_hz, sampling_rate_hz, model_domain_status, events_detected, event_ids, telemetry}`. Switches the source to `simulink`. `/api/ingest/chunk` with `source: "simulink"` does the same. | 400 for bad channels, 500 otherwise | MATLAB (`integration/matlab/`, `IEEE_9bus/`), tests |
| POST | `/api/simulation/disturbance` | `phase: str = "L1"`, `disturbance: str = "Normal"` | `{status: "updated", phase, disturbance, source}` (:319) | 400 if the adapter cannot inject, or `phase` is unknown. An unknown `disturbance` is accepted. | web (app.js:576), tests |
| POST | `/api/adapter/source` | `source: simulation\|sim\|mock_hardware\|mock\|hardware\|simulink\|matlab` (missing means `simulation`) | `{status: "source_switched", active_source, device_id}` (:334) | 400 for an unknown source | web (app.js:620,626), tests |
| POST | any other path | — | — | 404 `{error: "Endpoint not found"}` | — |

The mobile app and the firmware do **not** use this HTTP API. Both talk to Firebase (`mobile_app/src/config/firebase.js`, `firmware/src/firebase_client.cpp:25`). That is a second contract and is not documented yet (task T-005).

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
| `phases` | `{L1\|L2\|L3: float[]}` in per-unit. `validate()` flags values with \|x\| > 10 pu, NaN, Inf or unequal lengths, but `/api/ingest` does not reject them yet (N3). |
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

- **R1 — no 400 for bad query values on `/api/events`.** The handler calls `int()` / `float()` on query values (server.py:153-156), so bad input raises inside the handler. `limit` has no bound, and a negative value means "no limit" (event_store.py:176).
- **R2 — open write access.** There is no auth and CORS is `*`, yet several endpoints change state (`/api/adapter/source`, `/api/simulation/disturbance`, `/api/ingest*`). No body-size cap is applied (:252). Invalid JSON is silently treated as `{}` (:256-258).
- **R3 — documentation drift.** `docs/INTEGRATION_REGRESSION_REPORT.md:62` (historical) still documents `/api/telemetry/stream`, but the code serves `/api/stream/telemetry`. The weights route matches any path ending in `model_weights.json` (:236). `/api/health` hard-codes the `model` string (:141).
- **R4 — PQEvent persistence drift.** `feature_version`, `model_version` and `is_active` are not persisted. The `phase` filter is a LIKE match on JSON (event_store.py:121), and `multi_phase_only` matches on a comma (:130).
- **R5 — ingest semantics.**
  - `is_raw_adc: true` is ignored unless the active adapter is a `HardwareAdapter` (server.py:288).
  - The ring buffer is now reset when the source is switched. Old phase values and event state still carry over.
