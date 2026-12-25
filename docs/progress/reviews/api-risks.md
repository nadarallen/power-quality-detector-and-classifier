# T-003: API contract risk review (R1 to R5)

Date: 2026-12-25. Tree: branch `t3/pqd-t002-t004` (base `8735c28`) with its uncommitted files.
Method: tree copied to a scratch directory (without `.venv`), real `server.py` handler served on `127.0.0.1:8511`, default source (`simulink`), Python 3.12.14, raw HTTP requests. The server was stopped afterwards. The tracked `data/pq_events.db` in the worktree was never written by this review (SHA-256 `39bc3b61...2f68` before and after).

"EMPTY REPLY" below means the handler raised, the traceback went to the server log, and the connection closed with no status line. The server itself stayed up.

Severity is for a local demo server. `run_server` binds `''` (server.py:434), so anyone on the same network can reach it.

## Summary

| Risk | Verdict | Severity |
|---|---|---|
| R1 bad query values on `/api/events` | confirmed | minor |
| R2 open write access, no body cap, silent bad JSON | confirmed | major |
| R3 documentation drift | confirmed | minor |
| R4 PQEvent persistence and filters | partly (comma match works) | minor |
| R5 ingest semantics | partly (ring buffer part already fixed) | major (false success flag) |

New defects found (N1 to N5) are listed after the risks. N1 to N3 are major. No blockers.

## R1: confirmed (minor; minor on a LAN too)

| Request | Result |
|---|---|
| `GET /api/events?limit=abc` (also `offset=abc`) | EMPTY REPLY; `ValueError: invalid literal for int() with base 10: 'abc'` (server.py:173-174) |
| `?start_time_after=abc` | EMPTY REPLY; `ValueError: could not convert string to float: 'abc'` (server.py:175) |
| `?limit=<20-digit number>` (also `offset`) | EMPTY REPLY; `OverflowError: Python int too large to convert to SQLite INTEGER` (event_store.py:190) |
| `?limit=-1` | 200, unbounded |
| `?limit=1000000000` | 200, no cap |
| `?offset=-5` | 200, treated as 0 |
| `?start_time_after=nan` | 200, `total: 0` |
| `?multi_phase_only=yes` | 200, filter silently ignored |

Fix: parse in one `try`, return 400; require `0 <= limit <= 500`, `offset >= 0`, finite floats.
Contract change: yes (adds 400s and a maximum `limit`). The web client does not call `/api/events` list.

## R2: confirmed (major; the main same-network exposure)

- No authentication on any POST. `POST /api/adapter/source` from a foreign `Origin` with `Content-Type: text/plain` returned 200 `source_switched`. The body is parsed whatever the content type, so no preflight protects these routes. `OPTIONS` returns 501. A web page open in the operator's browser can therefore change server state even if the port were loopback only.
- Ingest routes feed the event engine and the SQLite file, so unauthenticated clients can alter what the dashboard shows and what is stored.
- No body cap: a 5 MB body to `/api/predict` was read in full and answered 400.
- No socket timeout: a `Content-Length` of `-1`, or one larger than the body, left the request thread blocked for as long as the client kept the connection open (no reply within 3 s).
- `Content-Length: abc`: EMPTY REPLY; `ValueError: invalid literal for int() with base 10: 'abc'` (server.py:272).
- Invalid JSON becomes `{}` (server.py:275-278), with these effects:
  - `POST /api/adapter/source` with an unparsable body: 200, source switched to `simulation` (the default).
  - `POST /api/simulation/disturbance` with an unparsable body: 200 `updated`, L1 set to `Normal`.
  - `POST /api/ingest` with an unparsable body: 200 `success` (see N3).
  - `POST /api/predict`: 400, but with a misleading "Invalid feature vector length".

Fix, smallest first:
1. Bind `127.0.0.1` by default, with an explicit opt-in (environment variable) for LAN use.
2. Require `Content-Type: application/json` on POST (415 otherwise) and drop `Access-Control-Allow-Origin: *` from POST replies.
3. Return 400 for bad `Content-Length` or bad JSON, 413 above a cap (for example 2 MB), and set a handler `timeout`.

A shared token is only needed if LAN ingestion is a real requirement.
Contract change: yes. MATLAB already sends `application/json` to `localhost`. Check that the `fetch` calls in `web/app.js` (576, 632-644) send that header before item 2 (UNVERIFIED).

## R3: confirmed (minor)

- `GET /api/telemetry/stream` returns 404. `docs/LIVE_OPERATION.md:113` and `docs/INTEGRATION_REGRESSION_REPORT.md:62` name it; the code serves `/api/stream/telemetry`.
- `/api/simulink/ingest_chunk` does not exist: POST returns 404 `{"error": "Endpoint not found"}`, GET returns an HTML 404. It is named at `README.md:43`, `RUNTHISPROJECT.md:105`, `docs/SOURCE_OF_TRUTH.md:89` and `:109`, and `docs/LIVE_MVP_PLAN.md:110`. The MATLAB clients post to `/api/ingest/simulink`.
- `GET /anything/model_weights.json` returns 200 with the weights (server.py:256). This is not a traversal; it only ever serves that one file. `web/app.js:92` depends on it (`../ml/models/model_weights.json`), so change the client to `/api/weights` before tightening the match.
- `/api/health` `model` is a literal string (server.py:160).
- `docs/LIVE_OPERATION.md:67-99` curl examples use `channels` as sample arrays for `/api/ingest`, and `raw_counts` for `/api/ingest/chunk`. Neither matches the handlers (read from code, not run).

Fix: correct the documents. Contract change: no for documents; yes if the weights match is tightened.

## R4: partly (minor)

- Confirmed: saving an event with `feature_version`, `model_version` and `is_active=False` and reading it back returns none of the three.
- Confirmed: `phase` is an unescaped `LIKE` pattern (event_store.py:121). With 4 stored events, a `%` wildcard matched all 4 and `_1` matched 3, the same as `L1`. The query is parameterised, so this is not SQL injection. Impact is wrong filter results only.
- Rejected as a defect: `multi_phase_only` comma match gave the right split (1 true, 3 false, 4 total). It is fragile but correct for `L1|L2|L3` lists.

Fix: accept only `L1`, `L2`, `L3` for `phase` (400 otherwise). Either add the three columns with a migration, or state in the contract that they are not stored.
Contract change: yes for the 400; persisting the columns adds response fields.

## R5: partly

**`is_raw_adc`: confirmed, worse than described (major).** On the `simulation` source, `POST /api/ingest/chunk` with `is_raw_adc: true` and count-sized samples returned 200 with `"is_raw_adc_calibrated": true`, although nothing was calibrated (server.py:369-387). The string `"false"` also gave `true`. The raw counts enter the buffer as per-unit values; this route has no amplitude limit (a 500 pu chunk was accepted).
Fix: require a JSON boolean; return 400 when `true` and the adapter is not a `HardwareAdapter`; report what was actually done.
Contract change: yes.

**Ring buffer on source switch: already fixed.** 900 samples, then a switch, then 100 samples produced no window; 900 more produced one. `set_active_source` rebuilds the buffer (server.py:117-148).
Residue (minor): after switching from `mock_hardware` to `simulink`, telemetry showed `nominal_frequency` 60 but `nominal_frequency_hz` 50. Phase values, waveforms and event-engine state are also carried over (the last two from code reading).
Fix: update both keys and reset phases, waveforms and engine state. Contract change: no.

## New defects

**N1 (major): one bad `sequence_number` stops Simulink ingestion.** `POST /api/ingest/simulink` with a string `sequence_number` returns 200. Every later chunk without that field returns 400 `can only concatenate str (not "int") to str` (acquisition_adapter.py:651-654, server.py:316) until the source is switched.
Fix: require a non-negative integer. Contract change: yes (400).

**N2 (major): Simulink metadata is unvalidated and applied before the samples are checked** (server.py:316-336).
- `sampling_rate_hz: "abc"` or `nominal_frequency_hz: null`: EMPTY REPLY (`ValueError` / `TypeError`, server.py:317-318).
- `sampling_rate_hz: -1`: 200, and `/api/health` then reports `-1.0`.
- `nominal_frequency_hz` NaN: 200, and `/api/health` returns a bare `NaN`, which is not valid JSON.
- A request rejected with 400 (missing phase) still changed `device_id` and `nominal_frequency` in `/api/health`.
Fix: validate all fields (finite, positive) and all channels first, then mutate. Contract change: yes (400).

**N3 (major): `/api/ingest` accepts invalid frames.** `process_frame` ignores the result of `frame.validate()` (realtime_pipeline.py:97). `{}`, an unparsable body, 50 pu samples, unequal lengths and null samples all returned 200 `success`. After the empty frame, telemetry had `phases: {}` and `spectrum: {}`. After the null samples, telemetry contained `NaN` tokens, so browser `JSON.parse` fails.
Fix: return 400 when the frame is invalid or L1, L2 and L3 are not all present. Decide whether clipped hardware frames stay accepted, because `validate()` also marks saturation invalid. Contract change: yes.

**N4 (minor): `/api/predict` and non-object bodies.**

| Body | Result |
|---|---|
| `features` with non-numeric strings, or an 8-character string | EMPTY REPLY; `ValueError` (server.py:64) |
| `features: 5` | EMPTY REPLY; `TypeError: object of type 'int' has no len()` (server.py:282) |
| body `[1,2]` or `"x"` on `/api/predict`, `[1]` on `/api/adapter/source`, `[]` on `/api/simulation/disturbance` | EMPTY REPLY; `AttributeError: ... no attribute 'get'` (server.py:281, 396, 413) |
| 8 nulls or 8 NaN | 200, `confidence: NaN`, `is_uncertain: false` (invalid JSON, and wrongly "certain") |

Fix: require an object body and 8 finite numbers. Contract change: yes (400).

**N5 (minor): disturbance control.** `disturbance: "NotAClass"` returns 200 `updated`. The server never calls `acquire_frame()` (read from code), so injection has no effect on server telemetry for any source.
Fix: validate against the class list; document or wire up the effect. Contract change: yes (400).

Also checked: `?iterations=abc` sends the 200 SSE headers, then raises `ValueError` (server.py:217) and closes with an empty stream. `0` and `-1` give an empty stream. `iterations` has no upper bound (code). Two encoded-traversal GETs returned 404.

## Where `docs/API_CONTRACTS.md` no longer matches the code

1. `server.py` line references are stale throughout.
2. Missing route `POST /api/ingest/simulink`: fields `channels` (`L1..L3` or `Va..Vc`), `current_channels`/`currents`, `device_id`, `sequence_number`, `timestamp_utc`, `sampling_rate_hz`, `nominal_frequency_hz` (default 60); reply adds `source`, `device_id`, `sequence_number`, `nominal_frequency_hz`, `sampling_rate_hz`, `model_domain_status`; errors 400 and 500.
3. `/api/ingest/chunk` with `source: "simulink"` takes that same path (different reply, `is_raw_adc` ignored).
4. `/api/health` also returns `nominal_frequency`. The default source is `simulink`, device `SIMULINK_IEEE9BUS_BUS5`, 60 Hz (`PQD_ACQUISITION_SOURCE` or `SOURCE` overrides).
5. `/api/adapter/source` also accepts `simulink` and `matlab`; a missing `source` means `simulation`. A Simulink post switches the source by itself.
6. `/api/telemetry` never returns `{}` at start; it returns seeded placeholder phase values with `frames_processed: 0`.
7. Telemetry also has `sampling_rate_hz`, `nominal_frequency`, `nominal_frequency_hz`, `model_domain_status`, `physical_status` and `waveforms`; each phase also has `peak_voltage`, `crest_factor`, `raw_model_prediction`, `physical_status`, `domain_status`.
8. `spectrum.freqs` is `h * f0`, not hard-coded to 50 Hz; `spectrum` can be `{}`.
9. WaveformFrame "values over 10 pu, NaN or Inf are rejected" is false over HTTP (N3).
10. `/api/simulation/disturbance` "400 if the value is unknown" is false for `disturbance` (true for `phase`).
11. R5's second bullet is out of date (ring buffer is rebuilt).
12. The MATLAB clients are an unlisted consumer of `/api/health` and `/api/ingest/simulink`.

## Fix order

1. R2 part 1: loopback bind, JSON content type, body cap, timeout, 400 on bad length or JSON.
2. N2 and N1: validate Simulink input before changing state.
3. N3: reject invalid frames.
4. R5: honest `is_raw_adc`.
5. N4 and R1: 400 instead of dropped connections; bound `limit`.
6. R5 residue: telemetry reset on source switch.
7. R4 phase whitelist and N5.
8. R3 and the contract document update (with each fix above where it changes the contract).

## Proposed failing tests (not added, not run)

For `tests/test_server_endpoints.py`, using its `live_server` fixture. Today each fails.

```python
def _status(url, body=None):
    data = None if body is None else json.dumps(body).encode()
    req = urllib.request.Request(url, data=data, headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=5) as r:
            return r.status
    except urllib.error.HTTPError as e:
        return e.code

CH = {p: [0.5] * 4 for p in ("L1", "L2", "L3")}

@pytest.mark.parametrize("path,body", [
    ("/api/events?limit=abc", None),                                             # R1
    ("/api/events?limit=-1", None),                                              # R1
    ("/api/events?phase=%25", None),                                             # R4
    ("/api/ingest", {}),                                                         # N3
    ("/api/ingest/simulink", {"channels": CH, "sequence_number": "x"}),          # N1
    ("/api/ingest/simulink", {"channels": CH, "sampling_rate_hz": -1}),          # N2
    ("/api/predict", {"features": ["a"] * 8}),                                   # N4
    ("/api/simulation/disturbance", {"phase": "L1", "disturbance": "unknown"}),  # N5
])
def test_bad_input_returns_400(live_server, path, body):
    assert _status(live_server + path, body) == 400

def test_raw_adc_refused_without_hardware(live_server):                          # R5
    _status(live_server + "/api/adapter/source", {"source": "simulation"})
    assert _status(live_server + "/api/ingest/chunk", {"channels": CH, "is_raw_adc": True}) == 400
```

## Test suite

`pytest -q` in the scratch copy (with `Dataset/`): 316 passed, 7 failed, 1 skipped. The 7 failures are SHA-256 integrity checks in `test_gate3e_sag_dataset`, `test_gate3k_interruption_dataset`, `test_phase4c_mlp` and `test_phase4d_test_eval`. The untracked `.gitattributes` describes this as a CRLF line-ending problem; that cause was not verified here. None of the failures touches the server. `quality.sh` was not run (it would run in the worktree).
