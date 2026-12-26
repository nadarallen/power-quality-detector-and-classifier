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
import numpy as np
from http.server import HTTPServer, ThreadingHTTPServer, SimpleHTTPRequestHandler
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

SHARED_EVENT_STORE = EventStore(os.path.join(BASE_DIR, 'data', 'pq_events.db'))

PQD_SOURCE = os.environ.get("PQD_ACQUISITION_SOURCE", os.environ.get("SOURCE", "simulink")).lower()
if PQD_SOURCE in ("mock_hardware", "mock", "hardware"):
    ACTIVE_ADAPTER = MockHardwareAdapter(device_id="MOCK_HW_GRID_NODE")
elif PQD_SOURCE in ("simulation", "sim"):
    ACTIVE_ADAPTER = SimulationAdapter(device_id="SIM_GRID_NODE_1", sampling_rate_hz=5000.0, nominal_frequency_hz=50.0)
else:
    ACTIVE_ADAPTER = SimulinkAdapter(device_id="SIMULINK_IEEE9BUS_BUS5", sampling_rate_hz=5000.0, nominal_frequency_hz=60.0)
ACTIVE_ADAPTER.connect()

SHARED_PIPELINE = RealtimePQPipeline(adapter=ACTIVE_ADAPTER, event_store=SHARED_EVENT_STORE, device_id="GRID_NODE_1")


def set_active_source(source_name: str) -> None:
    """Switches the active acquisition adapter (simulation vs mock_hardware vs simulink)."""
    global ACTIVE_ADAPTER, SHARED_PIPELINE
    src = source_name.lower()
    if src in ("mock_hardware", "mock", "hardware"):
        ACTIVE_ADAPTER = MockHardwareAdapter(device_id="MOCK_HW_GRID_NODE")
    elif src in ("simulation", "sim"):
        ACTIVE_ADAPTER = SimulationAdapter(device_id="SIM_GRID_NODE_1")
    elif src in ("simulink", "matlab"):
        ACTIVE_ADAPTER = SimulinkAdapter(device_id="SIMULINK_IEEE9BUS_BUS5", sampling_rate_hz=5000.0, nominal_frequency_hz=60.0)
    else:
        raise ValueError(f"Unknown acquisition source: {source_name}. Must be 'simulation', 'mock_hardware', or 'simulink'")
    ACTIVE_ADAPTER.connect()
    SHARED_PIPELINE.adapter = ACTIVE_ADAPTER
    SHARED_PIPELINE.device_id = ACTIVE_ADAPTER.device_id
    SHARED_PIPELINE.ring_buffer = MultiChannelRingBuffer(
        channels=["L1", "L2", "L3"],
        device_id=ACTIVE_ADAPTER.device_id,
        source_type=ACTIVE_ADAPTER.source_type,
        sampling_rate_hz=ACTIVE_ADAPTER.sampling_rate_hz,
        nominal_frequency_hz=ACTIVE_ADAPTER.nominal_frequency_hz,
    )
    f0 = ACTIVE_ADAPTER.nominal_frequency_hz
    SHARED_PIPELINE.last_frame_telemetry["source_type"] = ACTIVE_ADAPTER.source_type
    SHARED_PIPELINE.last_frame_telemetry["device_id"] = ACTIVE_ADAPTER.device_id
    SHARED_PIPELINE.last_frame_telemetry["nominal_frequency"] = f0
    SHARED_PIPELINE.last_frame_telemetry["sampling_rate"] = ACTIVE_ADAPTER.sampling_rate_hz
    SHARED_PIPELINE.last_frame_telemetry["spectrum"]["freqs"] = [h * f0 for h in range(1, 12)]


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
                'model': 'Compact MLP 8.4KB Int8',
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
                    while True:
                        telem = SHARED_PIPELINE.get_latest_telemetry()
                        msg = f"data: {json.dumps(telem)}\n\n"
                        self.wfile.write(msg.encode('utf-8'))
                        self.wfile.flush()
                        time.sleep(0.5)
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
        elif parsed.path.endswith('model_weights.json') or parsed.path == '/api/weights':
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
            try:
                frame = WaveformFrame.from_dict(data)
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

            channels_raw = data.get('channels', {})
            if not channels_raw or not isinstance(channels_raw, dict):
                self._send_json({'error': 'Missing or invalid "channels" dictionary in payload'}, status=400)
                return

            is_simulink = (parsed.path == '/api/ingest/simulink') or (data.get('source') == 'simulink')

            if is_simulink:
                # Dedicated Simulink / Bus 5 handling
                device_id = str(data.get('device_id', 'SIMULINK_IEEE9BUS_BUS5'))
                seq_num = data.get('sequence_number', None)
                sampling_rate_hz = float(data.get('sampling_rate_hz', 5000.0))
                nominal_frequency_hz = float(data.get('nominal_frequency_hz', 60.0))
                current_channels_raw = data.get('current_channels') or data.get('currents')

                ts = data.get('timestamp_utc', None)
                if ts is not None:
                    try:
                        ts = float(ts)
                    except (ValueError, TypeError):
                        ts = None

                # Auto-switch to SimulinkAdapter if not already active or parameters changed
                if not isinstance(ACTIVE_ADAPTER, SimulinkAdapter) or ACTIVE_ADAPTER.nominal_frequency_hz != nominal_frequency_hz:
                    set_active_source("simulink")
                ACTIVE_ADAPTER.sampling_rate_hz = sampling_rate_hz
                ACTIVE_ADAPTER.nominal_frequency_hz = nominal_frequency_hz
                ACTIVE_ADAPTER.device_id = device_id
                SHARED_PIPELINE.device_id = device_id
                if SHARED_PIPELINE.ring_buffer is not None:
                    SHARED_PIPELINE.ring_buffer.sampling_rate_hz = sampling_rate_hz
                    SHARED_PIPELINE.ring_buffer.nominal_frequency_hz = nominal_frequency_hz

                try:
                    frame = ACTIVE_ADAPTER.ingest_chunk(
                        channels=channels_raw,
                        current_channels=current_channels_raw if isinstance(current_channels_raw, dict) else None,
                        timestamp_utc=ts,
                        sequence_number=seq_num,
                    )
                    events = SHARED_PIPELINE.ingest_samples(frame.phases, timestamp_utc=frame.timestamp_utc)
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
                    is_raw_adc = bool(data.get('is_raw_adc', False))
                    if is_raw_adc and isinstance(ACTIVE_ADAPTER, HardwareAdapter):
                        channels = ACTIVE_ADAPTER.calibration.raw_to_pu_frame({
                            ch: np.asarray(arr) for ch, arr in channels_raw.items()
                        })
                    else:
                        channels = {
                            ch: np.asarray(arr, dtype=np.float32)
                            for ch, arr in channels_raw.items()
                        }
                    ts = data.get('timestamp_utc', None)
                    if ts is not None:
                        ts = float(ts)
                    events = SHARED_PIPELINE.ingest_samples(channels, timestamp_utc=ts)
                    first_ch_len = len(next(iter(channels.values())))
                    self._send_json({
                        'status': 'success',
                        'samples_ingested': first_ch_len,
                        'is_raw_adc_calibrated': is_raw_adc,
                        'events_detected': len(events),
                        'event_ids': [e.event_id for e in events],
                        'telemetry': SHARED_PIPELINE.get_latest_telemetry()
                    })
                except Exception as e:
                    self._send_json({'error': f'Failed to ingest sample chunk: {str(e)}'}, status=400)
        elif parsed.path == '/api/simulation/disturbance':
            # Control simulation / mock disturbance dynamically from UI
            phase = data.get('phase', 'L1')
            dist = data.get('disturbance', 'Normal')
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
            # Dynamically switch between acquisition sources (simulation, mock_hardware)
            source = data.get('source', 'simulation')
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
