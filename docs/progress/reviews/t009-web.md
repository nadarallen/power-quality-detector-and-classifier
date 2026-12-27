Verdict: APPROVE WITH FIXES

## Findings

### Blocker
None.

### Major
1. `web/app.js:771-775` — Switching to `hardware` mode immediately runs `generateWaveform()` and `runPipeline()`, displaying simulated 50 Hz waveforms and features while the UI header says `MODE: MOCK / LIVE HARDWARE`.
   - Scenario: User clicks `C. ESP32 HW` before any hardware frames arrive.
   - Fix: Clear waveforms/features to a waiting state (similar to `showWaitingForSimulink()`) when switching to `hardware` until `hasServerFrames(telem)` is true.

2. `web/app.js:1294-1334` — `hardware` mode telemetry handler updates `feat-rms`, `feat-peak`, `feat-crest`, `feat-thd`, `feat-domfreq`, `feat-sysfreq`, `val-predicted-name`, `lbl-confidence`, `bar-confidence-fill`, and `bus-system-status`, but leaves `feat-duration`, `feat-snr`, `pbar-*`/`pval-*`, `val-injected-name`, and `val-result-banner` with stale values from the previous mode.
   - Scenario: User switches from `simulation` to `hardware` and receives a hardware telemetry frame.
   - Fix: Reset `feat-duration`, `feat-snr`, and `pbar-*`/`pval-*` to `--` (or populate from telemetry if present) and update `val-injected-name` / `val-result-banner` for hardware mode.

### Minor
1. `web/app.js:1140-1143`, `web/app.js:1314-1319` — `!== undefined` checks do not guard against `null` values in `pData.rms_voltage`, `pData.thd`, or `p1.*`, which would throw `TypeError: Cannot read properties of null (reading 'toFixed')`.
   - Scenario: Server sends `null` for a phase metric field.
   - Fix: Use `fmtNum(val, digits)` (already defined at `web/app.js:1008`) instead of raw `.toFixed()`.

2. `web/app.js:1107-1111` — `#lamp-mode` LED changes between `green` and `amber` based on `telem.hardware_state`, but `#status-mode-text` only displays `source_type`, making LED colour the only indicator of `hardware_state`.
   - Scenario: `hardware_state` changes to a non-connected state.
   - Fix: Include `hardware_state` in `#status-mode-text` or an adjacent text label.

## Sequence Trace Summary
- Page load with no Simulink frames: `web/app.js:90-118`, `763-769`, `1032-1097` — clean waiting state.
- First Simulink frame arrives: `web/app.js:1100-1293` — updates bus bar, scope, prediction, domain note, features, and terminal log.
- Simulink stops for 30 s: `web/app.js:1244-1248` — `isFresh` becomes `false` after 10 s and shows `STOPPED`.
- User clicks a disturbance in Simulink mode: `web/app.js:686-688` — switches to `simulation` mode and runs pipeline.
- Switch simulation to hardware and back: see Major #1 and #2 above.
- Telemetry with `phases: {}`, `spectrum: {}`, or missing fields: `web/app.js:1126`, `1149-1241` — mostly safe; `null` values would throw (Minor #1).
- Telemetry before `/api/health` answers: `web/app.js:103-112` — handled cleanly via `userSelectedMode`.
- Reduced motion on: `web/app.js:91-95`, `web/styles.css:73-79` — freezes trace and disables CSS transitions.

## Unverified
- `git diff 0ddcab8..HEAD -- web` failed (`fatal: gitfile does not point to a valid repository: .../.git` in this worktree).
- `node --check web/app.js` failed (`node: command not found`).
- Live browser rendering, SSE streaming, and contrast ratios in a running browser were not executed.
