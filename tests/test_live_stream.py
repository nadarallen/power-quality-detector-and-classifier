import json
import os
import signal
import socket
import subprocess
import sys
import tempfile
import time
import urllib.request

import numpy as np
import pytest


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _wait_for_health(port: int, timeout: float = 10.0) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/health", timeout=1.0) as r:
                if r.status == 200:
                    return
        except OSError:
            time.sleep(0.1)
    raise RuntimeError(f"Server on port {port} did not become healthy")


def _post_simulink_chunk(port: int, seq: int, n: int = 250) -> dict:
    t = np.linspace(0, n / 5000.0, n, endpoint=False)
    sig = (0.83 * np.sin(2 * np.pi * 60.0 * t)).tolist()
    payload = {
        "device_id": "TEST_RACK",
        "sequence_number": seq,
        "sampling_rate_hz": 5000.0,
        "nominal_frequency_hz": 60.0,
        "channels": {"L1": sig, "L2": sig, "L3": sig},
    }
    req = urllib.request.Request(
        f"http://127.0.0.1:{port}/api/ingest/simulink",
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=5.0) as r:
        return json.loads(r.read().decode("utf-8"))


def test_hop_samples_validation():
    with tempfile.TemporaryDirectory() as d:
        db_path = os.path.join(d, "test_val.db")
        env_bad = dict(os.environ, PQD_EVENT_DB=db_path, PQD_HOP_SAMPLES="10")
        r = subprocess.run(
            [sys.executable, "-c", "import server"],
            env=env_bad,
            capture_output=True,
            text=True,
            timeout=10,
        )
        assert r.returncode != 0
        assert "PQD_HOP_SAMPLES" in r.stderr

        env_non_int = dict(os.environ, PQD_EVENT_DB=db_path, PQD_HOP_SAMPLES="abc")
        r2 = subprocess.run(
            [sys.executable, "-c", "import server"],
            env=env_non_int,
            capture_output=True,
            text=True,
            timeout=10,
        )
        assert r2.returncode != 0
        assert "PQD_HOP_SAMPLES" in r2.stderr


def test_live_stream_push_latency_and_slow_client_and_iterations():
    with tempfile.TemporaryDirectory() as d:
        port = _free_port()
        db_path = os.path.join(d, "test_stream.db")
        env = dict(os.environ, PQD_EVENT_DB=db_path, PQD_HOP_SAMPLES="250")
        srv = subprocess.Popen(
            [sys.executable, "server.py", str(port)],
            env=env,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        try:
            _wait_for_health(port)

            # 1. iterations=2 behaves as before
            with urllib.request.urlopen(
                f"http://127.0.0.1:{port}/api/stream/telemetry?iterations=2", timeout=5.0
            ) as resp:
                lines = [ln.decode("utf-8").strip() for ln in resp.readlines() if ln.strip()]
            assert len(lines) == 2
            assert lines[0].startswith("data: ")

            # 2. Open a slow client that connects and does not drain immediately
            slow_sock = socket.create_connection(("127.0.0.1", port), timeout=5.0)
            slow_sock.sendall(
                f"GET /api/stream/telemetry HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\n\r\n".encode("ascii")
            )

            # 3. Open a fast SSE client, ingest 4 chunks (1000 samples) to complete first window
            with urllib.request.urlopen(
                f"http://127.0.0.1:{port}/api/stream/telemetry", timeout=5.0
            ) as sse:
                # Read initial snapshot
                initial_line = b""
                while not initial_line.startswith(b"data: "):
                    initial_line = sse.readline()

                for seq in range(3):
                    _post_simulink_chunk(port, seq)

                t_send = time.monotonic()
                _post_simulink_chunk(port, 3)

                # Next SSE message should arrive in < 0.3 s
                msg_line = b""
                while not msg_line.startswith(b"data: "):
                    msg_line = sse.readline()
                latency = time.monotonic() - t_send
                assert latency < 0.3, f"SSE push took {latency:.3f}s"

                telem = json.loads(msg_line.decode("utf-8")[6:])
                assert telem["last_sequence_number"] == 3
                assert isinstance(telem["processed_at"], float)

            slow_sock.close()
            assert os.path.getsize(db_path) > 0
        finally:
            srv.send_signal(signal.SIGINT)
            srv.wait(timeout=10)
