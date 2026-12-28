import random
import numpy as np
import pytest

from demo.live_rack import (
    ALL_CLASSES,
    CHUNK_PERIOD_S,
    DISTURBANCE_CLASSES,
    build_script_schedule,
    compute_report_metrics,
    load_test_windows,
    run_replay,
    select_window,
    validate_target_url,
)


def test_validate_target_url_refuses_remote_by_default():
    assert validate_target_url("http://127.0.0.1:8500/") == "http://127.0.0.1:8500"
    assert validate_target_url("http://localhost:8500") == "http://localhost:8500"
    with pytest.raises(ValueError, match="--allow-remote"):
        validate_target_url("http://192.168.1.50:8500")
    assert (
        validate_target_url("http://192.168.1.50:8500", allow_remote=True)
        == "http://192.168.1.50:8500"
    )


def test_load_test_windows_and_seeded_selection():
    windows = load_test_windows(classes=["Normal", "Sag"])
    assert windows["Normal"].shape[1:] == (1000, 3)
    assert windows["Sag"].shape[1:] == (1000, 3)
    # Test split for Normal is 175 frames, Sag is 275 frames (from manifest/scenarios)
    assert len(windows["Normal"]) < 1120
    assert len(windows["Sag"]) < 1835

    w1 = select_window(windows, "Sag", random.Random(123))
    w2 = select_window(windows, "Sag", random.Random(123))
    assert np.array_equal(w1, w2)


def test_pacing_with_fake_clock_no_drift():
    fake_now = [100.0]
    sleeps = []
    sent_seqs = []

    def fake_clock():
        return fake_now[0]

    def fake_sleep(dt):
        sleeps.append(dt)
        fake_now[0] += dt

    def fake_post(base_url, chunk, seq_num, ts):
        sent_seqs.append(seq_num)
        fake_now[0] += 0.002  # 2 ms simulated HTTP RTT
        return {"sequence_number": seq_num, "telemetry": {"phases": {"L1": {"classification": "Normal"}}}}

    windows = {cls: np.zeros((2, 1000, 3), dtype=np.float32) for cls in ALL_CLASSES}
    report = run_replay(
        base_url="http://127.0.0.1:8500",
        windows_by_class=windows,
        script_mode="all",
        seconds=3.0,  # 15 windows * 4 chunks = 60 chunks
        seed=42,
        report_path=None,
        clock_fn=fake_clock,
        sleep_fn=fake_sleep,
        post_fn=fake_post,
        listen_sse=False,
    )
    assert report["chunks_sent"] == 60
    assert report["chunks_lost"] == 0
    assert report["late_chunks"] == 0
    assert sent_seqs == list(range(60))
    # Total elapsed time should be 60 * 0.05s + last 2ms RTT = 3.002s (no drift)
    assert abs((fake_now[0] - 100.0) - (60 * CHUNK_PERIOD_S + 0.002)) < 1e-6


def test_disturbance_first_sent_recorded_after_pacing_wait(monkeypatch):
    import demo.live_rack as lr

    fake_now = [100.0]
    post_times = []
    captured = {}

    def fake_clock():
        return fake_now[0]

    def fake_sleep(dt):
        fake_now[0] += dt

    def fake_post(base_url, chunk, seq_num, ts):
        post_times.append((seq_num, fake_now[0]))
        fake_now[0] += 0.002
        return {"sequence_number": seq_num, "telemetry": {"phases": {"L1": {"classification": "Normal"}}}}

    orig_compute = lr.compute_report_metrics

    def spy_compute(**kwargs):
        captured.update(kwargs["disturbance_first_sent"])
        return orig_compute(**kwargs)

    monkeypatch.setattr(lr, "compute_report_metrics", spy_compute)
    windows = {cls: np.zeros((2, 1000, 3), dtype=np.float32) for cls in ALL_CLASSES}
    run_replay(
        base_url="http://127.0.0.1:8500",
        windows_by_class=windows,
        script_mode="all",
        seconds=3.0,
        seed=42,
        report_path=None,
        clock_fn=fake_clock,
        sleep_fn=fake_sleep,
        post_fn=fake_post,
        listen_sse=False,
    )
    # First disturbance window starts at seq=4 (after Normal at seq 0..3); its POST time is after pacing sleep
    assert captured, "Expected disturbance_first_sent to be populated"
    first_seq = 4
    expected_post_time = dict(post_times)[first_seq]
    first_dist_time = min(captured.values())
    assert abs(first_dist_time - expected_post_time) < 1e-9


def test_compute_report_metrics_math():
    report = compute_report_metrics(
        chunks_sent=10,
        chunks_lost=1,
        late_chunks=2,
        rtts_ms=[1.0, 2.0, 3.0, 4.0, 10.0],
        disturbance_first_sent={"Sag": 10.0, "Swell": 20.0},
        disturbance_first_seen={"Sag": 10.045},
        per_class_preds={"Sag": {"Flicker": 3}},
    )
    assert report["chunks_sent"] == 10
    assert report["chunks_lost"] == 1
    assert report["late_chunks"] == 2
    assert report["round_trip_ms"]["median"] == 3.0
    assert report["round_trip_ms"]["max"] == 10.0
    assert report["detection_latency_ms"]["Sag"] == 45.0
    assert report["detection_latency_ms"]["Swell"] is None
    assert report["per_class_predictions"]["Sag"]["Flicker"] == 3
    assert report["mixed_windows"] == 0
    assert report["model_labels_reliable"] is False
    assert isinstance(report["model_labels_reason"], str) and report["model_labels_reason"]
    assert "Browser drawing time is not included" in report["note"]


def test_build_script_schedule_24s_even_spread():
    sched = build_script_schedule(24.0)
    assert len(sched) == 120
    assert sched[0] == "Normal"
    assert sched[-1] == "Normal"
    for cls_name in DISTURBANCE_CLASSES:
        assert cls_name in sched

    dist_indices = [i for i, c in enumerate(sched) if c != "Normal"]
    assert len(dist_indices) == 7
    gaps = [dist_indices[0]]
    gaps.extend(dist_indices[i + 1] - dist_indices[i] - 1 for i in range(len(dist_indices) - 1))
    gaps.append(len(sched) - 1 - dist_indices[-1])
    assert min(gaps) >= 5
    assert max(gaps) - min(gaps) <= 1


def test_telemetry_attribution_rules(monkeypatch):
    import demo.live_rack as lr

    emitted_events = []

    class FakeListener:
        def __init__(self, base_url, on_telemetry, stop_event):
            self.on_telemetry = on_telemetry

        def start(self):
            pass

        def join(self, timeout=None):
            for ev, ts in emitted_events:
                self.on_telemetry(ev, ts)

    monkeypatch.setattr(lr, "TelemetryListener", FakeListener)

    fake_now = [100.0]

    def fake_clock():
        return fake_now[0]

    def fake_sleep(dt):
        fake_now[0] += dt

    def fake_post(base_url, chunk, seq_num, ts):
        # Emit telemetry on the last chunk of each window or specific seqs
        return {"sequence_number": seq_num, "telemetry": {"phases": {"L1": {"classification": "Normal"}}}}

    # Schedule for 3.0s has 15 windows (60 chunks: seq 0..59).
    # Window 0: Normal (seq 0..3), Window 1: Sag (seq 4..7), Window 2: Normal (seq 8..11)
    # seq 5..7 + 8 is mixed (Sag + Normal)
    emitted_events.extend([
        ({"last_sequence_number": None, "physical_status": "ANOMALY", "phases": {"L1": {"classification": "Sag"}}}, 100.1),
        ({"last_sequence_number": 3, "physical_status": "NORMAL", "phases": {"L1": {"classification": "Normal"}}}, 100.2),
        # Duplicate of seq 3 (0.5s repeat) should be ignored
        ({"last_sequence_number": 3, "physical_status": "NORMAL", "phases": {"L1": {"classification": "Normal"}}}, 100.7),
        # Mixed window (seq 5..8 has Sag and Normal)
        ({"last_sequence_number": 8, "physical_status": "ANOMALY", "phases": {"L1": {"classification": "Sag"}}}, 100.45),
        # Out-of-range detection for Sag (last_dist_seq is 7, so 12 > 7 + 4)
        ({"last_sequence_number": 12, "physical_status": "ANOMALY", "phases": {"L1": {"classification": "Sag"}}}, 100.65),
    ])

    windows = {cls: np.zeros((2, 1000, 3), dtype=np.float32) for cls in ALL_CLASSES}
    report1 = run_replay(
        base_url="http://127.0.0.1:8500",
        windows_by_class=windows,
        script_mode="all",
        seconds=3.0,
        seed=42,
        report_path=None,
        clock_fn=fake_clock,
        sleep_fn=fake_sleep,
        post_fn=fake_post,
        listen_sse=True,
    )
    assert report1["per_class_predictions"]["Normal"] == {"Normal": 1}  # seq 3 (once)
    assert report1["mixed_windows"] == 2  # seq 8 (Sag+Normal) and seq 12 (Normal+Swell)
    # Sag was seen at seq 8 (4 <= 8 <= 7 + 4)
    assert report1["detection_latency_ms"]["Sag"] is not None

    # Second run with no events should reset all counters
    emitted_events.clear()
    report2 = run_replay(
        base_url="http://127.0.0.1:8500",
        windows_by_class=windows,
        script_mode="all",
        seconds=3.0,
        seed=42,
        report_path=None,
        clock_fn=fake_clock,
        sleep_fn=fake_sleep,
        post_fn=fake_post,
        listen_sse=True,
    )
    assert report2["mixed_windows"] == 0
    assert report2["per_class_predictions"] == {}
    assert report2["detection_latency_ms"]["Sag"] is None
