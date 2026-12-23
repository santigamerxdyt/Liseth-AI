"""Start, stop and verify one managed installation without changing the host."""
import asyncio
from contextlib import contextmanager, suppress
from datetime import datetime, timezone
import json
import logging
import os
from pathlib import Path
import re
import secrets
import shutil
import subprocess
import sys
import tempfile
import time

from . import profiles, runtime
from .incidents import IncidentHandler, IncidentLog
from .locks import instance_lock, local_path
from .release import verify_installation


def initialize(root):
    for folder in ("data/ops", "uploads", "tokens", "archivos_creados"):
        local_path(root / folder).mkdir(mode=0o700, parents=True, exist_ok=True)
    profiles.secrets_for(root, initialize=True)
    profile = root / "data/ops/profile.json"
    if not profile.exists():
        defaults = profiles.defaults()
        defaults["channel"] = json.loads((root / "liseth-install.json").read_bytes())["channel"]
        profiles.save(root, defaults)
    return profiles.read(root)


def record_failure(root, kind):
    with suppress(Exception):
        IncidentLog(root).record("core", kind, "HIGH", result="failed")


@contextmanager
def managed(root, *, first=False, probe=False):
    """Keep the instance lock from before service imports through the last write."""
    with instance_lock(root):
        from .updates import UpdateManager
        manager = UpdateManager(root)
        if manager.status()["pending"]:
            manager.recover()
            raise RuntimeError("Versión anterior recuperada. Vuelve a iniciar para cargar los módulos restaurados.")
        manifest = verify_installation(root, allow_personalization=True)
        profile = initialize(root) if first else profiles.read(root)
        if not profile["completed"] and not (probe or first):
            raise ValueError("Completa el primer inicio desde LISETH.bat.")
        if probe:
            profile = profiles.defaults()
        runtime.activate(root, profile)
        handler = IncidentHandler(root)
        log = logging.getLogger("jarvis")
        log.addHandler(handler)
        try:
            from .migrations import migrate
            migration = migrate(root)
            yield {"version": manifest["version"], "migration": migration["status"]}
        except Exception:
            record_failure(root, "startup_failed")
            raise
        finally:
            log.removeHandler(handler)
            handler.close()


def daily_backup(root):
    from .backup import BackupManager
    marker = local_path(root / "data/ops/last-backup.json")
    today = datetime.now(timezone.utc).date().isoformat()
    previous = {}
    if marker.exists():
        try:
            with marker.open("rb") as stream:
                raw = stream.read(4097)
            value = json.loads(raw) if len(raw) <= 4096 else None
            if isinstance(value, dict):
                previous = value
        except ValueError:
            pass
    old_id = previous.get("id") if previous.get("date") == today else None
    backup = BackupManager(root).scheduled(today, old_id)
    state = {"date": today, "id": backup["id"]}
    if previous != state:
        profiles.write_json(marker, state)


def import_copy(root, origin, backup_id):
    """Only during a clean install. Never execute code from a backup."""
    from .backup import BackupManager
    origin = local_path(origin)
    if (root / "data").exists() or not local_path(root / ".installing").is_file():
        raise ValueError("La recuperación requiere una instalación nueva.")
    if root.is_relative_to(origin) or origin.is_relative_to(root):
        raise ValueError("Usa dos instalaciones independientes.")
    index = verify_installation(root)
    with instance_lock(origin), tempfile.TemporaryDirectory(dir=root.parent) as temp:
        dest = Path(temp) / "restored"
        result = BackupManager(origin).restore(backup_id, dest)
        if not (dest / "data/jarvis.db").is_file():
            raise ValueError("La copia no incluye la base de datos.")
        profiles.secrets_for(dest)
        profile = profiles.read(dest)
        for path in dest.rglob("*"):
            if not path.is_file():
                continue
            name = path.relative_to(dest).as_posix()
            target = local_path(root / name)
            if name in index["files"] and name != "SOUL.md":
                if path.read_bytes() != target.read_bytes():
                    raise ValueError("Una habilidad incluida entra en conflicto con la versión instalada.")
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            if name == "SOUL.md":
                os.replace(path, target)
            else:
                path.rename(target)
        profile.update(completed=False, channel=index["channel"])
        profiles.save(root, profile)
        return {"restored": result["id"], "review_permissions": True}


def retire(root):
    """Deactivate a stopped private copy, retaining user data and unknown files in place."""
    manifest = verify_installation(root, allow_personalization=True)
    target = local_path(root / ("retired-" + secrets.token_hex(6)))
    target.mkdir(mode=0o700)
    moved = []
    names = sorted(name for name in manifest["files"]
                   if name != "SOUL.md" and not name.startswith("skills/"))
    try:
        for name in [*names, "liseth-install.json"]:
            dest = target / name
            dest.parent.mkdir(parents=True, exist_ok=True)
            local_path(root / name).rename(dest)
            moved.append(name)
    except Exception:
        for name in reversed(moved):
            (target / name).rename(root / name)
        raise
    return {"retired": True, "code": target.name, "preserved": ["data", "skills", "SOUL.md", ".venv"]}


async def supervise(root, stop, worker, engine):
    from .recovery import RecoveryEngine
    profile = runtime.ACTIVE
    jobs = []
    if profile["background"]:
        jobs.append(asyncio.create_task(RecoveryEngine(root).supervise(
            stop, worker=worker, engine=engine, authorized=profile["recovery"])))
    try:
        while not stop.is_set():
            if profile["backups"]:
                try:
                    await asyncio.to_thread(daily_backup, root)
                except Exception:
                    record_failure(root, "backup_failed")
            try:
                await asyncio.wait_for(stop.wait(), 3600)
            except TimeoutError:
                continue
    finally:
        stop.set()
        await asyncio.gather(*jobs, return_exceptions=True)


def _read_identity(root):
    marker = local_path(root / "data/ops/running.json")
    with marker.open("rb") as stream:
        raw = stream.read(4097)
    if len(raw) > 4096:
        raise ValueError("Marcador de servicio demasiado grande.")
    info = json.loads(raw)
    if (not isinstance(info, dict) or type(info.get("pid")) is not int or info["pid"] <= 0
            or type(info.get("port")) is not int or not 1 <= info["port"] <= 65535
            or not isinstance(info.get("instance"), str) or not re.fullmatch("[0-9a-f]{32}", info["instance"])
            or not isinstance(info.get("started"), str) or datetime.fromisoformat(info["started"]).tzinfo is None):
        raise ValueError("Marcador de servicio inválido.")
    return info


def _verified_instance(root):
    """Keep the identity that answered the probe. Never switch targets between probe and stop."""
    import psutil
    import httpx
    try:
        info = _read_identity(root)
        process = psutil.Process(info["pid"])
        if process.create_time() > datetime.fromisoformat(info["started"]).timestamp() + 2:
            return None
        response = httpx.get(f"http://127.0.0.1:{info['port']}/api/health", timeout=2, trust_env=False,
                             follow_redirects=False)
        if response.status_code != 200:
            return None
        body = response.json()
        if (isinstance(body, dict) and body.get("instance") == info["instance"]
                and body.get("status") == "online" and isinstance(body.get("version"), str)
                and _read_identity(root) == info):
            return info, body["version"]
    except (OSError, ValueError, TypeError, OverflowError, RecursionError, httpx.HTTPError, psutil.Error):
        return None
    return None


def status(root):
    verified = _verified_instance(root)
    if verified is None:
        if not (root / "data/ops/running.json").exists():
            return {"running": False}
        return {"running": False, "stale": True}
    info, version = verified
    return {"running": True, "pid": info["pid"], "port": info["port"], "version": version}


def stop_server(root):
    verified = _verified_instance(root)
    if verified is None:
        raise ValueError("El servicio no ha confirmado su identidad. No se detendrá ningún proceso.")
    info, _ = verified
    profiles.atomic(local_path(root / "data/ops/stop.request"), info["instance"].encode("ascii"))
    for _ in range(200):
        try:
            current = _read_identity(root)
        except FileNotFoundError:
            return {"stopped": True}
        if current != info:
            raise RuntimeError("Cambió la instancia mientras se esperaba el cierre. Revisa el estado.")
        time.sleep(.1)
    raise TimeoutError("El apagado sigue pendiente. No se ha forzado la salida.")


async def _open_browser(addr):
    """A browser failure must not take down the server or its shutdown listener."""
    try:
        import webbrowser
        if await asyncio.to_thread(webbrowser.open, addr):
            return
    except Exception:
        pass
    logging.getLogger("jarvis.ops").warning("El navegador no se abrió. Abre el servicio desde el panel.")


async def _monitor_service(server, marker, req, identity, addr, browser):
    while not server.started:
        await asyncio.sleep(.1)
    try:
        profiles.write_json(marker, identity)
    except Exception:
        server.should_exit = True
        raise
    launch = asyncio.create_task(_open_browser(addr)) if browser else None
    expected = identity["instance"].encode("ascii")
    warned = False
    try:
        while not server.should_exit:
            await asyncio.sleep(.5)
            try:
                if not req.is_file():
                    warned = False
                    continue
                with local_path(req).open("rb") as stream:
                    if stream.read(len(expected) + 1) == expected:
                        server.should_exit = True
                warned = False
            except FileNotFoundError:
                warned = False
            except (OSError, ValueError):
                if not warned:
                    logging.getLogger("jarvis.ops").warning("Solicitud de cierre ilegible. Se volverá a comprobar.")
                    warned = True
    finally:
        if launch is not None:
            launch.cancel()
            await asyncio.gather(launch, return_exceptions=True)


async def serve(root, port=3000, *, browser=False):
    import uvicorn
    from run import find_available_port
    from app.config import settings
    from app.main import app
    if not 1 <= port <= 65535:
        raise ValueError("Puerto no válido.")
    port = find_available_port(port)
    settings.PORT = port
    addr = f"http://127.0.0.1:{port}"
    for origin in (addr, f"http://localhost:{port}"):
        if origin not in settings.ALLOWED_ORIGINS:
            settings.ALLOWED_ORIGINS.append(origin)
    app.state.instance = secrets.token_hex(16)
    marker = local_path(root / "data/ops/running.json")
    req = local_path(root / "data/ops/stop.request")
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, access_log=False, log_config=None))

    identity = {"pid": os.getpid(), "port": port, "instance": app.state.instance,
                "started": datetime.now(timezone.utc).isoformat()}
    watcher = asyncio.create_task(_monitor_service(server, marker, req, identity, addr, browser))
    try:
        await server.serve()
        if not server.started:
            raise RuntimeError("El servidor no llegó a estar listo.")
    finally:
        watcher.cancel()
        try:
            with suppress(asyncio.CancelledError):
                await watcher
        finally:
            with suppress(FileNotFoundError, ValueError):
                if _read_identity(root) == identity:
                    with suppress(OSError, ValueError):
                        with local_path(req).open("rb") as stream:
                            owned = stream.read(33) == identity["instance"].encode("ascii")
                        if owned:
                            req.unlink(missing_ok=True)
                    local_path(marker).unlink(missing_ok=True)


async def probe():
    """Exercise the real ASGI lifespan, a readiness endpoint and a SQL query."""
    from app.main import app
    from app.core.database import engine
    from sqlalchemy import text
    import httpx
    async with app.router.lifespan_context(app):
        if not app.state.storage_ready:
            raise RuntimeError("El almacenamiento no se ha inicializado.")
        async with engine.connect() as connection:
            await connection.execute(text("SELECT id FROM scheduled_tasks LIMIT 1"))
            await connection.execute(text("SELECT id FROM chat_messages LIMIT 1"))
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),
                                     base_url="http://127.0.0.1", trust_env=False) as client:
            result = await client.get("/api/health")
            if result.status_code != 200 or result.json().get("status") != "online":
                raise RuntimeError("No se pudo comprobar la API.")
    return True


def isolated_health(root):
    """Never run the candidate against the owner's data while switching versions."""
    manifest = verify_installation(root, allow_personalization=True)
    with tempfile.TemporaryDirectory(prefix="liseth-health-") as temporary:
        copy = Path(temporary)
        from .release import DEFAULT_SOUL
        for name in [*manifest["files"], "liseth-install.json"]:
            target = copy / name
            target.parent.mkdir(exist_ok=True, parents=True)
            if name == "SOUL.md":
                target.write_bytes(DEFAULT_SOUL)
            else:
                shutil.copyfile(root / name, target)
        result = subprocess.run([sys.executable, "-I", "-B", str(copy / "tools/liseth_admin.py"), "initialize"],
                                cwd=copy, timeout=100, stdin=subprocess.DEVNULL,
                                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        return result.returncode == 0
