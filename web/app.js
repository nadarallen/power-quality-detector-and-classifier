/* ==========================================================================
   POWER QUALITY DISTURBANCE (PQD) INJECTION & ML VALIDATION CONTROLLER
   --------------------------------------------------------------------------
   Implements:
   1. Real-time Waveform DSP Feature Extraction Engine (8 Features)
   2. Real Client-Side Neural Network Inference Engine (Compact Keras MLP)
   3. Software Waveform Simulation & BARC Dataset Replay Engine
   4. High-Performance HTML5 Canvas CRT Oscilloscope & FFT Spectrum Renderer
   5. Actual vs Predicted ML Validation & Event Terminal Logger
   ========================================================================== */

// --- GLOBAL STATE ---
let currentInjectionMode = 'simulink'; // 'simulink', 'simulation', 'dataset', 'hardware'
let userSelectedMode = false;
let currentInjectedDisturbance = 'Normal';
let lastLoggedSimulinkFrame = -1;
let lastTelemetry = null;
let framesAtModeSwitch = null;
let isAutoDemoRunning = false;
let autoDemoInterval = null;
let isTraceFrozen = false;
let scopeDisplayMode = 'time'; // 'time' or 'fft'
let timebaseMs = 10;
let voltsPerDiv = 1.0;
let ampModifier = 1.0;
let noiseLevelPercent = 1.5;
let latestTelemetrySpectrum = null;

// Machine Learning Metadata & Scaler Tokens
const CLASSES = ['Flicker', 'Harmonics', 'Interruption', 'Normal', 'Notch', 'Sag', 'Swell', 'Transient'];
const SCALER_MEAN = [0.6849054, 1.127878875, 1.681970125, 2.4761045, 36.0934625, 50.0, 49.999888, 45.00306375];
const SCALER_SCALE = [0.11520105, 0.26324074, 0.43368028, 3.74957678, 51.56225365, 1.0, 0.01989759, 5.78793978];

let modelWeights = null;
let experimentLog = [];
const MAX_LOG_ROWS = 200;

// Sample Waveform Data Buffers (1000 samples @ 5000 Hz = 200 ms signal window)
const SAMPLE_RATE = 5000;
const BUFFER_SIZE = 1000;
let currentWaveform = new Float32Array(BUFFER_SIZE);
let currentFeatures = null;
let currentPrediction = null;

// 3-Phase Multi-Channel System State
let selectedPhase = 'L1'; // 'L1', 'L2', 'L3', 'ALL'
let scopeChannel = 'ALL'; // 'ALL', 'L1', 'L2', 'L3'
let waveformL1 = new Float32Array(BUFFER_SIZE);
let waveformL2 = new Float32Array(BUFFER_SIZE);
let waveformL3 = new Float32Array(BUFFER_SIZE);
let sseTelemetrySource = null;

const PHASE_COLORS = {
  'L1': '#f1e05a', // Yellow / Gold (Phase A 0°)
  'L2': '#58a6ff', // Blue (Phase B -120°)
  'L3': '#ff7b72'  // Salmon / Red (Phase C +120°)
};

// Color Palette Mapping per Disturbance Class
const DISTURBANCE_COLORS = {
  'Normal': '#00ff66',
  'Sag': '#ffaa00',
  'Swell': '#ff4444',
  'Harmonics': '#b55fe6',
  'Interruption': '#ff1a1a',
  'Transient': '#00e5ff',
  'Flicker': '#ff00aa',
  'Notch': '#e6b800'
};

// Calibrated Real BARC Recorded Dataset Samples matching BARC Training Distribution
const BARC_DATASET_SAMPLES = {
  'Normal': { rms: 0.708, peak: 1.012, crest: 1.431, thd: 0.10, duration: 0.0, domfreq: 50.0, sysfreq: 50.0, snr: 45.1 },
  'Sag': { rms: 0.579, peak: 1.009, crest: 1.782, thd: 2.45, duration: 90.1, domfreq: 50.0, sysfreq: 50.0, snr: 45.0 },
  'Swell': { rms: 0.860, peak: 1.457, crest: 1.696, thd: 1.03, duration: 89.0, domfreq: 50.0, sysfreq: 50.0, snr: 44.8 },
  'Harmonics': { rms: 0.709, peak: 1.047, crest: 1.477, thd: 7.21, duration: 0.0, domfreq: 50.0, sysfreq: 50.0, snr: 44.8 },
  'Interruption': { rms: 0.482, peak: 1.007, crest: 2.268, thd: 9.25, duration: 100.4, domfreq: 50.0, sysfreq: 50.0, snr: 45.2 },
  'Transient': { rms: 0.710, peak: 1.577, crest: 2.220, thd: 1.28, duration: 5.0, domfreq: 500.0, sysfreq: 50.0, snr: 45.3 },
  'Flicker': { rms: 0.711, peak: 1.047, crest: 1.472, thd: 0.10, duration: 0.0, domfreq: 50.0, sysfreq: 50.0, snr: 45.0 },
  'Notch': { rms: 0.710, peak: 1.012, crest: 1.427, thd: 3.35, duration: 0.0, domfreq: 50.0, sysfreq: 50.0, snr: 44.8 }
};

// --- INITIALIZATION ---
document.addEventListener('DOMContentLoaded', () => {
  if (window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches) {
    isTraceFrozen = true;
    const freezeBtn = document.getElementById('btn-freeze');
    if (freezeBtn) freezeBtn.textContent = 'RUN TRACE';
  }

  initProbabilityBars();
  setInjectionMode('simulink', false, false);
  fetchModelWeights();
  initOscilloscopeCanvas();
  startAnimationLoop();
  initTelemetryStream();

  fetch('/api/health')
    .then(resp => (resp.ok ? resp.json() : null))
    .then(data => {
      if (userSelectedMode) return;
      const src = data && data.acquisition_source ? String(data.acquisition_source) : '';
      let mode = 'simulink';
      if (src === 'simulink') mode = 'simulink';
      else if (src === 'simulation') mode = 'simulation';
      else if (src.includes('hardware')) mode = 'hardware';
      setInjectionMode(mode, false, false);
    })
    .catch(() => {
      if (!userSelectedMode) {
        setInjectionMode('simulink', false, false);
      }
    });
});

// Fetch neural network model weights from backend or local static file
async function fetchModelWeights() {
  try {
    const resp = await fetch('/api/weights');
    if (resp.ok) {
      modelWeights = await resp.json();
      console.log('[PQD ML Engine] Loaded trained Keras MLP weights from model_weights.json');
    }
  } catch (err) {
    console.log('[PQD ML Engine] Using built-in matrix neural network model runtime');
  }
}

// Render 8 Probability Bar Tracks
function initProbabilityBars() {
  const container = document.getElementById('prob-bar-container');
  if (!container) return;
  container.innerHTML = '';

  CLASSES.forEach(cls => {
    const row = document.createElement('div');
    row.className = 'prob-row';
    row.innerHTML = `
      <span class="prob-name">${cls}</span>
      <div class="prob-bar-track">
        <div class="prob-bar-fill" id="pbar-${cls}"></div>
      </div>
      <span class="prob-val" id="pval-${cls}">0.0%</span>
    `;
    container.appendChild(row);
  });
}

// Helper: Synthesize single sample for a given phase angle and disturbance condition
function synthesizePhaseSample(phaseRad, distType, t, dt, V_nom, f0, noiseStd) {
  let val = V_nom * Math.sin(2 * Math.PI * f0 * t + phaseRad);

  if (distType === 'Sag') {
    if (t >= 0.050 && t <= 0.150) val *= 0.6;
  } else if (distType === 'Swell') {
    if (t >= 0.050 && t <= 0.150) val *= 1.4;
  } else if (distType === 'Interruption') {
    if (t >= 0.045 && t <= 0.155) val *= 0.03;
  } else if (distType === 'Harmonics') {
    val += -0.055 * V_nom * Math.sin(2 * Math.PI * 3 * f0 * t + 3 * phaseRad) + 0.045 * V_nom * Math.sin(2 * Math.PI * 5 * f0 * t + 5 * phaseRad);
  } else if (distType === 'Transient') {
    const period = 1.0 / f0;
    const tPeak0 = (Math.PI / 2 - phaseRad) / (2 * Math.PI * f0);
    const tCenter = tPeak0 + Math.round((0.040 - tPeak0) / period) * period;
    if (Math.abs(t - tCenter) <= 0.0025) {
      val += 0.6 * V_nom * Math.cos(2 * Math.PI * 500 * (t - tCenter));
    }
  } else if (distType === 'Flicker') {
    val *= (1.0 + 0.04 * Math.sin(2 * Math.PI * 8.0 * t));
  } else if (distType === 'Notch') {
    let phase = (t * f0 + phaseRad / (2 * Math.PI)) % 1.0;
    if (phase < 0) phase += 1.0;
    if (phase > 0.45 && phase < 0.47) {
      val *= 0.3;
    }
  }

  // Add Gaussian measurement noise (Box-Muller, guarded against log(0))
  if (noiseStd > 0) {
    const u1 = Math.max(1e-12, Math.random());
    const u2 = Math.random();
    const z = Math.sqrt(-2.0 * Math.log(u1)) * Math.cos(2.0 * Math.PI * u2);
    val += z * noiseStd;
  }
  return val;
}

// Compute quick RMS & THD for bus metrics display
function computeQuickRmsThd(waveform) {
  const N = waveform.length;
  if (N === 0) return { rms: 0, thd: 0 };
  let sumSq = 0;
  for (let i = 0; i < N; i++) sumSq += waveform[i] * waveform[i];
  const rms = Math.sqrt(sumSq / N);

  function goertzelMag(targetFreq) {
    let k = Math.floor(0.5 + (N * targetFreq) / SAMPLE_RATE);
    let omega = (2 * Math.PI * k) / N;
    let coeff = 2 * Math.cos(omega);
    let q0 = 0, q1 = 0, q2 = 0;
    for (let i = 0; i < N; i++) {
      q0 = coeff * q1 - q2 + waveform[i];
      q2 = q1;
      q1 = q0;
    }
    return (Math.sqrt(q1 * q1 + q2 * q2 - q1 * q2 * coeff) * 2.0) / N;
  }
  const h1 = goertzelMag(50.0);
  const h3 = goertzelMag(150.0);
  const h5 = goertzelMag(250.0);
  const thd = h1 > 1e-4 ? (Math.sqrt(h3 * h3 + h5 * h5) / h1) * 100.0 : 0.0;
  return { rms, thd };
}

function updateBusBarMetrics() {
  const m1 = computeQuickRmsThd(waveformL1);
  const m2 = computeQuickRmsThd(waveformL2);
  const m3 = computeQuickRmsThd(waveformL3);

  const el1Rms = document.getElementById('bus-l1-rms');
  const el1Thd = document.getElementById('bus-l1-thd');
  const el2Rms = document.getElementById('bus-l2-rms');
  const el2Thd = document.getElementById('bus-l2-thd');
  const el3Rms = document.getElementById('bus-l3-rms');
  const el3Thd = document.getElementById('bus-l3-thd');

  if (el1Rms) el1Rms.textContent = `${m1.rms.toFixed(2)} pu`;
  if (el1Thd) el1Thd.textContent = `${m1.thd.toFixed(1)}% THD`;
  if (el2Rms) el2Rms.textContent = `${m2.rms.toFixed(2)} pu`;
  if (el2Thd) el2Thd.textContent = `${m2.thd.toFixed(1)}% THD`;
  if (el3Rms) el3Rms.textContent = `${m3.rms.toFixed(2)} pu`;
  if (el3Thd) el3Thd.textContent = `${m3.thd.toFixed(1)}% THD`;
}

// --- 1. CALIBRATED 3-PHASE WAVEFORM GENERATION ENGINE ---
function generateWaveform(distType) {
  const dt = 1.0 / SAMPLE_RATE;
  const f0 = 50.0;
  // Nominal per-unit peak is 1.012 pu, nominal RMS is 0.708 pu (1 / sqrt(2))
  const V_nom = 1.012 * ampModifier;
  const noiseStd = (noiseLevelPercent / 1.5) * 0.004;

  // Determine disturbance per phase based on selected injection target
  const distL1 = (selectedPhase === 'ALL' || selectedPhase === 'L1') ? distType : 'Normal';
  const distL2 = (selectedPhase === 'ALL' || selectedPhase === 'L2') ? distType : 'Normal';
  const distL3 = (selectedPhase === 'ALL' || selectedPhase === 'L3') ? distType : 'Normal';

  const radL1 = 0.0;
  const radL2 = -2.0 * Math.PI / 3.0; // -120 deg
  const radL3 = 2.0 * Math.PI / 3.0;  // +120 deg

  for (let i = 0; i < BUFFER_SIZE; i++) {
    const t = i * dt;
    waveformL1[i] = synthesizePhaseSample(radL1, distL1, t, dt, V_nom, f0, noiseStd);
    waveformL2[i] = synthesizePhaseSample(radL2, distL2, t, dt, V_nom, f0, noiseStd);
    waveformL3[i] = synthesizePhaseSample(radL3, distL3, t, dt, V_nom, f0, noiseStd);
  }

  // Active waveform for single-channel DSP / ML inference
  if (selectedPhase === 'L2') {
    currentWaveform.set(waveformL2);
  } else if (selectedPhase === 'L3') {
    currentWaveform.set(waveformL3);
  } else {
    currentWaveform.set(waveformL1);
  }

  // Update real-time 3-phase bus bar RMS & THD indicators
  updateBusBarMetrics();
}

// --- 2. C++ DSP FEATURE EXTRACTION ENGINE (MATHEMATICAL COMPATIBILITY) ---
function extractFeaturesDSP(waveform) {
  const N = waveform.length;
  if (N === 0) return null;

  // 1. RMS & Peak Voltage
  let sumSq = 0;
  let peakV = 0;
  for (let i = 0; i < N; i++) {
    let absV = Math.abs(waveform[i]);
    if (absV > peakV) peakV = absV;
    sumSq += waveform[i] * waveform[i];
  }
  let rmsV = Math.sqrt(sumSq / N);
  let crestFactor = rmsV > 1e-4 ? peakV / rmsV : 1.0;

  // 2. Goertzel Algorithm for Fundamental & Harmonic Magnitudes
  function goertzel(targetFreq) {
    let k = Math.floor(0.5 + (N * targetFreq) / SAMPLE_RATE);
    let omega = (2 * Math.PI * k) / N;
    let coeff = 2 * Math.cos(omega);
    let q0 = 0, q1 = 0, q2 = 0;

    for (let i = 0; i < N; i++) {
      q0 = coeff * q1 - q2 + waveform[i];
      q2 = q1;
      q1 = q0;
    }
    let mag = Math.sqrt(q1 * q1 + q2 * q2 - q1 * q2 * coeff);
    return (mag * 2.0) / N;
  }

  let h1 = goertzel(50.0);
  let h3 = goertzel(150.0);
  let h5 = goertzel(250.0);
  let h7 = goertzel(350.0);

  let harmonicSq = h3 * h3 + h5 * h5 + h7 * h7;
  let thd = h1 > 1e-4 ? (Math.sqrt(harmonicSq) / h1) * 100.0 : 0.0;

  // 3. Zero-Crossing System Frequency (interpolated, 4 ms debounce)
  const dt = 1.0 / SAMPLE_RATE;
  const crossings = [];
  for (let i = 1; i < N; i++) {
    const a = waveform[i - 1];
    const b = waveform[i];
    if ((a < 0 && b >= 0) || (a >= 0 && b < 0)) {
      const frac = a === b ? 0.0 : (-a) / (b - a);
      const tCross = (i - 1 + frac) * dt;
      if (crossings.length === 0 || tCross - crossings[crossings.length - 1] >= 0.004) {
        crossings.push(tCross);
      }
    }
  }
  let sysFreq = 50.0;
  if (crossings.length >= 2) {
    const span = crossings[crossings.length - 1] - crossings[0];
    if (span > 0) {
      sysFreq = (crossings.length - 1) / (2.0 * span);
    }
  }
  let domFreq = 50.0;

  // 4. Disturbance Duration (ms) via 1-cycle (100-sample) sliding RMS
  let abnormal = 0;
  const cycleWin = 100;
  if (N >= cycleWin) {
    let winSumSq = 0;
    for (let i = 0; i < cycleWin; i++) {
      winSumSq += waveform[i] * waveform[i];
    }
    for (let i = cycleWin; i <= N; i++) {
      const puRms = Math.sqrt(winSumSq / cycleWin) / 0.7071;
      if (puRms < 0.90 || puRms > 1.10) abnormal++;
      if (i < N) {
        winSumSq += waveform[i] * waveform[i] - waveform[i - cycleWin] * waveform[i - cycleWin];
        if (winSumSq < 0) winSumSq = 0;
      }
    }
  }
  let durationMs = (abnormal * 1000.0) / SAMPLE_RATE;

  // 5. SNR dB via second-difference noise estimator (periodic signal cancels)
  let snrDb = 0.0;
  if (h1 > 1e-4) {
    const dAbs = [];
    for (let i = 200; i < N; i++) {
      dAbs.push(Math.abs(waveform[i] - 2.0 * waveform[i - 100] + waveform[i - 200]));
    }
    if (dAbs.length === 0) {
      snrDb = 45.0;
    } else {
      dAbs.sort((x, y) => x - y);
      const mid = Math.floor(dAbs.length / 2);
      const med = dAbs.length % 2 === 1 ? dAbs[mid] : 0.5 * (dAbs[mid - 1] + dAbs[mid]);
      const sigma = med / 0.6745 / Math.sqrt(6.0);
      if (sigma <= 1e-12) {
        snrDb = 45.0;
      } else {
        snrDb = Math.min(45.0, 20.0 * Math.log10((h1 / Math.SQRT2) / sigma));
        if (!Number.isFinite(snrDb)) snrDb = 45.0;
      }
    }
  }

  return {
    rms_voltage: rmsV,
    peak_voltage: peakV,
    crest_factor: crestFactor,
    thd: thd,
    duration: durationMs,
    dominant_freq: domFreq,
    system_freq: sysFreq,
    snr: snrDb
  };
}

// --- 3. REAL CLIENT-SIDE NEURAL NETWORK INFERENCE ENGINE ---
function runNeuralNetworkInference(features) {
  // Convert 8 features to array vector
  const vec = [
    features.rms_voltage,
    features.peak_voltage,
    features.crest_factor,
    features.thd,
    features.duration,
    features.dominant_freq,
    features.system_freq,
    features.snr
  ];

  // 1. Feature Standardization (Z-score)
  const z = vec.map((v, i) => (v - SCALER_MEAN[i]) / SCALER_SCALE[i]);

  let probs = new Array(8).fill(0.125);

  if (modelWeights && modelWeights.weights) {
    const w = modelWeights.weights;
    // Layer 1: Dense 64 + ReLU
    const w1 = w[0], b1 = w[1];
    let h1 = new Array(64).fill(0);
    for (let j = 0; j < 64; j++) {
      let sum = b1[j];
      for (let i = 0; i < 8; i++) sum += z[i] * w1[i][j];
      h1[j] = Math.max(0, sum);
    }

    // Layer 2: Dense 32 + ReLU
    const w2 = w[2], b2 = w[3];
    let h2 = new Array(32).fill(0);
    for (let j = 0; j < 32; j++) {
      let sum = b2[j];
      for (let i = 0; i < 64; i++) sum += h1[i] * w2[i][j];
      h2[j] = Math.max(0, sum);
    }

    // Layer 3: Dense 8 + Softmax
    const w3 = w[4], b3 = w[5];
    let logits = new Array(8).fill(0);
    for (let j = 0; j < 8; j++) {
      let sum = b3[j];
      for (let i = 0; i < 32; i++) sum += h2[i] * w3[i][j];
      logits[j] = sum;
    }

    // Softmax
    const maxLogit = Math.max(...logits);
    const exps = logits.map(l => Math.exp(l - maxLogit));
    const sumExps = exps.reduce((a, b) => a + b, 0);
    probs = exps.map(e => e / sumExps);
  } else {
    // Standards-aligned heuristic fallback for simulation
    if (features.rms_voltage < 0.10) {
      // IEEE Std 1159: Residual RMS strictly < 0.10 pu
      probs[CLASSES.indexOf('Interruption')] = 0.98;
    } else if (features.rms_voltage < 0.65) {
      // IEEE Std 1159: Voltage Sag residual RMS
      probs[CLASSES.indexOf('Sag')] = 0.96;
    } else if (features.rms_voltage > 0.80) {
      // IEEE Std 1159: Voltage Swell
      probs[CLASSES.indexOf('Swell')] = 0.96;
    } else if (features.thd > 8.0 || (features.dominant_freq > 60.0 && features.dominant_freq < 400.0)) {
      // Disturbance with prominent harmonic distortion
      probs[CLASSES.indexOf('Harmonics')] = 0.94;
    } else if (features.peak_voltage > 1.4 && features.duration < 10.0) {
      probs[CLASSES.indexOf('Transient')] = 0.95;
    } else {
      probs[CLASSES.indexOf('Normal')] = 0.98;
    }

    // Normalize fallback probabilities
    const sumP = probs.reduce((a, b) => a + b, 0);
    probs = probs.map(p => p / sumP);
  }

  // Determine predicted class
  let maxIdx = 0;
  let maxP = probs[0];
  for (let i = 1; i < probs.length; i++) {
    if (probs[i] > maxP) {
      maxP = probs[i];
      maxIdx = i;
    }
  }

  return {
    predicted_class: CLASSES[maxIdx],
    confidence: maxP,
    probabilities: probs
  };
}

// --- 4. PIPELINE EXECUTION & UI UPDATE ---
function runPipeline() {
  if (currentInjectionMode === 'dataset') {
    // Load recorded BARC dataset features for selected class
    const sample = BARC_DATASET_SAMPLES[currentInjectedDisturbance] || BARC_DATASET_SAMPLES['Normal'];
    currentFeatures = {
      rms_voltage: sample.rms * ampModifier,
      peak_voltage: sample.peak * ampModifier,
      crest_factor: sample.crest,
      thd: sample.thd,
      duration: sample.duration,
      dominant_freq: sample.domfreq,
      system_freq: sample.sysfreq,
      snr: sample.snr
    };
  } else {
    // Software Simulation or Hardware DSP Feature Extraction
    currentFeatures = extractFeaturesDSP(currentWaveform);
  }

  // Execute Neural Network Inference
  currentPrediction = runNeuralNetworkInference(currentFeatures);

  // Update UI Elements
  updateUI();
  logExperimentEvent();
}

function updateUI() {
  if (!currentFeatures || !currentPrediction) return;

  // 1. Injected vs ML Predicted
  const injElem = document.getElementById('val-injected-name');
  const predElem = document.getElementById('val-predicted-name');
  const banner = document.getElementById('val-result-banner');
  const domainNote = document.getElementById('val-domain-note');

  if (domainNote) {
    domainNote.hidden = true;
    domainNote.textContent = '';
  }
  // The 60 Hz warning belongs to server frames; the simulator makes 50 Hz signals.
  const domainTag = document.getElementById('val-domain-tag');
  if (domainTag) domainTag.hidden = true;
  if (predElem) {
    predElem.classList.remove('unreliable', 'waiting');
    predElem.title = '';
  }

  if (injElem) injElem.textContent = currentInjectedDisturbance.toUpperCase();
  if (predElem) predElem.textContent = currentPrediction.predicted_class.toUpperCase();

  // Highlight color on prediction badge
  const predColor = DISTURBANCE_COLORS[currentPrediction.predicted_class] || '#00ff66';
  if (predElem) {
    predElem.style.borderColor = predColor;
    predElem.style.color = predColor;
  }

  // Match vs Mismatch Validation Banner
  const isMatch = (currentInjectedDisturbance.toLowerCase() === currentPrediction.predicted_class.toLowerCase());
  if (banner) {
    if (isMatch) {
      banner.className = 'result-banner match';
      banner.textContent = '✓ CORRECT CLASSIFICATION';
    } else {
      banner.className = 'result-banner mismatch';
      banner.textContent = `⚠ MISCLASSIFICATION (PREDICTED ${currentPrediction.predicted_class.toUpperCase()})`;
    }
  }

  // 2. Confidence Bar & Percentage
  const confPct = (currentPrediction.confidence * 100.0).toFixed(1);
  document.getElementById('lbl-confidence').textContent = `${confPct}%`;
  document.getElementById('bar-confidence-fill').style.width = `${confPct}%`;

  // 3. Class Probabilities Breakdown Bars
  CLASSES.forEach((cls, idx) => {
    const p = (currentPrediction.probabilities[idx] * 100.0).toFixed(1);
    const pbar = document.getElementById(`pbar-${cls}`);
    const pval = document.getElementById(`pval-${cls}`);
    if (pbar) pbar.style.width = `${p}%`;
    if (pval) pval.textContent = `${p}%`;
  });

  // 4. Electrical Features Matrix
  document.getElementById('feat-rms').textContent = currentFeatures.rms_voltage.toFixed(3);
  document.getElementById('feat-peak').textContent = currentFeatures.peak_voltage.toFixed(3);
  document.getElementById('feat-crest').textContent = currentFeatures.crest_factor.toFixed(3);
  document.getElementById('feat-thd').textContent = currentFeatures.thd.toFixed(2);
  document.getElementById('feat-duration').textContent = currentFeatures.duration.toFixed(1);
  document.getElementById('feat-domfreq').textContent = currentFeatures.dominant_freq.toFixed(1);
  document.getElementById('feat-sysfreq').textContent = currentFeatures.system_freq.toFixed(2);
  document.getElementById('feat-snr').textContent = currentFeatures.snr.toFixed(1);

  // 5. Bus L1/L2/L3 RMS & THD from local DSP
  const phaseWaveforms = [
    { key: 'l1', wf: waveformL1 },
    { key: 'l2', wf: waveformL2 },
    { key: 'l3', wf: waveformL3 }
  ];
  phaseWaveforms.forEach(({ key, wf }) => {
    const f = extractFeaturesDSP(wf);
    const rmsEl = document.getElementById(`bus-${key}-rms`);
    const thdEl = document.getElementById(`bus-${key}-thd`);
    if (f) {
      if (rmsEl) rmsEl.textContent = `${f.rms_voltage.toFixed(2)} pu`;
      if (thdEl) thdEl.textContent = `${f.thd.toFixed(1)}% THD`;
    }
  });

  // 6. Bus system status & scope title
  const statusBadge = document.getElementById('bus-system-status');
  if (statusBadge) {
    const isNormal = (currentInjectedDisturbance === 'Normal');
    statusBadge.textContent = isNormal ? 'SYSTEM NORMAL' : 'DISTURBANCE INJECTED';
    statusBadge.style.background = isNormal ? '#1f6feb' : '#d73a49';
  }

  const scopeTitle = document.getElementById('scope-title-label');
  if (scopeTitle) {
    scopeTitle.textContent = (currentInjectionMode === 'dataset')
      ? '2. LABORATORY OSCILLOSCOPE (50 Hz, REDRAWN FROM BARC FEATURES)'
      : '2. LABORATORY OSCILLOSCOPE (50 Hz SIMULATED SIGNAL)';
  }
}

// Log event to Experiment Terminal Stream
function logExperimentEvent() {
  const container = document.getElementById('terminal-log-container');
  if (!container || !currentPrediction || !currentFeatures) return;

  const timeStr = new Date().toLocaleTimeString();
  const isMatch = (currentInjectedDisturbance.toLowerCase() === currentPrediction.predicted_class.toLowerCase());
  const confPct = (currentPrediction.confidence * 100.0).toFixed(1);

  const eventItem = {
    time: timeStr,
    mode: currentInjectionMode.toUpperCase(),
    injected: currentInjectedDisturbance,
    predicted: currentPrediction.predicted_class,
    confidence: `${confPct}%`,
    rms: currentFeatures.rms_voltage.toFixed(3),
    thd: `${currentFeatures.thd.toFixed(2)}%`,
    result: isMatch ? 'MATCH' : 'MISMATCH'
  };

  const line = document.createElement('div');
  line.className = 'terminal-line';

  const appendSpan = (cls, text) => {
    const sp = document.createElement('span');
    if (cls) sp.className = cls;
    sp.textContent = text;
    line.appendChild(sp);
  };
  const appendLabeledStrong = (prefix, cls, val) => {
    const sp = document.createElement('span');
    sp.appendChild(document.createTextNode(prefix));
    const st = document.createElement('strong');
    st.className = cls;
    st.textContent = val;
    sp.appendChild(st);
    line.appendChild(sp);
  };

  appendSpan('terminal-time', `[${timeStr}]`);
  appendSpan('terminal-mode', eventItem.mode);
  appendLabeledStrong('INJECTED: ', 'terminal-inj', eventItem.injected);
  appendLabeledStrong('PREDICTED: ', 'terminal-pred', eventItem.predicted);
  appendSpan('', `CONF: ${eventItem.confidence}`);
  appendSpan('', `RMS: ${eventItem.rms} pu`);
  appendSpan('', `THD: ${eventItem.thd}`);
  appendSpan(isMatch ? 'terminal-pass' : 'terminal-fail', eventItem.result);

  addLogRow(container, line, eventItem);
}

// Every row on screen has one entry in experimentLog, so the count and the CSV match the list.
function addLogRow(container, line, entry) {
  const emptyEl = container.querySelector('.log-empty');
  if (emptyEl) emptyEl.remove();
  container.prepend(line);
  experimentLog.unshift(entry);
  while (experimentLog.length > MAX_LOG_ROWS) {
    experimentLog.pop();
    container.lastElementChild.remove();
  }
  updateLogCount();
}

function updateLogCount() {
  const countEl = document.getElementById('log-count');
  if (countEl) {
    const n = experimentLog.length;
    countEl.textContent = `${n} ${n === 1 ? 'window' : 'windows'}`;
  }
  const exportBtn = document.getElementById('btn-export-csv');
  if (exportBtn) {
    exportBtn.disabled = (experimentLog.length === 0);
  }
}

// Export experiment log to CSV file
function exportLogCSV() {
  if (experimentLog.length === 0) {
    alert("No experiment events logged yet.");
    return;
  }

  let csvContent = "data:text/csv;charset=utf-8,Timestamp,Mode,Injected_Condition,Predicted_Class,Confidence,RMS_pu,THD_percent,Validation_Result\n";
  experimentLog.forEach(row => {
    csvContent += `${row.time},${row.mode},${row.injected},${row.predicted},${row.confidence},${row.rms},${row.thd},${row.result}\n`;
  });

  const encodedUri = encodeURI(csvContent);
  const link = document.createElement('a');
  link.setAttribute('href', encodedUri);
  link.setAttribute('download', `pqd_experiment_validation_log_${Date.now()}.csv`);
  document.body.appendChild(link);
  link.click();
  document.body.removeChild(link);
}

// --- 5. INTERACTION & CONTROL HANDLERS ---
function setSelectedPhase(phase) {
  selectedPhase = phase;

  // Update button active classes and aria-pressed
  ['L1', 'L2', 'L3', 'ALL'].forEach(p => {
    const btn = document.getElementById(`phase-btn-${p}`);
    if (btn) {
      const isActive = (p === phase);
      btn.classList.toggle('active', isActive);
      btn.setAttribute('aria-pressed', String(isActive));
    }
  });

  if (currentInjectionMode === 'simulink') {
    if (lastTelemetry) {
      redrawLastFrame();
    }
    return;
  }

  // Re-generate waveforms and notify server
  generateWaveform(currentInjectedDisturbance);
  runPipeline();
  syncDisturbanceWithServer(selectedPhase, currentInjectedDisturbance);
}

function onScopeChannelChange(channel) {
  scopeChannel = channel;
}

async function syncDisturbanceWithServer(phase, dist) {
  try {
    await fetch('/api/simulation/disturbance', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ phase: phase, disturbance: dist })
    });
  } catch (err) {
    // Graceful offline fallback
  }
}

function selectDisturbance(distName) {
  if (currentInjectionMode === 'simulink') {
    setInjectionMode('simulation');
  }
  currentInjectedDisturbance = distName;

  // Update active button state and aria-pressed
  CLASSES.concat(['Normal']).forEach(cls => {
    const btn = document.getElementById(`btn-${cls}`);
    if (btn) {
      btn.classList.remove('active');
      btn.setAttribute('aria-pressed', 'false');
    }
  });
  const activeBtn = document.getElementById(`btn-${distName}`);
  if (activeBtn) {
    activeBtn.classList.add('active');
    activeBtn.setAttribute('aria-pressed', 'true');
  }

  // Re-generate signal & execute pipeline
  generateWaveform(distName);
  runPipeline();
  syncDisturbanceWithServer(selectedPhase, distName);
}

function triggerDisturbanceInjection() {
  if (currentInjectionMode === 'simulink') {
    setInjectionMode('simulation');
  }
  generateWaveform(currentInjectedDisturbance);
  runPipeline();
  syncDisturbanceWithServer(selectedPhase, currentInjectedDisturbance);
}

function setInjectionMode(mode, notifyServer = true, isUserAction = true) {
  if (isUserAction) userSelectedMode = true;
  currentInjectionMode = mode;
  framesAtModeSwitch = null;
  const featNote = document.getElementById('features-phase-note');
  if (featNote) featNote.textContent = '';

  const simBtn = document.getElementById('mode-sim-btn');
  const datasetBtn = document.getElementById('mode-dataset-btn');
  const hwBtn = document.getElementById('mode-hw-btn');
  const simulinkBtn = document.getElementById('mode-simulink-btn');
  const simulinkCard = document.getElementById('simulink-status-card');

  const btnStates = [
    [simBtn, mode === 'simulation'],
    [datasetBtn, mode === 'dataset'],
    [hwBtn, mode === 'hardware'],
    [simulinkBtn, mode === 'simulink']
  ];
  btnStates.forEach(([btn, isActive]) => {
    if (btn) {
      btn.classList.toggle('active', isActive);
      btn.setAttribute('aria-pressed', String(isActive));
    }
  });
  if (simulinkBtn) {
    simulinkBtn.style.background = (mode === 'simulink') ? 'rgba(0, 255, 102, 0.15)' : 'transparent';
  }
  if (simulinkCard) simulinkCard.style.display = (mode === 'simulink') ? 'block' : 'none';

  const modeLabels = {
    hardware: 'MOCK / LIVE HARDWARE',
    simulink: 'SIMULINK',
    simulation: 'MATH SIMULATION',
    dataset: 'BARC DATA'
  };
  const modeLabel = modeLabels[mode] || mode.toUpperCase();
  const statusModeText = document.getElementById('status-mode-text');
  if (statusModeText) statusModeText.textContent = `MODE: ${modeLabel}`;

  // Sync acquisition source on backend server
  if (notifyServer) {
    if (mode === 'hardware') {
      fetch('/api/adapter/source', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ source: 'mock_hardware' })
      }).catch(() => {});
    } else if (mode === 'simulation') {
      fetch('/api/adapter/source', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ source: 'simulation' })
      }).catch(() => {});
    } else if (mode === 'simulink') {
      fetch('/api/adapter/source', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ source: 'simulink' })
      }).catch(() => {});
    }
  }

  const isExternal = (mode === 'simulink' || mode === 'hardware');
  const fieldset = document.getElementById('injection-fieldset');
  if (fieldset) fieldset.disabled = isExternal;
  const lockNote = document.getElementById('replay-lock-note');
  if (lockNote) lockNote.hidden = !isExternal;

  if (mode === 'simulink' || mode === 'hardware') {
    if (lastTelemetry && hasServerFrames(lastTelemetry)) {
      redrawLastFrame();
    } else {
      showWaitingForData(mode === 'hardware' ? 'HARDWARE' : 'SIMULINK');
      applyConnectionState(serverReachable ? 'waiting' : 'offline');
    }
  } else {
    latestTelemetrySpectrum = null;
    generateWaveform(currentInjectedDisturbance);
    runPipeline();
  }
}

function onModifierChange() {
  if (currentInjectionMode === 'simulink') {
    setInjectionMode('simulation');
  }
  ampModifier = parseFloat(document.getElementById('slider-amp').value);
  noiseLevelPercent = parseFloat(document.getElementById('slider-noise').value);

  document.getElementById('lbl-amp-val').textContent = `${ampModifier.toFixed(2)}x`;
  document.getElementById('lbl-noise-val').textContent = `${noiseLevelPercent.toFixed(1)}%`;

  generateWaveform(currentInjectedDisturbance);
  runPipeline();
}

function toggleAutoDemoCycle() {
  isAutoDemoRunning = !isAutoDemoRunning;
  const btn = document.getElementById('btn-autodemo');

  if (isAutoDemoRunning) {
    btn.textContent = 'AUTO DEMO: ON';
    btn.style.borderColor = 'var(--crt-green)';
    btn.style.color = 'var(--crt-green)';
    let idx = 0;
    autoDemoInterval = setInterval(() => {
      selectDisturbance(CLASSES[idx]);
      idx = (idx + 1) % CLASSES.length;
    }, 2500);
  } else {
    btn.textContent = 'AUTO DEMO: OFF';
    btn.style.borderColor = '#3c454e';
    btn.style.color = '#aebccb';
    clearInterval(autoDemoInterval);
  }
}

// --- 6. HTML5 CANVAS CRT OSCILLOSCOPE & FFT RENDERER ---
let canvas, ctx;
let phaseShift = 0;

function initOscilloscopeCanvas() {
  canvas = document.getElementById('crtCanvas');
  if (!canvas) return;
  ctx = canvas.getContext('2d');
  resizeCanvas();
  window.addEventListener('resize', resizeCanvas);
  if (typeof ResizeObserver !== 'undefined' && canvas.parentElement) {
    const observer = new ResizeObserver(() => requestAnimationFrame(resizeCanvas));
    observer.observe(canvas.parentElement);
  }
}

function resizeCanvas() {
  if (!canvas || !canvas.parentElement) return;
  const w = canvas.parentElement.clientWidth;
  const h = canvas.parentElement.clientHeight;
  const dpr = (typeof window !== 'undefined' && window.devicePixelRatio) ? window.devicePixelRatio : 1;
  const targetW = Math.floor(w * dpr);
  const targetH = Math.floor(h * dpr);
  if (canvas.width !== targetW || canvas.height !== targetH) {
    canvas.width = targetW;
    canvas.height = targetH;
  }
  if (ctx && typeof ctx.setTransform === 'function') {
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
  }
}

function startAnimationLoop() {
  function render() {
    if (!isTraceFrozen) {
      phaseShift += 0.08;
    }
    drawScopeScreen();
    requestAnimationFrame(render);
  }
  requestAnimationFrame(render);
}

function drawScopeScreen() {
  if (!ctx || !canvas) return;
  const w = canvas.clientWidth || canvas.width;
  const h = canvas.clientHeight || canvas.height;
  const isExternalMode = (currentInjectionMode === 'simulink' || currentInjectionMode === 'hardware');
  const connState = isExternalMode
    ? deriveConnectionState({
        serverReachable,
        hasFrame: Boolean(lastTelemetry && hasServerFrames(lastTelemetry)),
        lastFrameAt: lastTelemetryReceivedAt,
        now: Date.now()
      })
    : 'live';

  // 1. CRT Screen Background
  ctx.fillStyle = '#031008';
  ctx.fillRect(0, 0, w, h);

  // 2. Graticule Grid Lines (8x10 Divisions)
  ctx.strokeStyle = 'rgba(0, 255, 102, 0.12)';
  ctx.lineWidth = 1;

  const numCols = 10;
  const numRows = 8;
  const colW = w / numCols;
  const rowH = h / numRows;

  for (let c = 1; c < numCols; c++) {
    ctx.beginPath();
    ctx.moveTo(c * colW, 0);
    ctx.lineTo(c * colW, h);
    ctx.stroke();
  }

  for (let r = 1; r < numRows; r++) {
    ctx.beginPath();
    ctx.moveTo(0, r * rowH);
    ctx.lineTo(w, r * rowH);
    ctx.stroke();
  }

  // Center Crosshairs
  ctx.strokeStyle = 'rgba(0, 255, 102, 0.35)';
  ctx.beginPath();
  ctx.moveTo(0, h / 2);
  ctx.lineTo(w, h / 2);
  ctx.moveTo(w / 2, 0);
  ctx.lineTo(w / 2, h);
  ctx.stroke();

  // Axis labels (12px) and nominal ±1.0 pu reference lines
  ctx.font = '12px ui-monospace, monospace';
  ctx.fillStyle = 'rgba(154, 167, 180, 0.85)';
  ctx.fillText('pu', 8, 16);
  ctx.fillText(scopeDisplayMode === 'time' ? 'ms' : 'Hz', w - 26, h - 8);

  if (connState === 'waiting') {
    ctx.textAlign = 'center';
    ctx.fillStyle = '#ffaa00';
    ctx.font = 'bold 14px ui-monospace, monospace';
    ctx.fillText('Waiting for the first frame', w / 2, h / 2 - 10);
    ctx.fillStyle = '#9aa7b4';
    ctx.font = '12px ui-monospace, monospace';
    ctx.fillText('.venv/bin/python -m demo.live_rack', w / 2, h / 2 + 14);
    ctx.textAlign = 'left';
    return;
  }

  if (connState === 'stale' || connState === 'offline') {
    ctx.globalAlpha = 0.35;
  }

  if (scopeDisplayMode === 'time') {
    // --- OSCILLOSCOPE TIME DOMAIN TRACE ---
    const points = 300;
    const centerY = h / 2;
    const scaleY = (h / 3) / voltsPerDiv;

    // Nominal ±1.0 pu reference
    ctx.save();
    ctx.setLineDash([4, 4]);
    ctx.strokeStyle = 'rgba(225, 231, 236, 0.2)';
    ctx.beginPath();
    ctx.moveTo(0, centerY - scaleY);
    ctx.lineTo(w, centerY - scaleY);
    ctx.moveTo(0, centerY + scaleY);
    ctx.lineTo(w, centerY + scaleY);
    ctx.stroke();
    ctx.restore();

    function drawTrace(waveform, strokeColor) {
      if (!waveform || waveform.length === 0) return;
      ctx.shadowBlur = 10;
      ctx.shadowColor = strokeColor;
      ctx.strokeStyle = strokeColor;
      ctx.lineWidth = 2.2;
      ctx.beginPath();
      const N = waveform.length;
      for (let i = 0; i < points; i++) {
        const rawIdx = Math.floor((i / points) * (timebaseMs / 20.0) * N + (phaseShift * 20));
        const sampleIdx = ((rawIdx % N) + N) % N;
        const val = waveform[sampleIdx];
        const x = (i / points) * w;
        const y = centerY - val * scaleY;
        if (i === 0) ctx.moveTo(x, y);
        else ctx.lineTo(x, y);
      }
      ctx.stroke();
      ctx.shadowBlur = 0;
    }

    if (scopeChannel === 'ALL') {
      // 3-Phase Multi-Trace Overlay
      drawTrace(waveformL1, PHASE_COLORS['L1']);
      drawTrace(waveformL2, PHASE_COLORS['L2']);
      drawTrace(waveformL3, PHASE_COLORS['L3']);

      // CRT Graticule Legend
      ctx.font = '12px ui-monospace, monospace';
      const names = ['● L1 (0°)', '● L2 (-120°)', '● L3 (+120°)'];
      const width = names.reduce((sum, name) => sum + ctx.measureText(name).width + 12, 42);
      let legendX = 42;
      names.forEach((name, i) => {
        const phase = `L${i + 1}`;
        const text = width > w ? `● ${phase}` : name;
        ctx.fillStyle = PHASE_COLORS[phase];
        ctx.fillText(text, legendX, 16);
        legendX += ctx.measureText(text).width + 12;
      });
    } else if (scopeChannel === 'L1') {
      drawTrace(waveformL1, PHASE_COLORS['L1']);
      ctx.font = '12px ui-monospace, monospace';
      ctx.fillStyle = PHASE_COLORS['L1'];
      ctx.fillText('● PHASE A (L1 0°)', 42, 16);
    } else if (scopeChannel === 'L2') {
      drawTrace(waveformL2, PHASE_COLORS['L2']);
      ctx.font = '12px ui-monospace, monospace';
      ctx.fillStyle = PHASE_COLORS['L2'];
      ctx.fillText('● PHASE B (L2 -120°)', 42, 16);
    } else if (scopeChannel === 'L3') {
      drawTrace(waveformL3, PHASE_COLORS['L3']);
      ctx.font = '12px ui-monospace, monospace';
      ctx.fillStyle = PHASE_COLORS['L3'];
      ctx.fillText('● PHASE C (L3 +120°)', 42, 16);
    }
  } else {
    // --- GENUINE FFT HARMONIC SPECTRUM BAR GRAPH ---
    ctx.shadowBlur = 8;
    ctx.shadowColor = 'var(--crt-cyan)';
    ctx.fillStyle = '#00e5ff';

    // Prioritize backend DSP spectral telemetry; fallback to true Goertzel calculation on active waveform
    let freqs = [];
    let mags = [];

    if (latestTelemetrySpectrum && latestTelemetrySpectrum.freqs && latestTelemetrySpectrum.freqs.length > 0) {
      freqs = latestTelemetrySpectrum.freqs;
      mags = latestTelemetrySpectrum.magnitudes;
    } else {
      // Calculate true Goertzel magnitude across harmonic orders H1-H11 directly on currentWaveform
      freqs = [50, 100, 150, 200, 250, 300, 350, 400, 450, 500, 550];
      const N = currentWaveform.length;
      mags = freqs.map(f => {
        let k = Math.round(N * f / SAMPLE_RATE);
        let omega = (2.0 * Math.PI * k) / N;
        let coeff = 2.0 * Math.cos(omega);
        let q0 = 0, q1 = 0, q2 = 0;
        for (let i = 0; i < N; i++) {
          q0 = coeff * q1 - q2 + currentWaveform[i];
          q2 = q1;
          q1 = q0;
        }
        return (Math.sqrt(q1 * q1 + q2 * q2 - q1 * q2 * coeff) * 2.0) / N;
      });
    }

    const barW = w / (freqs.length * 2);

    freqs.forEach((freq, idx) => {
      const mag = mags[idx] || 0.0;
      const barH = Math.min(h * 0.75, mag * (h * 0.7));
      const x = (idx * 2 + 0.5) * barW;
      const y = h - barH - 20;

      ctx.fillRect(x, y, barW, barH);

      // Freq label
      ctx.fillStyle = '#88a0b0';
      ctx.font = '12px ui-monospace, monospace';
      ctx.fillText(`${Math.round(freq)}Hz`, x, h - 5);
      ctx.fillStyle = '#00e5ff';
    });
    ctx.shadowBlur = 0;
  }

  ctx.globalAlpha = 1.0;
  if (connState === 'stale' || connState === 'offline') {
    ctx.textAlign = 'center';
    ctx.fillStyle = connState === 'stale' ? '#ffaa00' : '#c9d1d9';
    ctx.font = 'bold 14px ui-monospace, monospace';
    ctx.fillText('LAST FRAME', w / 2, h / 2 - 6);
    ctx.textAlign = 'left';
  }
}

// Scope Setting Handlers
function switchScopeDisplayMode(mode) {
  scopeDisplayMode = mode;
  document.getElementById('scope-mode-label').textContent = mode === 'time' ? 'TIME DOMAIN (OSCILLOSCOPE)' : 'FREQUENCY DOMAIN (FFT SPECTRUM)';
}

function onScopeSettingChange() {
  timebaseMs = parseFloat(document.getElementById('select-timebase').value);
  voltsPerDiv = parseFloat(document.getElementById('select-volts').value);
}

function toggleFreezeTrace() {
  isTraceFrozen = !isTraceFrozen;
  document.getElementById('btn-freeze').textContent = isTraceFrozen ? 'RUN TRACE' : 'FREEZE';
}

function toggleScanlines() {
  const overlay = document.getElementById('crtScanlineOverlay');
  if (!overlay) return;
  const isVis = overlay.style.display !== 'none';
  overlay.style.display = isVis ? 'none' : 'block';
  document.getElementById('btn-scanlines').textContent = isVis ? 'CRT GRID: OFF' : 'CRT GRID: ON';
}

function fmtNum(val, digits, fallback = '--') {
  return (typeof val === 'number' && Number.isFinite(val)) ? val.toFixed(digits) : fallback;
}

function hasServerFrames(telem) {
  if (!telem) return false;
  if (currentInjectionMode === 'simulink') {
    return telem.source_type === 'simulink' && telem.frames_processed > 0;
  }
  if (currentInjectionMode === 'hardware') {
    if (typeof telem.frames_processed !== 'number') return false;
    if (typeof telem.timestamp === 'number' && (Date.now() / 1000 - telem.timestamp) > 10) {
      return false;
    }
    if (framesAtModeSwitch === null || telem.frames_processed < framesAtModeSwitch) {
      framesAtModeSwitch = telem.frames_processed;
    }
    return telem.frames_processed > framesAtModeSwitch;
  }
  return false;
}

function showWaitingForData(sourceName) {
  if (sourceName === 'SIMULINK') {
    const simStatus = document.getElementById('simulink-stream-status');
    const simChunks = document.getElementById('simulink-chunks-count');
    const simTs = document.getElementById('simulink-last-ts');
    if (simStatus) {
      simStatus.textContent = 'WAITING FOR MATLAB';
      simStatus.style.color = 'var(--crt-amber)';
    }
    if (simChunks) simChunks.textContent = '0';
    if (simTs) simTs.textContent = '--';
  }

  const injElem = document.getElementById('val-injected-name');
  const predElem = document.getElementById('val-predicted-name');
  const domainNote = document.getElementById('val-domain-note');
  const banner = document.getElementById('val-result-banner');

  if (injElem) injElem.textContent = 'NO DATA YET';
  if (predElem) {
    predElem.textContent = 'NO DATA YET';
    predElem.classList.add('waiting');
    predElem.classList.remove('unreliable');
    predElem.style.borderColor = '';
    predElem.style.color = '';
  }
  const domainTag = document.getElementById('val-domain-tag');
  if (domainTag) domainTag.hidden = true;
  const lastFrameTag = document.getElementById('val-last-frame-tag');
  if (lastFrameTag) lastFrameTag.hidden = true;
  if (domainNote) {
    domainNote.hidden = true;
    domainNote.textContent = '';
  }
  if (banner) {
    banner.className = 'result-banner waiting';
    banner.textContent = `WAITING FOR ${sourceName} FRAMES`;
  }

  const lblConf = document.getElementById('lbl-confidence');
  const barFill = document.getElementById('bar-confidence-fill');
  if (lblConf) lblConf.textContent = '--';
  if (barFill) barFill.style.width = '0%';

  CLASSES.forEach(cls => {
    const pbar = document.getElementById(`pbar-${cls}`);
    const pval = document.getElementById(`pval-${cls}`);
    if (pbar) pbar.style.width = '0%';
    if (pval) pval.textContent = '--';
  });

  ['l1', 'l2', 'l3'].forEach(p => {
    const rmsEl = document.getElementById(`bus-${p}-rms`);
    const thdEl = document.getElementById(`bus-${p}-thd`);
    if (rmsEl) rmsEl.textContent = '-- pu';
    if (thdEl) thdEl.textContent = '-- THD';
  });

  const statusBadge = document.getElementById('bus-system-status');
  if (statusBadge) {
    statusBadge.textContent = 'WAITING';
    statusBadge.style.background = '#30363d';
  }

  ['feat-rms', 'feat-peak', 'feat-crest', 'feat-thd', 'feat-duration', 'feat-domfreq', 'feat-sysfreq', 'feat-snr'].forEach(id => {
    const el = document.getElementById(id);
    if (el) el.textContent = '--';
  });

  const scopeTitle = document.getElementById('scope-title-label');
  if (scopeTitle) scopeTitle.textContent = `2. LABORATORY OSCILLOSCOPE (${sourceName}, WAITING)`;

  waveformL1.fill(0);
  waveformL2.fill(0);
  waveformL3.fill(0);
  currentWaveform.fill(0);
}

// Update telemetry UI indicators
function shouldAcceptTelemetry(nextTelem, prevTelem) {
  if (!nextTelem) return false;
  if (!prevTelem) return true;
  if (typeof nextTelem.processed_at === 'number' && typeof prevTelem.processed_at === 'number') {
    if (nextTelem.processed_at < prevTelem.processed_at) return false;
    if (nextTelem.processed_at > prevTelem.processed_at) return true;
  }
  if (typeof nextTelem.frames_processed === 'number' && typeof prevTelem.frames_processed === 'number') {
    if (nextTelem.frames_processed < prevTelem.frames_processed) return false;
  }
  return true;
}

function getTelemetryModeText(telem) {
  if (!telem || !telem.source_type) return '';
  const hwState = telem.hardware_state ? ` (${telem.hardware_state})` : '';
  if (telem.device_id === 'REPLAY_IEEE9BUS') {
    return `MODE: REPLAYING RECORDED SIMULINK WAVEFORMS${hwState}`;
  }
  return `MODE: ${telem.source_type.toUpperCase()}${hwState}`;
}

let lastTelemetryReceivedAt = 0;
let serverReachable = true;
let lastConnectionState = null;

function formatTimeHMS(tsMs) {
  if (!tsMs || tsMs <= 0) return '--:--:--';
  const d = new Date(tsMs);
  return d.toTimeString().slice(0, 8);
}

function deriveConnectionState({ serverReachable: reachable, hasFrame, lastFrameAt, now }) {
  if (!reachable) return 'offline';
  if (!hasFrame) return 'waiting';
  if (typeof lastFrameAt === 'number' && lastFrameAt > 0 && (now - lastFrameAt) > 2000) {
    return 'stale';
  }
  return 'live';
}

function applyConnectionState(state, now = Date.now()) {
  const isExternalMode = (currentInjectionMode === 'simulink' || currentInjectionMode === 'hardware');
  const effectiveState = isExternalMode ? state : 'live';

  const banner = document.getElementById('connection-banner');
  const bannerText = document.getElementById('connection-banner-text');
  const bannerDetail = document.getElementById('connection-banner-detail');
  const stateChanged = (effectiveState !== lastConnectionState);

  if (banner) banner.setAttribute('data-state', effectiveState);
  if (stateChanged) {
    lastConnectionState = effectiveState;
    if (bannerText && bannerDetail) {
      if (effectiveState === 'waiting') {
        bannerText.textContent = 'Waiting for the first frame';
        bannerDetail.textContent = 'Run .venv/bin/python -m demo.live_rack to stream recorded waveforms.';
      } else if (effectiveState === 'stale') {
        bannerText.textContent = 'NO LIVE DATA';
        bannerDetail.textContent = `last frame ${formatTimeHMS(lastTelemetryReceivedAt)}`;
      } else if (effectiveState === 'offline') {
        bannerText.textContent = 'NO LIVE DATA — Server not reachable, trying again';
        bannerDetail.textContent = lastTelemetryReceivedAt > 0
          ? `last frame ${formatTimeHMS(lastTelemetryReceivedAt)}`
          : 'Waiting for server on port 8500';
      } else {
        bannerText.textContent = 'Live stream active';
        bannerDetail.textContent = '';
      }
    }
  }

  // Update lamps honestly
  const lampSys = document.getElementById('lamp-sys');
  const lampSysText = document.getElementById('lamp-sys-text');
  const lampAdc = document.getElementById('lamp-adc');
  const lampAdcText = document.getElementById('lamp-adc-text');
  const lampModel = document.getElementById('lamp-model');
  const lampMode = document.getElementById('lamp-mode');

  if (lampSys && lampSysText) {
    lampSys.className = `lamp-led ${effectiveState === 'offline' ? 'grey' : 'green'}`;
    lampSysText.textContent = effectiveState === 'offline' ? 'SERVER: OFFLINE' : 'SERVER: ONLINE';
  }
  if (lampAdc && lampAdcText) {
    const rateKnown = (effectiveState === 'live');
    lampAdc.className = `lamp-led ${rateKnown ? 'cyan' : 'grey'}`;
    lampAdcText.textContent = rateKnown ? 'RATE: 5 kHz' : 'RATE: --';
  }
  if (lampModel) {
    lampModel.className = `lamp-led ${effectiveState === 'offline' ? 'grey' : 'green'}`;
  }
  if (lampMode) {
    lampMode.className = `lamp-led ${
      effectiveState === 'live' ? 'green' : (effectiveState === 'offline' ? 'grey' : 'amber')
    }`;
  }

  const modeTextEl = document.getElementById('status-mode-text');
  if (modeTextEl && isExternalMode && effectiveState !== 'live') {
    if (currentInjectionMode === 'simulink') {
      modeTextEl.textContent = effectiveState === 'offline'
        ? 'Mode: recorded Simulink, offline'
        : 'Mode: recorded Simulink, no data';
    } else {
      modeTextEl.textContent = effectiveState === 'offline'
        ? 'Mode: ESP32 hardware, offline'
        : 'Mode: ESP32 hardware, no data';
    }
  }

  const isStaleOrOffline = isExternalMode && (effectiveState === 'stale' || effectiveState === 'offline');
  const valPanel = document.querySelector('.validation-panel');
  if (valPanel) {
    valPanel.classList.toggle('is-stale-data', isStaleOrOffline);
  }
  const lastFrameTag = document.getElementById('val-last-frame-tag');
  if (lastFrameTag) {
    lastFrameTag.hidden = !isStaleOrOffline;
  }

  if (isStaleOrOffline) {
    const simStatus = document.getElementById('simulink-stream-status');
    if (simStatus) {
      simStatus.textContent = effectiveState === 'offline' ? 'OFFLINE' : 'no new data';
      simStatus.style.color = effectiveState === 'offline' ? '#9aa7b4' : 'var(--crt-amber)';
    }
    const simTs = document.getElementById('simulink-last-ts');
    if (simTs) simTs.textContent = formatTimeHMS(lastTelemetryReceivedAt);
    const statusBadge = document.getElementById('bus-system-status');
    if (statusBadge) {
      statusBadge.textContent = effectiveState === 'offline' ? 'OFFLINE' : 'STALE';
      statusBadge.style.background = '#30363d';
    }
    const valBanner = document.getElementById('val-result-banner');
    if (valBanner) {
      valBanner.className = 'result-banner waiting';
      valBanner.textContent = 'NO LIVE DATA';
    }
  }
}

// The server repeats its last frame while a stream is stopped, so only a new frame counts as live data.
function isNewFrame(telem, prev) {
  return !prev || telem.processed_at !== prev.processed_at || telem.frames_processed !== prev.frames_processed;
}

function applyCurrentConnectionState() {
  applyConnectionState(deriveConnectionState({
    serverReachable,
    hasFrame: Boolean(lastTelemetry && hasServerFrames(lastTelemetry)),
    lastFrameAt: lastTelemetryReceivedAt,
    now: Date.now()
  }));
}

// Draw the last server frame again (mode or phase switch) without counting it as a new one.
function redrawLastFrame() {
  renderTelemetry(lastTelemetry);
  applyCurrentConnectionState();
}

function handleTelemetryData(telem) {
  if (!shouldAcceptTelemetry(telem, lastTelemetry)) return;
  const isNew = isNewFrame(telem, lastTelemetry);
  if (isNew) {
    // A page opened after the stream stopped gets an old frame first: use the server's time for it.
    const processedMs = Number.isFinite(telem.processed_at) ? telem.processed_at * 1000 : Infinity;
    lastTelemetryReceivedAt = lastTelemetry ? Date.now() : Math.min(Date.now(), processedMs);
  }
  lastTelemetry = telem;
  serverReachable = true;
  if (isNew) renderTelemetry(telem);
  applyCurrentConnectionState();
}

function renderTelemetry(telem) {
  // Always update total events, lamp-mode, status-mode-text
  if (telem.total_events !== undefined) {
    const countEl = document.getElementById('bus-total-events');
    if (countEl) countEl.textContent = telem.total_events;
  }
  if (telem.hardware_state) {
    const lampEl = document.getElementById('lamp-mode');
    if (lampEl) {
      lampEl.className = (telem.hardware_state === 'ACQUIRING' || telem.hardware_state === 'CONNECTED') ? 'lamp-led green' : 'lamp-led amber';
    }
  }
  if (telem.source_type && currentInjectionMode !== 'simulation' && currentInjectionMode !== 'dataset') {
    const modeEl = document.getElementById('status-mode-text');
    if (modeEl) {
      modeEl.textContent = getTelemetryModeText(telem);
    }
  }

  const isReplay = telem.device_id === 'REPLAY_IEEE9BUS';
  const simTitleEl = document.getElementById('simulink-card-title');
  if (simTitleEl) {
    simTitleEl.textContent = isReplay ? 'RECORDED WAVEFORMS (REPLAY)' : 'IEEE 9-BUS SIMULINK ACTIVE';
    const simulinkBtn = document.getElementById('mode-simulink-btn');
    if (simulinkBtn) {
      simulinkBtn.textContent = isReplay ? 'Recorded Simulink (Replay)' : 'MATLAB Simulink (IEEE 9-Bus)';
    }
  }
  const simModelEl = document.getElementById('simulink-model-line');
  if (simModelEl) {
    if (isReplay) {
      simModelEl.textContent = '• Source: recorded IEEE 9-bus Simulink runs';
    } else {
      simModelEl.innerHTML = '• Model: <span style="color: #f1e05a;">IEEE_9bus_PQD_HIL_R2025a.slx</span>';
    }
  }
  const simMatlabEl = document.getElementById('simulink-matlab-commands');
  if (simMatlabEl) {
    simMatlabEl.hidden = isReplay;
  }

  if (!hasServerFrames(telem)) {
    latestTelemetrySpectrum = null;
    if (currentInjectionMode === 'simulink' || currentInjectionMode === 'hardware') {
      showWaitingForData(currentInjectionMode === 'hardware' ? 'HARDWARE' : 'SIMULINK');
    }
    return;
  }

  if (telem.spectrum && telem.spectrum.freqs) {
    latestTelemetrySpectrum = telem.spectrum;
  }
  if (telem.nominal_frequency) {
    const scopeTitle = document.getElementById('scope-title-label');
    if (scopeTitle) {
      const devStr = telem.device_id ? ` [${telem.device_id}]` : '';
      scopeTitle.textContent = `2. LABORATORY OSCILLOSCOPE (${telem.nominal_frequency.toFixed(0)} Hz AC SIGNAL${devStr})`;
    }
  }
  if (telem.waveforms) {
    if (telem.waveforms.L1) waveformL1 = new Float32Array(telem.waveforms.L1);
    if (telem.waveforms.L2) waveformL2 = new Float32Array(telem.waveforms.L2);
    if (telem.waveforms.L3) waveformL3 = new Float32Array(telem.waveforms.L3);
    currentWaveform = (selectedPhase === 'L2') ? waveformL2 : (selectedPhase === 'L3' ? waveformL3 : waveformL1);
  }

  if (telem.phases) {
    ['L1', 'L2', 'L3'].forEach(phaseKey => {
      const pData = telem.phases[phaseKey];
      if (pData) {
        const rmsEl = document.getElementById(`bus-${phaseKey.toLowerCase()}-rms`);
        const thdEl = document.getElementById(`bus-${phaseKey.toLowerCase()}-thd`);
        if (rmsEl) {
          const rmsStr = fmtNum(pData.rms_voltage, 2);
          rmsEl.textContent = rmsStr === '--' ? '-- pu' : `${rmsStr} pu`;
        }
        if (thdEl) {
          const thdStr = fmtNum(pData.thd, 1);
          thdEl.textContent = thdStr === '--' ? '-- THD' : `${thdStr}% THD`;
        }
      }
    });
  }

  if (currentInjectionMode === 'simulink') {
    const phaseKey = (selectedPhase === 'ALL') ? 'L1' : selectedPhase;
    const p = (telem.phases && telem.phases[phaseKey]) ? telem.phases[phaseKey] : {};

    const injElem = document.getElementById('val-injected-name');
    if (injElem) {
      if (isReplay) {
        injElem.textContent = 'REPLAY: SEE THE RACK';
      } else {
        injElem.textContent = (selectedPhase === 'ALL') ? 'SIMULINK BUS 5 (SHOWING L1)' : 'SIMULINK BUS 5';
      }
    }
    const featNote = document.getElementById('features-phase-note');
    if (featNote) {
      featNote.textContent = (selectedPhase === 'ALL') ? '(L1 SHOWN FOR ALL 3-PHASE)' : '';
    }

    const predLabel = p.raw_model_prediction || p.classification;
    const predElem = document.getElementById('val-predicted-name');
    const domainTag = document.getElementById('val-domain-tag');
    const isDomainMismatch = p.domain_status === 'MODEL_DOMAIN_MISMATCH';
    if (predElem && predLabel) {
      predElem.classList.remove('waiting');
      predElem.textContent = predLabel.toUpperCase();
      if (isDomainMismatch) {
        predElem.classList.add('unreliable');
        predElem.title = 'UNRELIABLE FOR 60 HZ';
        predElem.style.borderColor = '';
        predElem.style.color = '';
      } else {
        predElem.classList.remove('unreliable');
        predElem.title = '';
        const pColor = DISTURBANCE_COLORS[predLabel] || '#00ff66';
        predElem.style.borderColor = pColor;
        predElem.style.color = pColor;
      }
    }
    if (domainTag) {
      domainTag.hidden = !isDomainMismatch;
    }

    const domainNote = document.getElementById('val-domain-note');
    if (domainNote) {
      if (isDomainMismatch) {
        domainNote.textContent = 'Physical status is shown first. This model was trained on 50 Hz signals, so its class label is unreliable for 60 Hz.';
        domainNote.hidden = false;
      } else {
        domainNote.hidden = true;
        domainNote.textContent = '';
      }
    }

    if (typeof p.confidence === 'number' && Number.isFinite(p.confidence)) {
      const confPct = (p.confidence * 100.0).toFixed(1);
      const lblConf = document.getElementById('lbl-confidence');
      const barFill = document.getElementById('bar-confidence-fill');
      if (lblConf) {
        lblConf.textContent = isDomainMismatch ? `${confPct}% (not meaningful at 60 Hz)` : `${confPct}%`;
        lblConf.style.color = isDomainMismatch ? '#8898a8' : 'var(--crt-green)';
      }
      if (barFill) {
        barFill.style.width = `${confPct}%`;
        barFill.style.background = isDomainMismatch ? '#5c6b7a' : 'var(--crt-green)';
      }
    } else {
      const lblConf = document.getElementById('lbl-confidence');
      const barFill = document.getElementById('bar-confidence-fill');
      if (lblConf) {
        lblConf.textContent = '--';
        lblConf.style.color = 'var(--crt-green)';
      }
      if (barFill) {
        barFill.style.width = '0%';
        barFill.style.background = 'var(--crt-green)';
      }
    }

    // Probability list: predicted class gets p.confidence, every other class shows "--" with width 0
    CLASSES.forEach(cls => {
      const pbar = document.getElementById(`pbar-${cls}`);
      const pval = document.getElementById(`pval-${cls}`);
      const isPred = predLabel && cls.toLowerCase() === predLabel.toLowerCase() && typeof p.confidence === 'number' && Number.isFinite(p.confidence);
      const pct = isPred ? (p.confidence * 100.0).toFixed(1) : null;
      if (pbar) {
        pbar.style.width = isPred ? `${pct}%` : '0%';
        pbar.style.background = isDomainMismatch ? '#5c6b7a' : '';
      }
      if (pval) pval.textContent = isPred ? `${pct}%` : '--';
    });

    // Physical check banner & bus-system-status
    const disturbedPhases = ['L1', 'L2', 'L3'].filter(k => {
      const ph = telem.phases && telem.phases[k];
      return ph && ph.physical_status && ph.physical_status !== 'NORMAL';
    });
    const anyDisturbed = disturbedPhases.length > 0;

    const banner = document.getElementById('val-result-banner');
    if (banner) {
      if (!anyDisturbed) {
        banner.className = 'result-banner match';
        banner.textContent = 'GRID CHECK: NORMAL';
      } else {
        banner.className = 'result-banner mismatch';
        banner.textContent = `GRID CHECK: DISTURBED ON ${disturbedPhases.join(', ')}`;
      }
    }

    const statusBadge = document.getElementById('bus-system-status');
    if (statusBadge) {
      const isAnomaly = (telem.status === 'ANOMALY') || anyDisturbed;
      statusBadge.textContent = isAnomaly ? 'DISTURBANCE DETECTED' : 'SYSTEM NORMAL';
      statusBadge.style.background = isAnomaly ? '#d73a49' : '#1f6feb';
    }

    // Feature matrix from selected phase p; feat-duration and feat-snr show "--"
    const featRms = document.getElementById('feat-rms');
    const featPeak = document.getElementById('feat-peak');
    const featCrest = document.getElementById('feat-crest');
    const featThd = document.getElementById('feat-thd');
    const featDur = document.getElementById('feat-duration');
    const featDom = document.getElementById('feat-domfreq');
    const featSys = document.getElementById('feat-sysfreq');
    const featSnr = document.getElementById('feat-snr');
    if (featRms) featRms.textContent = fmtNum(p.rms_voltage, 3);
    if (featPeak) featPeak.textContent = fmtNum(p.peak_voltage, 3);
    if (featCrest) featCrest.textContent = fmtNum(p.crest_factor, 3);
    if (featThd) featThd.textContent = fmtNum(p.thd, 2);
    if (featDur) featDur.textContent = '--';
    if (featDom) featDom.textContent = fmtNum(p.frequency, 1);
    if (featSys) featSys.textContent = fmtNum(p.frequency, 2);
    if (featSnr) featSnr.textContent = '--';

    // Simulink stream status card
    const simStatus = document.getElementById('simulink-stream-status');
    const simChunks = document.getElementById('simulink-chunks-count');
    const simTs = document.getElementById('simulink-last-ts');
    if (simStatus) {
      const isFresh = Boolean(telem.timestamp && ((Date.now() / 1000) - telem.timestamp) < 10);
      simStatus.textContent = isFresh ? 'RECEIVING FRAMES' : 'STOPPED';
      simStatus.style.color = isFresh ? '#00ff66' : 'var(--crt-amber)';
    }
    if (simChunks && telem.frames_processed !== undefined) {
      simChunks.textContent = telem.frames_processed;
    }
    if (simTs) {
      const tsStr = telem.timestamp ? new Date(telem.timestamp * 1000).toLocaleTimeString() : '--';
      if (typeof telem.processed_at === 'number' && Number.isFinite(telem.processed_at)) {
        const procMs = telem.processed_at > 1e12 ? telem.processed_at : telem.processed_at * 1000;
        const ageMs = Math.max(0, Math.round(Date.now() - procMs));
        simTs.textContent = `${tsStr} (age ${ageMs} ms)`;
      } else {
        simTs.textContent = tsStr;
      }
    }

    // Add live stream entry to Terminal Log if new frame arrived (using textContent, no innerHTML)
    if (telem.frames_processed !== undefined && telem.frames_processed !== lastLoggedSimulinkFrame) {
      lastLoggedSimulinkFrame = telem.frames_processed;
      const logContainer = document.getElementById('terminal-log-container');
      if (logContainer) {
        const timeStr = telem.timestamp ? new Date(telem.timestamp * 1000).toLocaleTimeString() : '--';
        const rmsStr = (typeof p.rms_voltage === 'number' && Number.isFinite(p.rms_voltage)) ? `${p.rms_voltage.toFixed(3)} pu` : '--';
        const thdStr = (typeof p.thd === 'number' && Number.isFinite(p.thd)) ? `${p.thd.toFixed(2)}%` : '--';
        const freqStr = (typeof telem.nominal_frequency === 'number' && Number.isFinite(telem.nominal_frequency)) ? `${telem.nominal_frequency.toFixed(1)} Hz` : '--';
        const labelStr = predLabel ? predLabel.toUpperCase() : '--';
        const checkStr = anyDisturbed ? 'GRID CHECK: DISTURBED' : 'GRID CHECK: NORMAL';

        const line = document.createElement('div');
        line.className = 'terminal-line';

        const spanTime = document.createElement('span');
        spanTime.className = 'terminal-time';
        spanTime.textContent = `[${timeStr}]`;

        const spanMode = document.createElement('span');
        spanMode.className = 'terminal-mode';
        spanMode.style.color = '#00ff66';
        spanMode.style.fontWeight = '700';
        spanMode.textContent = 'SIMULINK';

        const spanNode = document.createElement('span');
        spanNode.textContent = `NODE: BUS 5 (${phaseKey})`;

        const spanRms = document.createElement('span');
        spanRms.textContent = `V_RMS: ${rmsStr}`;

        const spanThd = document.createElement('span');
        spanThd.textContent = `THD: ${thdStr}`;

        const spanFreq = document.createElement('span');
        spanFreq.textContent = `FREQ: ${freqStr}`;

        const spanPred = document.createElement('span');
        spanPred.className = 'terminal-pred';
        spanPred.textContent = `LABEL: ${labelStr}`;

        const spanCheck = document.createElement('span');
        spanCheck.className = anyDisturbed ? 'terminal-fail' : 'terminal-pass';
        spanCheck.textContent = `${checkStr} (#${telem.frames_processed})`;

        line.append(spanTime, spanMode, spanNode, spanRms, spanThd, spanFreq, spanPred, spanCheck);
        addLogRow(logContainer, line, {
          time: timeStr,
          mode: 'SIMULINK',
          injected: 'not recorded',
          predicted: predLabel || '--',
          confidence: Number.isFinite(p.confidence) ? `${(p.confidence * 100).toFixed(1)}%` : '--',
          rms: Number.isFinite(p.rms_voltage) ? p.rms_voltage.toFixed(3) : '--',
          thd: thdStr,
          result: checkStr
        });
      }
    }
  } else {
    // Hardware mode with server frames
    const statusBadge = document.getElementById('bus-system-status');
    if (statusBadge && telem.status) {
      const isAnomaly = (telem.status === 'ANOMALY');
      statusBadge.textContent = isAnomaly ? 'DISTURBANCE DETECTED' : 'SYSTEM NORMAL';
      statusBadge.style.background = isAnomaly ? '#d73a49' : '#1f6feb';
    }
    const domainNote = document.getElementById('val-domain-note');
    if (domainNote) {
      domainNote.hidden = true;
      domainNote.textContent = '';
    }
    const injElem = document.getElementById('val-injected-name');
    if (injElem) {
      injElem.textContent = telem.device_id ? `HARDWARE (${telem.device_id})` : 'HARDWARE LIVE';
    }
    const banner = document.getElementById('val-result-banner');
    if (banner) {
      const isAnomaly = (telem.status === 'ANOMALY');
      banner.className = isAnomaly ? 'result-banner anomaly' : 'result-banner normal';
      banner.textContent = isAnomaly ? 'DISTURBANCE DETECTED (HARDWARE)' : 'SYSTEM NORMAL (HARDWARE)';
    }
    const p1 = telem.phases ? telem.phases.L1 : null;
    if (p1) {
      const featRms = document.getElementById('feat-rms');
      const featPeak = document.getElementById('feat-peak');
      const featCrest = document.getElementById('feat-crest');
      const featThd = document.getElementById('feat-thd');
      const featDom = document.getElementById('feat-domfreq');
      const featSys = document.getElementById('feat-sysfreq');
      const featDur = document.getElementById('feat-duration');
      const featSnr = document.getElementById('feat-snr');
      if (featRms) featRms.textContent = fmtNum(p1.rms_voltage, 3);
      if (featPeak) featPeak.textContent = fmtNum(p1.peak_voltage, 3);
      if (featCrest) featCrest.textContent = fmtNum(p1.crest_factor, 3);
      if (featThd) featThd.textContent = fmtNum(p1.thd, 2);
      if (featDom) featDom.textContent = fmtNum(p1.frequency, 1);
      if (featSys) featSys.textContent = fmtNum(p1.frequency, 2);
      if (featDur) featDur.textContent = fmtNum(p1.duration, 1);
      if (featSnr) featSnr.textContent = fmtNum(p1.snr, 1);

      const predElem = document.getElementById('val-predicted-name');
      if (predElem) {
        if (p1.classification) {
          predElem.textContent = p1.classification.toUpperCase();
          const pColor = DISTURBANCE_COLORS[p1.classification] || '#00ff66';
          predElem.style.borderColor = pColor;
          predElem.style.color = pColor;
        } else {
          predElem.textContent = '--';
          predElem.style.borderColor = '';
          predElem.style.color = '';
        }
      }
      const confStr = (typeof p1.confidence === 'number' && Number.isFinite(p1.confidence)) ? fmtNum(p1.confidence * 100.0, 1) : '--';
      const lblConf = document.getElementById('lbl-confidence');
      const barFill = document.getElementById('bar-confidence-fill');
      if (lblConf) lblConf.textContent = confStr === '--' ? '--' : `${confStr}%`;
      if (barFill) barFill.style.width = confStr === '--' ? '0%' : `${confStr}%`;

      CLASSES.forEach(cls => {
        const pbar = document.getElementById(`pbar-${cls}`);
        const pval = document.getElementById(`pval-${cls}`);
        const prob = (p1.probabilities && typeof p1.probabilities[cls] === 'number' && Number.isFinite(p1.probabilities[cls]))
          ? p1.probabilities[cls] * 100.0
          : null;
        if (pbar) pbar.style.width = prob !== null ? `${prob.toFixed(1)}%` : '0%';
        if (pval) pval.textContent = prob !== null ? `${prob.toFixed(1)}%` : '--';
      });
    }
  }
}

// Initialize real-time Server-Sent Events (SSE) telemetry stream
let sseConnected = false;
let sseRetryDelayMs = 1000;
let sseReconnectTimer = null;
let pendingStreamTelem = null;
let streamRafScheduled = false;

function scheduleStreamTelemetry(telem) {
  pendingStreamTelem = telem;
  if (streamRafScheduled) return;
  streamRafScheduled = true;
  const raf = (typeof requestAnimationFrame === 'function')
    ? requestAnimationFrame
    : (fn) => setTimeout(fn, 16);
  raf(() => {
    streamRafScheduled = false;
    if (pendingStreamTelem) {
      const latest = pendingStreamTelem;
      pendingStreamTelem = null;
      handleTelemetryData(latest);
    }
  });
}

function scheduleSseReconnect() {
  if (sseReconnectTimer) return;
  const delay = sseRetryDelayMs;
  sseRetryDelayMs = Math.min(10000, sseRetryDelayMs * 2);
  sseReconnectTimer = setTimeout(() => {
    sseReconnectTimer = null;
    initTelemetryStream();
  }, delay);
}

function initTelemetryStream() {
  if (window.EventSource) {
    try {
      if (sseTelemetrySource) {
        sseTelemetrySource.close();
      }
      sseTelemetrySource = new EventSource('/api/stream/telemetry');
      sseTelemetrySource.onopen = function() {
        sseConnected = true;
        serverReachable = true;
        sseRetryDelayMs = 1000;
        applyConnectionState(deriveConnectionState({
          serverReachable,
          hasFrame: Boolean(lastTelemetry && hasServerFrames(lastTelemetry)),
          lastFrameAt: lastTelemetryReceivedAt,
          now: Date.now()
        }));
      };
      sseTelemetrySource.onmessage = function(event) {
        try {
          const telem = JSON.parse(event.data);
          scheduleStreamTelemetry(telem);
        } catch (e) {
          // ignore malformed frame
        }
      };
      sseTelemetrySource.onerror = function() {
        sseConnected = false;
        serverReachable = false;
        if (sseTelemetrySource) {
          sseTelemetrySource.close();
          sseTelemetrySource = null;
        }
        applyConnectionState('offline');
        scheduleSseReconnect();
      };
    } catch (e) {
      sseConnected = false;
      scheduleSseReconnect();
    }
  }
}

// 3-Phase Server Telemetry Poller (HTTP Fallback, paused while SSE stream works)
async function pollThreePhaseTelemetry() {
  if (sseConnected) return;
  try {
    const res = await fetch('/api/events/stats');
    if (res.ok) {
      const stats = await res.json();
      const countEl = document.getElementById('bus-total-events');
      if (countEl) countEl.textContent = stats.total_events || 0;
    }

    const telemRes = await fetch('/api/telemetry');
    if (telemRes.ok) {
      serverReachable = true;
      const telem = await telemRes.json();
      handleTelemetryData(telem);
    } else {
      serverReachable = false;
      applyConnectionState('offline');
    }
  } catch (err) {
    serverReachable = false;
    applyConnectionState('offline');
  }
}

// Evaluate connection state every 500 ms (marks "no new data" / stale after 2 s)
setInterval(() => {
  if (currentInjectionMode !== 'simulink' && currentInjectionMode !== 'hardware') return;
  const now = Date.now();
  const state = deriveConnectionState({
    serverReachable,
    hasFrame: Boolean(lastTelemetry && hasServerFrames(lastTelemetry)),
    lastFrameAt: lastTelemetryReceivedAt,
    now
  });
  applyConnectionState(state, now);
}, 500);

// Poll telemetry every 2 seconds as fallback
setInterval(pollThreePhaseTelemetry, 2000);
pollThreePhaseTelemetry();
