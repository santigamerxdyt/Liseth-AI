"""Acceptance checks with synthetic data, served through the application's API."""
import io
import os
import shutil
import subprocess
import wave
from unittest.mock import AsyncMock, patch

import pytest
from fastapi.testclient import TestClient

from app.config import settings
from app.main import app


@pytest.fixture
def local(monkeypatch, tmp_path):
    monkeypatch.setattr(settings, "FREE_ACCESS", True)
    monkeypatch.setattr(settings, "BACKGROUND_ENABLED", False)
    monkeypatch.setattr(settings, "ARCHIVOS_CREADOS_DIR", tmp_path)
    with TestClient(app, base_url="http://localhost", client=("127.0.0.1", 5123)) as client:
        yield client


def test_health_and_confirmed_write(local, tmp_path):
    from app.actions.file_processor import file_processor
    health = local.get("/api/system/diagnostics").json()
    assert health["status"] == "ready" and not health["microphoneActive"]
    payload = {"filename": "prueba.py", "content": "def incompleta(\n"}
    saved = local.post("/api/save-generated-file", json=payload)
    assert saved.status_code == 200
    response = local.get(saved.json()["path"])
    assert response.content == payload["content"].encode()
    assert response.headers["content-disposition"].startswith("attachment")
    assert "sandbox" in response.headers["content-security-policy"]
    diagnostic = file_processor({"file_path": str(tmp_path / "prueba.py"), "action": "syntax"})
    assert "línea 1" in diagnostic
    from app.core.workspaces import workspace_path
    with pytest.raises(PermissionError):
        workspace_path(tmp_path.parent / "fuera.txt", write=True)


def test_project_memory_crud(local):
    endpoint = "/api/brain/memories/projects/ensayo"
    saved = local.post(endpoint, json={"note": "Recordar el cierre mensual"}).json()
    item = endpoint + "/" + str(saved["id"])
    try:
        assert local.get(endpoint, params={"q": "mensual"}).json()["notes"][0] == saved
        assert local.get(endpoint + "-separado").json()["notes"] == []
        assert local.put(item, json={"note": "Cierre anual"}).status_code == 200
        assert local.get(endpoint, params={"q": "anual"}).json()["notes"][0]["id"] == saved["id"]
    finally:
        assert local.delete(item).status_code == 200
    assert local.get(endpoint).json()["notes"] == []


def test_mic_failure_preserves_chat(local):
    with patch("app.services.voice_engine.microphone_manager.start_capture", return_value=False):
        assert local.post("/api/voice/toggle").status_code == 503
    assert local.get("/api/voice/state").json()["isRunning"] is False
    assert local.get("/health").status_code == 200


def test_no_ghost_audio(local):
    with patch("app.routers.tts_router.synthesize_speech", AsyncMock(return_value=b"")):
        assert local.post("/api/tts", json={"text": "Prueba", "provider": "edge"}).status_code == 503


@pytest.mark.parametrize("ext", ["pdf", "docx", "xlsx", "pptx", "md", "xml"])
def test_generated_document_reopens(local, ext):
    from docx import Document
    from openpyxl import load_workbook
    from pptx import Presentation
    from pypdf import PdfReader
    text = "<nota>Reunión</nota>" if ext == "xml" else "Reunión\nPresupuesto"
    payload = {"filename": "lectura." + ext, "content": text}
    url = "/api/save-generated-file"
    saved = local.post(url, json=payload)
    assert saved.status_code == 200
    assert local.post(url, json=payload).status_code == 409
    stream = io.BytesIO(local.get(saved.json()["path"]).content)
    if ext == "pdf":
        assert "Reunión" in PdfReader(stream).pages[0].extract_text()
    elif ext == "xlsx":
        book = load_workbook(stream, read_only=True)
        assert book.active["A1"].value == "Reunión"
        book.close()
    elif ext == "docx":
        assert Document(stream).paragraphs[0].text == "Reunión"
    elif ext == "pptx":
        assert Presentation(stream).slides[0].shapes.title.text == "Reunión"
    elif ext == "xml":
        from xml.etree.ElementTree import fromstring
        assert fromstring(stream.getvalue()).text == "Reunión"
    else:
        assert stream.getvalue().decode() == payload["content"]


def test_interrupt_discards_late_synthesis(local, monkeypatch):
    import threading
    from app.services.audio_manager import audio_manager
    entered, release = threading.Event(), threading.Event()
    played = []
    def worker(text, turn, playback, *args):
        entered.set()
        release.wait(3)
        if audio_manager.current_playback_id == playback:
            played.append(turn)
    monkeypatch.setattr(audio_manager, "_execute_playback_worker", worker)
    try:
        assert audio_manager.speak("Serie uno", turn_id="qa-uno")["ok"]
        assert entered.wait(2)
        thread = audio_manager._playback_thread
        assert not audio_manager.speak("Serie uno", turn_id="qa-uno")["ok"]
        assert audio_manager.speak("Serie dos", turn_id="qa-dos")["ok"]
        assert audio_manager._playback_thread is thread
        audio_manager.interrupt()
    finally:
        release.set()
    thread.join(2)
    assert not played and not thread.is_alive()


def test_spanish_roundtrip_without_microphone(local, tmp_path):
    if os.name != "nt" or not os.getenv("LISETH_VOSK_MODEL"):
        pytest.skip("Requiere voz española de Windows y modelo local de Vosk.")
    speech = local.post("/api/tts", json={"text": "Buenos días. Necesito preparar una reunión para mañana."})
    assert speech.status_code == 200 and speech.headers["content-type"] == "audio/wav"
    with wave.open(io.BytesIO(speech.content)) as wav:
        assert wav.getnframes() > wav.getframerate()
    result = local.post("/api/voice/transcribe", files={"file": ("ensayo.wav", speech.content, "audio/wav")})
    assert result.status_code == 200
    assert "reunión" in result.json()["text"]
    assert local.get("/api/voice/state").json()["microphone"]["isCapturing"] is False
    if shutil.which("ffmpeg"):
        from app.actions.file_processor import file_processor
        recording = tmp_path / "frase.wav"
        recording.write_bytes(speech.content)
        text = file_processor({"file_path": str(recording), "action": "transcribe", "save": False})
        assert "reunión" in text


@pytest.mark.skipif(not shutil.which("ffmpeg"), reason="Requiere FFmpeg en PATH.")
def test_extract_frame_verifies_image(local, tmp_path):
    from PIL import Image
    from app.actions.file_processor import file_processor
    video = tmp_path / "muestra.mp4"
    subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-f", "lavfi", "-i", "color=blue:s=64x48",
                    "-t", "0.5", "-c:v", "mpeg4", str(video)], check=True, timeout=15)
    job = {"file_path": str(video), "action": "extract_frame", "timestamp": "00:00:00"}
    assert "Saved" in file_processor(job)
    with Image.open(tmp_path / "muestra_frame_000000.jpg") as frame:
        assert frame.size == (64, 48)
    video.write_bytes(b"archivo de prueba incompleto")
    assert "failed" in file_processor({**job, "timestamp": "00:00:02"}).lower()
    assert not (tmp_path / "muestra_frame_000002.jpg").exists()


def test_installed_language_model(local, monkeypatch):
    if not os.getenv("LISETH_TEST_CHAT_DIR"):
        pytest.skip("Requiere la instalación local de Qwen.")
    monkeypatch.setenv("LISETH_LOCAL_CHAT_DIR", os.environ["LISETH_TEST_CHAT_DIR"])
    assert local.post("/api/brain/force", json={"brain": "qwen-local"}).status_code == 200
    try:
        reply = local.post("/api/brain/chat", json={"prompt": "¿Cuánto es 17 + 8? Responde solo con el número."}).json()
        assert reply["brainUsed"] == "qwen-local", reply["brainUsed"]
        assert "25" in reply["text"] and reply["usage"]["output"] > 0
    finally:
        local.post("/api/brain/force", json={"brain": None})


def test_spoken_question_to_spoken_answer(local, monkeypatch):
    if not all(os.getenv(name) for name in ("LISETH_VOSK_MODEL", "LISETH_TEST_CHAT_DIR")):
        pytest.skip("Requiere los dos modelos locales.")
    monkeypatch.setenv("LISETH_LOCAL_CHAT_DIR", os.environ["LISETH_TEST_CHAT_DIR"])
    question = local.post("/api/tts", json={"text": "¿Cuál es la capital de Francia?"})
    assert question.status_code == 200
    heard = local.post("/api/voice/transcribe", files={"file": ("consulta.wav", question.content, "audio/wav")})
    assert heard.status_code == 200
    reply = local.post("/api/brain/chat", json={"prompt": heard.json()["text"]}).json()
    assert reply["brainUsed"] == "qwen-local"
    assert "parís" in reply["text"].casefold()
    answer = local.post("/api/tts", json={"text": reply["text"]})
    assert answer.status_code == 200 and answer.content.startswith(b"RIFF")


def test_voice_conversation_interrupt_and_resume(local, monkeypatch):
    """Exercise both turns at microphone speed, replacing only the physical devices."""
    if os.name != "nt" or not all(os.getenv(k) for k in ("LISETH_VOSK_MODEL", "LISETH_TEST_CHAT_DIR")):
        pytest.skip("Requiere Windows, Vosk y Qwen locales.")
    from functools import partial
    import queue
    import time
    from unittest.mock import MagicMock

    import numpy as np
    import pygame
    import speech_recognition as sr
    from app.services.audio_manager import audio_manager
    from app.services.brain_router import brain_router
    from app.services.hermes_orchestrator import hermes_orchestrator
    from app.services.local_chat import local_chat
    from app.services.local_speech import synthesize_windows
    from app.services.microphone_manager import CHUNK, RATE
    from app.services.voice_engine import normalize_text, voice_engine

    monkeypatch.setenv("LISETH_LOCAL_CHAT_DIR", os.environ["LISETH_TEST_CHAT_DIR"])
    monkeypatch.setenv("SDL_AUDIODRIVER", "dummy")
    monkeypatch.setattr(brain_router, "forced_brain", "qwen-local")
    monkeypatch.setattr(hermes_orchestrator, "route_and_execute", partial(
        hermes_orchestrator.route_and_execute, user_id="qa_voz", session_id="qa_conversacion"
    ))
    local_chat.ensure_server()
    stream = MagicMock()
    monkeypatch.setattr("sounddevice.InputStream", stream)
    started = queue.Queue()
    ended = queue.Queue()
    monkeypatch.setattr(audio_manager, "_on_start_callbacks", [*audio_manager._on_start_callbacks, started.put])
    monkeypatch.setattr(audio_manager, "_on_end_callbacks", [*audio_manager._on_end_callbacks, ended.put])

    def speak_into_stream(phrase, playback=None):
        with sr.AudioFile(io.BytesIO(phrase)) as source:
            pcm = sr.Recognizer().record(source).get_raw_data(convert_rate=RATE, convert_width=2)
        signal = np.frombuffer(pcm, dtype="<i2")
        lead = 15 if playback is not None else 3
        signal = np.pad(signal, (lead * CHUNK, 16 * CHUNK + (-len(signal)) % CHUNK))
        # Only audio actually sent to the mixer returns to the microphone.
        # Two queued frames model the last 128 ms of echo after a successful stop.
        from collections import deque
        reflections = deque([np.zeros(CHUNK), np.zeros(CHUNK)])
        noise = np.random.default_rng(52)
        callback = stream.call_args.kwargs["callback"]
        for offset in range(0, len(signal), CHUNK):
            frame = signal[offset:offset + CHUNK]
            if playback is not None:
                block = np.zeros(CHUNK)
                if audio_manager.is_playing():
                    samples = playback[offset:offset + CHUNK]
                    block[:len(samples)] = .2 * samples
                reflections.append(block)
                mixed = frame + reflections.popleft() + noise.normal(0, 45, CHUNK)
                frame = np.clip(mixed, -32768, 32767).astype("<i2")
            callback(frame[:, None], CHUNK, None, None)
            time.sleep(CHUNK / RATE)

    story, silence, question = [
        synthesize_windows(phrase, "+6%", "+4Hz") for phrase in (
            "Cuéntame un cuento corto sobre un gato en dos frases.",
            "Liseth, silencio.",
            "¿Cuál es la capital de Francia? Responde solo con el nombre.",
        )
    ]
    try:
        assert local.post("/api/voice/state", json={"state": "LISTENING"}).json()["ok"]
        speak_into_stream(story)
        first = started.get(timeout=40)
        assert "gato" in voice_engine.last_transcript.lower()
        assert brain_router.active_brain == "qwen-local"
        assert pygame.mixer.music.get_busy() and voice_engine.is_speaking
        assert audio_manager.echo_reference is not None
        speak_into_stream(silence, audio_manager.echo_reference.samples)
        cut = ended.get(timeout=5)
        assert cut["playback_id"] == first["playback_id"] and cut["interrupted"]
        assert audio_manager.echo_reference is None
        assert not pygame.mixer.music.get_busy()
        time.sleep(.5)  # Allow the engine's post-playback echo window to expire.
        assert voice_engine.state == "LISTENING"
        speak_into_stream(question)
        second = started.get(timeout=40)
        assert "francia" in voice_engine.last_transcript.lower()
        assert "nombre" in voice_engine.last_transcript.lower()
        assert brain_router.active_brain == "qwen-local"
        assert second["turn_id"] != first["turn_id"]
        assert "paris" in normalize_text(second["text"])
        finish = ended.get(timeout=25)
        assert finish["playback_id"] == second["playback_id"] and not finish["interrupted"]
        assert not finish.get("error") and started.empty() and ended.empty()
        assert voice_engine.state == "LISTENING"
        stream.assert_called_once()
    finally:
        local.post("/api/voice/state", json={"state": "IDLE"})
    state = local.get("/api/voice/state").json()
    assert not state["isSpeaking"] and not state["microphone"]["isCapturing"]
    stream.return_value.close.assert_called_once()


def test_restart_own_model_preserves_note(local, monkeypatch):
    if not os.getenv("LISETH_TEST_CHAT_DIR"):
        pytest.skip("Requiere la instalación local de Qwen.")
    from app.services.local_chat import local_chat
    monkeypatch.setenv("LISETH_LOCAL_CHAT_DIR", os.environ["LISETH_TEST_CHAT_DIR"])
    local_chat.ensure_server()
    first = local_chat.process
    saved = local.post("/api/brain/memories/projects/reinicio", json={"note": "Revisar el informe"}).json()
    try:
        first.terminate()
        first.wait(timeout=5)
        answer = local.post("/api/brain/chat", json={"prompt": "¿Cuánto es dos más tres? Responde solo con un número."}).json()
        assert answer["brainUsed"] == "qwen-local" and "5" in answer["text"]
        assert local_chat.process.pid != first.pid
        assert saved in local.get("/api/brain/memories/projects/reinicio").json()["notes"]
    finally:
        local.delete("/api/brain/memories/projects/reinicio/" + str(saved["id"]))
