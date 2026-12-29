# UI Polish Review

Verdict: PASS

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

## Second look

- **Prior Blocker (`web/app.js:824-828`) — Fixed:** `setInjectionMode` (`web/app.js:848-854`) now calls `redrawLastFrame()` (`web/app.js:1425-1428`) instead of `handleTelemetryData(lastTelemetry)`, or `showWaitingForData(...)` + `applyConnectionState(serverReachable ? 'waiting' : 'offline')`, without refreshing `lastTelemetryReceivedAt` or `serverReachable`.
- **Prior Minor (`web/index.html:14-315`) — Fixed:** `<h1 class="brand-name">` (`web/index.html:16`) and five `<h2>` section headings (`web/index.html:65, 159, 216, 265, 315`) are now present.
- **Indicators without fresh data:** `applyConnectionState` (`web/app.js:1388-1410`) overrides `simulink-stream-status`, `bus-system-status`, and `val-result-banner` to `NO LIVE DATA` / `STALE` / `OFFLINE` when `isStaleOrOffline` is true, and `status-mode-text` (`web/app.js:1374-1384`) avoids `acquiring`/`replaying` outside `live`.
- **Log row count:** `logExperimentEvent` (`web/app.js:663`) trims old rows, whereas `renderTelemetry` (`web/app.js:1726-1735`) appends via `addLogRow` without a visible cap in `renderTelemetry`.
- **Text contrast:** Normal (`#e1e7ec` on `#181b1e` / `#1e2226`) and hover (`#fff` on `#2f3740` / `#2c333a`, `web/styles.css:361-365, 416-419`) exceed 4.5:1. However, `.btn-primary:disabled` (`#7a8694` on `#22272c`, `web/styles.css:1212-1220`) is ~4.06:1 (< 4.5:1), and `.injection-fieldset:disabled` (`opacity: 0.55`, `web/styles.css:907-909`) further lowers contrast.
- **Responsive order & controls:** Below 1200 px (`web/styles.css:1155-1169`), `.console-grid` orders Scope (`1`) -> Validation (`2`) -> Controls (`3`). Controls use plain labels.
- **Tests:** `tests/web/state_check.js` exercises `deriveConnectionState`, `applyConnectionState`, `setInjectionMode`, and `logExperimentEvent` in a `vm` stub; it does not test CSS/layout or `renderTelemetry` log capping. (`node` not in allowed commands; unverified.)

## Last look

- **Disabled control contrast — Fixed:** `.btn-primary:disabled` (`web/styles.css:1213-1221`) now uses `#a3afbb` on `#22272c` (~6.65:1), and `.injection-fieldset:disabled` (`web/styles.css:907-910`) raised `opacity` from `0.55` to `0.8` (~4.8:1 when composited over `#1e2226`), both above 4.5:1.
- **Log row limit — Fixed:** `MAX_LOG_ROWS = 200` (`web/app.js:36`) is enforced in `addLogRow` (`web/app.js:656-666`), which is called by both `logExperimentEvent` (`web/app.js:652`) and `renderTelemetry` (`web/app.js:1732`).
- **Frame freshness & ordering (`web/app.js:1270-1281, 1413-1444`):**
  - **Page opened late:** `handleTelemetryData` (`web/app.js:1436-1439`) initializes `lastTelemetryReceivedAt` to `Math.min(Date.now(), processedMs)` when `lastTelemetry` is null, so an old frame is marked `stale` rather than `live`.
  - **Mode or phase switched:** `redrawLastFrame` (`web/app.js:1427-1430`) calls `renderTelemetry(lastTelemetry)` and `applyCurrentConnectionState()` without refreshing `lastTelemetryReceivedAt` or `serverReachable`.
  - **Stream reconnected:** `isNewFrame` (`web/app.js:1413-1415`) requires `processed_at` or `frames_processed` to change, so repeated frames do not refresh `lastTelemetryReceivedAt`.
  - **Server restarted counting from 1:** `shouldAcceptTelemetry` (`web/app.js:1273-1276`) accepts any frame with `processed_at > prev.processed_at` even if `frames_processed` resets to 1 (a new frame would only be ignored if `processed_at` were absent and `frames_processed` decreased).
