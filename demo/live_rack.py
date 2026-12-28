"""
Live Rack Replay Tool (demo.live_rack)
--------------------------------------
Replays recorded 60 Hz IEEE 9-bus Simulink waveforms from the test split
to POST /api/ingest/simulink in 250-sample (50 ms) chunks.

This tool replays recorded Simulink waveforms; it is not a running Simulink
model and not physical hardware.
"""

import argparse
import json
import os
import random
import select
import sys
import termios
import threading
import time
import tty
import urllib.error
import urllib.parse
import urllib.request
from typing import Any, Callable, Dict, List, Optional, Tuple

import numpy as np

DEFAULT_URL = "http://127.0.0.1:8500"
DEVICE_ID = "REPLAY_IEEE9BUS"
SAMPLING_RATE_HZ = 5000.0
NOMINAL_FREQ_HZ = 60.0
CHUNK_SAMPLES = 250
WINDOW_SAMPLES = 1000
CHUNK_PERIOD_S = CHUNK_SAMPLES / SAMPLING_RATE_HZ  # 0.05 s (50 ms)

LOCAL_HOSTS = frozenset({"127.0.0.1", "localhost", "::1", "[::1]"})

DISTURBANCE_CLASSES = [
    "Sag",
    "Swell",
    "Interruption",
    "Harmonics",
    "Flicker",
    "Notch",
    "Transient",
]
ALL_CLASSES = ["Normal"] + DISTURBANCE_CLASSES

KEY_TO_CLASS = {
    "0": "Normal",
    "1": "Sag",
    "2": "Swell",
    "3": "Interruption",
    "4": "Harmonics",
    "5": "Flicker",
    "6": "Notch",
    "7": "Transient",
}


def validate_target_url(url: str, allow_remote: bool = False) -> str:
    """Validates that the target URL is http(s) and local unless allow_remote=True."""
    parsed = urllib.parse.urlparse(url)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        raise ValueError(f"Invalid server URL: {url!r}")
    hostname = (parsed.hostname or "").lower()
    if not allow_remote and hostname not in LOCAL_HOSTS:
        raise ValueError(
            f"Refusing remote host {hostname!r} without --allow-remote"
        )
    return url.rstrip("/")


def load_test_windows(
    data_dir: str = os.path.join("data", "ieee9bus_60hz"),
    classes: Optional[List[str]] = None,
) -> Dict[str, np.ndarray]:
    """
    Loads only the 'waveforms' array (allow_pickle=False) for each class,
    restricted to the test split as defined in *_scenarios.json.
    """
    target_classes = classes or ALL_CLASSES
    loaded: Dict[str, np.ndarray] = {}
    for cls_name in target_classes:
        slug = cls_name.lower()
        npz_path = os.path.join(data_dir, slug, f"{slug}_waveforms.npz")
        scen_path = os.path.join(data_dir, slug, f"{slug}_scenarios.json")
        if not os.path.exists(npz_path):
            raise FileNotFoundError(f"Missing waveform archive: {npz_path}")

        with np.load(npz_path, allow_pickle=False) as archive:
            if "waveforms" not in archive.files:
                raise KeyError(f"'waveforms' array missing in {npz_path}")
            waveforms = np.asarray(archive["waveforms"], dtype=np.float32)

        test_indices: List[int] = []
        if os.path.exists(scen_path):
            with open(scen_path, "r", encoding="utf-8") as f:
                scenarios = json.load(f)
            if isinstance(scenarios, list) and len(scenarios) == len(waveforms):
                test_indices = [
                    i for i, s in enumerate(scenarios)
                    if isinstance(s, dict)
                    and s.get("dataset_partition", {}).get("split") == "test"
                ]

        if not test_indices:
            # Fallback to last 15% if scenario metadata is absent or mismatched
            start = max(0, int(len(waveforms) * 0.85))
            test_indices = list(range(start, len(waveforms)))

        loaded[cls_name] = waveforms[test_indices]
    return loaded


def select_window(
    windows_by_class: Dict[str, np.ndarray],
    cls_name: str,
    rng: random.Random,
) -> np.ndarray:
    """Selects a single (1000, 3) window for cls_name using rng."""
    pool = windows_by_class[cls_name]
    idx = rng.randrange(len(pool))
    return pool[idx]


def build_script_schedule(total_seconds: float) -> List[str]:
    """
    Builds a deterministic sequence of 200 ms windows covering all 7 disturbance
    classes spread evenly over total_seconds, with Normal first and last.
    """
    total_windows = max(15, int(round(total_seconds / 0.2)))
    n_dist = len(DISTURBANCE_CLASSES)
    n_gaps = n_dist + 1
    n_normal = total_windows - n_dist
    base_gap, rem = divmod(n_normal, n_gaps)

    schedule: List[str] = []
    for i in range(n_gaps):
        gap_len = base_gap + (1 if i < rem else 0)
        schedule.extend(["Normal"] * gap_len)
        if i < n_dist:
            schedule.append(DISTURBANCE_CLASSES[i])
    return schedule


def compute_report_metrics(
    chunks_sent: int,
    chunks_lost: int,
    late_chunks: int,
    rtts_ms: List[float],
    disturbance_first_sent: Dict[str, float],
    disturbance_first_seen: Dict[str, float],
    per_class_preds: Dict[str, Dict[str, int]],
    mixed_windows: int = 0,
) -> Dict[str, Any]:
    """Computes summary statistics for --report JSON."""
    if rtts_ms:
        arr = np.asarray(rtts_ms, dtype=np.float64)
        rtt_summary = {
            "median": round(float(np.median(arr)), 3),
            "p95": round(float(np.percentile(arr, 95)), 3),
            "max": round(float(np.max(arr)), 3),
        }
    else:
        rtt_summary = {"median": 0.0, "p95": 0.0, "max": 0.0}

    detection_latency_ms: Dict[str, Optional[float]] = {}
    for cls_name in DISTURBANCE_CLASSES:
        t_sent = disturbance_first_sent.get(cls_name)
        t_seen = disturbance_first_seen.get(cls_name)
        if t_sent is not None and t_seen is not None and t_seen >= t_sent:
            detection_latency_ms[cls_name] = round((t_seen - t_sent) * 1000.0, 2)
        else:
            detection_latency_ms[cls_name] = None

    return {
        "device_id": DEVICE_ID,
        "chunks_sent": chunks_sent,
        "chunks_lost": chunks_lost,
        "late_chunks": late_chunks,
        "round_trip_ms": rtt_summary,
        "detection_latency_ms": detection_latency_ms,
        "per_class_predictions": per_class_preds,
        "mixed_windows": mixed_windows,
        "model_labels_reliable": False,
        "model_labels_reason": (
            "The live model was trained on 50 Hz data (task T-010), "
            "so its class labels on 60 Hz waveforms are unreliable."
        ),
        "note": (
            "Replayed recorded 60 Hz IEEE 9-bus waveforms (not live Simulink or hardware). "
            "Browser drawing time is not included; clocks are from the same host."
        ),
    }


def post_chunk(
    base_url: str,
    window_chunk: np.ndarray,
    seq_num: int,
    timestamp_utc: float,
    timeout: float = 5.0,
) -> Dict[str, Any]:
    """Posts a single 250-sample 3-phase chunk to /api/ingest/simulink."""
    payload = {
        "device_id": DEVICE_ID,
        "sequence_number": seq_num,
        "timestamp_utc": timestamp_utc,
        "sampling_rate_hz": SAMPLING_RATE_HZ,
        "nominal_frequency_hz": NOMINAL_FREQ_HZ,
        "channels": {
            "L1": window_chunk[:, 0].tolist(),
            "L2": window_chunk[:, 1].tolist(),
            "L3": window_chunk[:, 2].tolist(),
        },
    }
    body = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(
        f"{base_url}/api/ingest/simulink",
        data=body,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


class TelemetryListener(threading.Thread):
    """Background SSE listener on /api/stream/telemetry."""

    def __init__(
        self,
        base_url: str,
        on_telemetry: Callable[[Dict[str, Any], float], None],
        stop_event: threading.Event,
    ):
        super().__init__(daemon=True)
        self.base_url = base_url
        self.on_telemetry = on_telemetry
        self.stop_event = stop_event
        self.error: Optional[str] = None

    def run(self) -> None:
        url = f"{self.base_url}/api/stream/telemetry"
        try:
            req = urllib.request.Request(url, method="GET")
            with urllib.request.urlopen(req, timeout=5.0) as resp:
                while not self.stop_event.is_set():
                    line = resp.readline()
                    if not line:
                        break
                    text = line.decode("utf-8", errors="replace").strip()
                    if text.startswith("data: "):
                        now = time.monotonic()
                        try:
                            data = json.loads(text[6:])
                            self.on_telemetry(data, now)
                        except json.JSONDecodeError:
                            pass
        except Exception as exc:
            if not self.stop_event.is_set():
                self.error = str(exc)


def run_replay(
    base_url: str,
    windows_by_class: Dict[str, np.ndarray],
    script_mode: Optional[str],
    seconds: float,
    seed: int,
    report_path: Optional[str],
    clock_fn: Callable[[], float] = time.monotonic,
    sleep_fn: Callable[[float], None] = time.sleep,
    post_fn: Callable[..., Dict[str, Any]] = post_chunk,
    listen_sse: bool = True,
) -> Dict[str, Any]:
    """Runs the paced replay loop (scripted or interactive) and returns the report."""
    rng = random.Random(seed)
    chunks_sent = 0
    chunks_lost = 0
    late_chunks = 0
    rtts_ms: List[float] = []
    disturbance_first_sent: Dict[str, float] = {}
    disturbance_first_seen: Dict[str, float] = {}
    disturbance_seq_range: Dict[str, Tuple[int, int]] = {}
    per_class_preds: Dict[str, Dict[str, int]] = {}
    seq_to_class: Dict[int, str] = {}
    seen_seqs: set = set()
    mixed_windows = 0
    state_lock = threading.Lock()

    def _on_telemetry(telem: Dict[str, Any], recv_mono: float) -> None:
        nonlocal mixed_windows
        last_seq = telem.get("last_sequence_number")
        if last_seq is None:
            return

        is_disturbed = telem.get("physical_status") == "ANOMALY" or any(
            isinstance(p, dict) and p.get("physical_status") == "DISTURBED"
            for p in telem.get("phases", {}).values()
        )
        phases = telem.get("phases", {})
        l1 = phases.get("L1", {})
        pred = l1.get("raw_model_prediction") or l1.get("classification")

        with state_lock:
            if last_seq in seen_seqs:
                return
            seen_seqs.add(last_seq)

            window_seqs = range(max(0, last_seq - 3), last_seq + 1)
            chunk_classes = {seq_to_class[s] for s in window_seqs if s in seq_to_class}
            if len(chunk_classes) > 1:
                mixed_windows += 1
            elif len(chunk_classes) == 1 and pred:
                truth = next(iter(chunk_classes))
                bucket = per_class_preds.setdefault(truth, {})
                bucket[pred] = bucket.get(pred, 0) + 1

            if is_disturbed:
                for cls_name, (first_s, last_s) in disturbance_seq_range.items():
                    if first_s <= last_seq <= last_s + 4 and cls_name not in disturbance_first_seen:
                        disturbance_first_seen[cls_name] = recv_mono

    stop_event = threading.Event()
    listener: Optional[TelemetryListener] = None
    if listen_sse:
        listener = TelemetryListener(base_url, _on_telemetry, stop_event)
        listener.start()

    schedule = build_script_schedule(seconds) if script_mode == "all" else None
    seq_num = 0
    start_mono = clock_fn()
    interactive_queue: List[str] = []

    old_term_settings = None
    if schedule is None:
        print("Interactive mode: 1-7 inject class, 0 Normal, q quit.")
        if sys.stdin.isatty():
            old_term_settings = termios.tcgetattr(sys.stdin.fileno())
            tty.setcbreak(sys.stdin.fileno())

    try:
        win_idx = 0
        while True:
            if schedule is not None:
                if win_idx >= len(schedule):
                    break
                cls_name = schedule[win_idx]
                win_idx += 1
            else:
                if sys.stdin.isatty():
                    rlist, _, _ = select.select([sys.stdin], [], [], 0.0)
                    if rlist:
                        ch = sys.stdin.read(1).strip().lower()
                        if ch == "q":
                            break
                        if ch in KEY_TO_CLASS:
                            interactive_queue.append(KEY_TO_CLASS[ch])
                cls_name = interactive_queue.pop(0) if interactive_queue else "Normal"

            window = select_window(windows_by_class, cls_name, rng)
            if cls_name in DISTURBANCE_CLASSES:
                with state_lock:
                    prev = disturbance_seq_range.get(cls_name)
                    if prev is None:
                        disturbance_seq_range[cls_name] = (seq_num, seq_num + 3)
                    else:
                        disturbance_seq_range[cls_name] = (prev[0], seq_num + 3)

            for chunk_offset in range(0, WINDOW_SAMPLES, CHUNK_SAMPLES):
                chunk = window[chunk_offset:chunk_offset + CHUNK_SAMPLES]
                deadline = start_mono + (seq_num + 1) * CHUNK_PERIOD_S
                now_before = clock_fn()
                if now_before > deadline:
                    late_chunks += 1
                else:
                    sleep_fn(deadline - now_before)

                with state_lock:
                    seq_to_class[seq_num] = cls_name

                if (
                    chunk_offset == 0
                    and cls_name in DISTURBANCE_CLASSES
                    and cls_name not in disturbance_first_sent
                ):
                    disturbance_first_sent[cls_name] = clock_fn()

                t0 = clock_fn()
                resp = post_fn(base_url, chunk, seq_num, time.time())
                t1 = clock_fn()
                rtts_ms.append((t1 - t0) * 1000.0)
                chunks_sent += 1

                if resp.get("sequence_number") != seq_num:
                    chunks_lost += 1

                if schedule is None and chunk_offset == 0:
                    telem = resp.get("telemetry", {})
                    l1_cls = telem.get("phases", {}).get("L1", {}).get("classification", "?")
                    print(f"Injected {cls_name} (seq={seq_num}) -> server L1={l1_cls}")

                seq_num += 1
    finally:
        if old_term_settings is not None:
            termios.tcsetattr(sys.stdin.fileno(), termios.TCSADRAIN, old_term_settings)
        stop_event.set()
        if listener is not None:
            listener.join(timeout=1.0)

    with state_lock:
        report = compute_report_metrics(
            chunks_sent=chunks_sent,
            chunks_lost=chunks_lost,
            late_chunks=late_chunks,
            rtts_ms=rtts_ms,
            disturbance_first_sent=disturbance_first_sent,
            disturbance_first_seen=disturbance_first_seen,
            per_class_preds=per_class_preds,
            mixed_windows=mixed_windows,
        )
    if report_path:
        with open(report_path, "w", encoding="utf-8") as f:
            json.dump(report, f, indent=2)
    return report


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Replay recorded IEEE 9-bus waveforms to PQD server.")
    parser.add_argument("--url", default=DEFAULT_URL, help="Target server base URL")
    parser.add_argument("--allow-remote", action="store_true", help="Allow non-loopback server URLs")
    parser.add_argument("--script", choices=["all"], default=None, help="Run scripted sequence of all classes")
    parser.add_argument("--seconds", type=float, default=24.0, help="Target duration for --script all")
    parser.add_argument("--seed", type=int, default=42, help="Random seed for repeatable window selection")
    parser.add_argument("--report", default=None, help="Write JSON summary report to FILE")
    args = parser.parse_args(argv)

    try:
        base_url = validate_target_url(args.url, allow_remote=args.allow_remote)
        windows = load_test_windows()
        run_replay(
            base_url=base_url,
            windows_by_class=windows,
            script_mode=args.script,
            seconds=args.seconds,
            seed=args.seed,
            report_path=args.report,
        )
        return 0
    except KeyboardInterrupt:
        return 0
    except (ValueError, FileNotFoundError, KeyError, urllib.error.URLError, urllib.error.HTTPError, OSError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
