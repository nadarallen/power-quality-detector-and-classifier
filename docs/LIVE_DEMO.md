# Live Demonstration Guide (Phase 5 Software Replay)

## What It Is and Is Not
- **What it is:** A live software demonstration that replays recorded 60 Hz, 5 kHz, 3-phase IEEE 9-bus Simulink waveforms (`REPLAY_IEEE9BUS`) from the locked test split to the REST/SSE server and web dashboard.
- **What it is not:** It is **not** a running Simulink model and **not** physical hardware.

## Starting the Server and Replay Rack
Start the server with a separate database so `data/pq_events.db` stays clean (without `PQD_EVENT_DB`, the demo writes into the tracked `data/pq_events.db`), and set `PQD_HOP_SAMPLES=500` (250 is too heavy for a 4-core laptop):

```bash
PQD_EVENT_DB=/tmp/pqd_demo.db PQD_HOP_SAMPLES=500 .venv/bin/python server.py
```

In a second terminal, start the replay rack:

```bash
.venv/bin/python -m demo.live_rack
```

Open `http://127.0.0.1:8500` in a browser.

## Interactive Rack Keys
| Key | Action |
|---|---|
| `0` | Normal |
| `1` | Sag |
| `2` | Swell |
| `3` | Interruption |
| `4` | Harmonics |
| `5` | Flicker |
| `6` | Notch |
| `7` | Transient |
| `q` | Quit rack |

## What to Look At
- **Connection banner & lamps:** Shows `Waiting for the first frame` before the rack starts, `NO LIVE DATA` with `last frame HH:MM:SS` if no frame arrives for 2 s (`stale`) or `Server not reachable, trying again` (`offline`), and hides once frames are `live`. Top lamps show server reachability, frame sampling rate (`5 kHz`), model (`50 Hz MLP`), and active mode.
- **Mode indicator:** Shows `REPLAYING RECORDED SIMULINK WAVEFORMS` when `REPLAY_IEEE9BUS` is active, and locks the manual injection controls (`The replay rack chooses the disturbance`).
- **Grid Check (Physical Status):** Shown first in the validation panel (`GRID CHECK: NORMAL` or `GRID CHECK: DISTURBED ON ...`). Watch this for disturbance detection.
- **Oscilloscope & Frame Age:** Live 3-phase waveforms with frame age in ms (`age ... ms`), or a dimmed `LAST FRAME` trace if nothing arrives for 2 s.

## Known Limits
- **Replay only:** Waveforms are replayed from recorded test-split `.npz` files.
- **50 Hz model on 60 Hz data:** The live server uses a 50 Hz model and reports `MODEL_DOMAIN_MISMATCH` on 60 Hz frames. In our runs it called nearly every window "Interruption", Normal included, so the class label means nothing in this demo until task T-010 is done; the physical status is the one to watch.
- **Unbuilt MATLAB parts:** The plan's MATLAB controller (`pqd_controller.m`), live Simulink demo model (`IEEE_9bus_PQD_LIVE_DEMO.slx`), and streaming bridge (`live_stream.m`) are not built.

## Measurements
| Metric | Result |
|---|---|
| End-to-end latency | see the report |
| Frame rate / hop timing | see the report |
| Physical detection accuracy | see the report |
