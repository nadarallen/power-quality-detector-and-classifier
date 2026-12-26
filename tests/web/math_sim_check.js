'use strict';

const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const repoRoot = path.resolve(__dirname, '..', '..');
const appPath = path.join(repoRoot, 'web', 'app.js');
const weightsPath = path.join(repoRoot, 'ml', 'models', 'model_weights.json');

const appCode = fs.readFileSync(appPath, 'utf8');
const weightsData = JSON.parse(fs.readFileSync(weightsPath, 'utf8'));

// Deterministic PRNG (Mulberry32)
function makeRng(seed) {
  let a = seed >>> 0;
  return function () {
    a |= 0;
    a = (a + 0x6d2b79f5) | 0;
    let t = Math.imul(a ^ (a >>> 15), 1 | a);
    t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}

const dummyEl = () => ({
  textContent: '',
  innerHTML: '',
  style: {},
  classList: { add() {}, remove() {}, toggle() {} },
  addEventListener() {},
  getContext: () => null,
});

const sandboxMath = Object.create(Math);
sandboxMath.random = makeRng(12345);

const context = {
  console: { log() {}, warn() {}, error() {} },
  Math: sandboxMath,
  Float32Array,
  Array,
  Number,
  Object,
  JSON,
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

// Inject real weights and ensure Math Sim mode defaults
vm.runInContext('modelWeights = ' + JSON.stringify(weightsData) + ';', context);

const CLASSES = [
  'Normal',
  'Sag',
  'Swell',
  'Interruption',
  'Harmonics',
  'Flicker',
  'Transient',
  'Notch',
];
const PHASES = ['ALL', 'L2', 'L3'];
const RUNS = 30;

const counts = {};
const normalFeatures = {};

for (const phase of PHASES) {
  counts[phase] = {};
  normalFeatures[phase] = [];
  for (const dist of CLASSES) {
    counts[phase][dist] = {};
    for (let r = 0; r < RUNS; r++) {
      vm.runInContext(
        `selectedPhase = ${JSON.stringify(phase)}; ampModifier = 1.0; noiseLevelPercent = 1.5; generateWaveform(${JSON.stringify(dist)});`,
        context
      );
      const res = vm.runInContext(
        `(() => {
          const f = extractFeaturesDSP(currentWaveform);
          const pred = runNeuralNetworkInference(f);
          return { features: f, predictedClass: pred.predicted_class };
        })()`,
        context
      );
      const pred = res.predictedClass;
      counts[phase][dist][pred] = (counts[phase][dist][pred] || 0) + 1;
      if (dist === 'Normal') {
        normalFeatures[phase].push({
          duration: res.features.duration,
          snr: res.features.snr,
          system_freq: res.features.system_freq,
        });
      }
    }
  }
}

// Edge cases: noise 0, noise 10, amplitude 0.1, amplitude 2.0
const edgeConfigs = [
  { noise: 0, amp: 1.0 },
  { noise: 10, amp: 1.0 },
  { noise: 1.5, amp: 0.1 },
  { noise: 1.5, amp: 2.0 },
];
let allFinite = true;
const nonFiniteDetails = [];

for (const cfg of edgeConfigs) {
  for (const phase of PHASES) {
    for (const dist of CLASSES) {
      vm.runInContext(
        `selectedPhase = ${JSON.stringify(phase)}; ampModifier = ${cfg.amp}; noiseLevelPercent = ${cfg.noise}; generateWaveform(${JSON.stringify(dist)});`,
        context
      );
      const f = vm.runInContext('extractFeaturesDSP(currentWaveform)', context);
      for (const [k, v] of Object.entries(f)) {
        if (!Number.isFinite(v)) {
          allFinite = false;
          nonFiniteDetails.push({ cfg, phase, dist, feature: k, value: String(v) });
        }
      }
    }
  }
}

// Pure sine frequency checks across 47, 50, 53, 60 Hz and 0, -120, +120 deg phases
const freqChecks = [];
for (const freq of [47, 50, 53, 60]) {
  for (const phaseDeg of [0, -120, 120]) {
    const phaseRad = (phaseDeg * Math.PI) / 180.0;
    const wf = new Float32Array(1000);
    for (let i = 0; i < 1000; i++) {
      wf[i] = Math.sin(2.0 * Math.PI * freq * (i / 5000.0) + phaseRad);
    }
    const f = vm.runInContext(
      `extractFeaturesDSP(new Float32Array(${JSON.stringify(Array.from(wf))}))`,
      context
    );
    freqChecks.push({ freq, phase_deg: phaseDeg, estimated: f.system_freq });
  }
}

process.stdout.write(
  JSON.stringify({
    counts,
    normal_features: normalFeatures,
    edge_cases: { all_finite: allFinite, non_finite: nonFiniteDetails },
    freq_checks: freqChecks,
  }) + '\n'
);
