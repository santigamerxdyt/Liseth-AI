"""File roots used by the local desktop tools."""
import os
from pathlib import Path

from app.config import settings


def workspace_path(path: Path, *, write: bool = False) -> Path:
    return WorkspaceScope(write=write).validate(path)


class WorkspaceScope:
    """Snapshot root configuration for one operation, still resolve each individual path."""
    def __init__(self, *, write=False):
        self.write = write
        self.base = settings.BASE_DIR.resolve()
        self.data = settings.DATA_DIR.resolve()
        roots = [settings.ARCHIVOS_CREADOS_DIR.resolve(), settings.UPLOADS_DIR.resolve()]
        roots.extend(Path(item).expanduser().resolve() for item in
                     os.getenv("LISETH_WORKSPACE_ROOTS", "").split(os.pathsep)
                     if item.strip() and Path(item).is_absolute())
        if not write:
            roots.append(self.base)
        self.roots = tuple(roots)

    def validate(self, path: Path) -> Path:
        target = path.expanduser().resolve()
        return _validate(target, self)


def _validate(target: Path, scope: WorkspaceScope) -> Path:
    reserved = {".git", ".ssh", ".aws", ".codex", ".venv", ".agents", "node_modules",
                ".obsidian", "tokens", "api_keys.json", ".session_secret", "scratch",
                "_backup_pre_upgrade", "_backup_pre_hardening", "jarvis.zip"}
    # Match reserved locations inside this installation even when the repository
    # itself lives inside an ancestor named "scratch" or ".codex".
    base = scope.base
    parts = target.relative_to(base).parts if target.is_relative_to(base) else target.parts
    if any(p.lower() in reserved or p.lower().startswith(".env") for p in parts):
        raise PermissionError("Recurso reservado para la aplicación.")
    if target.match("*claves*.txt") or target.match("*api*key*.txt") or target.suffix.lower() in {".db", ".sqlite", ".pfx", ".key", ".pem"}:
        raise PermissionError("Archivo de credenciales o almacenamiento interno.")
    if target.is_relative_to(scope.data):
        raise PermissionError("Los datos internos se administran desde su panel.")
    if not any(target.is_relative_to(root) and (not scope.write or target != root) for root in scope.roots):
        raise PermissionError("Ruta fuera de los espacios de trabajo autorizados.")
    return target
