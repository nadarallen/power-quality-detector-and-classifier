# Phase 5 Software Demo — Independent Review

Verdict: PASS WITH FIXES

## Findings

### Major
1. **Wrong env var in `docs/LIVE_DEMO.md` causes writes to tracked `data/pq_events.db`**
   - Location: `docs/LIVE_DEMO.md:10` vs `server.py:137`
   - Scenario: `docs/LIVE_DEMO.md` instructs starting the server with `PQD_DB_PATH=/tmp/pqd_demo.db`, but `server.py:137` reads `PQD_EVENT_DB`. Running the documented command silently falls back to `data/pq_events.db` and writes demo events into the tracked database.
   - Smallest fix: Change `PQD_DB_PATH=/tmp/pqd_demo.db` to `PQD_EVENT_DB=/tmp/pqd_demo.db` in `docs/LIVE_DEMO.md:10`.

### Minor
2. **`disturbance_first_sent` recorded before pacing sleep in `demo/live_rack.py`**
   - Location: `demo/live_rack.py:362-377`
   - Scenario: `disturbance_first_sent[cls_name] = clock_fn()` is captured before `sleep_fn(deadline - now_before)` for the first chunk of the disturbance window, inflating `detection_latency_ms` by up to one chunk period (50 ms).
   - Smallest fix: Record `disturbance_first_sent[cls_name]` right before `post_fn(...)` on the first chunk (`chunk_offset == 0`).

## What Could Not Be Verified
- Full `pytest` suite (only `tests/test_live_demo.py`, `tests/test_live_stream.py`, and `tests/test_web_telemetry.py` were run: 12 passed).
- Live browser rendering, SSE reconnect, and `no new data` indicator in a real browser.
