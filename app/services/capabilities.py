"""Local, bounded observations. Never retain URLs, arguments, content or exception messages."""
from datetime import datetime, timezone
from functools import wraps
from threading import Lock

_last = {}
_lock = Lock()


def _now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def observe(name, result):
    with _lock:
        _last[name] = {"last_run": _now(), "result": result, "runs": _last.get(name, {}).get("runs", 0) + 1}


def track_tool(fn):
    @wraps(fn)
    async def call(self, name, args):
        from app.services.action_dispatcher import SYSTEM_TOOL_DECLARATIONS, _SYNC_TOOL_REGISTRY
        known = name in _SYNC_TOOL_REGISTRY or any(t["name"] == name for t in SYSTEM_TOOL_DECLARATIONS)
        try:
            result = await fn(self, name, args)
            if not result or not str(result).strip():
                result = "Error ejecutando la herramienta. Falta confirmación del resultado."
            if known:
                observe(name, "ERROR" if str(result).startswith(("Error ejecutando", "No se pudo")) else "RESPONSE")
            return result
        except BaseException:
            if known:
                observe(name, "INTERRUPTED")
            raise
    return call


def registry():
    from app.services.action_dispatcher import SYSTEM_TOOL_DECLARATIONS, _SYNC_TOOL_REGISTRY
    from app.services.terminal_payments import configuration
    from app.services.action_dispatcher import action_dispatcher
    from app.services.nfc_hardware import proximity
    with _lock:
        observations = _last.copy()
    now = _now()
    entries = {}

    def add(name, service, deps, permissions, state, limits):
        entries[name] = {"service": service, "dependencies": deps, "permissions": permissions,
                         "connection": state, "limitations": limits, "last_check": now,
                         "last_run": None, "result": None, "runs": 0, **observations.get(name, {})}

    for name in sorted(set(_SYNC_TOOL_REGISTRY) | {item["name"] for item in SYSTEM_TOOL_DECLARATIONS}):
        module, function = _SYNC_TOOL_REGISTRY.get(name, ("app.services.action_dispatcher", "execute_tool"))
        add(name, module + "." + function, [module], action_dispatcher.classify_permission_level(name, {}),
            "REGISTERED", "Una respuesta de la herramienta no demuestra un efecto externo.")
    add("nfc.windows", "nfc_hardware.exchange", ["WinRT Proximity", "ndeflib"], "Propietario y sensor",
        proximity()["state"], "Escritura con confirmación explícita. Sin validación bancaria.")
    add("nfc.terminal", "terminal_payments", ["stripe", "lector registrado"], "Propietario, clave de prueba",
        configuration(), "Solo pruebas US/USD. La configuración no confirma conectividad.")
    formats = {}
    for extensions, features, dependency in [
        ("txt md csv tsv json xml yaml yml html css js ts py java c cpp", ["write_utf8"], "document_writer"),
        ("pdf", ["create", "extract_text", "ocr"], "PDFium, ReportLab, OCR"),
        ("docx pptx", ["create", "replace_text_copy"], "Office Open XML"),
        ("xlsx", ["create", "stats"], "openpyxl, pandas"),
        ("doc ppt xls", ["extract_text"], "Windows IFilter"),
        ("png jpg jpeg bmp tiff", ["ocr"], "Pillow, OCR"),
        ("mp3 wav flac", ["detect_type", "info"], "pydub, FFmpeg"),
        ("mp4 mov webm", ["detect_type", "info"], "FFprobe"),
        ("zip", ["list"], "zipfile"),
    ]:
        for ext in extensions.split():
            formats[ext] = {"operations": features, "dependency": dependency}
    return {"checked_at": now, "capabilities": entries, "file_formats": formats,
            "scope": "Proceso actual. El catálogo de formatos es conservador y no verifica cada archivo."}
