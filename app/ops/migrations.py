"""Managed migrations for Liseth's local SQLite store. No app.startup imports."""
from __future__ import annotations

from contextlib import closing
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import sqlite3
import tempfile

from sqlalchemy import URL, create_engine

from app.core.models import Base
from .backup import BackupManager, check_database, database_path
from .locks import local_path, operation_lock


_MIGRATION = {
    "id": "001-liseth-local",
    "from": 0, "to": 1, "dependencies": [],
    "description": "Crear tablas ORM ausentes y completar columnas opcionales de perfil e historial.",
    "checks": ["integrity_check", "foreign_key_check", "orm", "tasks", "memory", "legacy_json"],
}
_HISTORY = "liseth_schema_migrations"
_OPTIONAL_COLUMNS = {
    "user_profiles": {"pin_salt": "VARCHAR(64)", "pin_hash": "VARCHAR(128)"},
    "chat_messages": {"meta_info": "JSON"},
}
_SERVICE_COLUMNS = {
    "smart_memories": {"id", "scope", "project_id", "content", "content_hash", "importance"},
    "auto_tasks": {"id", "state", "goal_id", "assigned_agent", "priority", "created_at"},
    "auto_goals": {"id", "title", "status"},
    "auto_skills": {"id", "name", "version", "status"},
    "auto_config": {"key", "value_json"},
}


def _tables(db):
    return {name for name, in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}


def _columns(db, table):
    return {row[1] for row in db.execute("SELECT * FROM pragma_table_info(?)", (table,))}


def _version(db):
    version = db.execute("PRAGMA user_version").fetchone()[0]
    if version not in (0, 1) or (_HISTORY in _tables(db)) != (version == 1):
        raise ValueError("Versión o historial del esquema incompatible. Conserva la base actual.")
    return version


def _check_columns(db, *, legacy):
    tables = _tables(db)
    for table in Base.metadata.sorted_tables:
        name = table.name
        if legacy and name not in tables:
            continue
        available = _columns(db, name)
        missing = set(table.columns.keys()) - available
        if legacy:
            missing.difference_update(_OPTIONAL_COLUMNS.get(name, {}))
        if missing:
            raise ValueError(f"Estructura incompatible en {name}.")
    for name, columns in _SERVICE_COLUMNS.items():
        if name in tables and columns - _columns(db, name):
            raise ValueError(f"Estructura incompatible en {name}.")


def validate_schema(db: sqlite3.Connection) -> str:
    """Check a snapshot or a migrated database without invoking any service."""
    if _version(db) == 0:
        return "requires_migration"
    rows = db.execute("SELECT id, source, target, result FROM liseth_schema_migrations").fetchall()
    if rows != [(_MIGRATION["id"], 0, 1, "applied")]:
        raise ValueError("Historial de migración inconsistente.")
    _check_columns(db, legacy=False)
    for table in ("user_profiles", "chat_messages", "scheduled_tasks", "saas_users",
                  "saas_subscriptions", "saas_agents", "saas_skills", "app_settings"):
        db.execute(f"SELECT * FROM {table} LIMIT 1").fetchone()
    return "ok"


def _legacy_inputs(root: Path):
    # The existing JSON importer runs after schema preparation, including on restart.
    for name, expected in (("liseth_db", dict), ("token_usage", dict),
                           ("audit_log", list), ("scheduled_tasks", list)):
        path = local_path(root / "data" / f"{name}.json")
        if not path.exists():
            continue
        try:
            value = json.loads(path.read_text(encoding="utf-8"))
            if not isinstance(value, expected):
                raise ValueError
            if expected is list:
                ids = [str(row["id"]) for row in value if isinstance(row, dict) and row.get("id") is not None]
                if len(set(ids)) != len(value):
                    raise ValueError
            if name == "liseth_db":
                for key in ("chat_history", "files"):
                    entries = value.get(key, [])
                    if not isinstance(entries, list) or any(not isinstance(entry, dict) for entry in entries):
                        raise ValueError
        except (TypeError, ValueError):
            raise ValueError(f"Revisa el formato de data/{name}.json antes de importar.") from None


def _record(path: Path, status: str, backup_id: str, **extra):
    entry = {**_MIGRATION, "status": status, "backup_id": backup_id,
             "updated_at": datetime.now(timezone.utc).isoformat(), **extra}
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False, suffix=".tmp") as tmp:
        tmp.write(json.dumps(entry).encode())
        tmp.flush()
        os.fsync(tmp.fileno())
    Path(tmp.name).replace(path)
    return entry


def _apply(path: Path, backup_id: str):
    engine = create_engine(URL.create("sqlite", database=str(path)), connect_args={"timeout": 3})
    try:
        with engine.begin() as connection:
            db = connection.connection.driver_connection
            db.execute("PRAGMA trusted_schema=OFF")
            db.execute("PRAGMA foreign_keys=ON")
            # SQLite's legacy transaction mode does not begin a transaction on DDL.
            connection.exec_driver_sql("BEGIN IMMEDIATE")
            if _version(db) != _MIGRATION["from"]:
                raise ValueError("El esquema cambió durante la copia.")
            _check_columns(db, legacy=True)
            Base.metadata.create_all(connection)
            for name, additions in _OPTIONAL_COLUMNS.items():
                for column, sql_type in additions.items():
                    if column not in _columns(db, name):
                        db.execute(f"ALTER TABLE {name} ADD COLUMN {column} {sql_type}")
            db.execute("""CREATE TABLE liseth_schema_migrations (
                id TEXT PRIMARY KEY, source INTEGER NOT NULL, target INTEGER NOT NULL,
                description TEXT NOT NULL, dependencies TEXT NOT NULL, checks TEXT NOT NULL,
                backup_id TEXT NOT NULL, applied_at TEXT NOT NULL, result TEXT NOT NULL
            )""")
            db.execute("INSERT INTO liseth_schema_migrations VALUES (?,?,?,?,?,?,?,?,?)", (
                _MIGRATION["id"], _MIGRATION["from"], _MIGRATION["to"], _MIGRATION["description"],
                json.dumps(_MIGRATION["dependencies"]), json.dumps(_MIGRATION["checks"]),
                backup_id, datetime.now(timezone.utc).isoformat(), "applied"))
            db.execute("PRAGMA user_version=1")
            validate_schema(db)
            check_database(db)
    finally:
        engine.dispose()


def migrate(root: Path) -> dict:
    """Call under instance_lock before importing app.main or running maintenance."""
    root = local_path(root)
    with operation_lock(root):
        path = database_path(root)
        journal = local_path(root / "data" / "ops" / "migration.json")
        state = json.loads(journal.read_text("utf-8")) if journal.exists() else {}
        if journal.exists() and (not isinstance(state, dict) or state.get("id") != _MIGRATION["id"]
                                 or state.get("status") not in {"applying", "failed", "applied"}):
            raise ValueError("Revisa el registro de la migración.")
        if path.exists():
            # Open an existing database read/write so SQLite can recover a hot journal.
            with closing(sqlite3.connect(path.as_uri() + "?mode=rw", uri=True, timeout=3)) as db:
                check_database(db, quick=True)
                if _version(db) == 1:
                    validate_schema(db)
                    _legacy_inputs(root)
                    backup_id = db.execute("SELECT backup_id FROM liseth_schema_migrations").fetchone()[0]
                    if state.get("status") != "applied" or state.get("backup_id") != backup_id:
                        _record(journal, "applied", backup_id)
                    return {**_MIGRATION, "status": "current", "backup_id": backup_id}
        if state.get("status") == "applied":
            raise ValueError("Falta la base migrada. Recupera una copia antes de iniciar.")
        backup = BackupManager(root)._create("full", "pre-migration")
        backup_id = backup["id"]
        _record(journal, "applying", backup_id)
        try:
            _legacy_inputs(root)
            _apply(path, backup_id)
        except Exception as exc:
            _record(journal, "failed", backup_id, error=type(exc).__name__)
            raise
        return _record(journal, "applied", backup_id)
