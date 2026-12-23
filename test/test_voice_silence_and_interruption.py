"""
Tests for Liseth Voice Interruption, Silence Commands ("cállate", "deja de hablar"),
and HTTP Client Lifecycle Hardening.
"""
from unittest.mock import Mock
import numpy as np
import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.services.brain_router import brain_router, detect_direct_intent, GEMINI_PRIORITY_MODELS
from app.services.action_dispatcher import ActionDispatcher
from app.services.voice_engine import voice_engine
from app.services.audio_manager import audio_manager

from app.config import settings

pytestmark = pytest.mark.usefixtures("simulated_voice_io")
client = TestClient(app)


@pytest.fixture(autouse=True, scope="module")
def owner_login():
    assert client.post("/api/auth/login", json={"pin": settings.JARVIS_ACCESS_PIN}).status_code == 200


def test_gemini_configured_model_order():
    """Verify that configured models (3.1-flash-lite, 2.5-flash, 2.0-flash) are prioritized first."""
    assert GEMINI_PRIORITY_MODELS[0] == "gemini-3.1-flash-lite"
    assert "gemini-2.5-flash" in GEMINI_PRIORITY_MODELS[:4]
    assert "gemini-2.0-flash" in GEMINI_PRIORITY_MODELS[:4]


def test_detect_direct_intent_silence_and_callate():
    """Verify 'cállate', 'silencio', 'deja de hablar', etc. trigger immediate stop_speaking intent."""
    triggers = [
        "cállate",
        "callate",
        "cállate ya",
        "callate ya",
        "deja de hablar",
        "para de hablar",
        "no hables",
        "no hables más",
        "silencio liseth",
        "liseth cállate",
        "liseth callate",
        "shh",
        "shhh",
    ]
    for phrase in triggers:
        res = detect_direct_intent(phrase)
        assert res is not None, f"Failed to detect intent for: '{phrase}'"
        tool_name, args, text = res
        assert tool_name == "stop_speaking", f"Expected 'stop_speaking' for '{phrase}', got '{tool_name}'"
        assert args.get("action") == "stop_speaking"


@pytest.mark.asyncio
async def test_action_dispatcher_stop_speaking():
    """Verify ActionDispatcher handles 'stop_speaking' gracefully."""
    dispatcher = ActionDispatcher()
    res = await dispatcher.execute_tool("stop_speaking", {})
    assert "silencio" in res.lower()
    assert voice_engine.is_speaking is False


def test_voice_engine_stop_speaking_method():
    """Verify VoiceEngine.stop_speaking() sets flags and emits SSE event."""
    voice_engine.is_speaking = True
    voice_engine._stop_requested = False

    events = []
    # Temporary broadcast interceptor
    orig_broadcast = voice_engine.broadcast_event
    voice_engine.broadcast_event = lambda ev, data: events.append((ev, data))
    try:
        voice_engine.stop_speaking()
        assert voice_engine.is_speaking is False
        assert voice_engine._stop_requested is True
        event_types = [e[0] for e in events]
        assert "stop_speaking" in event_types
        assert "speaking" in event_types
    finally:
        voice_engine.broadcast_event = orig_broadcast


@pytest.mark.parametrize("words,active_turn,should_stop", [
    ("Liseth, silencio", "actual", True),
    ("lizeth silencio", "actual", True),
    ("silencio", "actual", True),
    ("Liseth, silencio", "anterior", False),
    ("necesito silencio para leer", "actual", False),
    ("en la historia le pidió a Liseth silencio", "actual", False),
])
def test_spoken_interruption_only_stops_current_answer(monkeypatch, words, active_turn, should_stop):
    import importlib
    module = importlib.import_module("app.services.voice_engine")
    monkeypatch.setattr(module, "transcribe", lambda audio, allow_remote: words)
    monkeypatch.setattr(audio_manager, "is_playing", lambda: True)
    stop = Mock()
    monkeypatch.setattr(audio_manager, "stop", stop)
    monkeypatch.setattr(voice_engine, "is_speaking", True)
    monkeypatch.setattr(voice_engine, "is_running", True)
    monkeypatch.setattr(voice_engine, "current_execution_token", "actual")
    voice_engine.set_state("SPEAKING")
    voice_engine._check_and_handle_interrupt(
        np.zeros(16000, dtype=np.int16), voice_engine._capture_session, active_turn
    )
    if should_stop:
        stop.assert_called_once_with(interrupted=True)
        assert voice_engine.state == "LISTENING"
        assert voice_engine.current_execution_token is None
    else:
        stop.assert_not_called()
        assert voice_engine.state == "SPEAKING"


def test_api_voice_stop_endpoint():
    """Verify POST /api/voice/stop endpoint halts speaking with 200 OK for an authenticated owner."""
    voice_engine.is_speaking = True
    res = client.post("/api/voice/stop")
    assert res.status_code == 200
    data = res.json()
    assert data.get("ok") is True
    assert data.get("stopped") is True
    assert voice_engine.is_speaking is False


def test_google_consent_is_explicit_and_scoped_to_one_capture(simulated_voice_io):
    path = "/api/voice/state"
    listening = {"state": "LISTENING"}
    consent = {**listening, "allow_remote": True}
    assert client.post(path, json={**listening, "allow_remote": "true"}).status_code == 422
    simulated_voice_io.assert_not_called()
    assert client.post(path, json=listening).json()["remoteAllowed"] is False
    assert client.post(path, json=consent).status_code == 409
    assert not voice_engine.remote_allowed
    assert not client.post(path, json={"state": "IDLE"}).json()["remoteAllowed"]
    assert client.post(path, json=consent).json()["remoteAllowed"] is True
    assert client.post("/api/voice/stop").json()["remoteAllowed"] is True
    assert client.post(path, json=listening).status_code == 409
    assert client.get(path).json()["remoteAllowed"] is True
    assert not client.post(path, json={"state": "PAUSED"}).json()["remoteAllowed"]
    assert not client.post("/api/voice/toggle").json()["remoteAllowed"]


def test_stale_recording_cannot_borrow_new_sessions_google_consent(monkeypatch):
    recognize = Mock(return_value="silencio")
    monkeypatch.setattr("app.services.voice_engine.transcribe", recognize)
    assert voice_engine.start()
    session = voice_engine._capture_session
    voice_engine.stop()
    assert voice_engine.start(allow_remote=True)
    signal = np.full(16000, 750, dtype=np.int16)
    voice_engine._process_speech(signal, session)
    voice_engine._check_and_handle_interrupt(signal, session, voice_engine.current_execution_token)
    recognize.assert_not_called()


def test_open_failure_discards_google_consent(monkeypatch):
    monkeypatch.setattr("app.services.voice_engine.microphone_manager.start_capture", lambda: False)
    result = client.post("/api/voice/state", json={"state": "LISTENING", "allow_remote": True})
    assert result.status_code == 503
    assert not voice_engine.remote_allowed and not voice_engine._allow_remote


def test_interrupt_button_preserves_microphone(simulated_voice_io):
    assert client.post("/api/voice/state", json={"state": "LISTENING"}).json()["isRunning"]
    voice_engine.current_execution_token = "pensando"
    voice_engine.is_thinking = True
    voice_engine.set_state("THINKING")
    stopped = client.post("/api/voice/stop").json()
    assert stopped["state"] == "LISTENING" and stopped["isRunning"]
    assert not stopped["isThinking"] and not stopped["isSpeaking"]
    assert voice_engine.current_execution_token is None
    simulated_voice_io.return_value.close.assert_not_called()
    assert not client.post("/api/voice/state", json={"state": "IDLE"}).json()["isRunning"]
    simulated_voice_io.return_value.close.assert_called_once()


def test_delayed_echo_preserves_overlapping_speech():
    from app.services.playback_echo import PlaybackReference
    rng = np.random.default_rng(42)
    reference = rng.integers(-9000, 9000, size=16000, dtype=np.int16)
    echo = PlaybackReference(reference)
    echo.started -= .2
    reflected = reference[512:2560] // 4
    assert np.max(np.abs(echo.subtract(reflected[:1024]))) <= 2
    other = rng.integers(-12000, 12000, size=1024, dtype=np.int16)
    mixed = reflected[1024:] + other
    assert np.max(np.abs(echo.subtract(mixed) - other)) <= 2
    assert np.array_equal(PlaybackReference(reference).subtract(other), other)
    assert PlaybackReference.from_audio(b"unavailable") is None


def test_close_while_transcribing_discards_old_question(monkeypatch):
    import importlib
    import threading
    entered, release = threading.Event(), threading.Event()
    dispatched = Mock()

    def delayed_recognition(*args):
        entered.set()
        release.wait(3)
        return "pregunta del turno anterior"

    module = importlib.import_module("app.services.voice_engine")
    monkeypatch.setattr(module, "transcribe", delayed_recognition)
    monkeypatch.setattr(voice_engine, "_execute_user_command", dispatched)
    assert voice_engine.start()
    worker = threading.Thread(target=voice_engine._process_speech,
                              args=(np.full(16000, 750, dtype=np.int16), voice_engine._capture_session))
    worker.start()
    try:
        assert entered.wait(2)
        voice_engine.stop()
        assert voice_engine.start()
    finally:
        release.set()
        worker.join(3)
    assert not worker.is_alive()
    dispatched.assert_not_called()
    assert voice_engine.state == "LISTENING"


def test_google_interrupt_keeps_name_and_order_in_one_request(monkeypatch):
    from app.services.microphone_manager import CHUNK
    speech = np.full(CHUNK, 750, dtype=np.int16)
    quiet = np.zeros(CHUNK, dtype=np.int16)
    recognize = Mock(return_value="")
    monkeypatch.setattr("app.services.voice_engine.transcribe", recognize)
    monkeypatch.setattr(voice_engine, "energy_threshold", 280)
    assert voice_engine.start(allow_remote=True)
    with voice_engine._lifecycle_lock:
        voice_engine.is_speaking = True
        session = voice_engine._capture_session
        # 448 ms between "Liseth" and "silencio", then 256 ms of silence.
        frames = [quiet] * 3 + [speech] * 6 + [quiet] * 7 + [speech] * 8 + [quiet] * 4
        for frame in frames:
            voice_engine._consume_frame(frame, session)
        worker = voice_engine._interrupt_worker
    worker.join(timeout=2)
    recognize.assert_called_once_with(np.concatenate(frames).tobytes(), True)


def test_recorded_pause_between_words_does_not_split_a_question(monkeypatch):
    from app.services.microphone_manager import CHUNK
    speech = np.full(CHUNK, 750, dtype=np.int16)
    quiet = np.zeros(CHUNK, dtype=np.int16)
    monkeypatch.setattr(voice_engine, "speech_end_time", 0)
    monkeypatch.setattr(voice_engine, "energy_threshold", 280)
    assert voice_engine.start()
    with voice_engine._lifecycle_lock:
        session = voice_engine._capture_session
        for frame in [speech] + [quiet] * 12 + [speech] + [quiet] * 14:
            assert voice_engine._consume_frame(frame, session) is None
        question = voice_engine._consume_frame(quiet, session)
        assert len(question) == CHUNK * 29
        assert np.count_nonzero(question) == CHUNK * 2


@pytest.mark.parametrize("speaking", [False, True])
def test_voice_onset_keeps_short_lead_in_for_questions_and_interruptions(monkeypatch, speaking):
    monkeypatch.setattr(voice_engine, "speech_end_time", 0)
    monkeypatch.setattr(voice_engine, "is_speaking", speaking)
    monkeypatch.setattr(voice_engine, "_is_recording", False)
    monkeypatch.setattr(voice_engine, "_is_recording_interrupt", False)
    monkeypatch.setattr(voice_engine, "_audio_buffer", [])
    monkeypatch.setattr(voice_engine, "_interrupt_buffer", [])
    for level in [10, 20, 30, 40, 750]:
        voice_engine._classify_frame(np.full(1024, level, dtype=np.int16))
    frames = voice_engine._interrupt_buffer if speaking else voice_engine._audio_buffer
    assert [chunk[0] for chunk in frames] == [20, 30, 40, 750]
    assert not voice_engine._pre_roll


@pytest.mark.asyncio
async def test_brain_router_client_loop_resilience():
    """Verify get_client handles loop changes without raising unhandled 'Event loop is closed' tasks."""
    c1 = brain_router.get_client()
    assert c1 is not None

    # Simulate loop change or closed loop without creating orphaned task errors
    brain_router._http_client_loop = None
    c2 = brain_router.get_client()
    assert c2 is not None
    assert not c2.is_closed
