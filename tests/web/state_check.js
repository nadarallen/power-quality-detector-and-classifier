'use strict';

const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const repoRoot = path.resolve(__dirname, '..', '..');
const appPath = path.join(repoRoot, 'web', 'app.js');
const appCode = fs.readFileSync(appPath, 'utf8');

const dummyEl = () => ({
  textContent: '',
  innerHTML: '',
  style: {},
  hidden: false,
  disabled: false,
  className: '',
  classList: { add() {}, remove() {}, toggle() {} },
  setAttribute() {},
  addEventListener() {},
  appendChild() {},
  append() {},
  getContext: () => null,
});

const elements = {};
const getOrCreateEl = (key) => {
  if (!elements[key]) {
    const classes = new Set();
    elements[key] = {
      textContent: '',
      innerHTML: '',
      style: {},
      hidden: false,
      disabled: false,
      className: '',
      classList: {
        add(c) { classes.add(c); },
        remove(...cs) { cs.forEach((c) => classes.delete(c)); },
        toggle(c, force) {
          if (force === undefined) {
            if (classes.has(c)) classes.delete(c); else classes.add(c);
          } else if (force) {
            classes.add(c);
          } else {
            classes.delete(c);
          }
        },
        contains(c) { return classes.has(c); },
      },
      setAttribute() {},
      addEventListener() {},
      querySelector: () => null,
      prepend() {},
      lastElementChild: { remove() {} },
      getContext: () => null,
    };
  }
  return elements[key];
};

const context = {
  console: { log() {}, warn() {}, error() {} },
  Math,
  Float32Array,
  Array,
  Number,
  Object,
  JSON,
  Date,
  document: {
    getElementById: (id) => getOrCreateEl(`#${id}`),
    querySelector: (sel) => getOrCreateEl(sel),
    querySelectorAll: () => [],
    addEventListener: () => {},
    createElement: dummyEl,
    createTextNode: (t) => ({ textContent: t }),
  },
  window: {
    addEventListener: () => {},
    location: { protocol: 'http:', host: 'localhost:8500' },
  },
  fetch: async () => ({ ok: false, json: async () => ({}) }),
  setInterval: () => 0,
  clearInterval: () => {},
  setTimeout: () => 0,
  clearTimeout: () => {},
  requestAnimationFrame: () => 0,
};
context.globalThis = context;

vm.createContext(context);
vm.runInContext(appCode, context, { filename: 'web/app.js' });

const derive = context.deriveConnectionState;
assert.equal(typeof derive, 'function', 'deriveConnectionState must be defined');

// 1. waiting: server reachable, no frame yet
assert.equal(
  derive({ serverReachable: true, hasFrame: false, lastFrameAt: 0, now: 10000 }),
  'waiting'
);

// 2. live: server reachable, frame within 2 s
assert.equal(
  derive({ serverReachable: true, hasFrame: true, lastFrameAt: 9000, now: 10000 }),
  'live'
);

// 3. stale: server reachable, no new frame for > 2 s
assert.equal(
  derive({ serverReachable: true, hasFrame: true, lastFrameAt: 7000, now: 10000 }),
  'stale'
);

// 4. offline: server not reachable
assert.equal(
  derive({ serverReachable: false, hasFrame: true, lastFrameAt: 9500, now: 10000 }),
  'offline'
);

// 5. recovery: server reachable again with fresh frame
assert.equal(
  derive({ serverReachable: true, hasFrame: true, lastFrameAt: 10500, now: 11000 }),
  'live'
);

// 6. replay wording
const modeText = context.getTelemetryModeText({
  source_type: 'simulink',
  device_id: 'REPLAY_IEEE9BUS',
  hardware_state: 'CONNECTED',
});
assert.ok(modeText.includes('REPLAYING RECORDED SIMULINK WAVEFORMS'));

// 7. Item 1: Outside live, mode lamp must not say acquiring or replaying
context.applyConnectionState('offline');
const offlineModeText = elements['#status-mode-text'].textContent;
assert.ok(!/acquiring|replaying/i.test(offlineModeText), `Expected no acquiring/replaying when offline, got: ${offlineModeText}`);

// 8. Item 2: Offline/stale dims prediction & shows last frame tag
assert.ok(elements['.validation-panel'].classList.contains('is-stale-data'), 'Expected .validation-panel to have is-stale-data when offline');
assert.equal(elements['#val-last-frame-tag'].hidden, false, 'Expected #val-last-frame-tag to be visible when offline');

// 9. Item 4: Waiting prediction box has waiting class (not green)
context.showWaitingForData('SIMULINK');
assert.ok(elements['#val-predicted-name'].classList.contains('waiting'), 'Expected #val-predicted-name to have waiting class');

// 10. Item 6: Log count matches rows and enables export button
vm.runInContext(
  "currentPrediction = { predicted_class: 'Sag', confidence: 0.92 }; currentFeatures = { rms_voltage: 0.78, thd: 1.5 };",
  context
);
context.logExperimentEvent();
assert.equal(elements['#log-count'].textContent, '1 window');
assert.equal(elements['#btn-export-csv'].disabled, false);

// 11. Coming back to recorded data shows its own last frame, and old data is not called live
vm.runInContext(`
  setInjectionMode('simulation', false);
  lastTelemetry = {
    source_type: 'simulink', device_id: 'REPLAY_IEEE9BUS', frames_processed: 5,
    waveforms: { L1: [0, 1], L2: [0, 1], L3: [0, 1] },
    phases: Object.fromEntries(['L1', 'L2', 'L3'].map((p) => [p, { classification: 'Swell', confidence: 0.9 }])),
  };
  lastTelemetryReceivedAt = Date.now() - 60000;
  serverReachable = true;
  setInjectionMode('simulink', false);
`, context);
assert.equal(elements['#val-predicted-name'].textContent, 'SWELL');
assert.equal(elements['#val-last-frame-tag'].hidden, false);
assert.equal(elements['#val-result-banner'].textContent, 'NO LIVE DATA');
assert.equal(vm.runInContext('experimentLog[0].mode + experimentLog[0].predicted', context), 'SIMULINKSwell');
assert.equal(elements['#log-count'].textContent, `${vm.runInContext('experimentLog.length', context)} windows`);
assert.ok(vm.runInContext('Date.now() - lastTelemetryReceivedAt', context) >= 60000);

// 12. The server repeats its last frame while the stream is stopped: that is not live data
vm.runInContext(`
  lastTelemetryReceivedAt = Date.now() - 5000;
  handleTelemetryData({ ...lastTelemetry });
`, context);
assert.equal(elements['#val-result-banner'].textContent, 'NO LIVE DATA');
assert.equal(elements['#bus-system-status'].textContent, 'STALE');
vm.runInContext('handleTelemetryData({ ...lastTelemetry, frames_processed: 6 });', context);
assert.equal(elements['#val-result-banner'].textContent, 'GRID CHECK: NORMAL');

// 13. A page opened after the stream stopped does not call the old frame live
vm.runInContext(`
  const old = { ...lastTelemetry, processed_at: Date.now() / 1000 - 30 };
  lastTelemetry = null;
  handleTelemetryData(old);
`, context);
assert.equal(elements['#val-result-banner'].textContent, 'NO LIVE DATA');

// 14. The log keeps at most 200 rows, and the count matches
vm.runInContext(`
  for (let i = 100; i < 350; i++) handleTelemetryData({ ...lastTelemetry, processed_at: undefined, frames_processed: i });
`, context);
assert.equal(vm.runInContext('experimentLog.length', context), 200);
assert.equal(elements['#log-count'].textContent, '200 windows');

// 15. The 60 Hz warning of a server frame does not stay on in the 50 Hz simulator
vm.runInContext(`
  handleTelemetryData({ ...lastTelemetry, frames_processed: 999, domain_status: 'MODEL_DOMAIN_MISMATCH',
    phases: Object.fromEntries(['L1', 'L2', 'L3'].map((p) => [p, { classification: 'Swell', confidence: 0.9, domain_status: 'MODEL_DOMAIN_MISMATCH' }])) });
`, context);
assert.equal(elements['#val-domain-tag'].hidden, false);
assert.ok(elements['#val-predicted-name'].classList.contains('unreliable'));
vm.runInContext("setInjectionMode('simulation');", context);
assert.equal(elements['#val-domain-tag'].hidden, true);
assert.ok(!elements['#val-predicted-name'].classList.contains('unreliable'));

console.log('state_check.js: all assertions passed');
