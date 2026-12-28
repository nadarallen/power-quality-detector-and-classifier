from pathlib import Path
import re


REPO_ROOT = Path(__file__).resolve().parent.parent
APP_JS = REPO_ROOT / "web" / "app.js"
INDEX_HTML = REPO_ROOT / "web" / "index.html"
LIVE_DEMO_MD = REPO_ROOT / "docs" / "LIVE_DEMO.md"


def test_replay_mode_text_and_ordering_helpers_present():
    js = APP_JS.read_text(encoding="utf-8")
    assert "function shouldAcceptTelemetry(nextTelem, prevTelem)" in js
    assert "nextTelem.processed_at < prevTelem.processed_at" in js
    assert "nextTelem.frames_processed < prevTelem.frames_processed" in js
    assert "function getTelemetryModeText(telem)" in js
    assert "REPLAY_IEEE9BUS" in js
    assert "REPLAYING RECORDED SIMULINK WAVEFORMS" in js


def test_sse_reconnect_and_polling_pause_present():
    js = APP_JS.read_text(encoding="utf-8")
    assert "Math.min(10000, sseRetryDelayMs * 2)" in js
    assert "if (sseConnected) return;" in js
    assert "no new data" in js
    assert "UNRELIABLE FOR 60 HZ" in js


def test_physical_status_before_prediction_in_html():
    html = INDEX_HTML.read_text(encoding="utf-8")
    banner_pos = html.find('id="val-result-banner"')
    pred_pos = html.find('id="val-predicted-name"')
    assert banner_pos != -1 and pred_pos != -1
    assert banner_pos < pred_pos


def test_live_demo_doc_under_90_lines():
    lines = LIVE_DEMO_MD.read_text(encoding="utf-8").splitlines()
    assert 0 < len(lines) <= 90


def test_replay_vs_simulink_card_and_domain_mismatch_confidence():
    html = INDEX_HTML.read_text(encoding="utf-8")
    js = APP_JS.read_text(encoding="utf-8")

    # HTML has ids for title, model line, and matlab commands so JS can toggle them
    assert 'id="simulink-card-title"' in html
    assert 'id="simulink-model-line"' in html
    assert 'id="simulink-matlab-commands"' in html

    # Replay mode updates title, source line, hides MATLAB commands, and sets injected condition
    assert "RECORDED WAVEFORMS (REPLAY)" in js
    assert "Source: recorded IEEE 9-bus Simulink runs" in js
    assert "simMatlabEl.hidden = isReplay;" in js
    assert "REPLAY: SEE THE RACK" in js

    # Switching back to real simulink restores original title, model line, and injected label
    assert "IEEE 9-BUS SIMULINK ACTIVE" in js
    assert "IEEE_9bus_PQD_HIL_R2025a.slx" in js
    assert "SIMULINK BUS 5" in js

    # Domain mismatch confidence shows "not meaningful at 60 Hz" and muted bar color
    assert "not meaningful at 60 Hz" in js
    assert "isDomainMismatch ? '#5c6b7a' : 'var(--crt-green)'" in js
