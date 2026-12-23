"""Local, read-only diagnostic probes with a deliberately narrow export schema."""
from __future__ import annotations

from contextlib import closing
from datetime import datetime, timezone
from importlib import metadata
from itertools import islice
import json
import os
from pathlib import Path
import re
import shutil
import sqlite3
import sys
import time
import zipfile

from app import __version__
from app.services.resource_optimizer_service import resource_optimizer_service
from .incidents import IncidentLog, safe_path, sqlite_path

MiB = 1024 * 1024
CORE = ("fastapi", "uvicorn", "sqlalchemy", "aiosqlite", "pydantic", "cryptography", "python-dotenv", "psutil")
PACKAGES = CORE + (
    "httpx", "requests", "google-genai", "groq", "edge-tts", "SpeechRecognition", "vosk",
    "sounddevice", "pygame-ce", "pywebview", "pywin32", "pyautogui", "apscheduler",
    "winrt-Windows.Networking.Proximity", "ndeflib", "stripe", "pyyaml", "playwright",
)
_ENUMS = {
    "profile": ("normal", "offline", "development", "intensive", "low", "research", "autonomous"),
    "model": ("auto", "local", "qwen-local", "gemini", "openai", "claude", "groq"),
    "voice": ("off", "local", "online"), "channel": ("stable", "beta", "development"),
    "language": ("es", "en", "es-CO", "es-ES", "es-MX"),
}
_FLAGS = ("background", "recovery", "memory", "backups", "tools")
_RESULT = {"ok": "Comprobación superada", "warning": "Requiere revisión", "error": "Falló la comprobación",
           "unverified": "Falta verificación", "not_configured": "Sin configurar o desactivado"}


def _read(path, limit=65536):
    with path.open("rb") as src:
        data = src.read(limit + 1)
    if len(data) > limit:
        raise ValueError("Archivo superior al límite de la comprobación.")
    return data.decode("utf-8-sig")


def _profile(root):
    path = safe_path(root, "data/ops/profile.json")
    if not path.exists():
        return {}
    raw = json.loads(_read(path))
    if not isinstance(raw, dict):
        raise ValueError("Perfil inválido.")
    result = {}
    for key, choices in _ENUMS.items():
        if key in raw:
            if raw[key] not in choices:
                raise ValueError("Opción inválida.")
            result[key] = raw[key]
    for key in _FLAGS:
        if key in raw:
            if type(raw[key]) is not bool:
                raise ValueError("Indicador inválido.")
            result[key] = raw[key]
    return result


def _presence(root):
    """Return only presence flags. Do not expand variables or decrypt the vault."""
    path = safe_path(root, ".env")
    if not path.exists():
        return set()
    from dotenv.parser import parse_stream
    from io import StringIO
    keys = set()
    for entry in parse_stream(StringIO(_read(path, MiB))):
        if entry.error:
            raise ValueError("Configuración ilegible.")
        if entry.key and (entry.value or "").strip():
            keys.add(entry.key)
    return keys


def dependencies():
    versions = {}
    for package in PACKAGES:
        try:
            value = metadata.version(package)
            versions[package] = value if re.fullmatch(r"\d{1,6}(\.\d{1,6}){0,5}", value) else "present"
        except metadata.PackageNotFoundError:
            versions[package] = None
        except (OSError, ValueError, TypeError):
            versions[package] = "unknown"
    return versions


def local_db(root, relative="data/jarvis.db", budget=1.5):
    path = sqlite_path(root, relative)
    if not path.is_file() or not path.stat().st_size:
        raise FileNotFoundError
    db = sqlite3.connect(path.as_uri() + "?mode=ro", uri=True, timeout=0.25)
    deadline = time.monotonic() + budget
    db.set_progress_handler(lambda: int(time.monotonic() > deadline), 5000)
    db.execute("PRAGMA trusted_schema=OFF")
    db.execute("PRAGMA query_only=ON")
    return db


def task_counts(root):
    """Read counts only. Match TaskScheduler.detect_stuck_tasks' default grace."""
    with closing(local_db(root)) as db:
        row = db.execute("""
            SELECT count(*), count(*) FILTER (WHERE state='RUNNING'),
            count(*) FILTER (WHERE state='RUNNING' AND
              (julianday('now') - julianday(started_at))*86400 > max(300,timeout_seconds*2)),
            count(*) FILTER (WHERE state IN ('PENDING','READY','RETRYING','WAITING_APPROVAL','PAUSED')
              AND julianday('now') - julianday(updated_at) >= 7)
            FROM auto_tasks
        """).fetchone()
    return dict(zip(("total", "running", "stalled", "old"), row))


def _database(root):
    with closing(local_db(root)) as db:
        if db.execute("PRAGMA quick_check(1)").fetchone() != ("ok",):
            return "error", "SQLite indica daños de integridad."
        db.execute("SELECT id FROM user_profiles LIMIT 1").fetchone()
    return "ok", "SQLite superó quick_check y respondió a la consulta de perfiles."


def _memory(root):
    with closing(local_db(root)) as db:
        count = db.execute("SELECT count(*) FROM smart_memories").fetchone()[0]
    return "ok", f"Registros accesibles en smart_memories = {count}."


def _agents(root):
    t = task_counts(root)
    return ("warning" if t["stalled"] or t["old"] else "ok",
            f"Tareas en ejecución = {t['running']}, con plazo excedido = {t['stalled']}, antiguas = {t['old']}.")


def _skills(root):
    count = 0
    for subdir in ("skills", ".agents/skills"):
        folder = safe_path(root, subdir)
        if not folder.is_dir():
            continue
        for i, child in enumerate(islice(folder.iterdir(), 257)):
            if i >= 256:
                return "warning", "Inventario parcial por límite de 256 entradas por carpeta."
            md = safe_path(root, f"{subdir}/{child.name}/SKILL.md")
            if md.is_file():
                with md.open("rb") as stream:
                    count += bool(stream.read(2048).strip())
    return ("ok" if count else "not_configured"), f"Fichas SKILL.md legibles con contenido = {count}."


def _nfc():
    from app.services.nfc_hardware import inventory
    info = inventory()
    available = sum(bool(r.get("available")) for r in info["readers"])
    return ("unverified" if available else "warning"), f"Lectores PC/SC disponibles = {available}. NFC sin probar."


def _updates(root):
    if not safe_path(root, "liseth-install.json").is_file():
        return "not_configured", "Falta el manifiesto de instalación."
    for name in ("trust", "channel"):
        safe_path(root, f".liseth-updates/{name}.json")
    from .updates import UpdateManager
    status = UpdateManager(root).status()
    channel = status.get("channel")
    if channel not in _ENUMS["channel"]:
        return "error", "Canal desconocido."
    trusted = status.get("trusted") is True
    pending = status.get("pending") is True
    return ("warning" if pending or not trusted else "ok",
            f"Canal {channel}. Clave registrada = {int(trusted)}, operación pendiente = {int(pending)}.")


def _services(root):
    marker = safe_path(root, "data/ops/running.json")
    if not marker.exists():
        return "unverified", "No hay marcador de proceso local."
    import psutil
    info = json.loads(_read(marker))
    pid, port = info["pid"], info["port"]
    if type(pid) is not int or type(port) is not int or pid <= 0 or not 0 < port < 65536:
        raise ValueError("Marcador inválido.")
    proc = psutil.Process(pid)
    started = datetime.fromisoformat(info["started"].replace("Z", "+00:00")).timestamp()
    if proc.create_time() > started + 2 or proc.status() in (psutil.STATUS_STOPPED, psutil.STATUS_ZOMBIE):
        return "error", "Marcador obsoleto o proceso detenido."
    try:
        if any(c.status == psutil.CONN_LISTEN and c.laddr.port == port
               for c in proc.net_connections(kind="tcp")):
            return "ok", "El proceso registrado escucha en el puerto esperado. Respuesta HTTP sin probar."
    except psutil.AccessDenied:
        return "unverified", "Proceso presente. El sistema no permite consultar sus puertos."
    return "warning", "El proceso registrado carece del puerto esperado en escucha."


def _models(root, flags, vault, failures, selected=None):
    if selected == "local":
        from app.services.embedded_brain import embedded_engine
        result = embedded_engine.process("Hola", user_name="QA")
        ready = result.get("brain") == "liseth-embedded-core" and bool(result.get("text", "").strip())
        if not ready:
            return "error", "El motor básico no devolvió una respuesta válida."
        return "ok", "El motor básico respondió a una consulta sintética sin acceder a Internet."
    remote = len(flags & {"GEMINI_API_KEY", "GROQ_API_KEY", "OPENAI_API_KEY", "ANTHROPIC_API_KEY"})
    gguf = safe_path(root, "data/local-chat/model.gguf")
    server = safe_path(root, "data/local-chat/llama-server.exe")
    local = False
    if gguf.is_file() and server.is_file():
        with gguf.open("rb") as model, server.open("rb") as exe:
            local = model.read(4) == b"GGUF" and exe.read(2) == b"MZ"
    if selected == "qwen-local" and not local:
        return "error", "El perfil selecciona Qwen, pero falta el servidor o el archivo GGUF válido."
    configured = remote or local or vault or "OLLAMA_ENABLED" in flags or "LISETH_LOCAL_CHAT_DIR" in flags
    state = "warning" if failures else "unverified" if configured else "not_configured"
    return state, f"Cabeceras GGUF y ejecutable local = {int(local)}, claves declaradas = {remote}, almacén protegido = {int(vault)}."


def _files(root):
    folder = safe_path(root, "data")
    if not folder.is_dir() or not os.access(folder, os.R_OK | os.W_OK):
        return "error", "El directorio data falta o su acceso es insuficiente."
    with os.scandir(folder) as stream:
        next(stream, None)
    return "ok", "Se pudo enumerar data. El sistema indica permiso de escritura. No se crearon archivos."


def metrics(root):
    raw = resource_optimizer_service.get_system_metrics()
    numbers = {k: int(raw[k]) for k in ("process_rss_mb", "process_threads", "host_ram_available_mb",
                                        "host_ram_used_percent", "host_cpu_percent") if k in raw}
    numbers["free_mib"] = shutil.disk_usage(root).free // MiB
    return numbers


def _audio(packages):
    if not packages.get("sounddevice"):
        return "error", "Falta sounddevice."
    cache = getattr(sys.modules.get("app.core.audio_devices"), "_cache", None)
    if not cache:
        return "unverified", "Biblioteca disponible, sin inventario de dispositivos en este proceso."
    inputs, outputs = len(cache.get("input", [])), len(cache.get("output", []))
    return ("ok" if inputs and outputs else "warning"), f"Inventario en memoria con {inputs} entradas y {outputs} salidas."


def runtime_failures(root):
    # Never start a provider or import a service with constructor side effects.
    config = sys.modules.get("app.config")
    if getattr(config, "BASE_DIR", None) != Path(root).absolute():
        return 0
    router = getattr(sys.modules.get("app.services.brain_router"), "brain_router", None)
    now = time.monotonic()
    return sum(when > now for _, when in list(getattr(router, "_provider_failures", {}).values()))


def diagnose(root: Path) -> dict:
    started = time.monotonic()
    root = Path(root)
    report = {"version": __version__, "system": sys.platform, "python": sys.version.split()[0],
              "checked_at": datetime.now(timezone.utc).isoformat(), "checks": []}
    packages = report["dependencies"] = dependencies()
    settings, flags, vault, failures, invalid = {}, set(), False, 0, False
    try:
        settings = _profile(root)
        flags = _presence(root)
        vault = safe_path(root, "data/ops/secrets.dpapi").is_file()
        failures = runtime_failures(root)
    except Exception:
        invalid = True
    report["config"] = settings

    def check(component, probe, recommendation):
        try:
            state, evidence = probe()
        except FileNotFoundError:
            state, evidence = "error", "Falta el archivo requerido o está vacío."
        except sqlite3.Error:
            state, evidence = "error", "SQLite no respondió, superó el tiempo o falta el esquema previsto."
        except Exception:
            state, evidence = "error", "No se pudo completar la lectura local. Revisa el formato y los permisos."
        report["checks"].append({
            "component": component, "status": state, "checked_at": datetime.now(timezone.utc).isoformat(),
            "result": _RESULT[state], "evidence": evidence,
            "problems": [] if state == "ok" else [evidence], "recommendation": recommendation,
        })

    def core():
        missing = sum(packages[k] in (None, "unknown") for k in CORE)
        entry = safe_path(root, "app/main.py").is_file()
        ok = entry and not invalid and not missing and sys.version_info >= (3, 10)
        return ("error" if not ok else "ok" if settings else "warning",
                f"Entrada presente = {int(entry)}, requisitos básicos fallidos = {missing}, perfil leído = {int(bool(settings))}, configuración ilegible = {int(invalid)}.")

    def resources():
        m = report["metrics"] = metrics(root)
        state = "warning" if m["free_mib"] < 512 or m.get("host_ram_used_percent", 0) >= 92 else "ok"
        return state, f"Libres = {m['free_mib']} MiB. RAM ocupada = {m.get('host_ram_used_percent', 'sin lectura')} %."

    def voice():
        if settings.get("voice") == "off":
            return "not_configured", "Voz desactivada en el perfil."
        tts = packages["edge-tts"] if settings.get("voice") == "online" else packages["pywin32"]
        return ("unverified" if tts else "warning",
                f"Biblioteca de síntesis = {int(bool(tts))}, Vosk = {int(bool(packages['vosk']))}. Sin reproducir audio.")

    def payments():
        stripe = {"STRIPE_SECRET_KEY", "STRIPE_WEBHOOK_SECRET"} <= flags
        terminal = {"LISETH_TERMINAL_TEST_KEY", "LISETH_TERMINAL_READER", "LISETH_TERMINAL_COUNTRY"} <= flags
        payment_file = safe_path(root, "data/payment_gateways_config.json").is_file()
        configured = stripe or terminal or payment_file
        return ("unverified" if configured else "not_configured",
                f"SDK Stripe = {int(bool(packages['stripe']))}. Configuración posible = {int(configured)}. Sin transacción.")

    def automation():
        if settings.get("tools") is False:
            return "not_configured", "Herramientas desactivadas en el perfil."
        ready = packages["pyautogui"] and packages["apscheduler"]
        return ("unverified" if ready else "warning",
                f"PyAutoGUI = {int(bool(packages['pyautogui']))}, planificador = {int(bool(packages['apscheduler']))}.")

    check("core", core, "Revisa el entorno Python, la instalación y el asistente de configuración.")
    check("models", lambda: _models(root, flags, vault, failures, settings.get("model")),
          "Prueba el modelo elegido con una consulta autorizada.")
    check("voice", voice, "Prueba la voz seleccionada en el panel local.")
    check("audio", lambda: _audio(packages), "Revisa los dispositivos y permisos de audio.")
    check("memory", lambda: _memory(root), "Revisa el almacenamiento de memoria y sus migraciones.")
    check("agents", lambda: _agents(root), "Comprueba el historial antes de repetir una tarea.")
    check("skills", lambda: _skills(root), "Comprueba el catálogo local y valida las habilidades antes de usarlas.")
    check("database", lambda: _database(root), "Ante errores de SQLite conserva la base y valida una copia aislada.")
    check("nfc", _nfc, "Comprueba el controlador y la compatibilidad NFC del lector.")
    check("payments", payments, "Comprueba la pasarela en el entorno de pruebas autorizado.")
    check("files", lambda: _files(root), "Verifica permisos del usuario sobre data.")
    check("automation", automation, "Comprueba permisos y herramientas en una sesión interactiva.")
    check("services", lambda: _services(root), "Consulta el monitor del servidor local.")
    check("connections", lambda: ("warning" if failures else "unverified",
                                  f"Proveedores en espera observados en este proceso = {failures}. Sin sondeo de red."),
          "Comprueba el proveedor cuando se autorice una conexión.")
    check("updates", lambda: _updates(root), "Revisa la clave de confianza y el canal antes de actualizar.")
    check("resources", resources, "Revisa el espacio libre y la carga de memoria.")
    try:
        report["incidents"] = [{key: i[key] for key in ("component", "kind", "severity", "count", "status")}
                               for i in IncidentLog(root).list(limit=50)]
    except Exception:
        report["incidents"] = None
    report["duration_ms"] = round((time.monotonic() - started) * 1000)
    report["ok"] = all(c["status"] != "error" for c in report["checks"])
    return report


def export_support(root: Path, destination: Path) -> Path:
    target = Path(destination).absolute()
    if target.suffix.lower() != ".zip":
        raise ValueError("Elige un nombre de archivo .zip nuevo.")
    safe_path(Path(target.anchor), str(target.relative_to(target.anchor)))
    payload = json.dumps(diagnose(root), indent=2, ensure_ascii=False).encode("utf-8")
    with zipfile.ZipFile(target, "x", compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("diagnostic.json", payload)
    return target
