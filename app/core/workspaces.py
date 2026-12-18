"""File roots used by the local desktop tools."""
import os
from pathlib import Path

from app.config import settings


def workspace_path(path: Path, *, write: bool = False) -> Path:
    target = path.expanduser().resolve()
    reserved = {".git", ".ssh", ".aws", ".codex", ".venv", ".agents", "node_modules",
                ".obsidian", "tokens", "api_keys.json", ".session_secret", "scratch",
                "_backup_pre_upgrade", "_backup_pre_hardening", "jarvis.zip"}
    # Match reserved locations inside this installation even when the repository
    # itself lives inside an ancestor named "scratch" or ".codex".
    base = settings.BASE_DIR.resolve()
    parts = target.relative_to(base).parts if target.is_relative_to(base) else target.parts
    if any(p.lower() in reserved or p.lower().startswith(".env") for p in parts):
        raise PermissionError("Recurso reservado para la aplicación.")
    if target.match("*claves*.txt") or target.match("*api*key*.txt") or target.suffix.lower() in {".db", ".sqlite", ".pfx", ".key", ".pem"}:
        raise PermissionError("Archivo de credenciales o almacenamiento interno.")
    if target.is_relative_to(settings.DATA_DIR.resolve()):
        raise PermissionError("Los datos internos se administran desde su panel.")
    roots = [settings.ARCHIVOS_CREADOS_DIR.resolve(), settings.UPLOADS_DIR.resolve()]
    roots.extend(Path(item).expanduser().resolve() for item in
                 os.getenv("LISETH_WORKSPACE_ROOTS", "").split(os.pathsep) if item.strip() and Path(item).is_absolute())
    if not write:
        roots.append(settings.BASE_DIR.resolve())
    if not any(target.is_relative_to(root) and (not write or target != root) for root in roots):
        raise PermissionError("Ruta fuera de los espacios de trabajo autorizados.")
    return target
