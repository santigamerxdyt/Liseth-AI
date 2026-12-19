"""Check the actual local panel against an isolated Python server and silent audio."""
import os
import socket
import threading
import time
from pathlib import Path
from unittest.mock import MagicMock

import pytest


def test_voice_panel_controls_and_closes_capture(monkeypatch):
    if os.name != "nt" or os.getenv("SDL_AUDIODRIVER") != "dummy":
        pytest.skip("Ejecutar en la copia aislada de tools/verify_local.py con salida silenciosa.")
    browser_api = pytest.importorskip("playwright.sync_api")
    if not any((Path(os.environ.get(key, "")) / "Microsoft/Edge/Application/msedge.exe").exists()
               for key in ("ProgramFiles(x86)", "ProgramFiles", "LocalAppData")):
        pytest.skip("Requiere Microsoft Edge instalado.")
    import uvicorn
    from app.config import settings
    from app.main import app
    from app.services.audio_manager import audio_manager
    from app.services.microphone_manager import microphone_manager
    from app.services.voice_engine import voice_engine

    stream = MagicMock()
    monkeypatch.setattr("sounddevice.InputStream", stream)
    monkeypatch.setattr(settings, "FREE_ACCESS", True)
    monkeypatch.setattr(settings, "BACKGROUND_ENABLED", False)
    monkeypatch.setattr(audio_manager, "official_voice", "windows")
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
        origin = f"http://127.0.0.1:{port}"
        monkeypatch.setattr(settings, "PORT", port)
        monkeypatch.setattr(settings, "ALLOWED_ORIGINS", [origin])
        config = uvicorn.Config(app, host="127.0.0.1", port=port, log_level="error",
                                timeout_graceful_shutdown=3)
        server = uvicorn.Server(config)
        thread = threading.Thread(target=server.run, kwargs={"sockets": [sock]}, daemon=True)
        thread.start()
        try:
            deadline = time.monotonic() + 15
            while not server.started and thread.is_alive() and time.monotonic() < deadline:
                time.sleep(.05)
            assert server.started
            with browser_api.sync_playwright() as playwright:
                browser = playwright.chromium.launch(channel="msedge", headless=True, args=["--mute-audio"])
                page = browser.new_page(viewport={"width": 1600, "height": 900})
                page.set_default_timeout(8000)
                page.route("**/*", lambda route: route.continue_() if route.request.url.startswith(origin + "/")
                           else route.abort())
                events = []
                page.on("request", lambda req: events.append(req.url) if req.url.endswith("/api/voice/events") else None)
                errors = []
                page.on("pageerror", lambda error: errors.append(str(error)))
                page.on("console", lambda msg: errors.append(msg.text)
                        if msg.text.startswith("Error al recibir un evento de voz") else None)
                page.goto(origin, wait_until="domcontentloaded")
                page.locator("#btn-liseth-suite").click()
                page.locator("button[data-tab=voice]").click()
                toggle = page.locator("#native-voice-toggle")
                interrupt = page.locator("#native-voice-interrupt")
                status = page.locator("#native-voice-status")
                browser_api.expect(toggle).to_be_enabled()
                assert not microphone_manager.is_capturing and interrupt.is_disabled()
                toggle.click()
                browser_api.expect(status).to_have_text("Escuchando")
                assert microphone_manager.is_capturing
                voice_engine.broadcast_event("transcript", {"text": "Prueba de pregunta oral"})
                voice_engine.broadcast_event("thinking", {})
                voice_engine.broadcast_event("response", {"text": "Prueba de respuesta oral"})
                chat = page.locator("#chat-messages")
                browser_api.expect(chat.get_by_text("Prueba de pregunta oral", exact=True)).to_have_count(1)
                browser_api.expect(chat.get_by_text("Prueba de respuesta oral", exact=True)).to_have_count(1)
                playback_started = threading.Event()
                assert audio_manager.speak("Respuesta para probar el botón de interrupción. "
                                           "Esta frase debe detenerse antes de terminar.", pitch="+0Hz",
                                           on_start=lambda _: playback_started.set())["ok"]
                assert playback_started.wait(21), audio_manager.last_error
                browser_api.expect(interrupt).to_be_enabled()
                assert audio_manager.is_playing()
                interrupt.click()
                browser_api.expect(status).to_have_text("Escuchando")
                assert voice_engine.is_running and not audio_manager.is_playing()
                assert interrupt.is_disabled()
                toggle.click()
                browser_api.expect(status).to_have_text("Micrófono cerrado")
                assert not microphone_manager.is_capturing
                stream.assert_called_once()
                assert len(events) == 1
                assert not errors, errors
                toggle.click()
                browser_api.expect(status).to_have_text("Escuchando")
                page.goto("about:blank")
                deadline = time.monotonic() + 4
                while microphone_manager.is_capturing and time.monotonic() < deadline:
                    time.sleep(.05)
                assert not microphone_manager.is_capturing
                assert stream.return_value.close.call_count == 2
                browser.close()
        finally:
            server.should_exit = True
            thread.join(timeout=8)
            assert not thread.is_alive()
