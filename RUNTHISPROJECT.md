# Project Quickstart & Execution Guide

**Project Title:** AI-Based Real-Time Power Quality Disturbance Classification Using Machine Learning with IEEE 9-Bus Simulation  
**Current Status:** Phase 4 Complete (60 Hz Model Trained and Evaluated)  
**Authoritative Frequency:** 60 Hz  
**Authoritative Sampling Rate:** 5,000 Hz ($T_s = 200\ \mu\text{s}$, $N = 1,000$ samples per 200 ms frame)  

---

## 1. Environment Setup

### 1.1 Python Environment
Requires Python 3.12 or newer (the pinned packages need it; tested on 3.12).

```bash
# Clone repository and navigate to root
cd power-quality-detector-and-classifier

# Install the pinned packages
pip install -r requirements.txt

# Only for the Streamlit dashboard (Workflow 2)
pip install -r requirements-dashboard.txt
```

### 1.2 MATLAB / Simulink Environment (Optional for Simulation)
- **Version:** MATLAB R2024b or R2025a
- **Toolboxes:** Simulink, Simscape Electrical (Specialized Power Systems)
- **Note:** All pre-generated datasets under `data/ieee9bus_60hz/` are bundled directly in the repository; MATLAB is only required for re-running physical simulations or generating new grid scenarios.

---

## 2. Verified Active Workflows

### Workflow 1: Run the Complete Automated Test Suite

Verify all DSP algorithms, SNR phase invariance, physical disturbance validators, and streaming adapters:

```bash
pytest -v
```

**Expected Result:**
```
================= 323 passed, 1 skipped, 2 warnings ==================
```
*(The skipped test needs physical DAQ hardware.)*

The tests write to `data/pq_events.db`. Run `git restore data/pq_events.db` afterwards.

---

### Workflow 2: Launch the Interactive Research Dashboard

Launch the Streamlit research platform to explore frozen IEEE 9-bus recorded experiments, view 3-phase waveforms, inspect 32-feature extractions, evaluate models, and view audit evidence:

```bash
streamlit run app.py
```

Then open your web browser to:
```
http://localhost:8501
```

**Features available on the research dashboard:**
- **Mode A (Recorded Experiment Explorer):** Browse all 8 disturbance classes from the frozen 60 Hz IEEE 9-bus dataset, plot $V_A, V_B, V_C$ waveforms, compute and display 32 canonical features, and run inference using the frozen Phase 4C candidate MLP model. (Fully functional without MATLAB).
- **Mode B (Simulink Live Experiment Runner):** Interface and parameter validation to initiate live electromagnetic simulations via MATLAB R2024b/R2025a when available.
- **Model Comparison & Gate Evidence:** Benchmark results across five baseline architectures (Phase 4B) and independent locked test evaluations (Phase 4D).
- **Feature Engineering & Explainability:** Mathematical explanations and definitions for the 32 physical and spectral descriptors codified in IEEE Std 1159 and IEEE Std 519.

---

### Workflow 3: Launch the REST Server & Laboratory Oscilloscope UI

Start the lightweight REST & Server-Sent Events (SSE) telemetry server:

```bash
python server.py
```

Then open your web browser to:
```
http://localhost:8500
```

**Features available on the dashboard:**
- **CRT Oscilloscope:** Real-time canvas rendering of 3-phase Bus 5 voltages ($L_1, L_2, L_3$).
- **FFT Spectrum Analyzer:** Real-time harmonic spectrum (H1–H11).
- **32-Feature Parameter Matrix:** Instantaneous DSP metric values.
- **Physical Event Logger:** Live logging of detected disturbances with timestamps and RMS nadirs.

For the Phase 5 software replay demo (recorded 60 Hz IEEE 9-bus waveforms via `demo.live_rack`), see [docs/LIVE_DEMO.md](docs/LIVE_DEMO.md).

---

### Workflow 4: Run Simulink-to-Python Ingestion Bridge (Simulation Mode)

In MATLAB:
```matlab
% Add integration path
addpath('integration/matlab');

% Run the simulation in a loop and stream frames to http://localhost:8500
stream_simulink_live('cycles', 20);

% Or, after running the model yourself in Simulink, send that result
send_pqd_now();
```

The MATLAB script will:
1. Execute the 60-Hz IEEE 9-bus simulation.
2. Capture continuous three-phase voltages at Bus 5.
3. Resample to 5,000 Hz.
4. Send the samples by HTTP POST to `/api/ingest/simulink`.
5. Display live waveform oscillations in the web dashboard.

---

### Workflow 5: Inspect Audited 60-Hz Disturbance Datasets

All 8 audited disturbance classes are organized under `data/ieee9bus_60hz/`:

```python
import numpy as np
import pandas as pd

# Load Sag features
sag_features = pd.read_csv("data/ieee9bus_60hz/sag/sag_features.csv")
print(f"Sag dataset shape: {sag_features.shape}") # (1152, 48)

# Load raw Sag waveforms
sag_waveforms = np.load("data/ieee9bus_60hz/sag/sag_waveforms.npz", allow_pickle=True)
print(f"Sag waveform tensor: {sag_waveforms['waveforms'].shape}") # (1152, 1000, 3)
```

---

### Workflow 6: Run Production 32-Feature DSP on Custom Signals

```python
import numpy as np
from dsp.enhanced_features import extract_enhanced_features

# Generate 200 ms 60-Hz test signal at 5 kHz (1,000 samples)
t = np.linspace(0, 0.200, 1000, endpoint=False)
v_test = np.sin(2 * np.pi * 60.0 * t) + 0.05 * np.sin(2 * np.pi * 300.0 * t)

# Extract the features (the model uses 32 of the values returned)
features = extract_enhanced_features(v_test, sample_rate=5000.0, f0=60.0)

print(f"RMS Voltage: {features['rms_voltage']:.4f} pu")
print(f"Total Harmonic Distortion (THD): {features['thd']:.2f}%")
print(f"Orthogonal Projection SNR: {features['snr']:.2f} dB")
```

---

## 3. Engineering Phases & Future Workflows

### Phase 4 (Completed): 60-Hz Machine Learning Training & Evaluation
- **Objective:** Trajectory-grouped dataset splitting, train-only scaler fitting, 5-baseline classifier benchmarking, hyperparameter tuning, and independent evaluation on locked test partition (99.92% accuracy, 99.93% macro F1).
- **Reproduction Guide:** Specified in [docs/REPRODUCING_PHASE4.md](docs/REPRODUCING_PHASE4.md).
- **Integrity Audit:** Reconciled in [docs/ARTIFACT_INTEGRITY_RECONCILIATION.md](docs/ARTIFACT_INTEGRITY_RECONCILIATION.md).
- **Status:** **COMPLETE (Gates 4A–4D Passed)**.

### Phase 5 (Future): Live Demonstration MVP
- **Objective:** Interactive disturbance triggering via MATLAB API (`pqd.sag(...)`, `pqd.reset()`) and Simulink dashboard controls during continuous live simulation.
- **Specification:** Detailed in [docs/LIVE_MVP_PLAN.md](docs/LIVE_MVP_PLAN.md).
- **Status:** PENDING.

### Phase 6 (Optional Extension): Embedded ESP32 Hardware-in-the-Loop
- **Objective:** Microcontroller ADC acquisition and on-device inference using TFLite-Micro on ESP32 hardware.
- **Codebase:** Preserved in `firmware/` and `hardware/` with automated firmware parity tests in `tests/test_firmware_parity.py`.
- **Status:** OPTIONAL FUTURE EXTENSION.

---

## 4. Documentation Index

For in-depth technical specifications, consult the master documentation:

- [Documentation Index](docs/README.md)
- [Reproducing Phase 4 on a Clean Clone](docs/REPRODUCING_PHASE4.md)
- [Artifact Integrity Reconciliation Audit](docs/ARTIFACT_INTEGRITY_RECONCILIATION.md)
- [Master Project Status](docs/PROJECT_STATUS.md)
- [Source of Truth Registry](docs/SOURCE_OF_TRUTH.md)
- [Multi-Phase Roadmap](docs/ROADMAP.md)
- [System Architecture](docs/ARCHITECTURE.md)
- [Dataset Specification](docs/DATASET.md)
- [Gate Registry (Gates 1–4D)](docs/GATE_INDEX.md)
- [Full Reproducibility Guide](docs/REPRODUCIBILITY.md)
