import json
import shutil
import subprocess
from pathlib import Path

import pytest


REPO_ROOT = Path(__file__).resolve().parent.parent
CHECK_SCRIPT = REPO_ROOT / "tests" / "web" / "math_sim_check.js"

MUST_PASS_CLASSES = ("Normal", "Sag", "Swell", "Harmonics", "Transient")
OTHER_CLASSES = ("Interruption", "Flicker", "Notch")
PHASES = ("ALL", "L2", "L3")


def test_web_math_sim_classification_and_features():
    node_bin = shutil.which("node")
    if node_bin is None:
        pytest.skip("node is not installed in this environment")

    proc = subprocess.run(
        [node_bin, str(CHECK_SCRIPT)],
        cwd=str(REPO_ROOT),
        capture_output=True,
        text=True,
        check=True,
    )
    data = json.loads(proc.stdout)

    counts = data["counts"]
    for phase in PHASES:
        for cls in MUST_PASS_CLASSES:
            assert counts[phase][cls].get(cls, 0) == 30, (
                f"{phase}/{cls} misclassified: {counts[phase][cls]}"
            )

        for feat in data["normal_features"][phase]:
            assert feat["duration"] == 0, f"{phase} Normal duration != 0: {feat}"
            assert 40.0 <= feat["snr"] <= 45.0, f"{phase} Normal SNR out of [40, 45]: {feat}"
            assert abs(feat["system_freq"] - 50.0) <= 0.1, (
                f"{phase} Normal system_freq not within 0.1 Hz of 50: {feat}"
            )

    # Record counts for the other three classes without asserting their predicted class
    other_summary = {
        phase: {cls: counts[phase][cls] for cls in OTHER_CLASSES} for phase in PHASES
    }
    print("Other classes counts:", json.dumps(other_summary))

    assert data["edge_cases"]["all_finite"], (
        f"Non-finite features detected: {data['edge_cases']['non_finite']}"
    )

    for entry in data["freq_checks"]:
        assert abs(entry["estimated"] - entry["freq"]) <= 0.05, (
            f"Frequency estimate out of 0.05 Hz tolerance: {entry}"
        )
