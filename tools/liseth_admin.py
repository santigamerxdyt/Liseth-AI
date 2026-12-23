"""Local maintenance surface, never exposed through an administrative HTTP route."""
import argparse
import asyncio
import json
import os
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.ops import profiles
from app.ops.locks import instance_lock


def parser():
    cli = argparse.ArgumentParser(description=__doc__)
    sub = cli.add_subparsers(dest="action", required=True)
    for name in ("wizard", "initialize", "probe", "status", "stop", "diagnose", "maintain", "backups",
                 "migrate", "update-status", "recover-update", "profile"):
        sub.add_parser(name)
    serve = sub.add_parser("serve")
    serve.add_argument("--port", type=int, default=3000)
    serve.add_argument("--browser", action="store_true")
    serve.add_argument("--desktop", action="store_true")
    preset = sub.add_parser("configure")
    preset.add_argument("mode", choices=profiles.MODES)
    preset.add_argument("--channel", choices=profiles.CHANNELS)
    sub.add_parser("backup").add_argument("--incremental", action="store_true")
    sub.add_parser("retire").add_argument("--approve", action="store_true")
    sub.add_parser("verify").add_argument("id")
    rescue = sub.add_parser("restore")
    rescue.add_argument("id")
    rescue.add_argument("destination", type=Path)
    rescue.add_argument("--component", action="append")
    recover = sub.add_parser("import-copy")
    recover.add_argument("origin", type=Path)
    recover.add_argument("id")
    sub.add_parser("support").add_argument("destination", type=Path)
    incidents = sub.add_parser("incidents")
    incidents.add_argument("--severity")
    incidents.add_argument("--component")
    for action in ("check-update", "update", "rollback"):
        command = sub.add_parser(action)
        if action != "rollback":
            command.add_argument("manifest", nargs="?")
        if action != "check-update":
            command.add_argument("--approve", action="store_true")
        if action == "update":
            command.add_argument("--sha256")
    return cli


def execute(root, args):
    from app.ops import lifecycle
    from app.ops.backup import BackupManager
    from app.ops.updates import UpdateManager
    action = args.action
    if not (root / "liseth-install.json").is_file():
        raise ValueError("Usa el panel de la copia instalada, no el directorio de código.")
    if action == "wizard":
        from app.ops.wizard import open_panel
        return open_panel(root)
    if action == "status":
        return lifecycle.status(root)
    if action == "stop":
        return lifecycle.stop_server(root)
    if action == "profile":
        return profiles.read(root)
    if action == "import-copy":
        return lifecycle.import_copy(root, args.origin, args.id)
    if action in ("diagnose", "support"):
        from app.ops.diagnostics import diagnose, export_support
        return diagnose(root) if action == "diagnose" else {"file": str(export_support(root, args.destination))}
    if action == "incidents":
        from app.ops.incidents import IncidentLog
        return IncidentLog(root).list(severity=args.severity, component=args.component)
    if action == "backups":
        return BackupManager(root).list()
    if action == "verify":
        return BackupManager(root).verify(args.id)
    if action in ("initialize", "probe", "serve"):
        if action == "serve" and (root / ".installing").exists():
            raise RuntimeError("Falta la verificación de la instalación.")
        with lifecycle.managed(root, first=action == "initialize", probe=action != "serve") as state:
            if action != "serve":
                state["application"] = asyncio.run(lifecycle.probe())
                return state
            if args.desktop:
                import desktop_app
                desktop_app.main()
            else:
                asyncio.run(lifecycle.serve(root, port=args.port, browser=args.browser))
            return {"stopped": True}
    manager = UpdateManager(root, healthcheck=lifecycle.isolated_health)
    if action == "update-status":
        return manager.status()
    with instance_lock(root):
        if action == "recover-update":
            return manager.recover()
        if manager.status()["pending"]:
            raise RuntimeError("Completa la recuperación antes de iniciar otra operación.")
        if action == "retire":
            if not args.approve:
                raise ValueError("La retirada requiere confirmación.")
            return lifecycle.retire(root)
        if action == "backup":
            return BackupManager(root).create("incremental" if args.incremental else "full")
        if action == "restore":
            return BackupManager(root).restore(args.id, args.destination, args.component)
        if action == "migrate":
            from app.ops.migrations import migrate
            return migrate(root)
        if action == "maintain":
            from app.ops.maintenance import maintain
            return maintain(root)
        if action == "configure":
            p = profiles.defaults(args.mode)
            p["channel"] = args.channel or manager.status()["channel"]
            return profiles.configure(root, p, manager=manager)
        if action == "rollback":
            return manager.rollback(approve=args.approve)
        if action in ("check-update", "update"):
            if profiles.read(root)["profile"] == "offline" and (
                    not args.manifest or "://" in args.manifest):
                raise ValueError("Sin conexión solo se admite un manifiesto firmado local.")
            if action == "check-update":
                return manager.check(args.manifest)
            return manager.apply(args.manifest, approve=args.approve, expected_sha256=args.sha256)
        raise ValueError("Operación desconocida.")


def main():
    os.chdir(ROOT)
    args = parser().parse_args()
    try:
        result = execute(ROOT, args)
        if result is not None:
            print(json.dumps(result, ensure_ascii=True, default=str))
    except Exception as exc:
        if (ROOT / "liseth-install.json").is_file() and args.action in (
                "update", "rollback", "initialize", "serve", "maintain", "backup", "migrate"):
            from app.ops.lifecycle import record_failure
            kind = {"update": "update_failed", "rollback": "update_failed", "backup": "backup_failed",
                    "maintain": "maintenance_failed"}.get(args.action, "startup_failed")
            record_failure(ROOT, kind)
        reason = str(exc) if type(exc) in (ValueError, RuntimeError, FileExistsError) else type(exc).__name__
        if args.action == "wizard":
            from tkinter import messagebox
            messagebox.showerror("Liseth · No se pudo abrir el panel", reason)
        else:
            print(json.dumps({"ok": False, "action": args.action, "error": reason}))
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
