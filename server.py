"""
Power Quality Disturbance (PQD) Classifier — Lightweight REST & Telemetry Server
----------------------------------------------------------------------------------
Serves the retro laboratory web dashboard and provides backend ML inference endpoints
loading the exact trained Keras MLP model, scaler.pkl, and label_encoder.pkl.
"""

import os
import sys
import json
import math
import time
import socket
import pickle
import threading
import numpy as np
from http.server import HTTPServer, ThreadingHTTPServer, SimpleHTTPRequestHandler
from typing import Optional
from urllib.parse import parse_qs, urlparse

# Standard feature order
STANDARD_FEATURES = [
    'rms_voltage', 'peak_voltage', 'crest_factor', 'thd',
    'duration', 'dominant_freq', 'system_freq', 'snr'
]

# Load ML artifacts
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
MODEL_DIR = os.path.join(BASE_DIR, 'ml', 'models')
SCALER_PATH = os.path.join(MODEL_DIR, 'scaler.pkl')
LABEL_ENCODER_PATH = os.path.join(MODEL_DIR, 'label_encoder.pkl')
WEIGHTS_JSON_PATH = os.path.join(MODEL_DIR, 'model_weights.json')
WEIGHTS_32_JSON_PATH = os.path.join(MODEL_DIR, 'model_weights_32.json')

CLASSES = ['Flicker', 'Harmonics', 'Interruption', 'Normal', 'Notch', 'Sag', 'Swell', 'Transient']
SCALER_MEAN = [0.6849054, 1.127878875, 1.681970125, 2.4761045, 36.0934625, 50.0, 49.999888, 45.00306375]
SCALER_SCALE = [0.11520105, 0.26324074, 0.43368028, 3.74957678, 51.56225365, 1.0, 0.01989759, 5.78793978]
WEIGHTS_DATA = None

if os.path.exists(WEIGHTS_JSON_PATH):
    try:
        with open(WEIGHTS_JSON_PATH, 'r') as f:
            WEIGHTS_DATA = json.load(f)
            CLASSES = WEIGHTS_DATA.get('classes', CLASSES)
            SCALER_MEAN = WEIGHTS_DATA.get('scaler_mean', SCALER_MEAN)
            SCALER_SCALE = WEIGHTS_DATA.get('scaler_scale', SCALER_SCALE)
            print("[PQD Server] Successfully loaded ML model_weights.json!")
    except Exception as e:
        print(f"[PQD Server] Warning loading weights JSON: {e}")

def _get_model_label() -> str:
    """Returns model layer summary from loaded weights, or 'not loaded'."""
    if not WEIGHTS_DATA or not isinstance(WEIGHTS_DATA.get('weights'), list):
        return 'not loaded'
    weights = WEIGHTS_DATA['weights']
    if not weights:
        return 'not loaded'
    try:
        dims = [len(weights[0])] + [len(weights[i][0]) for i in range(0, len(weights), 2)]
        return 'MLP ' + '->'.join(str(d) for d in dims)
    except Exception:
        return 'not loaded'


def relu(x):
    return np.maximum(0, x)

def softmax(x):
    e_x = np.exp(x - np.max(x))
    return e_x / e_x.sum(axis=-1, keepdims=True)

def run_python_ml_inference(feature_vector):
    """
    Executes forward pass of the Compact Keras MLP model (Dense 64 -> Dense 32 -> Dense 8).
    """
    if len(feature_vector) != 8:
        raise ValueError("Expected 8 features")
    
    # 1. Feature Standardization
    z = (np.array(feature_vector, dtype=np.float32) - np.array(SCALER_MEAN, dtype=np.float32)) / np.array(SCALER_SCALE, dtype=np.float32)
    
    if WEIGHTS_DATA and 'weights' in WEIGHTS_DATA:
        w = WEIGHTS_DATA['weights']
        # Layer 1
        w1, b1 = np.array(w[0]), np.array(w[1])
        h1 = relu(np.dot(z, w1) + b1)
        # Layer 2
        w2, b2 = np.array(w[2]), np.array(w[3])
        h2 = relu(np.dot(h1, w2) + b2)
        # Layer 3 (Output)
        w3, b3 = np.array(w[4]), np.array(w[5])
        logits = np.dot(h2, w3) + b3
        probs = softmax(logits)
    else:
        # Simple fallback probabilities if weights file missing
        probs = np.ones(8) / 8.0
    
    pred_idx = int(np.argmax(probs))
    pred_class = CLASSES[pred_idx]
    confidence = float(probs[pred_idx])

    prob_dict = {CLASSES[i]: float(probs[i]) for i in range(len(CLASSES))}

    return {
        'predicted_class': pred_class,
        'confidence': confidence,
        'probabilities': prob_dict,
        'features_used': feature_vector,
        'is_uncertain': bool(confidence < 0.60)
    }

# Shared storage and pipeline components
from storage.event_store import EventStore
from dsp.waveform_frame import WaveformFrame
from dsp.acquisition_adapter import SimulationAdapter, MockHardwareAdapter, HardwareAdapter, SimulinkAdapter
from dsp.ring_buffer import MultiChannelRingBuffer
from pipeline.realtime_pipeline import RealtimePQPipeline

def _parse_hop_samples() -> int:
    raw = os.environ.get("PQD_HOP_SAMPLES", "").strip()
    if not raw:
        return 1000
    try:
        val = int(raw)
    except ValueError as exc:
        raise ValueError(
            f"Invalid PQD_HOP_SAMPLES={raw!r}: must be a whole number from 50 to 1000"
        ) from exc
    if not (50 <= val <= 1000):
        raise ValueError(
            f"Invalid PQD_HOP_SAMPLES={raw!r}: must be a whole number from 50 to 1000"
        )
    return val


PQD_HOP_SAMPLES = _parse_hop_samples()
PQD_EVENT_DB = os.environ.get("PQD_EVENT_DB", "").strip() or os.path.join(BASE_DIR, 'data', 'pq_events.db')
SHARED_EVENT_STORE = EventStore(PQD_EVENT_DB)

PQD_SOURCE = os.environ.get("PQD_ACQUISITION_SOURCE", os.environ.get("SOURCE", "simulink")).lower()
if PQD_SOURCE in ("mock_hardware", "mock", "hardware"):
    ACTIVE_ADAPTER = MockHardwareAdapter(device_id="MOCK_HW_GRID_NODE")
elif PQD_SOURCE in ("simulation", "sim"):
    ACTIVE_ADAPTER = SimulationAdapter(device_id="SIM_GRID_NODE_1", sampling_rate_hz=5000.0, nominal_frequency_hz=50.0)
else:
    ACTIVE_ADAPTER = SimulinkAdapter(device_id="SIMULINK_IEEE9BUS_BUS5", sampling_rate_hz=5000.0, nominal_frequency_hz=60.0)
ACTIVE_ADAPTER.connect()

SHARED_PIPELINE = RealtimePQPipeline(
    adapter=ACTIVE_ADAPTER,
    event_store=SHARED_EVENT_STORE,
    device_id="GRID_NODE_1",
    hop_size=PQD_HOP_SAMPLES,
)


SOURCE_LOCK = threading.RLock()


def set_active_source(
    source_name: str,
    sampling_rate_hz: Optional[float] = None,
    nominal_frequency_hz: Optional[float] = None,
) -> None:
    """Switches the active acquisition adapter (simulation vs mock_hardware vs simulink)."""
    global ACTIVE_ADAPTER
    if not isinstance(source_name, str) or not source_name.strip():
        raise ValueError("Unknown acquisition source: must be 'simulation', 'mock_hardware', or 'simulink'")
    src = source_name.lower()
    if src in ("mock_hardware", "mock", "hardware"):
        target_type = "mock_hardware"
    elif src in ("simulation", "sim"):
        target_type = "simulation"
    elif src in ("simulink", "matlab"):
        target_type = "simulink"
    else:
        raise ValueError(
            f"Unknown acquisition source: {source_name}. Allowed: simulation, mock_hardware, simulink"
        )

    with SOURCE_LOCK:
        if getattr(ACTIVE_ADAPTER, "source_type", None) == target_type:
            rate_unchanged = (
                sampling_rate_hz is None
                or getattr(ACTIVE_ADAPTER, "sampling_rate_hz", None) == sampling_rate_hz
            )
            freq_unchanged = (
                nominal_frequency_hz is None
                or getattr(ACTIVE_ADAPTER, "nominal_frequency_hz", None) == nominal_frequency_hz
            )
            if rate_unchanged and freq_unchanged:
                return

        if target_type == "mock_hardware":
            new_adapter = MockHardwareAdapter(device_id="MOCK_HW_GRID_NODE")
        elif target_type == "simulation":
            new_adapter = SimulationAdapter(
                device_id="SIM_GRID_NODE_1",
                sampling_rate_hz=sampling_rate_hz if sampling_rate_hz is not None else 5000.0,
                nominal_frequency_hz=nominal_frequency_hz if nominal_frequency_hz is not None else 50.0,
            )
        else:
            new_adapter = SimulinkAdapter(
                device_id="SIMULINK_IEEE9BUS_BUS5",
                sampling_rate_hz=sampling_rate_hz if sampling_rate_hz is not None else 5000.0,
                nominal_frequency_hz=nominal_frequency_hz if nominal_frequency_hz is not None else 60.0,
            )
        new_adapter.connect()
        new_ring_buffer = MultiChannelRingBuffer(
            channels=["L1", "L2", "L3"],
            device_id=new_adapter.device_id,
            source_type=new_adapter.source_type,
            sampling_rate_hz=new_adapter.sampling_rate_hz,
            nominal_frequency_hz=new_adapter.nominal_frequency_hz,
            hop_size=PQD_HOP_SAMPLES,
        )
        SHARED_PIPELINE.switch_source(new_adapter, new_ring_buffer)
        ACTIVE_ADAPTER = new_adapter


MAX_POST_BYTES = 2 * 1024 * 1024  # 2 MiB
LOOPBACK_BIND_HOSTS = frozenset({'127.0.0.1', 'localhost', '::1', '[::1]'})
ALLOWED_HOST_HEADERS = frozenset({'localhost', '127.0.0.1', '[::1]'})
VALID_PHASES = frozenset({'L1', 'L2', 'L3'})
POST_ROUTES = frozenset({
    '/api/predict',
    '/api/ingest',
    '/api/ingest/chunk',
    '/api/ingest/simulink',
    '/api/simulation/disturbance',
    '/api/adapter/source',
})


def _is_loopback_bind_host() -> bool:
    host = os.environ.get('PQD_BIND_HOST', '127.0.0.1').strip().lower()
    return host in LOOPBACK_BIND_HOSTS


def _reject_non_finite_json(token: str):
    raise ValueError(f"Non-finite JSON constant: {token}")


def _is_finite_number(val) -> bool:
    return isinstance(val, (int, float)) and not isinstance(val, bool) and math.isfinite(val)


def _parse_int_param(query: dict, name: str, default: int, min_val: int, max_val: int) -> int:
    raw = query.get(name, [None])[0]
    if raw is None:
        return default
    try:
        val = int(raw)
    except ValueError:
        raise ValueError(f"{name} must be an integer between {min_val} and {max_val}")
    if val < min_val or val > max_val:
        raise ValueError(f"{name} must be an integer between {min_val} and {max_val}")
    return val


def _parse_events_query(query: dict) -> dict:
    event_class = query.get('event_class', [None])[0]
    phase = query.get('phase', [None])[0]
    if phase is not None and phase not in VALID_PHASES:
        raise ValueError("phase must be one of L1, L2, L3")

    limit = _parse_int_param(query, 'limit', 50, 1, 500)
    offset = _parse_int_param(query, 'offset', 0, 0, 1_000_000)

    def _parse_float_param(name: str):
        raw = query.get(name, [None])[0]
        if raw is None:
            return None
        try:
            val = float(raw)
        except ValueError:
            raise ValueError(f"{name} must be a finite number")
        if not math.isfinite(val):
            raise ValueError(f"{name} must be a finite number")
        return val

    start_time_after = _parse_float_param('start_time_after')
    end_time_before = _parse_float_param('end_time_before')

    mp_str = query.get('multi_phase_only', [None])[0]
    if mp_str is None:
        multi_phase_only = None
    elif mp_str == 'true':
        multi_phase_only = True
    elif mp_str == 'false':
        multi_phase_only = False
    else:
        raise ValueError("multi_phase_only must be 'true' or 'false'")

    return {
        'event_class': event_class,
        'phase': phase,
        'limit': limit,
        'offset': offset,
        'start_time_after': start_time_after,
        'end_time_before': end_time_before,
        'multi_phase_only': multi_phase_only,
    }


def _validate_channel_samples(arr, name: str, max_pu=10.0) -> list:
    if not isinstance(arr, list):
        raise ValueError(f"Channel '{name}' must be an array")
    if not (1 <= len(arr) <= 100000):
        raise ValueError(f"Channel '{name}' must have 1 to 100000 samples")
    for x in arr:
        if not _is_finite_number(x):
            raise ValueError(f"Channel '{name}' contains non-finite or non-numeric sample")
        if max_pu is not None and abs(x) > max_pu:
            raise ValueError(f"Channel '{name}' exceeds {max_pu} pu")
    return arr


def _validate_three_phase_channels(channels_raw, max_pu=10.0) -> dict:
    if not isinstance(channels_raw, dict) or not channels_raw:
        raise ValueError('Missing or invalid "channels" dictionary in payload')

    phases = {}
    for canonical, alias in (("L1", "Va"), ("L2", "Vb"), ("L3", "Vc")):
        if canonical in channels_raw:
            arr = channels_raw[canonical]
        elif alias in channels_raw:
            arr = channels_raw[alias]
        else:
            raise ValueError(f"Missing required phase '{canonical}' in channels")
        phases[canonical] = _validate_channel_samples(arr, canonical, max_pu=max_pu)

    first_len = len(phases["L1"])
    for p in ("L2", "L3"):
        if len(phases[p]) != first_len:
            raise ValueError(f"Phase length mismatch: L1 has {first_len} samples, {p} has {len(phases[p])}")
    return phases


def _validate_current_channels(current_raw):
    if current_raw is None:
        return None
    if not isinstance(current_raw, dict) or not current_raw:
        raise ValueError("current_channels must be a non-empty object")
    first_len = None
    for name, arr in current_raw.items():
        _validate_channel_samples(arr, str(name), max_pu=None)
        if first_len is None:
            first_len = len(arr)
        elif len(arr) != first_len:
            raise ValueError(f"Current channel length mismatch on '{name}'")
    return current_raw


class PQDServerRequestHandler(SimpleHTTPRequestHandler):
    timeout = 15

    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=os.path.join(BASE_DIR, 'web'), **kwargs)

    def _check_host(self) -> bool:
        if not _is_loopback_bind_host():
            return True
        host_header = (self.headers.get('Host') or '').strip().lower()
        if host_header.startswith('['):
            host_part = host_header[:host_header.index(']') + 1] if ']' in host_header else host_header
        else:
            host_part = host_header.split(':', 1)[0]
        if host_part not in ALLOWED_HOST_HEADERS:
            self.close_connection = True
            self._send_json({'error': 'Forbidden Host header'}, status=403)
            return False
        return True

    def _read_json_post_body(self, path: str):
        if path not in POST_ROUTES:
            self.close_connection = True
            self._send_json({'error': 'Endpoint not found'}, status=404)
            return None

        raw_len = self.headers.get('Content-Length')
        if raw_len is None:
            self.close_connection = True
            self._send_json({'error': 'Content-Length header is required'}, status=411)
            return None
        try:
            content_length = int(raw_len.strip())
        except ValueError:
            self.close_connection = True
            self._send_json({'error': 'Invalid Content-Length'}, status=400)
            return None
        if content_length < 0:
            self.close_connection = True
            self._send_json({'error': 'Invalid Content-Length'}, status=400)
            return None
        if content_length > MAX_POST_BYTES:
            self.close_connection = True
            self._send_json({'error': 'Payload too large (max 2 MiB)'}, status=413)
            return None

        ctype = (self.headers.get('Content-Type') or '').split(';', 1)[0].strip().lower()
        if ctype != 'application/json':
            self.close_connection = True
            self._send_json({'error': 'Content-Type must be application/json'}, status=415)
            return None

        body = self.rfile.read(content_length)
        if len(body) != content_length:
            self.close_connection = True
            self._send_json({'error': 'Incomplete request body'}, status=400)
            return None

        try:
            data = json.loads(body.decode('utf-8'), parse_constant=_reject_non_finite_json)
        except (UnicodeDecodeError, json.JSONDecodeError, ValueError):
            self._send_json({'error': 'Invalid UTF-8 JSON body'}, status=400)
            return None

        if not isinstance(data, dict):
            self._send_json({'error': 'Payload must be a JSON object'}, status=400)
            return None

        return data

    def do_GET(self):
        if not self._check_host():
            return
        parsed = urlparse(self.path)
        query = parse_qs(parsed.query)
        try:
            self._handle_get(parsed, query)
        except Exception as exc:
            self.log_error("Unexpected error in GET %s: %s", self.path, exc)
            self._send_json({'error': 'Internal server error'}, status=500)

    def _handle_get(self, parsed, query):

        if parsed.path == '/api/classes':
            self._send_json({'classes': CLASSES, 'status': 'success'})
        elif parsed.path == '/api/health':
            self._send_json({
                'status': 'online',
                'model': _get_model_label(),
                'three_phase_engine': 'active',
                'acquisition_source': getattr(ACTIVE_ADAPTER, 'source_type', 'simulation'),
                'hardware_state': getattr(ACTIVE_ADAPTER, 'state', 'CONNECTED'),
                'sampling_rate': getattr(ACTIVE_ADAPTER, 'sampling_rate_hz', 5000.0),
                'nominal_frequency': getattr(ACTIVE_ADAPTER, 'nominal_frequency_hz', 50.0),
                'device_id': getattr(ACTIVE_ADAPTER, 'device_id', 'DEV_LOCAL'),
                'events_persisted': SHARED_EVENT_STORE.count_events(),
                'timestamp': time.time()
            })
        elif parsed.path == '/api/events':
            try:
                params = _parse_events_query(query)
            except ValueError as e:
                self._send_json({'error': str(e)}, status=400)
                return

            events = SHARED_EVENT_STORE.query_events(
                event_class=params['event_class'],
                phase=params['phase'],
                start_time_after=params['start_time_after'],
                end_time_before=params['end_time_before'],
                multi_phase_only=params['multi_phase_only'],
                limit=params['limit'],
                offset=params['offset'],
            )
            total = SHARED_EVENT_STORE.count_events(
                event_class=params['event_class'],
                phase=params['phase'],
                start_time_after=params['start_time_after'],
                end_time_before=params['end_time_before'],
                multi_phase_only=params['multi_phase_only'],
            )
            self._send_json({
                'events': events,
                'count': len(events),
                'total': total,
                'limit': params['limit'],
                'offset': params['offset'],
            })
        elif parsed.path == '/api/events/stats':
            stats = SHARED_EVENT_STORE.get_event_stats()
            self._send_json(stats)
        elif parsed.path == '/api/telemetry':
            telem = SHARED_PIPELINE.get_latest_telemetry()
            self._send_json(telem)
        elif parsed.path == '/api/stream/telemetry':
            iterations = None
            if 'iterations' in query:
                try:
                    iterations = _parse_int_param(query, 'iterations', 1, 1, 1000)
                except ValueError as e:
                    self._send_json({'error': str(e)}, status=400)
                    return

            self.send_response(200)
            self.send_header('Content-Type', 'text/event-stream')
            self.send_header('Cache-Control', 'no-cache')
            self.send_header('Connection', 'close' if iterations is not None else 'keep-alive')
            self.end_headers()
            if iterations is not None:
                for _ in range(iterations):
                    telem = SHARED_PIPELINE.get_latest_telemetry()
                    msg = f"data: {json.dumps(telem)}\n\n"
                    self.wfile.write(msg.encode('utf-8'))
                    self.wfile.flush()
                    if iterations > 1:
                        time.sleep(0.05)
                self.close_connection = True
                return
            else:
                try:
                    last_seq = -1
                    while True:
                        telem, last_seq = SHARED_PIPELINE.wait_for_telemetry(last_seq, timeout=0.5)
                        msg = f"data: {json.dumps(telem)}\n\n"
                        self.wfile.write(msg.encode('utf-8'))
                        self.wfile.flush()
                except (BrokenPipeError, ConnectionResetError, socket.error):
                    pass
                return
        elif parsed.path.startswith('/api/events/'):
            event_id = parsed.path.split('/')[-1]
            evt = SHARED_EVENT_STORE.get_event(event_id)
            if evt:
                self._send_json(evt)
            else:
                self._send_json({'error': 'Event not found'}, status=404)
        elif parsed.path == '/api/weights/32':
            if os.path.exists(WEIGHTS_32_JSON_PATH):
                with open(WEIGHTS_32_JSON_PATH, 'rb') as f:
                    self.send_response(200)
                    self.send_header('Content-Type', 'application/json')
                    self.end_headers()
                    self.wfile.write(f.read())
                return
            else:
                self._send_json({'error': '32-feature weights not found'}, status=404)
        elif parsed.path == '/api/weights':
            if os.path.exists(WEIGHTS_JSON_PATH):
                with open(WEIGHTS_JSON_PATH, 'rb') as f:
                    self.send_response(200)
                    self.send_header('Content-Type', 'application/json')
                    self.end_headers()
                    self.wfile.write(f.read())
                return
            else:
                self._send_json({'error': 'Weights not found'}, status=404)
        else:
            super().do_GET()

    def do_POST(self):
        if not self._check_host():
            return
        parsed = urlparse(self.path)
        data = self._read_json_post_body(parsed.path)
        if data is None:
            return
        try:
            self._handle_post(parsed, data)
        except Exception as exc:
            self.log_error("Unexpected error in POST %s: %s", self.path, exc)
            self._send_json({'error': 'Internal server error'}, status=500)

    def _handle_post(self, parsed, data):
        if parsed.path == '/api/predict':
            features = data.get('features')
            if not isinstance(features, list) or len(features) != 8 or not all(_is_finite_number(x) for x in features):
                self._send_json({'error': 'features must be a list of 8 finite numbers'}, status=400)
                return
            res = run_python_ml_inference(features)
            self._send_json(res)
        elif parsed.path == '/api/ingest':
            # Accepts a WaveformFrame JSON payload from remote edge/acquisition adapters
            if not isinstance(data, dict):
                self._send_json({'error': 'Payload must be a JSON object'}, status=400)
                return
            try:
                frame = WaveformFrame.from_dict(data)
                with SOURCE_LOCK:
                    events = SHARED_PIPELINE.process_frame(frame)
                self._send_json({
                    'status': 'success',
                    'frame_sequence': frame.sequence_number,
                    'events_detected': len(events),
                    'event_ids': [e.event_id for e in events]
                })
            except Exception as e:
                self._send_json({'error': f'Failed to process waveform frame: {str(e)}'}, status=400)
        elif parsed.path in ('/api/ingest/chunk', '/api/ingest/simulink'):
            # Ingestion handler supporting both standard chunks and Simulink electrical stream chunks
            if not isinstance(data, dict):
                self._send_json({'error': 'Payload must be a JSON object'}, status=400)
                return

            is_simulink = (parsed.path == '/api/ingest/simulink') or (data.get('source') == 'simulink')

            if is_simulink:
                try:
                    # Validate all metadata and channels before mutating any state
                    seq_num = data.get('sequence_number', None)
                    if seq_num is not None and (
                        isinstance(seq_num, bool) or not isinstance(seq_num, int) or seq_num < 0
                    ):
                        raise ValueError('sequence_number must be null or a non-negative integer')

                    if 'sampling_rate_hz' in data:
                        sr_raw = data['sampling_rate_hz']
                        if not _is_finite_number(sr_raw) or not (1000.0 <= float(sr_raw) <= 100000.0):
                            raise ValueError('sampling_rate_hz must be a finite number between 1000 and 100000')
                        sampling_rate_hz = float(sr_raw)
                    else:
                        sampling_rate_hz = 5000.0

                    if 'nominal_frequency_hz' in data:
                        nf_raw = data['nominal_frequency_hz']
                        if not _is_finite_number(nf_raw) or not (40.0 <= float(nf_raw) <= 70.0):
                            raise ValueError('nominal_frequency_hz must be a finite number between 40 and 70')
                        nominal_frequency_hz = float(nf_raw)
                    else:
                        nominal_frequency_hz = 60.0

                    if 'device_id' in data:
                        device_id = data['device_id']
                        if not isinstance(device_id, str) or not (1 <= len(device_id) <= 64) or not device_id.isprintable():
                            raise ValueError('device_id must be a string of 1 to 64 printable characters')
                    else:
                        device_id = 'SIMULINK_IEEE9BUS_BUS5'

                    ts = data.get('timestamp_utc', None)
                    if ts is not None:
                        if not _is_finite_number(ts) or float(ts) < 0.0:
                            raise ValueError('timestamp_utc must be null or a finite non-negative number')
                        ts = float(ts)

                    validated_channels = _validate_three_phase_channels(data.get('channels'), max_pu=10.0)
                    current_raw = data['current_channels'] if 'current_channels' in data else data.get('currents')
                    validated_currents = _validate_current_channels(current_raw)
                except (ValueError, TypeError, OverflowError) as e:
                    self._send_json({'error': f'Simulink ingestion validation error: {str(e)}'}, status=400)
                    return

                # All validation passed: switch source (if needed), set rates, and ingest under SOURCE_LOCK
                try:
                    with SOURCE_LOCK:
                        if (
                            not isinstance(ACTIVE_ADAPTER, SimulinkAdapter)
                            or ACTIVE_ADAPTER.sampling_rate_hz != sampling_rate_hz
                            or ACTIVE_ADAPTER.nominal_frequency_hz != nominal_frequency_hz
                        ):
                            set_active_source(
                                "simulink",
                                sampling_rate_hz=sampling_rate_hz,
                                nominal_frequency_hz=nominal_frequency_hz,
                            )
                        ACTIVE_ADAPTER.device_id = device_id
                        SHARED_PIPELINE.device_id = device_id
                        if SHARED_PIPELINE.ring_buffer is not None:
                            SHARED_PIPELINE.ring_buffer.device_id = device_id

                        frame = ACTIVE_ADAPTER.ingest_chunk(
                            channels=validated_channels,
                            current_channels=validated_currents,
                            timestamp_utc=ts,
                            sequence_number=seq_num,
                        )
                        events = SHARED_PIPELINE.ingest_samples(
                            frame.phases,
                            timestamp_utc=frame.timestamp_utc,
                            sequence_number=frame.sequence_number,
                        )
                    first_ch_len = len(frame.phases["L1"])
                    dom_status = "MODEL_DOMAIN_MISMATCH" if abs(nominal_frequency_hz - 50.0) > 2.0 else "MODEL_COMPATIBLE"
                    self._send_json({
                        'status': 'success',
                        'source': 'simulink',
                        'device_id': device_id,
                        'sequence_number': frame.sequence_number,
                        'samples_ingested': first_ch_len,
                        'nominal_frequency_hz': nominal_frequency_hz,
                        'sampling_rate_hz': sampling_rate_hz,
                        'model_domain_status': dom_status,
                        'events_detected': len(events),
                        'event_ids': [e.event_id for e in events],
                        'telemetry': SHARED_PIPELINE.get_latest_telemetry()
                    })
                except (ValueError, TypeError, OverflowError) as e:
                    self._send_json({'error': f'Simulink ingestion validation error: {str(e)}'}, status=400)
                except Exception as e:
                    self._send_json({'error': f'Failed to process Simulink chunk: {str(e)}'}, status=500)
            else:
                # Standard legacy chunk ingestion
                try:
                    if 'is_raw_adc' in data:
                        is_raw_adc = data['is_raw_adc']
                        if not isinstance(is_raw_adc, bool):
                            raise ValueError('is_raw_adc must be a JSON boolean')
                    else:
                        is_raw_adc = False

                    with SOURCE_LOCK:
                        if is_raw_adc and not isinstance(ACTIVE_ADAPTER, HardwareAdapter):
                            raise ValueError('is_raw_adc=true requires an active HardwareAdapter')

                        ts = data.get('timestamp_utc', None)
                        if ts is not None:
                            if not _is_finite_number(ts) or float(ts) < 0.0:
                                raise ValueError('timestamp_utc must be null or a finite non-negative number')
                            ts = float(ts)

                        # Raw ADC counts bypass the 10 pu input limit, but calibrated values must still be <= 10 pu
                        validated_channels = _validate_three_phase_channels(
                            data.get('channels'),
                            max_pu=None if is_raw_adc else 10.0,
                        )

                        if is_raw_adc:
                            channels = ACTIVE_ADAPTER.calibration.raw_to_pu_frame({
                                ch: np.asarray(arr) for ch, arr in validated_channels.items()
                            })
                            for ch, arr in channels.items():
                                if not np.isfinite(arr).all() or np.any(np.abs(arr) > 10.0):
                                    raise ValueError(f"Calibrated channel '{ch}' exceeds 10.0 pu or is non-finite")
                            calibrated = True
                        else:
                            channels = {
                                ch: np.asarray(arr, dtype=np.float32)
                                for ch, arr in validated_channels.items()
                            }
                            calibrated = False

                        events = SHARED_PIPELINE.ingest_samples(channels, timestamp_utc=ts)
                    first_ch_len = len(next(iter(channels.values())))
                    self._send_json({
                        'status': 'success',
                        'samples_ingested': first_ch_len,
                        'is_raw_adc_calibrated': calibrated,
                        'events_detected': len(events),
                        'event_ids': [e.event_id for e in events],
                        'telemetry': SHARED_PIPELINE.get_latest_telemetry()
                    })
                except Exception as e:
                    self._send_json({'error': f'Failed to ingest sample chunk: {str(e)}'}, status=400)
        elif parsed.path == '/api/simulation/disturbance':
            # Control simulation / mock disturbance dynamically from UI
            phase = data.get('phase')
            dist = data.get('disturbance')
            if not isinstance(phase, str) or phase not in ('L1', 'L2', 'L3', 'ALL'):
                self._send_json({'error': "Invalid or missing 'phase'. Allowed: L1, L2, L3, ALL"}, status=400)
                return
            if not isinstance(dist, str) or dist not in CLASSES:
                self._send_json({'error': f"Invalid or missing 'disturbance'. Allowed: {', '.join(CLASSES)}"}, status=400)
                return
            try:
                if hasattr(ACTIVE_ADAPTER, 'set_phase_disturbance'):
                    ACTIVE_ADAPTER.set_phase_disturbance(phase, dist)
                    self._send_json({
                        'status': 'updated',
                        'phase': phase,
                        'disturbance': dist,
                        'source': getattr(ACTIVE_ADAPTER, 'source_type', 'unknown')
                    })
                else:
                    self._send_json({'error': 'Active adapter does not support dynamic disturbance injection'}, status=400)
            except Exception as e:
                self._send_json({'error': str(e)}, status=400)
        elif parsed.path == '/api/adapter/source':
            # Dynamically switch between acquisition sources
            source = data.get('source')
            if not isinstance(source, str) or not source.strip():
                self._send_json(
                    {'error': "Missing or invalid 'source'. Allowed: simulation, mock_hardware, simulink"},
                    status=400,
                )
                return
            try:
                set_active_source(source)
                self._send_json({
                    'status': 'source_switched',
                    'active_source': getattr(ACTIVE_ADAPTER, 'source_type', source),
                    'device_id': getattr(ACTIVE_ADAPTER, 'device_id', 'DEV_LOCAL')
                })
            except Exception as e:
                self._send_json({'error': str(e)}, status=400)
        else:
            self._send_json({'error': 'Endpoint not found'}, status=404)

    def _send_json(self, data, status=200):
        self.send_response(status)
        self.send_header('Content-Type', 'application/json')
        self.end_headers()
        self.wfile.write(json.dumps(data).encode('utf-8'))


def run_server(port=8500):
    bind_host = os.environ.get('PQD_BIND_HOST', '127.0.0.1').strip() or '127.0.0.1'
    if bind_host.lower() not in LOOPBACK_BIND_HOSTS:
        print(
            f"[PQD Server] WARNING: Binding to non-loopback host '{bind_host}'. "
            "Anyone on the network can read and change data!",
            file=sys.stderr,
        )
    server_address = (bind_host, port)
    httpd = ThreadingHTTPServer(server_address, PQDServerRequestHandler)
    display_host = 'localhost' if bind_host in LOOPBACK_BIND_HOSTS else bind_host
    print(f"\n========================================================")
    print(f"  PQD RETRO LABORATORY SERVER ONLINE AT: http://{display_host}:{port}")
    print(f"========================================================\n")
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\nShutting down server...")
        httpd.server_close()

if __name__ == '__main__':
    port = 8500
    if len(sys.argv) > 1:
        port = int(sys.argv[1])
    run_server(port)
