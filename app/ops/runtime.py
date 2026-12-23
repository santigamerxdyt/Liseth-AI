"""Policy applied only to a managed process, before importing the existing FastAPI app."""
import ipaddress
import os
import sys

from .profiles import PROVIDERS, secrets_for

ACTIVE = None


def _local_host(host):
    if host in (None, "", b"", "localhost", b"localhost"):
        return True
    try:
        return ipaddress.ip_address(host.decode("ascii") if isinstance(host, bytes) else host).is_loopback
    except (ValueError, UnicodeError):
        return False


def local_only(event, args):
    if event in {"socket.connect", "socket.sendto", "socket.bind"}:
        address = args[-1]
        if isinstance(address, tuple) and not _local_host(address[0]):
            raise PermissionError("Conexión externa desactivada por el perfil.")
    if event in {"socket.getaddrinfo", "socket.gethostbyname", "socket.gethostbyaddr"} and not _local_host(args[0]):
        raise PermissionError("DNS externo desactivado por el perfil.")


def activate(root, profile):
    global ACTIVE
    if ACTIVE is not None:
        raise RuntimeError("El proceso ya tiene un perfil.")
    values = secrets_for(root)
    for key in list(os.environ):
        if key.upper().startswith(("LISETH_", "GEMINI_", "OPENAI_", "ANTHROPIC_", "FIREBASE_", "TELEGRAM_",
                                   "GOOGLE_", "META_", "PAYPAL_", "GROQ_", "OLLAMA_", "STRIPE_", "JARVIS_",
                                   "ELEVENLABS_", "WOMPI_", "MERCADOPAGO_", "NEQUI_", "BANCOLOMBIA_", "BRE_B_",
                                   "WHATSAPP_", "DESKTOP_MODE", "TRM_USD_COP")) or key.upper() in (
                "DATABASE_URL", "ALLOWED_ORIGINS", "MASTER_ENCRYPTION_KEY", "SESSION_SECRET", "HOST",
                "PORT", "HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY"):
            os.environ.pop(key, None)
    ACTIVE = dict(profile)
    if profile["profile"] == "offline":
        sys.addaudithook(local_only)
    if profile["model"] in PROVIDERS:
        field = PROVIDERS[profile["model"]]
        if not values.get(field):
            raise ValueError("Falta la clave del modelo seleccionado.")
        os.environ[field] = values[field]
    os.environ.update(ENV="production", LOCAL_ONLY="true", LISETH_BACKGROUND_ENABLED=str(profile["background"]),
                      LISETH_LOCAL_CHAT="false" if profile["model"] == "local" else "true",
                      LISETH_WORKSPACE_ROOTS=os.pathsep.join(profile["roots"]),
                      LISETH_LOCALE=profile["language"], DAILY_TOKEN_LIMIT=str(profile["tokenLimit"]),
                      OPENBLAS_NUM_THREADS=str(profile["threads"]), OMP_NUM_THREADS=str(profile["threads"]))
    if profile["voice"] == "local":
        os.environ["LISETH_VOSK_MODEL"] = str(root / "data/models/vosk-model-small-es-0.42")
    return {name: values[name] for name in ("MASTER_ENCRYPTION_KEY", "JARVIS_ACCESS_PIN", "SESSION_SECRET")}


def check_model(root):
    import httpx
    import subprocess
    import socket
    import time
    folder = root / "data/local-chat"
    if not (folder / "llama-server.exe").is_file() or not (folder / "model.gguf").is_file():
        raise ValueError("Qwen aún no está instalado. Puedes comenzar con el motor local.")
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    command = [str(folder / "llama-server.exe"), "-m", str(folder / "model.gguf"),
               "--host", "127.0.0.1", "--port", str(port), "-t", "2", "--no-webui", "-ngl", "0"]
    child = subprocess.Popen(command, cwd=folder, stdin=subprocess.DEVNULL,
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                             creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    try:
        with httpx.Client(trust_env=False, timeout=2) as client:
            for _ in range(65):
                if child.poll() is not None:
                    break
                try:
                    if client.get(f"http://127.0.0.1:{port}/health").is_success:
                        return
                except httpx.TransportError:
                    pass
                time.sleep(.25)
        raise ValueError("Qwen no respondió a la comprobación local.")
    finally:
        if child.poll() is None:
            child.terminate()
            child.wait(timeout=8)


def check_voice(root, voice, online_check):
    import sounddevice
    sounddevice.check_input_settings(channels=1)
    sounddevice.check_output_settings(channels=1)
    from app.services.local_speech import list_local_voices
    if not list_local_voices():
        raise ValueError("Windows no tiene una voz local disponible.")
    if voice == "local":
        from vosk import Model
        folder = root / "data/models/vosk-model-small-es-0.42"
        if not folder.is_dir():
            raise ValueError("Falta el modelo local de reconocimiento español.")
        Model(str(folder))
    elif not online_check:
        raise ValueError("La voz remota requiere autorización de prueba.")
    else:
        import io
        import speech_recognition as sr
        from app.services.local_speech import synthesize_windows
        from app.services.speech_input import GOOGLE_SPEECH_ENDPOINT
        recognizer = sr.Recognizer()
        recognizer.operation_timeout = 8
        with sr.AudioFile(io.BytesIO(synthesize_windows("naranja planeta ventana"))) as source:
            synthetic = recognizer.record(source)
        words = recognizer.recognize_google(synthetic, language="es-CO", endpoint=GOOGLE_SPEECH_ENDPOINT)
        if not all(word in words.casefold() for word in ("naranja", "planeta", "ventana")):
            raise ValueError("La transcripción en línea no superó la comprobación sintética.")


def restricted(path, method):
    """Enforce policy server-side even when a client calls a route directly."""
    p = ACTIVE
    if not p or not path.startswith("/api/"):
        return None
    if path.startswith(("/api/credentials", "/api/brain/switch", "/api/brain/force",
                        "/api/brain/test-models", "/api/system/admin", "/api/saas/")):
        return "Gestiona el perfil desde el panel local de Liseth."
    if p["profile"] == "offline" and path.startswith(("/api/google", "/api/notifications", "/api/nfc/payments",
                                                       "/api/search", "/api/whatsapp", "/api/telegram")):
        return "Operación de red no disponible sin conexión."
    if p["voice"] == "off" and path.startswith(("/api/tts", "/api/voice")):
        return "La voz está desactivada."
    if not p["tools"] and path.startswith(("/api/system/read", "/api/system/search", "/api/system/processes")):
        return "La consulta requiere permisos de herramientas."
    if not p["memory"] and path.startswith(("/api/memory", "/api/brain/memories", "/api/brain/soul", "/api/history")):
        return "La memoria se ha desactivado en este perfil."
    if method not in ("HEAD", "GET", "OPTIONS"):
        if p["autonomy"] < 2 and path.startswith(("/api/autonomous", "/api/scheduler", "/api/routines",
                                                  "/api/system/routines", "/api/system/tasks/background")):
            return "La autonomía del perfil no permite iniciar tareas."
        if not p["tools"] and path.startswith(("/api/system", "/api/suite", "/api/code", "/api/nfc",
                                               "/api/documents/copy", "/api/voice/execute")):
            return "Las herramientas están desactivadas en el perfil."
    return None


def public_status():
    if not ACTIVE:
        return {"managed": False}
    return {"managed": True, **{k: ACTIVE[k] for k in (
        "profile", "model", "voice", "tools", "autonomy", "background", "memory", "language", "channel",
        "backups", "tokenLimit", "recovery", "remoteBudget")}, "folders": len(ACTIVE["roots"])}


def managed_index(html):
    """Use only profile enums and booleans. No secrets or paths are passed to the browser."""
    import json
    script = """
    <script>
    (() => {
      const p = PROFILE_JSON;
      const unavailable = (ids, reason) => {
        for (const id of ids) {
          const el = document.getElementById(id);
          if (!el) continue;
          el.title = reason;
          el.setAttribute('aria-disabled', 'true');
          el.setAttribute('aria-label', reason);
          el.style.opacity = '0.42';
          el.addEventListener('click', e => { e.preventDefault(); e.stopImmediatePropagation(); }, true);
          if ('disabled' in el) el.disabled = true;
        }
      };
      unavailable(['btn-quick-saas'], 'Cuentas comerciales no configuradas en la edición local');
      if (!p.tools) unavailable(['btn-quick-nfc','btn-nfc-terminal','nav-item-nfc'], 'Herramientas desactivadas');
      if (p.autonomy < 2) unavailable(['nav-item-autonomous','btn-quick-agenthub'], 'Autonomía desactivada');
      if (p.voice === 'off') {
        unavailable(['btn-voice-toggle','mic-btn','btn-preview-voice'], 'Activa la voz en Preferencias');
      }
      const indicator = document.getElementById('hud-mic-indicator');
      if (indicator) {
        const tag = document.createElement('span');
        tag.textContent = (p.profile === 'offline' ? 'Sin conexión' : p.profile) + ' · ' + p.model;
        if (p.voice === 'off') {
          indicator.hidden = true;
          indicator.style.display = 'none';
          tag.textContent += ' · Voz desactivada';
        }
        tag.style.cssText = 'font:12px system-ui;color:inherit;align-self:center;max-width:15rem';
        tag.title = 'Perfil activo. Consulta los servicios y las tareas en el panel local de Liseth.';
        indicator.after(tag);
      }
    })();
    </script>
    """.replace("PROFILE_JSON", json.dumps(public_status()).replace("<", "\\u003c"))
    head, end, tail = html.rpartition("</body>")
    return head + script + end + tail if end else html
