"""HTTP layer tests for server.py (R1, R2, N4)."""
import json
import socket
import threading
import time
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer

import pytest

import server
from server import PQDServerRequestHandler


@pytest.fixture(scope="module")
def live_server():
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), PQDServerRequestHandler)
    port = httpd.server_address[1]
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    time.sleep(0.1)
    yield f"http://127.0.0.1:{port}", ("127.0.0.1", port)
    httpd.shutdown()
    httpd.server_close()


def _raw_request(addr, raw_bytes: bytes) -> tuple[int, dict, bytes]:
    with socket.create_connection(addr, timeout=5.0) as sock:
        sock.sendall(raw_bytes)
        chunks = []
        while True:
            data = sock.recv(4096)
            if not data:
                break
            chunks.append(data)
    raw_resp = b"".join(chunks)
    head, _, body = raw_resp.partition(b"\r\n\r\n")
    lines = head.decode("latin-1").split("\r\n")
    status_code = int(lines[0].split(" ", 2)[1])
    headers = {}
    for line in lines[1:]:
        if ":" in line:
            k, v = line.split(":", 1)
            headers[k.strip().lower()] = v.strip()
    return status_code, headers, body


def _http_json(url, method="GET", body=None, headers=None):
    req = urllib.request.Request(url, data=body, method=method, headers=headers or {})
    try:
        with urllib.request.urlopen(req, timeout=5.0) as resp:
            return resp.status, dict(resp.headers), json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as err:
        return err.code, dict(err.headers), json.loads(err.read().decode("utf-8"))


def test_host_header_enforcement(live_server, monkeypatch):
    base_url, addr = live_server
    port = addr[1]

    status, _, data = _raw_request(
        addr,
        f"GET /api/health HTTP/1.1\r\nHost: evil.example.com:{port}\r\nConnection: close\r\n\r\n".encode(),
    )
    assert status == 403
    assert "error" in json.loads(data.decode("utf-8"))

    for valid_host in (f"localhost:{port}", f"127.0.0.1:{port}", f"[::1]:{port}"):
        status, _, _ = _raw_request(
            addr,
            f"GET /api/health HTTP/1.1\r\nHost: {valid_host}\r\nConnection: close\r\n\r\n".encode(),
        )
        assert status == 200

    monkeypatch.setenv("PQD_BIND_HOST", "0.0.0.0")
    status, _, _ = _raw_request(
        addr,
        f"GET /api/health HTTP/1.1\r\nHost: evil.example.com:{port}\r\nConnection: close\r\n\r\n".encode(),
    )
    assert status == 200


def test_no_wildcard_cors_anywhere(live_server):
    base_url, _ = live_server
    for path in ("/api/health", "/api/classes", "/api/weights", "/api/weights/32"):
        req = urllib.request.Request(f"{base_url}{path}")
        with urllib.request.urlopen(req, timeout=5.0) as resp:
            assert resp.headers.get("Access-Control-Allow-Origin") is None

    req = urllib.request.Request(f"{base_url}/api/stream/telemetry?iterations=1")
    with urllib.request.urlopen(req, timeout=5.0) as resp:
        assert resp.headers.get("Access-Control-Allow-Origin") is None

    status, headers, _ = _http_json(
        f"{base_url}/api/predict",
        method="POST",
        body=json.dumps({"features": [0.7, 1.1, 1.6, 2.4, 36.0, 50.0, 50.0, 45.0]}).encode(),
        headers={"Content-Type": "application/json"},
    )
    assert status == 200
    assert "Access-Control-Allow-Origin" not in headers


def test_post_raw_socket_rules(live_server):
    _, addr = live_server
    port = addr[1]

    # Unknown path -> 404 even before Content-Length check
    status, _, _ = _raw_request(
        addr,
        f"POST /api/does-not-exist HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\nConnection: close\r\n\r\n".encode(),
    )
    assert status == 404

    # Missing Content-Length -> 411
    status, _, _ = _raw_request(
        addr,
        f"POST /api/predict HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\nContent-Type: application/json\r\nConnection: close\r\n\r\n".encode(),
    )
    assert status == 411

    # Non-numeric Content-Length -> 400
    status, _, _ = _raw_request(
        addr,
        f"POST /api/predict HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\nContent-Length: abc\r\nContent-Type: application/json\r\nConnection: close\r\n\r\n".encode(),
    )
    assert status == 400

    # Negative Content-Length -> 400
    status, _, _ = _raw_request(
        addr,
        f"POST /api/predict HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\nContent-Length: -1\r\nContent-Type: application/json\r\nConnection: close\r\n\r\n".encode(),
    )
    assert status == 400

    # Too large (> 2 MiB) -> 413 without reading body
    too_big = 2 * 1024 * 1024 + 1
    status, _, _ = _raw_request(
        addr,
        f"POST /api/predict HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\nContent-Length: {too_big}\r\nContent-Type: application/json\r\nConnection: close\r\n\r\n".encode(),
    )
    assert status == 413


def test_post_content_type_and_json_rules(live_server):
    base_url, _ = live_server

    # Wrong Content-Type -> 415
    status, _, _ = _http_json(
        f"{base_url}/api/predict",
        method="POST",
        body=b'{"features": [1,2,3,4,5,6,7,8]}',
        headers={"Content-Type": "text/plain"},
    )
    assert status == 415

    # Content-Type with charset parameter -> allowed
    status, _, _ = _http_json(
        f"{base_url}/api/predict",
        method="POST",
        body=json.dumps({"features": [0.7, 1.1, 1.6, 2.4, 36.0, 50.0, 50.0, 45.0]}).encode(),
        headers={"Content-Type": "application/json; charset=utf-8"},
    )
    assert status == 200

    # Invalid JSON / non-UTF-8 / NaN / Infinity / non-object -> 400
    for bad_body in (
        b"{not json",
        b"\xff\xfe",
        b'{"features": [NaN, 1, 2, 3, 4, 5, 6, 7]}',
        b'{"features": [Infinity, 1, 2, 3, 4, 5, 6, 7]}',
        b'{"features": [-Infinity, 1, 2, 3, 4, 5, 6, 7]}',
        b"[1, 2, 3]",
        b'"just a string"',
    ):
        status, _, data = _http_json(
            f"{base_url}/api/predict",
            method="POST",
            body=bad_body,
            headers={"Content-Type": "application/json"},
        )
        assert status == 400
        assert "error" in data


def test_events_query_validation(live_server):
    base_url, _ = live_server

    bad_queries = [
        "limit=abc",
        "limit=0",
        "limit=501",
        "offset=abc",
        "offset=-1",
        "offset=1000001",
        "start_time_after=abc",
        "start_time_after=nan",
        "end_time_before=inf",
        "multi_phase_only=yes",
        "phase=L4",
        "phase=%25",
    ]
    for q in bad_queries:
        status, _, data = _http_json(f"{base_url}/api/events?{q}")
        assert status == 400, f"Expected 400 for {q}, got {status}"
        assert "error" in data

    status, _, data = _http_json(
        f"{base_url}/api/events?limit=10&offset=0&phase=L1&multi_phase_only=false"
    )
    assert status == 200
    assert data["limit"] == 10


def test_stream_telemetry_iterations_validation(live_server):
    base_url, _ = live_server
    for bad in ("abc", "0", "-1", "1001"):
        status, _, data = _http_json(f"{base_url}/api/stream/telemetry?iterations={bad}")
        assert status == 400
        assert "error" in data


def test_predict_features_validation(live_server):
    base_url, _ = live_server
    bad_payloads = [
        {},
        {"features": "12345678"},
        {"features": 5},
        {"features": [1, 2, 3]},
        {"features": [True, 1, 2, 3, 4, 5, 6, 7]},
        {"features": ["a", 1, 2, 3, 4, 5, 6, 7]},
    ]
    for payload in bad_payloads:
        status, _, data = _http_json(
            f"{base_url}/api/predict",
            method="POST",
            body=json.dumps(payload).encode(),
            headers={"Content-Type": "application/json"},
        )
        assert status == 400
        assert "error" in data


def test_unexpected_exception_returns_500_without_traceback(live_server, monkeypatch):
    base_url, _ = live_server

    def boom(*args, **kwargs):
        raise RuntimeError("secret_internal_path /tmp/boom")

    monkeypatch.setattr(server.SHARED_EVENT_STORE, "get_event_stats", boom)
    status, _, data = _http_json(f"{base_url}/api/events/stats")
    assert status == 500
    assert data == {"error": "Internal server error"}
    assert "Traceback" not in json.dumps(data)
