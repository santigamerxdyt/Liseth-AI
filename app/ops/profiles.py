"""Local policy and per-account bootstrap secrets for managed Windows installations."""
import json
import os
from pathlib import Path
import secrets
import tempfile

from .locks import local_path

PROVIDERS = {"gemini": "GEMINI_API_KEY", "openai": "OPENAI_API_KEY", "claude": "ANTHROPIC_API_KEY",
             "groq": "GROQ_API_KEY"}
LANGUAGES = ("es-CO", "es-ES", "es-MX")
MODES = ("normal", "low", "development", "research", "autonomous", "intensive", "offline")
MODELS = ("local", "qwen-local", "auto", *PROVIDERS)
CHANNELS = ("stable", "beta", "development")
CONTROL = ("MASTER_ENCRYPTION_KEY", "SESSION_SECRET", "JARVIS_ACCESS_PIN")


def atomic(path, content):
    path = local_path(path)
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    handle = tempfile.NamedTemporaryFile(dir=path.parent, delete=False)
    pending = Path(handle.name)
    try:
        with handle as f:
            f.write(content)
            f.flush()
            os.fsync(f.fileno())
        os.replace(pending, path)
    finally:
        pending.unlink(missing_ok=True)


def write_json(path, data):
    atomic(path, (json.dumps(data, ensure_ascii=False, indent=2) + "\n").encode())


def defaults(mode="offline"):
    if mode not in MODES:
        raise ValueError("Perfil desconocido.")
    return dict(profile=mode, language="es-CO", model="local" if mode in ("offline", "low") else "auto",
                voice="off", memory=True, roots=[], tools=False, notifications=False,
                background=mode == "autonomous", recovery=False, backups=False, autonomy=0,
                gpu=False, channel="development" if mode == "development" else "beta",
                threads=2 if mode in ("low", "offline") else 4,
                tokenLimit={"intensive": 150000, "low": 8000, "research": 70000}.get(mode, 30000),
                remoteBudget=0, agents=[], completed=False)


def validate(profile):
    if not isinstance(profile, dict):
        raise ValueError("El perfil guardado debe ser un objeto.")
    p = dict(profile)
    if set(p) != set(defaults()):
        raise ValueError("El perfil no corresponde a esta versión.")
    for key, choices in (("profile", MODES), ("model", MODELS), ("language", LANGUAGES),
                         ("channel", CHANNELS), ("voice", ("off", "local", "online"))):
        if p[key] not in choices:
            raise ValueError("Selección incorrecta en " + key)
    for key, default in defaults().items():
        if type(p[key]) is not type(default):
            raise ValueError("Tipo incorrecto en " + key)
    if not (1 <= p["threads"] <= 8 and 100 <= p["tokenLimit"] <= 500000
            and 0 <= p["remoteBudget"] <= p["tokenLimit"] and p["autonomy"] in (0, 1, 2)):
        raise ValueError("Límite de uso no válido.")
    if p["gpu"]:
        raise ValueError("La candidata utiliza CPU. GPU pendiente de validación.")
    if p["profile"] == "offline" and (p["model"] in PROVIDERS or p["voice"] == "online"
                                       or p["remoteBudget"] or p["notifications"]):
        raise ValueError("El modo sin conexión no admite servicios remotos.")
    if p["model"] in PROVIDERS and not p["remoteBudget"]:
        raise ValueError("Indica el presupuesto diario en tokens antes de activar un proveedor.")
    if p["profile"] == "development" and p["channel"] != "development":
        raise ValueError("El perfil de desarrollo requiere el canal de desarrollo.")
    if p["agents"] not in ([], ["local"]):
        raise ValueError("Grupo de agentes desconocido.")
    if (p["autonomy"] or p["agents"]) and not p["background"]:
        raise ValueError("La autonomía requiere activar el trabajo en segundo plano.")
    if (p["notifications"] or p["recovery"]) and not p["background"]:
        raise ValueError("Activa el segundo plano para notificaciones o recuperación.")
    if p["autonomy"] == 2 and not p["tools"]:
        raise ValueError("Falta autorización de herramientas locales.")
    paths = []
    for raw in p["roots"]:
        if not isinstance(raw, str) or os.pathsep in raw or raw.startswith(("\\\\", "//")):
            raise ValueError("La carpeta debe ser una ruta local.")
        folder = Path(raw)
        if not folder.is_absolute() or not local_path(folder).is_dir():
            raise ValueError("Falta una carpeta autorizada o es un enlace.")
        folder = folder.resolve()
        if folder in (Path(folder.anchor), Path.home()) or Path(os.environ.get("SystemRoot", r"C:\Windows")) in (folder, *folder.parents):
            raise ValueError("Selecciona una carpeta de trabajo más específica.")
        paths.append(str(folder))
    p["roots"] = list(dict.fromkeys(paths))
    return p


def for_installation(root, p):
    root = local_path(root)
    p = validate(p)
    for name in p["roots"]:
        path = Path(name)
        if path.is_relative_to(root) or root.is_relative_to(path):
            raise ValueError("Separa la carpeta de trabajo de la instalación y sus credenciales.")
    return p


def read(root):
    path = local_path(root / "data/ops/profile.json")
    return for_installation(root, json.loads(path.read_bytes()))


def save(root, p):
    write_json(root / "data/ops/profile.json", for_installation(root, p))


def secrets_for(root, *, initialize=False, changes=None):
    import win32crypt
    store = local_path(root / "data/ops/secrets.dpapi")
    if store.exists():
        values = json.loads(win32crypt.CryptUnprotectData(store.read_bytes(), None, None, None, 1)[1])
    elif initialize and not (root / "data/jarvis.db").exists():
        values = {key: secrets.token_urlsafe(36) for key in CONTROL}
    else:
        raise ValueError("El almacén de la cuenta no está disponible. Recupera la configuración.")
    if not all(isinstance(values.get(k), str) and len(values[k]) >= 32 for k in CONTROL):
        raise ValueError("Almacén incompleto.")
    for key, value in (changes or {}).items():
        if key not in PROVIDERS.values():
            raise ValueError("Proveedor no reconocido.")
        if value:
            values[key] = value
        else:
            values.pop(key, None)
    if changes or (initialize and not store.exists()):
        data = win32crypt.CryptProtectData(json.dumps(values).encode(), "Liseth 5", None, None, None, 1)
        atomic(store, data)
    return values


def check_provider(provider, key):
    """Only called from an explicit online check. Never log the request or its response."""
    import httpx
    urls = {"openai": "https://api.openai.com/v1/models", "groq": "https://api.groq.com/openai/v1/models",
            "gemini": "https://generativelanguage.googleapis.com/v1beta/models",
            "claude": "https://api.anthropic.com/v1/models"}
    headers = {"Authorization": "Bearer " + key}
    if provider == "gemini":
        headers = {"x-goog-api-key": key}
    if provider == "claude":
        headers = {"x-api-key": key, "anthropic-version": "2023-06-01"}
    try:
        response = httpx.get(urls[provider], headers=headers, timeout=6, trust_env=False, follow_redirects=False)
        if response.status_code == 200 and (response.json().get("models") or response.json().get("data")):
            return
    except (httpx.HTTPError, ValueError, AttributeError):
        pass
    raise ValueError("No se pudo verificar el catálogo del proveedor. Revisa clave, permisos y conexión.")


def configure(root, p, *, key="", online_check=False, manager=None):
    """Caller holds instance_lock. Check all paths before provider access or local writes."""
    p = for_installation(root, p)
    profile = local_path(root / "data/ops/profile.json")
    vault = local_path(root / "data/ops/secrets.dpapi")
    channel = local_path(root / ".liseth-updates/channel.json")
    if manager and (manager.root != local_path(root) or manager.status()["pending"]):
        raise ValueError("Revisa la instalación y las actualizaciones pendientes antes de guardar.")
    values = secrets_for(root)
    changes = {}
    if p["model"] == "qwen-local":
        from .runtime import check_model
        check_model(root)
    if p["voice"] != "off":
        from .runtime import check_voice
        check_voice(root, p["voice"], online_check)
    if p["model"] in PROVIDERS:
        field = PROVIDERS[p["model"]]
        key = key.strip() or values.get(field)
        if not key or not online_check:
            raise ValueError("La clave y la autorización de comprobación en línea son obligatorias.")
        check_provider(p["model"], key)
        if values.get(field) != key:
            changes[field] = key
    p["completed"] = True
    # Keep the prior encrypted vault, never a plaintext copy of a key.
    paths = [vault, profile, channel] if manager else [vault, profile]
    original = {path: path.read_bytes() if path.exists() else None for path in paths}
    try:
        if changes:
            secrets_for(root, changes=changes)
        save(root, p)
        if manager:
            manager.select_channel(p["channel"])
    except Exception:
        for path in reversed(paths):
            before = original[path]
            if before is None:
                local_path(path).unlink(missing_ok=True)
            elif not local_path(path).exists() or path.read_bytes() != before:
                atomic(path, before)
        raise
    return p
