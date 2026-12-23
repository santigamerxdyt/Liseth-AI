"""Snapshot or recover the Liseth project store to a NEW, offline SQLite file."""
import argparse
from contextlib import closing
import hashlib
import hmac
import json
from pathlib import Path
import sqlite3


TABLES = {"projects", "files", "events", "runs", "extensions", "report_keys"}


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def check(db):
    db.execute("PRAGMA trusted_schema=OFF")
    if db.execute("PRAGMA user_version").fetchone() != (1,):
        raise ValueError("Versión no admitida.")
    if db.execute("PRAGMA integrity_check").fetchall() != [("ok",)]:
        raise ValueError("Integridad SQLite incorrecta.")
    items = db.execute("SELECT name,type FROM sqlite_master WHERE type!='index' AND name NOT LIKE 'sqlite_%'")
    if set(items) != {(t, "table") for t in TABLES}:
        raise ValueError("Estructura de proyectos incompatible.")
    for name, revision, body in db.execute("SELECT name,revision,body FROM projects"):
        state = json.loads(body)
        if state.get("name") != name or state.get("revision") != revision:
            raise ValueError("Revisión incoherente.")
    for name in ("runs", "files"):
        sql = f"SELECT count(*) FROM {name} WHERE project NOT IN (SELECT name FROM projects)"
        if db.execute(sql).fetchone()[0]:
            raise ValueError("Se detectaron registros huérfanos.")


def transfer(source: Path, target: Path, expected=None):
    if not source.is_file() or source.is_symlink() or target.is_symlink():
        raise ValueError("Usa una base de proyectos regular.")
    if expected is not None and not hmac.compare_digest(digest(source), expected):
        raise ValueError("La huella de la copia no coincide.")
    if any(Path(str(target) + suffix).exists() for suffix in ("-wal", "-shm", "-journal")):
        raise FileExistsError("Hay archivos de una base anterior en el destino.")
    uri = source.resolve().as_uri() + ("?mode=ro&immutable=1" if expected is not None else "?mode=ro")
    with closing(sqlite3.connect(uri, uri=True, timeout=3)) as src:
        check(src)
        # Exclusive allocation. Existing files and the source are never overwritten.
        target.touch(mode=0o600, exist_ok=False)
        try:
            with closing(sqlite3.connect(target)) as out:
                src.backup(out, pages=128)
                check(out)
                out.execute("PRAGMA journal_mode=DELETE")
                out.execute("PRAGMA secure_delete=ON")
                with out:
                    out.execute("DELETE FROM report_keys")
                    if expected is not None:
                        pending = out.execute("SELECT id,body FROM runs WHERE status='pending'").fetchall()
                        for ident, body in pending:
                            state = json.loads(body)
                            state.update(status="cancelled", reason="recovery")
                            out.execute("UPDATE runs SET status='cancelled',body=? WHERE id=?",
                                        (json.dumps(state), ident))
                        out.execute("UPDATE projects SET revision=revision+1,body=json_set(body,'$.revision',revision+1)")
                check(out)
                count = out.execute("SELECT count(*) FROM projects").fetchone()[0]
        except Exception:
            target.unlink(missing_ok=True)
            raise
    return {"sha256": digest(target), "projects": count, "keys": 0, "integrity": "ok",
            "operation": "restore" if expected is not None else "backup"}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("backup", "restore"))
    parser.add_argument("source", type=Path)
    parser.add_argument("destination", type=Path)
    parser.add_argument("--sha256")
    args = parser.parse_args()
    if (args.mode == "restore") != bool(args.sha256):
        parser.error("Solo la recuperación requiere --sha256.")
    print(json.dumps(transfer(args.source, args.destination, args.sha256)))
