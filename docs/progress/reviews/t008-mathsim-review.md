Verdict: APPROVE WITH FIXES

Independent security and correctness review of T-008 (`server.py`, `pipeline/realtime_pipeline.py`, `storage/event_store.py`, `docs/API_CONTRACTS.md`) and the Math Sim fix (`web/app.js`, `tests/test_web_math_sim.py`).

## 1. R1–R5 and N1–N5 status

- **R1 (bad query values on `/api/events`)**: **fixed** (`server.py:232-277`, `413-439`). Proven by `tests/test_server_http.py:187` (`test_events_query_validation`).
- **R2 (open write access, body cap, timeout, bad JSON)**: **fixed** (`server.py:194-200`, `325-391`, `766-775`). Proven by `tests/test_server_http.py:58,84,105,146` (`test_host_header_enforcement`, `test_no_wildcard_cors_anywhere`, `test_post_raw_socket_rules`, `test_post_content_type_and_json_rules`).
- **R3 (documentation drift, weights route, `/api/health` model)**: **fixed** (`server.py:49-58`, `514-525`, `docs/API_CONTRACTS.md`). Proven by `tests/test_server_source.py:125,134` (`test_weights_route_only_at_api_weights`, `test_health_model_from_weights`).
- **R4 (`PQEvent` persistence and filters)**: **fixed** (`storage/event_store.py:118-137`, `docs/API_CONTRACTS.md:19`). Proven by `tests/test_server_source.py:117` (`test_phase_filter_rejects_wildcards_at_store_level`).
- **R5 (`is_raw_adc` and source-switch residue)**: **fixed** (`server.py:141-191`, `650-706`, `pipeline/realtime_pipeline.py:98-114`). Proven by `tests/test_server_ingest.py:150` (`test_raw_adc_refused_without_hardware_and_honest_flag`) and `tests/test_server_source.py:66` (`test_source_switch_resets_telemetry_and_no_op_on_same_source`).
- **N1 (bad `sequence_number` poisoning Simulink ingest)**: **fixed** (`server.py:570-574`). Proven by `tests/test_server_ingest.py:100` (`test_simulink_recovery_and_sequence_after_refusal`).
- **N2 (unvalidated Simulink metadata mutating state before sample checks)**: **fixed** (`server.py:570-619`). Proven by `tests/test_server_ingest.py:91` (`test_simulink_rejects_invalid_and_preserves_state`).
- **N3 (`/api/ingest` accepting invalid frames)**: **fixed** (`pipeline/realtime_pipeline.py:120-131`, `server.py:546-560`). Proven by `tests/test_server_ingest.py:189,197` (`test_ingest_frame_rejects_invalid_and_preserves_state`, `test_ingest_frame_accepts_clipped_hardware_frame`).
- **N4 (`/api/predict` and non-object bodies)**: **fixed** (`server.py:385-387`, `537-542`). Proven by `tests/test_server_http.py:224` (`test_predict_features_validation`).
- **N5 (disturbance control validation)**: **fixed** (`server.py:712-721`). Proven by `tests/test_server_source.py:98` (`test_simulation_disturbance_validation`).

## 2. Paper-breakage checks

- **Refused request changing state**: Checked `/api/ingest/simulink`, `/api/ingest/chunk`, `/api/ingest`, `/api/adapter/source`, `/api/simulation/disturbance`. Validation runs before state mutation; none found.
- **Request ending without reply**: `do_GET` and `do_POST` wrap dispatch in `try/except Exception` returning 500 JSON (`server.py:392-399`, `529-535`). `SimpleHTTPRequestHandler.timeout = 15` (`server.py:326`) bounds stalled bodies.
- **Body read although too large**: `content_length > MAX_POST_BYTES` (2 MiB) returns 413 before `self.rfile.read(content_length)` (`server.py:368-371`).
- **Timeout against endless telemetry stream**: `/api/stream/telemetry` without `iterations` loops with `time.sleep(0.5)` and `self.wfile.write(...)` (`server.py:486-496`), which only writes, so `socket.timeout` on `rfile` does not kill an active SSE stream.
- **Host check (ports, upper case, IPv6, missing header)**: `_check_host()` lowercases, strips `:port`, preserves `[::1]`, and rejects missing `Host` with 403 (`server.py:331-342`).
- **Cross-site form post**: Requires `Content-Type: application/json` (415 otherwise, `server.py:373-377`) and drops `Access-Control-Allow-Origin: *`.
- **Two threads during source switch**: `SOURCE_LOCK` (`RLock`) serializes `set_active_source` and ingest (`server.py:138`, `550`, `610`, `661`).
- **NaN/Infinity in reply**: `json.loads(..., parse_constant=_reject_non_finite_json)` rejects `NaN`/`Infinity` on input (`server.py:381`), and `_is_finite_number` rejects non-finite numbers.
- **Integers too large for SQLite / booleans as numbers**: `limit`/`offset` bounded to `1..500` and `0..1_000_000`; `_is_finite_number` and `isinstance(seq_num, bool)` reject `bool` (`server.py:210`, `572`).

## 3. MATLAB clients and `web/app.js` compatibility

- `integration/matlab/pqd_stream_client.m:44,122,131` and `run_simulink_pqd.m:26` use `http://localhost:8500/api/ingest/simulink` and `/api/health` with `weboptions('ContentType', 'json')`, which sends `Host: localhost:8500`, `Content-Type: application/json`, and `Content-Length`. Compatible.
- `web/app.js:97,118,710,798,804,810,1509,1516`: GETs `/api/health`, `/api/weights`, `/api/events/stats`, `/api/telemetry`; POSTs `/api/simulation/disturbance` and `/api/adapter/source` with `headers: { 'Content-Type': 'application/json' }`. Compatible.

## 4. Math Sim (`web/app.js`)

- **One-cycle RMS** (`web/app.js:332-348`): 100-sample (1 cycle at 5 kHz / 50 Hz) sliding window normalized by `0.7071`, counting samples outside `[0.90, 1.10]` pu. Correct for 50 Hz.
- **Second difference and `sqrt(6)`** (`web/app.js:353-372`): Computes `|x[i] - 2*x[i-100] + x[i-200]|`, takes median / `0.6745 / sqrt(6)` for noise `sigma`, and `20*log10((h1/sqrt(2))/sigma)` capped at 45 dB. Correct.
- **Interpolated crossings** (`web/app.js:310-328`): **Bug** — see Major finding below.
- **Test coverage**: `tests/test_web_math_sim.py:13,44` only asserts `Normal`, `Sag`, `Swell`, `Harmonics`, `Transient`; `Interruption`, `Flicker`, and `Notch` are not asserted.

## 5. `docs/API_CONTRACTS.md` vs code

Matches `server.py`, `pipeline/realtime_pipeline.py`, and `storage/event_store.py` on routes, status codes, limits, and schemas.

## Findings

### Major
1. **`web/app.js:325` — `sysFreq` formula ignores `crossings.length`**: `sysFreq = Math.round(span * 100.0) / (2.0 * span)` cancels `span` and always evaluates to ~50.0 Hz regardless of actual signal frequency.
   - Failing input: a 60 Hz sine wave (`crossings.length = 24`, `span = 0.19167` s) yields `49.56` Hz instead of `60.0` Hz.
   - Fix: `sysFreq = (crossings.length - 1) / (2.0 * span);`.
2. **`server.py:617-618` — `/api/ingest/simulink` does not update `ring_buffer.device_id`** (coordinator point 2 confirmed): `ACTIVE_ADAPTER.device_id` and `SHARED_PIPELINE.device_id` are updated, but `SHARED_PIPELINE.ring_buffer.device_id` stays at `"SIMULINK_IEEE9BUS_BUS5"`. Frames, telemetry, and stored `PQEvent`s carry the default device ID instead of the sender's.
   - Failing input: `POST /api/ingest/simulink` with `"device_id": "CUSTOM_BUS_9"` and 1000 samples produces telemetry with `"device_id": "SIMULINK_IEEE9BUS_BUS5"`.
   - Fix: also set `if SHARED_PIPELINE.ring_buffer is not None: SHARED_PIPELINE.ring_buffer.device_id = device_id`.

### Minor
3. **`pipeline/realtime_pipeline.py:234-258` — `ingest_samples` holds `self._lock` across `process_frame`** (coordinator point 1 confirmed): `ingest_samples` acquires `self._lock` (`RLock`) and calls `process_frame(frame)` inside it, so `self.store.save_event(evt)` and callbacks (`on_event_callback`, `on_frame_callback`) run with `self._lock` held, contradicting the comment at `pipeline/realtime_pipeline.py:207`.
   - Impact: Cannot self-deadlock (same thread re-enters `RLock`), but slow SQLite writes or callbacks block `get_latest_telemetry()` and `switch_source()`.
   - Fix: pop ready frames under `self._lock`, then call `process_frame(frame)` outside `self._lock` (or update the comment if serialization is intentional).

## What could not be run

- `tests/test_web_math_sim.py` was **skipped** by pytest because `node` is not installed in this sandbox (`370 passed, 2 skipped` in `pytest -q --tb=short -x tests`).

## After the review

- **Finding 1 (`sysFreq` formula)**: Updated `extractFeaturesDSP` in `web/app.js` to `(crossings.length - 1) / (2.0 * span)`; proven by `tests/test_web_math_sim.py::test_web_math_sim_classification_and_features` (`freq_checks` in `tests/web/math_sim_check.js`).
- **Finding 2 (`ring_buffer.device_id` on Simulink ingest)**: Updated `/api/ingest/simulink` in `server.py` to also set `SHARED_PIPELINE.ring_buffer.device_id = device_id` under `SOURCE_LOCK`; proven by `tests/test_server_source.py::test_simulink_device_id_updates_telemetry`.
- **Finding 3 (untrue lock comment)**: Updated `ingest_samples` docstring and `process_frame` comment in `pipeline/realtime_pipeline.py` to state that `self._lock` is held across `process_frame` to preserve frame order across source switches and that slow saves delay telemetry reads and source switches.
