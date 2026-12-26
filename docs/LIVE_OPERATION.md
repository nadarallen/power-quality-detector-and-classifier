# Operational Guide: Modes of Acquisition & Telemetry Streaming

This guide explains how to operate the Power Quality Monitoring system across different data acquisition sources, switch operational modes dynamically, ingest chunks, and monitor real-time telemetry.

---

## 1. Operational Acquisition Modes

The system architecture supports four distinct operational modes without modifying any downstream DSP, machine learning, or event storage components:

| Mode Identifier | Adapter Class | Description | Intended Use |
|---|---|---|---|
| `simulation` | `SimulationAdapter` | Continuous mathematical synthesis of balanced 3-phase waveforms with controllable disturbance injections. | Software development, UI testing, fault scenario benchmarking. |
| `mock_hardware` | `MockHardwareAdapter` | Synthesizes realistic 16-bit integer ADC counts, converts them through `ThreePhaseCalibration` (Counts $\to$ Volts $\to$ pu), models rail saturation clipping, and tracks hardware sequence counters. | Hardware interface validation, driver testing, protocol verification without physical equipment. |
| `replay` | `CSVReplayAdapter` / `WaveformFrame.load` | Streams recorded `.npz`, `.json`, or `.csv` waveform captures sequentially at realistic time cadences. | Regression testing against historically captured real-world field events. |
| `hardware` | `DAQAdapter` / `NetworkAdapter` / `SerialAdapter` | Connects to physical multi-channel DAQ devices or receives external raw ADC chunks via REST/socket. | Production grid monitoring on certified isolated transducer hardware. |

> [!NOTE]
> Until an isolated physical measurement front-end is connected and verified, the system must **NEVER** be reported as "real-world validated". It is classified as **Hardware-Agnostic & Acquisition-Ready**.

### Network Binding (`PQD_BIND_HOST`)
By default, `server.py` binds to `127.0.0.1` (loopback only) and rejects requests whose `Host` header is not `localhost`, `127.0.0.1`, or `[::1]`. To expose the server to other devices on the local network (e.g. an external Simulink host), set `PQD_BIND_HOST=0.0.0.0` before starting `server.py`. When bound to a non-loopback address, the server logs a startup warning that anyone on the network can read and change data.

---

## 2. Dynamic Source Switching

The active acquisition source can be changed on-the-fly via the REST API without restarting the server:

### Switching via REST API
```bash
curl -X POST http://localhost:8500/api/adapter/source \
  -H "Content-Type: application/json" \
  -d '{"source": "mock_hardware"}'
```

Response:
```json
{
  "status": "source_switched",
  "active_source": "mock_hardware",
  "device_id": "MOCK_HW_GRID_NODE"
}
```

### Checking System Health & Source Mode
```bash
curl http://localhost:8500/api/health
```

Response:
```json
{
  "status": "online",
  "model": "MLP 8->64->32->8",
  "three_phase_engine": "active",
  "acquisition_source": "mock_hardware",
  "hardware_state": "CONNECTED",
  "sampling_rate": 5000.0,
  "nominal_frequency": 50.0,
  "device_id": "MOCK_HW_GRID_NODE",
  "events_persisted": 42,
  "timestamp": 1726830000.0
}
```

---

## 3. Real-Time Ingestion Endpoints

### 3.1 Calibrated Voltage Ingestion (`POST /api/ingest`)
Accepts one frame of calibrated values in per-unit (pu). The three phases must have the same length:

```bash
curl -X POST http://localhost:8500/api/ingest \
  -H "Content-Type: application/json" \
  -d '{
    "sampling_rate_hz": 5000.0,
    "nominal_frequency_hz": 50.0,
    "timestamp_utc": 1726830000.0,
    "device_id": "FIELD-DAQ-01",
    "phases": {
      "L1": [0.0, 0.05, 0.1, ...],
      "L2": [-0.86, -0.80, -0.75, ...],
      "L3": [0.86, 0.75, 0.65, ...]
    }
  }'
```

### 3.2 Raw ADC Chunk Ingestion (`POST /api/ingest/chunk`)
Accepts chunks of any length. With `is_raw_adc` set to `true`, a `HardwareAdapter` (such as `mock_hardware`) must be active so raw ADC counts can be converted to per-unit; otherwise the server returns 400. For non-hardware sources, omit `is_raw_adc` (or set it to `false`) and send per-unit values:

```bash
curl -X POST http://localhost:8500/api/ingest/chunk \
  -H "Content-Type: application/json" \
  -d '{
    "is_raw_adc": true,
    "timestamp_utc": 1726830001.25,
    "channels": {
      "L1": [120, 1500, 3100, ...],
      "L2": [-2500, -1800, -900, ...],
      "L3": [2380, 300, -2200, ...]
    }
  }'
```

---

## 4. End-to-End Pipeline Execution

Regardless of whether samples originate from `SimulationAdapter`, `MockHardwareAdapter`, or `POST /api/ingest/chunk`, the execution path remains strictly identical:

1. **Ingestion & Validation**: Channel length consistency, NaN/Inf checks, sequence gap detection, and saturation flags.
2. **Circular Buffering**: `MultiChannelRingBuffer` accumulates synchronized continuous samples and extracts sliding analysis windows (e.g., 200 ms / 1000 samples at 5 kHz with 50% overlap).
3. **Feature Extraction & DSP**: `PhaseProcessor` extracts 32 statistical, higher-order spectral ($H_1\text{--}H_{11}$), and shape features per phase.
4. **Machine Learning Inference**: Evaluates the trained Compact MLP (`model_weights_32.json`) forward pass per phase; applies uncertainty gating ($P(\text{class}) \ge 0.60$).
5. **Event Aggregation**: `ThreePhaseEventEngine` correlates single-phase and multi-phase disturbances, monitors nadir/peak duration, merges overlapping windows, and avoids spurious duplicates.
6. **Persistence**: Saves confirmed `PQEvent` records into SQLite (`data/pq_events.db`).
7. **Telemetry**: Broadcasts live waveform snapshots and event notifications via Server-Sent Events (`/api/stream/telemetry`) to connected dashboard clients.
