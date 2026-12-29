# UI Polish Review

Verdict: FAIL

## Findings

### Blocker

- **web/app.js:824-828** — Switching back to `simulink` or `hardware` mode calls `handleTelemetryData(lastTelemetry)`, which sets `lastTelemetryReceivedAt = Date.now()`, `serverReachable = true`, and `applyConnectionState('live')` (`web/app.js:1353-1384`), even when `lastTelemetry` is stale or the server is offline.
  - **What should happen:** Re-entering `simulink` or `hardware` must evaluate `deriveConnectionState({ serverReachable, hasFrame: Boolean(lastTelemetry && hasServerFrames(lastTelemetry)), lastFrameAt: lastTelemetryReceivedAt, now: Date.now() })` without refreshing `lastTelemetryReceivedAt` or `serverReachable`.
  - **Smallest fix:** In `setInjectionMode`, call `applyConnectionState(deriveConnectionState(...))` instead of `handleTelemetryData(lastTelemetry)`, or only render the cached frame when `deriveConnectionState(...) === 'live'`.

### Minor

- **web/index.html:14-315** — The page has no semantic heading elements (`<h1>`–`<h6>`); the brand title (`web/index.html:15`) and all five section titles (`web/index.html:66, 159, 217, 257, 307`) use `<div>` and `<span>`, so screen-reader heading navigation finds no landmarks.
  - **What should happen:** Use `<h1>` for the brand title and `<h2>` for the five panel/section titles.
  - **Smallest fix:** Replace `<span class="brand-name">` with `<h1 class="brand-name">` and each `.panel-title` / `.features-heading` / `.terminal-title` wrapper with `<h2>` styled to match.

## Verified

- `innerHTML` usage (`web/app.js:132, 137, 1391`): only static `CLASSES` and a static model string; telemetry log entries use `textContent`.
- Timers and streams (`web/app.js:1737-1826`): single `EventSource` closed before reconnect, backoff capped at 10 s, HTTP poll skipped while SSE is connected.
- Accessibility & responsive CSS (`web/styles.css:70, 83-90, 1187`): `focus-visible` outlines, `prefers-reduced-motion: reduce`, `44px` phone touch targets, and `overflow-x: hidden` are present.

## Unverified

- `tests/web/state_check.js` and `tests/web/math_sim_check.js` (`node` is not in the allowed command list).
- Live browser rendering, keyboard tab order, and computed contrast ratios at 360, 768, and 1440 px.
