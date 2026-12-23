"""Check the actual local panel against an isolated Python server and silent audio."""
import os
import socket
import threading
import time
from pathlib import Path
from unittest.mock import MagicMock

import pytest


@pytest.mark.parametrize("miss_initial_probe", [False, True])
def test_voice_panel_controls_and_closes_capture(monkeypatch, miss_initial_probe):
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
                # Native voice must connect even if the initial server probe times out.
                if miss_initial_probe:
                    page.route("**/api/status", lambda route: route.abort())
                events = []
                page.on("request", lambda req: events.append(req.url) if req.url.endswith("/api/voice/events") else None)
                errors = []
                page.on("pageerror", lambda error: errors.append(str(error)))
                page.on("console", lambda msg: errors.append(msg.text)
                        if msg.text.startswith("Error al recibir un evento de voz") else None)
                page.goto(origin, wait_until="domcontentloaded")
                # Desktop NFC panel, isolated server, no write or payment.
                page.locator("#btn-quick-nfc").evaluate("(button) => button.click()")
                browser_api.expect(page.locator("#nfc-pane-read")).to_be_visible()
                page.locator("#tab-btn-nfc-pay").click()
                browser_api.expect(page.locator("#nfc-terminal-status")).to_contain_text("Configuración pendiente")
                assert page.locator("#nfc-send").is_disabled()
                assert not page.locator("#nfc-receipt-card").count()
                page.locator("#tab-btn-nfc-write").click()
                page.locator("#nfc-vcard-name").fill("Prueba sin escritura")
                browser_api.expect(page.locator("#nfc-vcard-preview")).to_contain_text("Prueba sin escritura")
                page.locator("#tab-btn-nfc-ledger").click()
                browser_api.expect(page.locator("#nfc-ledger-tbody")).to_be_visible()
                page.locator("#tab-btn-nfc-invoice").click()
                assert page.locator("#nfc-invoice-preview-card").is_hidden()
                page.locator("#nfc-pane-invoice button.btn-primary").first.click()
                browser_api.expect(page.locator("#nfc-invoice-preview-card")).to_be_visible()
                browser_api.expect(page.locator("#nfc-invoice-preview-card")).to_contain_text("No acredita pago")
                page.locator("#btn-close-nfc").click()
                page.locator("#btn-liseth-suite").click()
                page.locator("button[data-tab=projects]").click()
                browser_api.expect(page.locator("#work-steps")).to_contain_text("Identificar cambios")
                name = "Panel " + str(port)
                page.locator("#work-name").fill(name)
                page.locator("#work-tasks").fill("Revisar notas")
                page.locator("#work-save").click()
                browser_api.expect(page.locator("#work-overview")).to_contain_text("Revisar notas")
                page.locator("#work-use").click()
                browser_api.expect(page.locator("#memory-project")).to_have_value(name)
                page.locator("#work-simulate").click()
                browser_api.expect(page.locator("#work-result")).to_contain_text("Simulación")
                page.locator("#work-prepare").click()
                page.locator("#work-pending").get_by_text("Aprobar", exact=True).click()
                browser_api.expect(page.locator("#work-result")).to_contain_text("Completado")
                with page.expect_response("**/api/personality"):
                    page.locator("button[data-tab=personality]").click()
                page.locator("#cfg-pers-humor").select_option("ninguno")
                page.locator("#cfg-pers-technical").select_option("avanzado")
                page.locator("#cfg-pers-closeness").select_option("reservada")
                with page.expect_response(lambda res: res.url.endswith("/api/personality")
                                          and res.request.method == "POST") as response:
                    page.get_by_text("Guardar Personalidad", exact=True).click()
                assert response.value.json()["personality"]["technical"] == "avanzado"
                browser_api.expect(page.locator("#memory-project")).to_have_value(name)
                page.locator("button[data-tab=autonomous]").click()
                auto = page.locator("#liseth-pane-autonomous")
                summary = auto.locator("#auto-status-summary")
                browser_api.expect(summary).to_contain_text("Motor")
                auto.get_by_text("Pausar", exact=True).click()
                browser_api.expect(summary).to_contain_text("Pausado: SÍ")
                auto.get_by_text("Ejecutar Ciclo", exact=True).click()
                browser_api.expect(summary).to_contain_text("No se ejecutaron tareas")
                auto.get_by_text("Reanudar", exact=True).click()
                browser_api.expect(summary).to_contain_text("Pausado: NO")
                page.locator("button[data-tab=voice]").click()
                toggle = page.locator("#native-voice-toggle")
                interrupt = page.locator("#native-voice-interrupt")
                status = page.locator("#native-voice-status")
                browser_api.expect(toggle).to_be_enabled()
                assert not microphone_manager.is_capturing and interrupt.is_disabled()
                remote = page.locator("#native-voice-remote")
                browser_api.expect(remote).not_to_be_checked()
                remote.check()
                toggle.click()
                browser_api.expect(status).to_have_text("Escuchando")
                assert voice_engine.remote_allowed and remote.is_disabled()
                assert microphone_manager.is_capturing
                assert len(events) == 1 and len(voice_engine._subscribers) == 1, (events, errors)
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
                browser_api.expect(remote).not_to_be_checked()
                assert not voice_engine.remote_allowed and remote.is_enabled()
                assert not microphone_manager.is_capturing
                stream.assert_called_once()
                assert len(events) == 1
                assert not errors, errors
                toggle.click()
                browser_api.expect(status).to_have_text("Escuchando")
                assert not voice_engine.remote_allowed
                page.goto("about:blank")
                deadline = time.monotonic() + 4
                while microphone_manager.is_capturing and time.monotonic() < deadline:
                    time.sleep(.05)
                assert not microphone_manager.is_capturing
                assert stream.return_value.close.call_count == 2
                if not miss_initial_probe:
                    page.goto(origin, wait_until="domcontentloaded")
                    sent = []

                    def account(route):
                        if route.request.url.endswith("/messages"):
                            sent.append(route.request.post_data_json)
                            return route.fulfill(json={"assistant_message": {
                                "content":"Resultado sintético 25", "model_used":"fixture"},
                                "quota":{"credits_charged":0}})
                        return route.fulfill(json={"conversation":{"id":"fixture", "title":"Prueba", "messages":[]}})

                    page.route("**/api/saas/conversations**", account)
                    page.evaluate("""() => {
                        window.LISETH_FREE_ACCESS = false;
                        localStorage.setItem("liseth_saas_token","qa");
                        window.dispatchEvent(new Event("liseth-account-changed"));
                        window.enforceMandatoryOnboardingGate = () => true;
                    }""")
                    page.locator("#user-input").evaluate("""input => {
                        input.value = "17 + 8";
                        input.dispatchEvent(new Event("input", {bubbles:true}));
                        document.getElementById("send-btn").click();
                    }""")
                    browser_api.expect(page.locator("#chat-messages")).to_contain_text("Resultado sintético 25")
                    assert sent == [{"content":"17 + 8", "use_live_ai":False}]
                    assert not errors, errors
                browser.close()
        finally:
            server.should_exit = True
            thread.join(timeout=8)
            assert not thread.is_alive()
