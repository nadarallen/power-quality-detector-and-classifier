# Second Independent Review: Web Dashboard (`t009-web-rereview`)

Verdict: APPROVE WITH FIXES

## Previous Findings Status
1. **Major 1 (`web/app.js:762-768`) — Fixed.** Switching to `hardware` mode no longer runs `generateWaveform()` / `runPipeline()`. It checks `hasServerFrames(lastTelemetry)` and otherwise calls `showWaitingForData('HARDWARE')`.
2. **Major 2 (`web/app.js:1333-1404`) — Fixed.** The `hardware` telemetry branch now updates `val-domain-note`, `val-injected-name`, `val-result-banner`, `feat-duration`, `feat-snr`, and `pbar-*`/`pval-*`.
3. **Minor 1 (`web/app.js:1008-1010, 1138-1154, 1365-1372`) — Fixed.** `fmtNum(val, digits)` guards against `null`, `undefined`, and non-finite numbers before calling `.toFixed()`.
4. **Minor 2 (`web/app.js:1104-1110`) — Fixed.** `#status-mode-text` now includes `telem.hardware_state` alongside `telem.source_type`.

## Mode Switch Trace (All 6 Directions)
- `simulation -> simulink` / `hardware -> simulink`: `setInjectionMode('simulink')` clears `features-phase-note`, shows `#simulink-status-card`, and either applies valid Simulink telemetry or calls `showWaitingForData('SIMULINK')`, resetting all badges, banners, confidence, probability bars, bus metrics, features, and waveforms. No stale fields.
- `simulation -> hardware` / `simulink -> hardware`: `setInjectionMode('hardware')` resets `framesAtModeSwitch = null`, so `hasServerFrames()` returns `false` on the existing telemetry and `showWaitingForData('HARDWARE')` clears all fields until a newer frame arrives. No stale fields.
- `simulink -> simulation` / `hardware -> simulation`: `setInjectionMode('simulation')` hides `#simulink-status-card`, clears `latestTelemetrySpectrum`, and runs `generateWaveform()` + `runPipeline()` + `updateUI()`, overwriting all fields. No stale fields.

## New Findings

### Blocker
None.

### Major
None.

### Minor
1. `web/app.js:1351` vs `web/styles.css:494-518` — `hardware` mode sets `banner.className` to `'result-banner anomaly'` or `'result-banner normal'`, but `web/styles.css` only defines `.result-banner.match`, `.result-banner.mismatch`, and `.result-banner.waiting`.
   - Scenario: User switches to `hardware` mode and receives a live hardware frame; `#val-result-banner` loses its status border, background, and text color.
   - Fix: Use `result-banner mismatch` / `result-banner match` (or add `.result-banner.anomaly` and `.result-banner.normal` rules in `web/styles.css`).

## Unverified
- `node --check web/app.js` could not run (`node: command not found` in sandbox).
- Live browser rendering, SSE streaming, and hardware/Simulink frame transitions were not executed in a browser.
