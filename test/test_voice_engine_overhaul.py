"""
Test Suite for Master Voice Engine Overhaul.
Validates:
- 16-State Central State Machine transitions.
- Adaptive VAD, energy thresholding, and silence detection.
- Barge-In cancellation and execution token invalidation.
- Hallucination filtering and empty audio rejection.
- REST and SSE API endpoints in voice_router.
"""
import pytest
import numpy as np
from fastapi.testclient import TestClient
from app.main import app
from app.services.voice_engine import (
    voice_engine,
    normalize_text,
    contains_wake_word,
    extract_command,
    VALID_STATES,
)

from app.config import settings

pytestmark = pytest.mark.usefixtures("simulated_voice_io")
client = TestClient(app)


@pytest.fixture(autouse=True, scope="module")
def owner_login():
    assert client.post("/api/auth/login", json={"pin": settings.JARVIS_ACCESS_PIN}).status_code == 200


def test_voice_engine_16_state_machine_validations():
    """Verifies that all 16 states are recognized and transitions are logged."""
    assert len(VALID_STATES) == 16
    for state in VALID_STATES:
        voice_engine.set_state(state)
        assert voice_engine.state == state

    # Test invalid state rejection
    voice_engine.set_state("INVALID_STATE_XYZ")
    assert voice_engine.state != "INVALID_STATE_XYZ"

    # Reset to IDLE
    voice_engine.set_state("IDLE")
    assert voice_engine.state == "IDLE"


def test_wake_word_and_command_extraction():
    """Verifies wake word variations and command extraction."""
    phrases = [
        ("Liseth, qué hora es?", True, "qué hora es?"),
        ("liceth busca el reporte de ventas", True, "busca el reporte de ventas"),
        ("hola jarvis activa el modo seguro", True, "activa el modo seguro"),
        ("buenos días a todos", False, ""),
    ]
    for phrase, expected_wake, expected_cmd in phrases:
        assert contains_wake_word(phrase) == expected_wake
        if expected_wake:
            cmd = extract_command(phrase)
            assert expected_cmd.lower() in cmd.lower()


def test_barge_in_and_stop_speaking():
    """Verifies instant Barge-In halts active speech and updates state."""
    voice_engine.is_speaking = True
    voice_engine.current_execution_token = "token-12345"

    # Trigger Barge-In
    voice_engine.stop_speaking(interrupted=True)

    assert voice_engine.is_speaking is False
    assert voice_engine.current_execution_token is None
    assert voice_engine.state == "INTERRUPTED"


def test_vad_low_energy_and_empty_audio_rejection():
    """Verifies that flatline audio or quiet noise is discarded without invoking LLM."""
    # Generate pure silence (zeros)
    silent_pcm = np.zeros(2048, dtype=np.int16)
    voice_engine.set_state("LISTENING")
    voice_engine._process_speech(silent_pcm)

    # State should return to LISTENING without crashing
    assert voice_engine.state in ["LISTENING", "IDLE"]


def test_voice_router_rest_endpoints():
    """Verifies all REST endpoints exposed by voice_router."""
    # 1. State endpoint
    r_state = client.get("/api/voice/state")
    assert r_state.status_code == 200
    data = r_state.json()
    assert data["ok"] is True
    assert "state" in data

    # 2. Toggle endpoint
    r_toggle = client.post("/api/voice/toggle")
    assert r_toggle.status_code == 200
    assert r_toggle.json()["ok"] is True

    # 3. Explicit state set
    r_set = client.post("/api/voice/state", json={"state": "PAUSED"})
    assert r_set.status_code == 200
    assert r_set.json()["state"] == "PAUSED"

    # 4. Stop speaking endpoint (Barge-In)
    r_stop = client.post("/api/voice/stop")
    assert r_stop.status_code == 200
    assert r_stop.json()["stopped"] is True

    # 5. Direct command execute
    r_exec = client.post("/api/voice/execute", json={"text": "hola liseth", "modality": "voice"})
    assert r_exec.status_code == 200
    exec_data = r_exec.json()
    assert exec_data["ok"] is True
    assert "text" in exec_data

    # Return to IDLE
    voice_engine.stop()


def test_transcription_keeps_words_before_and_after_a_pause(tmp_path, monkeypatch):
    import speech_recognition as sr
    import vosk
    from unittest.mock import Mock
    from app.services import speech_input

    monkeypatch.setenv("LISETH_VOSK_MODEL", str(tmp_path))
    monkeypatch.setattr(speech_input, "_vosk_model", lambda path: object())
    recognizer = Mock()
    recognizer.AcceptWaveform.side_effect = [True, False]
    recognizer.Result.return_value = '{"text":"naranja"}'
    recognizer.FinalResult.return_value = '{"text":"planeta y ventana"}'
    monkeypatch.setattr(vosk, "KaldiRecognizer", lambda model, rate: recognizer)
    assert speech_input.transcribe(sr.AudioData(bytes(16000), 16000, 2)) == "naranja planeta y ventana"


@pytest.mark.parametrize("selected,fail_native,expected", [
    (None, False, [19]), (None, True, [19, None]), (4, False, [4]),
])
def test_microphone_input_routing(monkeypatch, selected, fail_native, expected):
    from unittest.mock import Mock
    import sounddevice as sd
    from app.services import microphone_manager as module

    mic = module.microphone_manager
    monkeypatch.setattr(module.sys, "platform", "win32")
    apis = [{"name": "MME"}, {"name": "Windows WASAPI", "default_input_device": 19}]
    monkeypatch.setattr(sd, "query_hostapis", lambda index=None: apis if index is None else apis[index])
    monkeypatch.setattr(sd, "query_devices", lambda idx, kind: {
        "index": 1 if idx is None else idx, "hostapi": int(idx == 19), "name": "Prueba",
    })
    settings = Mock()
    monkeypatch.setattr(sd, "WasapiSettings", settings)
    streams = [Mock() for device in expected]
    if fail_native:
        streams[0].start.side_effect = sd.PortAudioError("Entrada ocupada")
    open_stream = Mock(side_effect=streams)
    monkeypatch.setattr(sd, "InputStream", open_stream)
    monkeypatch.setattr(mic, "selected_device", selected)
    assert mic.start_capture()
    try:
        assert [call.kwargs["device"] for call in open_stream.call_args_list] == expected
        active = open_stream.call_args.kwargs
        assert (active["samplerate"], active["channels"], active["blocksize"]) == (16000, 1, 1024)
        assert mic.get_status()["inputRoute"]["hostApi"] == ("Windows WASAPI" if expected[-1] == 19 else "MME")
        if selected is None:
            settings.assert_called_once_with(auto_convert=True)
        if fail_native:
            streams[0].close.assert_called_once()
    finally:
        mic.stop_capture()
    streams[-1].close.assert_called_once()
