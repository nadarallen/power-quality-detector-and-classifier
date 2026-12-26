"""Ingest validation tests for server.py (T-008 part 2: N1, N2, N3, R5)."""
import json
import threading
import time
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer

import pytest

import server
from server import PQDServerRequestHandler


CH_GOOD = {
    "L1": [0.0, 0.5, 0.0, -0.5] * 25,
    "L2": [0.5, 0.0, -0.5, 0.0] * 25,
    "L3": [-0.5, 0.0, 0.5, 0.0] * 25,
}


@pytest.fixture(scope="module")
def live_server():
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), PQDServerRequestHandler)
    port = httpd.server_address[1]
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    time.sleep(0.1)
    yield f"http://127.0.0.1:{port}"
    httpd.shutdown()
    httpd.server_close()


def _http_json(url, method="GET", payload=None):
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    headers = {"Content-Type": "application/json"} if payload is not None else {}
    req = urllib.request.Request(url, data=data, method=method, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=5.0) as resp:
            return resp.status, json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as err:
        return err.code, json.loads(err.read().decode("utf-8"))


def _strip_time_fields(obj, extra_fields=()):
    if isinstance(obj, dict):
        return {
            k: _strip_time_fields(v, extra_fields=extra_fields)
            for k, v in obj.items()
            if k not in ("timestamp_utc", "uptime_s", "last_update_utc", "server_time_utc")
            and k not in extra_fields
        }
    if isinstance(obj, list):
        return [_strip_time_fields(v, extra_fields=extra_fields) for v in obj]
    return obj


def _snapshot(base_url):
    _, health = _http_json(f"{base_url}/api/health")
    _, telemetry = _http_json(f"{base_url}/api/telemetry")
    return _strip_time_fields(health, extra_fields=("timestamp",)), _strip_time_fields(telemetry)


@pytest.mark.parametrize(
    "bad_payload",
    [
        {"channels": CH_GOOD, "sequence_number": "x"},
        {"channels": CH_GOOD, "sequence_number": True},
        {"channels": CH_GOOD, "sequence_number": -1},
        {"channels": CH_GOOD, "sampling_rate_hz": "abc"},
        {"channels": CH_GOOD, "sampling_rate_hz": -1},
        {"channels": CH_GOOD, "sampling_rate_hz": 500},
        {"channels": CH_GOOD, "sampling_rate_hz": 200000},
        {"channels": CH_GOOD, "nominal_frequency_hz": None},
        {"channels": CH_GOOD, "nominal_frequency_hz": 10},
        {"channels": CH_GOOD, "nominal_frequency_hz": 100},
        {"channels": CH_GOOD, "device_id": ""},
        {"channels": CH_GOOD, "device_id": "x" * 65},
        {"channels": CH_GOOD, "device_id": "bad\nid"},
        {"channels": CH_GOOD, "timestamp_utc": "not-a-number"},
        {"channels": CH_GOOD, "timestamp_utc": -5.0},
        {"channels": {"L1": [0.1] * 10, "L2": [0.1] * 10}},
        {"channels": {"L1": [], "L2": [], "L3": []}},
        {"channels": {"L1": [0.1] * 10, "L2": [0.1] * 9, "L3": [0.1] * 10}},
        {"channels": {"L1": [15.0] * 10, "L2": [0.1] * 10, "L3": [0.1] * 10}},
        {"channels": {"L1": [None] * 10, "L2": [0.1] * 10, "L3": [0.1] * 10}},
        {"channels": CH_GOOD, "current_channels": "bad"},
        {"channels": CH_GOOD, "current_channels": {"Ia": [None] * 10}},
    ],
)
def test_simulink_rejects_invalid_and_preserves_state(live_server, bad_payload):
    before = _snapshot(live_server)
    status, body = _http_json(f"{live_server}/api/ingest/simulink", method="POST", payload=bad_payload)
    assert status == 400
    assert "error" in body
    after = _snapshot(live_server)
    assert after == before


def test_simulink_recovery_and_sequence_after_refusal(live_server):
    # Refused string sequence_number must not break subsequent chunks
    status, _ = _http_json(
        f"{live_server}/api/ingest/simulink",
        method="POST",
        payload={"channels": CH_GOOD, "sequence_number": "x"},
    )
    assert status == 400

    # Good numbered chunk works
    status, body = _http_json(
        f"{live_server}/api/ingest/simulink",
        method="POST",
        payload={"channels": CH_GOOD, "sequence_number": 7},
    )
    assert status == 200
    assert body["sequence_number"] == 7

    # Chunk without sequence_number after a numbered one works
    status, body = _http_json(
        f"{live_server}/api/ingest/simulink",
        method="POST",
        payload={"channels": CH_GOOD},
    )
    assert status == 200
    assert body["sequence_number"] == 8


def test_matlab_client_payload_shape_accepted(live_server):
    # Matches integration/matlab/pqd_stream_client.m payload shape
    payload = {
        "source": "simulink",
        "device_id": "SIMULINK_IEEE9BUS_BUS5",
        "sequence_number": 1,
        "timestamp_utc": 1700000000.0,
        "sampling_rate_hz": 5000.0,
        "nominal_frequency_hz": 60.0,
        "channels": CH_GOOD,
        "current_channels": {
            "Ia": [12.0] * 100,
            "Ib": [-6.0] * 100,
            "Ic": [-6.0] * 100,
        },
    }
    status, body = _http_json(f"{live_server}/api/ingest/simulink", method="POST", payload=payload)
    assert status == 200
    assert body["status"] == "success"
    assert body["samples_ingested"] == 100


def test_raw_adc_refused_without_hardware_and_honest_flag(live_server):
    _http_json(f"{live_server}/api/adapter/source", method="POST", payload={"source": "simulation"})
    before = _snapshot(live_server)

    status, body = _http_json(
        f"{live_server}/api/ingest/chunk",
        method="POST",
        payload={"channels": {"L1": [2048] * 10, "L2": [2048] * 10, "L3": [2048] * 10}, "is_raw_adc": True},
    )
    assert status == 400
    assert _snapshot(live_server) == before

    status, _ = _http_json(
        f"{live_server}/api/ingest/chunk",
        method="POST",
        payload={"channels": CH_GOOD, "is_raw_adc": "false"},
    )
    assert status == 400
    assert _snapshot(live_server) == before

    status, body = _http_json(
        f"{live_server}/api/ingest/chunk",
        method="POST",
        payload={"channels": CH_GOOD, "is_raw_adc": False},
    )
    assert status == 200
    assert body["is_raw_adc_calibrated"] is False


@pytest.mark.parametrize(
    "bad_frame",
    [
        {},
        {"phases": {"L1": [50.0] * 100, "L2": [0.1] * 100, "L3": [0.1] * 100}, "sampling_rate_hz": 5000.0},
        {"phases": {"L1": [0.1] * 10, "L2": [0.1] * 9, "L3": [0.1] * 10}, "sampling_rate_hz": 5000.0},
        {"phases": {"L1": [None] * 10, "L2": [0.1] * 10, "L3": [0.1] * 10}, "sampling_rate_hz": 5000.0},
        {"phases": {"L1": [0.1] * 10, "L2": [0.1] * 10}, "sampling_rate_hz": 5000.0},
    ],
)
def test_ingest_frame_rejects_invalid_and_preserves_state(live_server, bad_frame):
    before = _snapshot(live_server)
    status, body = _http_json(f"{live_server}/api/ingest", method="POST", payload=bad_frame)
    assert status == 400
    assert "error" in body
    assert _snapshot(live_server) == before


def test_ingest_frame_accepts_clipped_hardware_frame(live_server):
    clipped_frame = {
        "timestamp_utc": 1700000000.0,
        "sampling_rate_hz": 5000.0,
        "nominal_frequency_hz": 50.0,
        "source_type": "hardware",
        "device_id": "HW_01",
        "sequence_number": 1,
        "phases": CH_GOOD,
        "channels": {
            "L1": {"channel_id": "L1", "phase": "L1", "is_saturated": True},
            "L2": {"channel_id": "L2", "phase": "L2", "is_saturated": False},
            "L3": {"channel_id": "L3", "phase": "L3", "is_saturated": False},
        },
    }
    status, body = _http_json(f"{live_server}/api/ingest", method="POST", payload=clipped_frame)
    assert status == 200
    assert body["status"] == "success"
