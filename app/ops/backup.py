"""Liseth Backup & Recovery. Local, user-bound DPAPI snapshots for Windows."""
from __future__ import annotations

from contextlib import closing, contextmanager, nullcontext
from datetime import datetime, timezone
import hashlib
import io
import json
import os
from pathlib import Path
import re
import secrets
import sqlite3
import tempfile
import time

from dotenv import dotenv_values

from app import __version__
from .locks import local_path, operation_lock, reject_link


_CHUNK = 4 * 1024**2
_MAX_MANIFEST = 32 * 1024**2
_ID = re.compile(r"[0-9]{8}T[0-9]{12}Z-[0-9a-f]{12}")
_FOLDERS = {
    "data": "data", "tokens": "tokens", "config": "config", "skills": "skills",
    ".agents/skills": "skills", "uploads": "documents", "archivos_creados": "documents",
    "Knowledge": "documents",
}
_FILES = {
    ".env": "config", ".env.local": "config", "SOUL.md": "config", "skills-lock.json": "skills",
    "data/ops/profile.json": "config", "data/ops/secrets.dpapi": "config",
}
_EXCLUDED = {"ops", "backups", "models", "local-chat", "downloads", "diagnostics", "cache", "logs", "tmp"}
_SIDECARS = ("-wal", "-shm", "-journal")
_DATABASES = (".db", ".sqlite", ".sqlite3")


def _protect(data: bytes) -> bytes:
    import win32crypt

    return win32crypt.CryptProtectData(data, "Liseth", None, None, None, 1)


def _unprotect(path: Path, limit: int) -> bytes:
    import win32crypt

    reject_link(path)
    with path.open("rb") as stream:
        block = stream.read(limit + 4097)
    if len(block) > limit + 4096:
        raise ValueError("Bloque de respaldo demasiado grande.")
    try:
        data = win32crypt.CryptUnprotectData(block, None, None, None, 1)[1]
    except Exception:
        raise ValueError("Copia dañada o cuenta de Windows incorrecta.") from None
    if len(data) > limit:
        raise ValueError("Bloque de respaldo no válido.")
    return data


def _write(path: Path, data: bytes) -> int:
    encrypted = _protect(data)
    with path.open("xb") as stream:
        stream.write(encrypted)
        stream.flush()
        os.fsync(stream.fileno())
    return len(encrypted)


def _component(name: str) -> str:
    if name in _FILES:
        return _FILES[name]
    for prefix, component in _FOLDERS.items():
        if name.startswith(prefix + "/"):
            if component == "data":
                part = name.split("/")[1].lower()
                if part in _EXCLUDED or name.lower().endswith((".log", ".tmp", *_SIDECARS)):
                    break
                if name.lower().endswith(_DATABASES):
                    return "database"
            return component
    raise ValueError("Componente ajeno al respaldo.")


def _inventory(root: Path):
    def files(directory):
        for item in sorted(directory.iterdir()):
            reject_link(item)
            if item.name.lower() in {"__pycache__", ".git", "node_modules", ".venv"}:
                continue
            if directory == root / "data" and item.name.lower() in _EXCLUDED:
                continue
            if item.is_dir():
                yield from files(item)
            elif not item.is_file():
                raise ValueError("Se esperaba un archivo ordinario.")
            elif (item.is_relative_to(root / "data")
                  and item.name.lower().endswith((".log", ".tmp", *_SIDECARS))):
                continue
            else:
                yield item

    for folder in _FOLDERS:
        directory = local_path(root / folder)
        if directory.exists():
            yield from files(directory)
    for name in _FILES:
        path = local_path(root / name)
        if path.exists():
            if not path.is_file():
                raise ValueError("Configuración de Liseth inválida.")
            yield path


def database_path(root: Path) -> Path:
    """Other URLs cannot safely be backed up with the local data directory."""
    expected = local_path(root / "data" / "jarvis.db")
    env_path = local_path(root / ".env")
    url = os.environ.get("DATABASE_URL")
    if url is None and env_path.is_file():
        url = dotenv_values(env_path, interpolate=False).get("DATABASE_URL")
    if url is not None:
        prefix = "sqlite+aiosqlite:///"
        if not url.startswith(prefix) or local_path(root / url[len(prefix):]) != expected:
            raise ValueError("Solo se admite la base local data/jarvis.db en modo gestionado.")
    for suffix in _SIDECARS:
        reject_link(Path(str(expected) + suffix))
    return expected


def check_database(db: sqlite3.Connection, *, quick=False):
    db.execute("PRAGMA trusted_schema=OFF")
    query = "PRAGMA quick_check" if quick else "PRAGMA integrity_check"
    if db.execute(query).fetchall() != [("ok",)] or db.execute("PRAGMA foreign_key_check").fetchone():
        raise ValueError("Falló la validación de integridad SQLite.")


@contextmanager
def _source(path: Path, component: str):
    if component == "database":
        # Capture WAL pages without placing an unencrypted staging DB on disk.
        deadline = time.monotonic() + 60

        def progress(status, remaining, pages):
            if time.monotonic() > deadline:
                raise TimeoutError("SQLite ocupada. Detén las escrituras y repite la copia.")

        uri = path.as_uri() + "?mode=ro"
        with closing(sqlite3.connect(uri, uri=True, timeout=3)) as db, closing(sqlite3.connect(":memory:")) as copy:
            db.backup(copy, pages=256, progress=progress)
            check_database(copy)
            data = copy.serialize() if copy.execute("PRAGMA page_count").fetchone()[0] else b""
        with io.BytesIO(data) as stream:
            yield stream
    else:
        before = path.stat()
        with path.open("rb") as stream:
            yield stream
        after = path.stat()
        if (before.st_size, before.st_mtime_ns, before.st_ino) != (after.st_size, after.st_mtime_ns, after.st_ino):
            raise RuntimeError("Archivo modificado durante la copia. Vuelve a intentarlo.")


def _validate_entry(name: str, item: dict):
    if not isinstance(name, str) or any(not part or part in {".", ".."} or os.path.isreserved(part) or "\\" in part
           for part in name.split("/")):
        raise ValueError("Ruta de respaldo no válida.")
    if (not isinstance(item, dict) or item.get("component") != _component(name)
            or not isinstance(item.get("origin"), str) or not _ID.fullmatch(item["origin"])
            or not isinstance(item.get("blob"), str) or not re.fullmatch("[0-9a-f]{32}", item["blob"])
            or not isinstance(item.get("sha256"), str) or not re.fullmatch("[0-9a-f]{64}", item["sha256"])
            or type(item.get("size")) is not int or item["size"] < 0):
        raise ValueError("Referencia de respaldo no válida.")


def _validate_restore(path: Path, name: str) -> str:
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro&immutable=1", uri=True)) as db:
        check_database(db)
        if name.lower() == "data/jarvis.db":
            from .migrations import validate_schema
            return validate_schema(db)
        if name.lower() == "data/projects.sqlite3":
            from tools.project_recovery import check
            check(db)
    return "ok"


class BackupManager:
    def __init__(self, root: Path):
        self.root = local_path(root)
        self.directory = local_path(self.root / "data" / "backups" / "liseth")

    def _folder(self, backup_id: str) -> Path:
        if not isinstance(backup_id, str) or not _ID.fullmatch(backup_id):
            raise ValueError("Identificador de respaldo no válido.")
        return local_path(self.directory / backup_id)

    def _manifest(self, backup_id, staging=None):
        folder = staging or self._folder(backup_id)
        data = json.loads(_unprotect(folder / "manifest.dpapi", _MAX_MANIFEST))
        if (not isinstance(data, dict) or data.get("format") != 1 or data.get("id") != backup_id
                or not isinstance(data.get("files"), dict) or data.get("kind") not in ("full", "incremental")
                or not all(isinstance(data.get(k), str) for k in ("reason", "created_at", "version"))
                or type(data.get("size")) is not int or data["size"] < 0):
            raise ValueError("Manifiesto incompatible.")
        for name, item in data["files"].items():
            _validate_entry(name, item)
        return data

    def _summary(self, manifest, status):
        files = manifest["files"]
        folder = self._folder(manifest["id"])
        encrypted = folder / "manifest.dpapi"
        reject_link(encrypted)
        return {
            **{key: manifest[key] for key in ("id", "kind", "reason", "created_at", "version")},
            "location": str(folder), "status": status,
            "size": manifest["size"] + encrypted.stat().st_size,
            "integrity": "DPAPI + SHA-256",
            "components": sorted({item["component"] for item in files.values()}),
            "depends_on": sorted({item["origin"] for item in files.values()} - {manifest["id"]}),
            "files": len(files),
        }

    def _ids(self):
        if not local_path(self.directory).exists():
            return []
        return sorted((p.name for p in self.directory.iterdir() if _ID.fullmatch(p.name)), reverse=True)

    def list(self) -> list[dict]:
        result = []
        for backup_id in self._ids():
            try:
                result.append(self._summary(self._manifest(backup_id), "available"))
            except (OSError, TypeError, KeyError, ValueError):
                result.append({"id": backup_id, "status": "unreadable", "components": []})
        return result

    def create(self, kind="full", reason="manual") -> dict:
        with operation_lock(self.root):
            return self._create(kind, reason)

    def _check_parts(self, manifest):
        """Check presence and size hourly. Re-read protected data if a part changed after publication."""
        published = (self._folder(manifest["id"]) / "manifest.dpapi").stat().st_mtime_ns
        for item in manifest["files"].values():
            source = self._folder(item["origin"])
            for offset in range(0, item["size"], _CHUNK):
                part = source / f"{item['blob']}.{offset // _CHUNK}"
                reject_link(part)
                info = part.stat()
                expected = min(_CHUNK, item["size"] - offset)
                if not expected <= info.st_size <= expected + 4096 or info.st_mtime_ns > published:
                    self._read(manifest)
                    return

    def scheduled(self, today, previous_id=None):
        """Keep manual incrementals strict. A broken scheduled chain starts a fresh full copy."""
        from .incidents import IncidentLog
        with operation_lock(self.root):
            if previous_id:
                try:
                    manifest = self._manifest(previous_id)
                    if manifest["reason"] == "scheduled" and manifest["created_at"][:10] == today:
                        self._check_parts(manifest)
                        return self._summary(manifest, "available")
                except (FileNotFoundError, ValueError, TypeError, KeyError):
                    pass
            ids = self._ids()
            if ids:
                try:
                    prior = self.verify(ids[0])
                except (FileNotFoundError, ValueError, TypeError, KeyError):
                    # Do not rewrite the damaged backup. The full copy still has to pass _read.
                    rebuilt = self._create("full", "scheduled")
                    try:
                        IncidentLog(self.root).record("backup", "backup_chain_broken", "HIGH",
                                                     action="full_backup", result="verified")
                    except Exception:
                        # The independent incident database must not invalidate a verified snapshot.
                        pass
                    return rebuilt
                if prior["reason"] == "scheduled" and prior["created_at"][:10] == today:
                    return prior
            return self._create("incremental", "scheduled")

    def _create(self, kind: str, reason: str) -> dict:
        """Caller holds the operation lock through validation and publication."""
        if kind not in {"full", "incremental"}:
            raise ValueError("Tipo de copia no válido.")
        database_path(self.root)
        previous = {}
        if kind == "incremental":
            ids = self._ids()
            if ids:
                previous = self._manifest(ids[0])["files"]
            else:
                kind = "full"
        now = datetime.now(timezone.utc)
        backup_id = now.strftime("%Y%m%dT%H%M%S%fZ-") + secrets.token_hex(6)
        folder = self._folder(backup_id)
        self.directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        manifest = {"format": 1, "id": backup_id, "kind": kind, "reason": reason,
                    "version": __version__, "created_at": now.isoformat(), "files": {}, "size": 0}
        with tempfile.TemporaryDirectory(dir=self.directory, prefix=".pending-") as pending:
            staging = Path(pending)
            for path in _inventory(self.root):
                name = path.relative_to(self.root).as_posix()
                component = _component(name)
                old = previous.get(name)
                with _source(path, component) as stream:
                    if old:
                        if hashlib.file_digest(stream, "sha256").hexdigest() == old["sha256"]:
                            manifest["files"][name] = old
                            continue
                        stream.seek(0)
                    blob = secrets.token_hex(16)
                    digest = hashlib.sha256()
                    size = 0
                    while block := stream.read(_CHUNK):
                        part = staging / f"{blob}.{size // _CHUNK}"
                        manifest["size"] += _write(part, block)
                        digest.update(block)
                        size += len(block)
                    manifest["files"][name] = dict(component=component, blob=blob, origin=backup_id,
                                                   size=size, sha256=digest.hexdigest())
            data = json.dumps(manifest).encode()
            if len(data) > _MAX_MANIFEST:
                raise ValueError("Demasiados archivos para el manifiesto.")
            _write(staging / "manifest.dpapi", data)
            checked = self._manifest(backup_id, staging)
            self._read(checked, staging=staging)
            staging.rename(folder)
        return self._summary(checked, "verified")

    def _read(self, manifest, *, staging=None, destination=None, components=None) -> dict:
        checks = {}
        for name, item in manifest["files"].items():
            selected = destination is not None and (components is None or item["component"] in components)
            source = staging if staging and item["origin"] == manifest["id"] else self._folder(item["origin"])
            digest = hashlib.sha256()
            if selected:
                path = destination / name
                path.parent.mkdir(parents=True, exist_ok=True)
            with (path.open("xb") if selected else nullcontext()) as out:
                for offset in range(0, item["size"], _CHUNK):
                    block = _unprotect(source / f"{item['blob']}.{offset // _CHUNK}", _CHUNK)
                    if len(block) != min(_CHUNK, item["size"] - offset):
                        raise ValueError("Bloque de tamaño incorrecto.")
                    digest.update(block)
                    if out:
                        out.write(block)
            if digest.hexdigest() != item["sha256"]:
                raise ValueError("Huella del respaldo incorrecta.")
            if selected and item["component"] == "database":
                checks[name] = _validate_restore(path, name)
        return checks

    def verify(self, backup_id: str) -> dict:
        manifest = self._manifest(backup_id)
        self._read(manifest)
        return self._summary(manifest, "verified")

    def restore(self, backup_id: str, destination: Path, components=None) -> dict:
        """Materialize a private, new directory. Never activate files or replace live data."""
        destination = local_path(destination)
        if destination.exists():
            raise FileExistsError("El destino ya existe.")
        if destination.is_relative_to(self.root) or not destination.parent.is_dir():
            raise ValueError("Elige una carpeta nueva fuera de la instalación con un padre existente.")
        manifest = self._manifest(backup_id)
        summary = self._summary(manifest, "restored")
        if components is not None:
            selected = {components} if isinstance(components, str) else set(components)
            if not selected or not selected.issubset(summary["components"]):
                raise ValueError("El respaldo no incluye los componentes indicados.")
            summary["components"] = sorted(selected)
        with tempfile.TemporaryDirectory(dir=destination.parent, prefix=".recovery-") as pending:
            staging = Path(pending)
            checks = self._read(manifest, destination=staging, components=summary["components"])
            staging.rename(destination)
        count = sum(item["component"] in summary["components"] for item in manifest["files"].values())
        return {**summary, "destination": str(destination), "databases": checks, "files": count}
