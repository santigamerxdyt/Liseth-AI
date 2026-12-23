"""LISETH UPDATE MANAGER. El llamador mantiene instance_lock durante cada operación."""
from __future__ import annotations

import base64
import contextlib
from http.client import HTTPException
import os
from pathlib import Path
import sysconfig
import re
import shutil
import sys
import tempfile
import time
from urllib.request import HTTPRedirectHandler, build_opener
from uuid import uuid4

from .release import (
    CHANNELS, INDEX, LOCK, MAX_CONTENT, MAX_FILE, MAX_JSON, MAX_PACKAGE,
    build_installer, canonical, inspect_archive, parse_json, read_limited,
    regular, require, sha, validate_index, verify_installation, version_tuple,
)

_CONTROL = ".liseth-updates"
_HASH = re.compile("[0-9a-f]{64}")


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        raise ValueError("El servidor intentó redirigir la descarga.")


def _download(url: str, limit: int) -> bytes:
    try:
        with build_opener(_NoRedirect).open(url, timeout=30) as response:
            require(response.status == 200 and response.geturl() == url, "Origen HTTPS inesperado.")
            content = response.read(limit + 1)
            require(len(content) <= limit, "Descarga demasiado grande.")
            return content
    except (OSError, HTTPException) as exc:
        raise OSError("No se pudo completar la descarga HTTPS.") from exc


def _supported() -> bool:
    return (sys.platform == "win32" and sys.getwindowsversion().build >= 22000
            and sys.version_info[:2] == (3, 14) and sys.maxsize > 2**32
            and sysconfig.get_platform() == "win-amd64")


def _verify_manifest(raw: bytes, key, channel: str) -> dict:
    from cryptography.exceptions import InvalidSignature

    envelope = parse_json(raw)
    require(set(envelope) == {"manifest", "signature"} and isinstance(envelope["manifest"], dict)
            and isinstance(envelope["signature"], str), "Sobre de firma inválido.")
    data = envelope["manifest"]
    try:
        signature = base64.b64decode(envelope["signature"], validate=True)
        key.verify(signature, canonical(data))
    except (InvalidSignature, ValueError) as exc:
        raise ValueError("No se pudo autenticar la publicación.") from exc
    require(set(data) == {
        "product", "schema", "version", "channel", "critical", "size", "unpacked", "sha256",
        "lock_sha256", "issued", "expires", "evidence_sha256",
    } and data["product"] == "liseth-windows-amd64-py314" and type(data["schema"]) is int
        and data["schema"] == 1, "Formato o plataforma incompatible.")
    version_tuple(data["version"])
    require(data["channel"] == channel, "La publicación pertenece a otro canal.")
    require(type(data["critical"]) is bool and type(data["size"]) is int
            and type(data["unpacked"]) is int and 0 < data["size"] <= MAX_PACKAGE
            and 0 < data["unpacked"] <= MAX_CONTENT, "Tamaño o criticidad inválidos.")
    require(all(isinstance(data[k], str) and _HASH.fullmatch(data[k])
                for k in ("sha256", "lock_sha256", "evidence_sha256")), "Huella inválida.")
    require(type(data["issued"]) is int and type(data["expires"]) is int
            and data["issued"] <= time.time() < data["expires"] <= data["issued"] + 30 * 86400,
            "Manifiesto caducado o todavía no válido.")
    return data


class UpdateManager:
    def __init__(self, root: Path, *, healthcheck=None):
        self.root = Path(root).resolve(strict=True)
        self.healthcheck = healthcheck

    def _path(self, name: str) -> Path:
        return regular(self.root, f"{_CONTROL}/{name}")

    def _atomic(self, path: Path, data: bytes):
        folder = regular(self.root, _CONTROL)
        folder.mkdir(mode=0o700, exist_ok=True)
        # Un mismo volumen permite sustituir cada archivo sin una ventana de ausencia.
        with tempfile.NamedTemporaryFile(dir=folder, delete=False) as stream:
            tmp = Path(stream.name)
            try:
                stream.write(data)
                stream.flush()
                os.fsync(stream.fileno())
            except BaseException:
                stream.close()
                tmp.unlink(missing_ok=True)
                raise
        try:
            if path.suffix == ".py" and path.exists():
                # Invalidar también una caché pyc de igual longitud y del mismo segundo.
                stamp = int(tmp.stat().st_mtime)
                if stamp == int(path.stat().st_mtime):
                    os.utime(tmp, (stamp + 1, stamp + 1))
            os.replace(tmp, path)
        finally:
            tmp.unlink(missing_ok=True)

    def _log(self, phase: str, *, error=None, version=None, backup=None):
        # Nunca volcar excepciones, rutas, URL o contenido de la configuración al historial.
        with contextlib.suppress(OSError, ValueError):
            path = self._path("history.json")
            records = parse_json(read_limited(path, MAX_JSON)).get("events") if path.exists() else []
            if isinstance(records, list):
                event = {"time": int(time.time()), "phase": phase,
                         "error": type(error).__name__ if error else None,
                         "version": version, "backup": backup}
                self._atomic(path, canonical({"events": records[-99:] + [event]}))

    def _trust(self):
        path = self._path("trust.json")
        require(path.exists(), "Falta la clave pública de confianza.")
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

        config = parse_json(read_limited(path, MAX_JSON))
        require(isinstance(config.get("public_key"), str), "Clave pública inválida.")
        key = Ed25519PublicKey.from_public_bytes(base64.b64decode(config["public_key"], validate=True))
        base = config.get("base_url")
        if base is not None:
            require(isinstance(base, str) and re.fullmatch(
                r"https://[A-Za-z0-9][A-Za-z0-9.-]*(?::[0-9]{1,5})?/(?:[A-Za-z0-9_-]+/)*", base),
                "La fuente debe ser una URL HTTPS fija con barra final.")
        return key, base

    def _state(self):
        path = self._path("state.json")
        if not path.exists():
            return {"pending": None, "rollback": None}
        state = parse_json(read_limited(path, MAX_JSON))
        require(set(state) == {"pending", "rollback"}, "Registro de recuperación inválido.")
        for record in state.values():
            if record is not None:
                require(isinstance(record, dict) and isinstance(record.get("id"), str)
                        and re.fullmatch("[a-f0-9]{32}", record["id"])
                        and isinstance(record.get("sha256"), str) and _HASH.fullmatch(record["sha256"]),
                        "Registro de recuperación inválido.")
        return state

    def _save(self, state: dict):
        self._atomic(self._path("state.json"), canonical(state))

    def status(self) -> dict:
        path = regular(self.root, INDEX)
        index = validate_index(read_limited(path, MAX_JSON)) if path.exists() else {}
        location = self._path("channel.json")
        channel = (parse_json(read_limited(location, MAX_JSON)).get("channel")
                   if location.exists() else index.get("channel", "stable"))
        require(channel in CHANNELS, "Canal inválido.")
        state = self._state()
        try:
            self._trust()
            trusted = True
        except (OSError, ValueError, ImportError):
            trusted = False
        return {"version": index.get("version"), "channel": channel, "trusted": trusted,
                "pending": state["pending"] is not None, "rollback": state["rollback"] is not None}

    def select_channel(self, channel: str) -> dict:
        require(channel in CHANNELS, "Canal inválido.")
        require(self._state()["pending"] is None, "Hay una recuperación pendiente.")
        self._atomic(self._path("channel.json"), canonical({"channel": channel}))
        self._log("channel-" + channel)
        return self.status()

    def _local(self):
        require(self._state()["pending"] is None, "Es necesario recuperar la actualización pendiente.")
        require(_supported(), "La actualización exige Windows 11 AMD64 y Python 3.14 de 64 bits.")
        require(regular(self.root, INDEX).exists(), "Esta instalación no tiene inventario gestionado.")
        return verify_installation(self.root, allow_personalization=True)

    def _resolve(self, manifest, index):
        key, base = self._trust()
        channel = self.status()["channel"]
        local = None
        if manifest is None or "://" in str(manifest):
            require(base and (manifest is None or str(manifest) == f"{base}{channel}.json"),
                    "Fuente no autorizada para el canal seleccionado.")
            raw = _download(f"{base}{channel}.json", MAX_JSON)
        else:
            require(not str(manifest).startswith(("\\", "//")), "Se exige un manifiesto local.")
            local = Path(manifest).resolve(strict=True)
            raw = read_limited(local, MAX_JSON)
        data = _verify_manifest(raw, key, channel)
        require(data["lock_sha256"] == index["files"][LOCK],
                "El cambio de dependencias requiere un instalador compatible.")
        name = f"liseth-{data['version']}-{channel}.zip"
        source = regular(local.parent, name) if local else base + name
        return data, source

    def check(self, manifest: str | Path | None = None) -> dict:
        try:
            index = self._local()
            data, _ = self._resolve(manifest, index)
            result = {key: data[key] for key in ("version", "channel", "critical", "sha256", "size")}
            result["available"] = version_tuple(data["version"]) > version_tuple(index["version"])
            self._log("checked", version=data["version"])
            return result
        except Exception as exc:
            self._log("check-failed", error=exc)
            raise

    def _snapshot(self, record):
        raw = read_limited(self._path(record["id"] + ".zip"), MAX_PACKAGE)
        require(sha(raw) == record["sha256"], "Copia de código dañada. Se requiere revisión.")
        return inspect_archive(raw)

    def _discard(self, record):
        if record:
            with contextlib.suppress(OSError, ValueError):
                path = self._path(record["id"] + ".zip")
                if sha(read_limited(path, MAX_PACKAGE)) == record["sha256"]:
                    path.unlink()

    def _space(self, size):
        require(shutil.disk_usage(self.root).free >= size * 2 + 64 * 1024 * 1024,
                "Espacio insuficiente para actualizar y conservar la recuperación.")

    def _backup(self):
        from .backup import BackupManager

        manager = BackupManager(self.root)
        backup_id = manager.create(kind="full", reason="pre-update")["id"]
        require(manager.verify(backup_id)["status"] == "verified", "Respaldo previo sin verificar.")
        return backup_id

    def _health(self):
        require(callable(self.healthcheck) and self.healthcheck(self.root) is True,
                "Falló la comprobación aislada de la aplicación y sus servicios.")

    def _replace_files(self, previous, target, contents):
        # La lista cerrada excluye datos, cuentas, entornos virtuales y habilidades del usuario.
        # El único archivo mutable del instalador es una plantilla de primer inicio.
        for name in (*sorted(target["files"]), INDEX):
            if name == "SOUL.md":
                continue
            path = regular(self.root, name)
            observed = read_limited(path, MAX_FILE)
            if observed == contents[name]:
                continue
            if name == INDEX:
                require(validate_index(observed) == previous, "El inventario local cambió.")
            else:
                require(sha(observed) == previous["files"][name],
                        f"El archivo {name} cambió durante la actualización.")
            self._atomic(path, contents[name])
        require(verify_installation(self.root, allow_personalization=True) == target,
                "La instalación no coincide con la versión prevista.")

    def recover(self) -> dict:
        """Idempotente incluso si el proceso se interrumpe mientras restaura."""
        state = self._state()
        pending = state["pending"]
        if pending is not None:
            try:
                old, contents = self._snapshot(pending)
                candidate = validate_index(canonical(pending.get("candidate")))
                self._replace_files(candidate, old, contents)
                state["pending"] = None
                self._save(state)
                self._discard(pending)
                self._log("recovered", version=old["version"])
            except Exception as exc:
                self._log("recovery-failed", error=exc)
                raise
        return self.status()

    def _switch(self, current, target, contents, *, rollback=False):
        for name in (LOCK, "requirements.txt"):
            require(current["files"][name] == target["files"][name],
                    "No se admite cambiar dependencias en esta actualización.")
        self._health()
        size = sum(map(len, contents.values()))
        self._space(size)
        backup = self._backup()
        self._space(size)
        self._log("backup-verified", version=current["version"], backup=backup)
        state = self._state()
        previous = state["rollback"]
        token = uuid4().hex
        archive = self._path(token + ".zip")
        archive.parent.mkdir(mode=0o700, exist_ok=True)
        built = build_installer(self.root, archive, version=current["version"], channel=current["channel"])
        snapshot = {"id": token, "sha256": built["sha256"]}
        with archive.open("r+b") as stream:
            os.fsync(stream.fileno())
        require(self._snapshot(snapshot)[0] == current, "El código cambió durante el respaldo.")
        state["pending"] = {**snapshot, "candidate": target}
        self._save(state)
        try:
            self._replace_files(current, target, contents)
            self._health()
            require(verify_installation(self.root, allow_personalization=True) == target,
                    "Falló la verificación final.")
            self._save({"pending": None, "rollback": None if rollback else snapshot})
        except Exception as exc:
            self._log("activation-failed", error=exc, version=target["version"])
            self.recover()
            raise
        self._discard(previous)
        if rollback:
            self._discard(snapshot)
        self._log("rolled-back" if rollback else "applied", version=target["version"], backup=backup)
        return self.status()

    def apply(self, manifest: str | Path | None = None, *, approve=False, expected_sha256=None) -> dict:
        try:
            require(approve is True, "La actualización requiere autorización expresa.")
            current = self._local()
            data, source = self._resolve(manifest, current)
            require(expected_sha256 is None or data["sha256"] == expected_sha256,
                    "La versión cambió desde la consulta. Vuelve a comprobarla.")
            require(version_tuple(data["version"]) > version_tuple(current["version"]),
                    "No se admite reinstalar ni retroceder mediante el canal.")
            self._space(data["unpacked"])
            raw = (read_limited(source, data["size"]) if isinstance(source, Path)
                   else _download(source, data["size"]))
            require(len(raw) == data["size"] and sha(raw) == data["sha256"],
                    "La descarga no coincide con la publicación firmada.")
            target, contents = inspect_archive(raw)
            require(target["version"] == data["version"] and target["channel"] == data["channel"]
                    and sum(map(len, contents.values())) == data["unpacked"],
                    "El ZIP y el manifiesto no coinciden.")
            return self._switch(current, target, contents)
        except Exception as exc:
            self._log("update-failed", error=exc)
            raise

    def rollback(self, *, approve=False) -> dict:
        try:
            require(approve is True, "La reversión requiere autorización expresa.")
            current = self._local()
            snapshot = self._state()["rollback"]
            require(snapshot is not None, "No hay una versión anterior verificada.")
            target, contents = self._snapshot(snapshot)
            return self._switch(current, target, contents, rollback=True)
        except Exception as exc:
            self._log("rollback-failed", error=exc)
            raise
