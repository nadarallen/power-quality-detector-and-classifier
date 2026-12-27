import json
import math
import threading
import urllib.error
import urllib.request
from http.server import HTTPServer

import pytest

import server
from storage.event_store import EventStore


@pytest.fixture
def live_server(tmp_path):
    orig_store = server.SHARED_EVENT_STORE
    orig_pipeline = server.SHARED_PIPELINE
    orig_adapter = server.ACTIVE_ADAPTER

    test_store = EventStore(db_path=str(tmp_path / "test_source.db"))
    server.SHARED_EVENT_STORE = test_store
    server.SHARED_PIPELINE.store = test_store
    server.set_active_source("simulation")

    httpd = HTTPServer(("127.0.0.1", 0), server.PQDServerRequestHandler)
    port = httpd.server_address[1]
    t = threading.Thread(target=httpd.serve_forever, daemon=True)
    t.start()
    yield f"http://127.0.0.1:{port}"

    httpd.shutdown()
    httpd.server_close()
    server.SHARED_EVENT_STORE = orig_store
    server.SHARED_PIPELINE = orig_pipeline
    server.ACTIVE_ADAPTER = orig_adapter


def _request(url, method="GET", body=None):
    data = json.dumps(body).encode("utf-8") if body is not None else None
    headers = {"Content-Type": "application/json"} if body is not None else {}
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=5) as resp:
            raw = resp.read().decode("utf-8")
            try:
                return resp.status, json.loads(raw)
            except json.JSONDecodeError:
                return resp.status, raw
    except urllib.error.HTTPError as e:
        raw = e.read().decode("utf-8")
        try:
            return e.code, json.loads(raw)
        except json.JSONDecodeError:
            return e.code, raw


def _sine_frame(freq_hz=50.0, fs_hz=5000.0, n=1000):
    t = [i / fs_hz for i in range(n)]
    return {
        "L1": [math.sin(2 * math.pi * freq_hz * ti) for ti in t],
        "L2": [math.sin(2 * math.pi * freq_hz * ti - 2 * math.pi / 3) for ti in t],
        "L3": [math.sin(2 * math.pi * freq_hz * ti + 2 * math.pi / 3) for ti in t],
    }


def test_source_switch_resets_telemetry_and_no_op_on_same_source(live_server):
    status, _ = _request(f"{live_server}/api/ingest", "POST", {"phases": _sine_frame(50.0)})
    assert status == 200

    _, tel_before = _request(f"{live_server}/api/telemetry")
    assert tel_before["frames_processed"] >= 1

    # Posting to the already-active source must not reset anything
    status, _ = _request(f"{live_server}/api/adapter/source", "POST", {"source": "simulation"})
    assert status == 200
    _, tel_same = _request(f"{live_server}/api/telemetry")
    assert tel_same["frames_processed"] == tel_before["frames_processed"]

    # Switching to simulink resets telemetry and updates both frequency keys
    status, _ = _request(f"{live_server}/api/adapter/source", "POST", {"source": "simulink"})
    assert status == 200
    _, tel_after = _request(f"{live_server}/api/telemetry")
    assert tel_after["source_type"] == "simulink"
    assert tel_after["frames_processed"] == 0
    assert tel_after["nominal_frequency"] == 60.0
    assert tel_after["nominal_frequency_hz"] == 60.0
    assert tel_after["sampling_rate"] == 5000.0
    assert tel_after["sampling_rate_hz"] == 5000.0


def test_adapter_source_requires_known_source(live_server):
    for bad in ({}, {"source": ""}, {"source": "unknown_src"}, {"source": 123}):
        status, body = _request(f"{live_server}/api/adapter/source", "POST", bad)
        assert status == 400
        assert "error" in body


def test_simulation_disturbance_validation(live_server):
    status, body = _request(
        f"{live_server}/api/simulation/disturbance",
        "POST",
        {"phase": "L1", "disturbance": "Sag"},
    )
    assert status == 200
    assert body["status"] == "updated"

    for bad in (
        {"phase": "L1", "disturbance": "NotAClass"},
        {"phase": "L4", "disturbance": "Sag"},
        {"phase": "L1"},
        {"disturbance": "Sag"},
    ):
        status, _ = _request(f"{live_server}/api/simulation/disturbance", "POST", bad)
        assert status == 400


def test_phase_filter_rejects_wildcards_at_store_level(tmp_path):
    store = EventStore(db_path=str(tmp_path / "store.db"))
    with pytest.raises(ValueError):
        store.query_events(phase="%")
    with pytest.raises(ValueError):
        store.count_events(phase="_1")


def test_weights_route_only_at_api_weights(live_server):
    status, body = _request(f"{live_server}/api/weights")
    assert status == 200
    assert "weights" in body

    status, _ = _request(f"{live_server}/anything/model_weights.json")
    assert status == 404


def test_health_model_from_weights(live_server, monkeypatch):
    status, body = _request(f"{live_server}/api/health")
    assert status == 200
    assert body["model"] == "MLP 8->64->32->8"

    monkeypatch.setattr(server, "WEIGHTS_DATA", None)
    status, body = _request(f"{live_server}/api/health")
    assert status == 200
    assert body["model"] == "not loaded"


def test_simulink_rate_change_rebuilds_and_same_rate_keeps_sequence(live_server):
    # 60 Hz first
    ch_60 = _sine_frame(60.0)
    status, body60 = _request(
        f"{live_server}/api/ingest/simulink",
        "POST",
        {"nominal_frequency_hz": 60.0, "sampling_rate_hz": 5000.0, "channels": ch_60},
    )
    assert status == 200
    assert body60["nominal_frequency_hz"] == 60.0

    # Switch to 50 Hz -> must rebuild adapter/buffer/engine
    ch_50 = _sine_frame(50.0)
    status, body50_a = _request(
        f"{live_server}/api/ingest/simulink",
        "POST",
        {"nominal_frequency_hz": 50.0, "sampling_rate_hz": 5000.0, "channels": ch_50},
    )
    assert status == 200
    assert body50_a["nominal_frequency_hz"] == 50.0
    assert body50_a["sequence_number"] == 1

    # Second chunk at 50 Hz -> must keep its sequence
    status, body50_b = _request(
        f"{live_server}/api/ingest/simulink",
        "POST",
        {"nominal_frequency_hz": 50.0, "sampling_rate_hz": 5000.0, "channels": ch_50},
    )
    assert status == 200
    assert body50_b["sequence_number"] == 2


def test_concurrent_ingest_and_source_switch(live_server):
    errors = []
    frame = _sine_frame(50.0)
    expected_device = {
        "mock_hardware": "MOCK_HW_GRID_NODE",
        "simulation": "SIM_GRID_NODE_1",
        "simulink": "SIMULINK_IEEE9BUS_BUS5",
    }

    def ingest_worker():
        for _ in range(10):
            try:
                status, _ = _request(
                    f"{live_server}/api/ingest",
                    "POST",
                    {"device_id": "INGEST_TEST_DEV", "phases": frame},
                )
                if status != 200:
                    errors.append(f"ingest status {status}")
            except Exception as e:
                errors.append(f"ingest exc: {e}")

    def switch_worker():
        for src in ("mock_hardware", "simulation", "simulink", "simulation") * 2:
            try:
                status, _ = _request(f"{live_server}/api/adapter/source", "POST", {"source": src})
                if status != 200:
                    errors.append(f"switch status {status}")
                    continue
                _, tel = _request(f"{live_server}/api/telemetry")
                got_src = tel.get("source_type")
                if got_src not in (src, "network"):
                    errors.append(f"unexpected source_type {got_src} after switch to {src}")
                elif got_src == src and tel.get("frames_processed", 0) == 0 and tel.get("device_id") != expected_device[src]:
                    errors.append(
                        f"fresh switch to {src} had stale device_id {tel.get('device_id')}"
                    )
            except Exception as e:
                errors.append(f"switch exc: {e}")

    t1 = threading.Thread(target=ingest_worker)
    t2 = threading.Thread(target=switch_worker)
    t1.start()
    t2.start()
    t1.join()
    t2.join()
    assert errors == []


def test_simulink_device_id_updates_telemetry(live_server):
    ch = _sine_frame(50.0)
    status, body1 = _request(
        f"{live_server}/api/ingest/simulink",
        "POST",
        {"device_id": "CUSTOM_BUS_9", "channels": ch},
    )
    assert status == 200
    assert body1["device_id"] == "CUSTOM_BUS_9"

    status, tel1 = _request(f"{live_server}/api/telemetry")
    assert status == 200
    assert tel1["device_id"] == "CUSTOM_BUS_9"

    status, body2 = _request(
        f"{live_server}/api/ingest/simulink",
        "POST",
        {"device_id": "CUSTOM_BUS_12", "channels": ch},
    )
    assert status == 200
    assert body2["device_id"] == "CUSTOM_BUS_12"

    status, tel2 = _request(f"{live_server}/api/telemetry")
    assert status == 200
    assert tel2["device_id"] == "CUSTOM_BUS_12"
