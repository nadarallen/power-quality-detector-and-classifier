# Requirements

_Owner: coordinator. Requirements are never removed during context compaction. Change them only with user approval, and record why in the change log at the bottom. The IDs are stable, so cite them in tasks, ADRs and reviews._

## Functional requirements
| ID | Requirement | Source |
|---|---|---|
| FR-1 | Ingest synchronized 3-phase L1/L2/L3 `WaveformFrame`s at 5 kHz. Reject frames with unequal lengths or NaN/Inf values. | README.md#architecture, PROJECT_STATE.md#4 |
| FR-2 | Accept data through `SimulationAdapter`, `CSVReplayAdapter`, `MockHardwareAdapter`, `POST /api/ingest` and `POST /api/ingest/chunk`. | ACQUISITION_REQUIREMENTS.md#3,#5 |
| FR-3 | The chunk contract detects sequence gaps, counts dropped samples, and propagates saturation and `is_clipped`. | ACQUISITION_REQUIREMENTS.md#3 |
| FR-4 | Calibrate raw ADC counts to volts, then to per-unit. | ACQUISITION_REQUIREMENTS.md#4 |
| FR-5 | Extract three feature sets: an 8-feature baseline (Track A), a 32-feature enhanced set (Track B, Goertzel H1–H11) and a 47-feature research set. | PROJECT_STATE.md#2 |
| FR-6 | Classify 8 classes: Normal, Sag, Swell, Interruption, Harmonics, Transient, Flicker, Notch. | PROJECT_STATE.md#3 |
| FR-7 | Apply IEEE-bounded thresholds: Sag 0.10–0.90 pu, Swell 1.10–1.80 pu, Interruption below 0.10 pu for at least 0.5 cycle, THD₂₋₁₁ above 5 %. | PROJECT_STATE.md#3, AUDIT_STATUS.md |
| FR-8 | Flag any prediction with confidence below 0.60 as UNCERTAIN. | PROJECT_STATE.md#2 |
| FR-9 | Use sliding windows of 1000 samples with 50 % overlap. Merge events that span several windows, and correlate events across phases. | PROJECT_STATE.md#4 |
| FR-10 | Persist events in SQLite and expose `/api/events` and `/api/events/stats`. | PROJECT_STATE.md#4 |
| FR-11 | The dashboard shows a CRT scope, an FFT view, the feature matrix, a banner comparing injected and predicted disturbances, and class probabilities. | RUNTHISPROJECT.md |
| FR-12 | The firmware samples at 5 kHz from a timer ISR, extracts features and runs inference on the device, injects disturbances through a relay, and outputs to an OLED display and serial CSV telemetry. | doc/PQD_Project_Execution_Plan.md |
| FR-13 | Send event telemetry to Firebase, with an offline mock for testing. | doc/system_design.md#5.2 |
| FR-14 | Benchmark the models (RF, ExtraTrees, SVM, kNN, MLP) and report per-class recall. Flag any model whose Interruption recall is below 90 %. | doc/system_design.md#4.1 |
| FR-15 | A live validation harness produces a confusion matrix and flags a train-versus-deployment skew above 5 points. | doc/PQD_Project_Execution_Plan.md |

## Non-functional requirements
| ID | Requirement | Source |
|---|---|---|
| NFR-1 | Sample at 5 kHz with N=1000 samples per window. Target hardware is configurable from 5 to 20 kHz, and IEC Class A needs 10.24–20.48 kHz. | ACQUISITION_REQUIREMENTS.md#2 |
| NFR-2 | Hop of 100 ms. The full 3-phase engine currently takes 31.8 ms, which is 3.14× headroom. | LATENCY_BENCHMARK.md |
| NFR-3 | Embedded inference latency must be measured on the ESP32. The claim of ≤100 µs is unverified. The PC-side figure is about 310–326 µs. | PROJECT_STATE.md#5.4 |
| NFR-4 | Accuracy is 99.40 % for the 32-feature model and 96.87 % for the 8-feature model, on synthetic test data. Out-of-grid accuracy is 92.3 %. | PROJECT_STATE.md#5 |
| NFR-5 | Safety gate: Interruption recall must be at least 90 %. | doc/system_design.md#4.1 |
| NFR-6 | Acquisition hardware needs at least a 16-bit ADC, no more than 1 µs inter-channel skew, at least 2.0 pu headroom, a 4th-order anti-aliasing filter, and timestamps resolved to 10 µs or better. | ACQUISITION_REQUIREMENTS.md#2 |
| NFR-7 | Galvanic isolation of at least 2.5 kV RMS, rated CAT III 600 V or better, with no direct mains connection to the MCU. The test rig runs at 12 V AC with a 2 s watchdog. | ACQUISITION_REQUIREMENTS.md#1 |
| NFR-8 | The quantized model must be under 100 KB and lose no more than 2 % accuracy against the float model. Live on-device accuracy must be at least 90 %. | doc/PQD_Project_Execution_Plan.md#3 |
| NFR-9 | Reproducibility: frozen 70/15/15 splits (v1.0), a fixed seed, and Python↔C++ parity within 1e-4. | PROJECT_STATE.md |
| NFR-10 | Delegated code changes run in isolated git worktrees. Writers never edit overlapping files. | AGENTS.md §4 (process requirement) |

## Open questions
- Which acquisition hardware and PT front end to use. Not yet selected.
- Whether the REST API needs authentication beyond lab use. See API_CONTRACTS.md, risks.

## Change log
- 2026-12-15: Initial extraction from the existing docs.
