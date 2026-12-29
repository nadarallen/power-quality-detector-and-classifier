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
  getContext: () => null,
});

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
    getElementById: () => null,
    querySelector: () => null,
    querySelectorAll: () => [],
    addEventListener: () => {},
    createElement: dummyEl,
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

console.log('state_check.js: all assertions passed');
