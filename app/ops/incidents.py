"""Bounded local incident history. Callers supply codes, never message text."""
from __future__ import annotations

from contextlib import closing
from datetime import datetime, timedelta, timezone
import logging
from pathlib import Path
import sqlite3
import stat
import uuid

SEVERITIES = ("INFORMATIONAL", "LOW", "MEDIUM", "HIGH", "CRITICAL")
COMPONENTS = (
    "core", "models", "voice", "audio", "memory", "agents", "skills", "database",
    "nfc", "payments", "files", "automation", "services", "connections", "updates",
    "resources", "worker", "heartbeat", "telegram", "backup", "maintenance", "recovery",
)
# Codes are the privacy boundary. No exception, path, URL or arbitrary caller text
# is serialized, even when the message is an unfamiliar kind of credential.
CATALOG = {
    "startup_failed": ("Falló el arranque", "Configuración o dependencia indisponible"),
    "maintenance_failed": ("Falló el mantenimiento", "Error local de lectura o de integridad"),
    "backup_failed": ("Falló el respaldo", "Almacenamiento o bloqueo de operaciones"),
    "backup_chain_broken": ("Se creó una copia completa de reemplazo", "Revisa la copia anterior y sus bloques"),
    "update_failed": ("Falló la actualización", "Paquete, compatibilidad o bloqueo"),
    "runtime_error": ("Error durante la ejecución", "Consultar el módulo y la línea indicados"),
    "connection_failed": ("Conexión interrumpida", "Servicio o conexión indisponible"),
    "storage_failed": ("Almacenamiento indisponible", "Permisos, bloqueo o archivo dañado"),
    "worker_stopped": ("Cola detenida", "Falta el ejecutor local"),
    "service_stopped": ("Servicio detenido", "Hilo de servicio inactivo"),
    "stalled": ("Posible bloqueo", "El último ciclo excede el intervalo previsto"),
    "tasks_interrupted": ("Trabajo interrumpido", "Cierre durante una ejecución"),
    "resources_low": ("Recursos escasos", "Presión de memoria o espacio insuficiente"),
    "dependency_failed": ("Requisito incumplido", "Dependencia ausente o incompatible"),
    "integrity_failed": ("Control de integridad fallido", "Instalación o base alterada"),
    "repeated_errors": ("Errores repetidos", "Fallo persistente del componente"),
}
ACTIONS = ("none", "retry", "reconnect", "restart_worker", "recover_tasks", "review", "full_backup")
RESULTS = ("pending", "failed", "verified", "blocked", "exhausted", "deferred")
STATES = ("open", "resolved", "escalated")
_APP_ID = 0x4C35494E
_MAX_ROWS = 512


def safe_path(root: Path, relative: str) -> Path:
    """Use only local application-owned paths, including on Windows junctions."""
    current = Path(root).absolute()
    part = Path(relative)
    if current.drive.startswith("\\\\") or part.drive or part.root or ".." in part.parts:
        raise ValueError("Ruta local inválida.")
    for name in ("", *part.parts):
        current /= name
        try:
            info = current.lstat()
        except FileNotFoundError:
            continue
        if (stat.S_ISLNK(info.st_mode)
                or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
                or not (stat.S_ISDIR(info.st_mode) or stat.S_ISREG(info.st_mode) and info.st_nlink == 1)):
            raise ValueError("Ruta indirecta o archivo especial.")
    return current


def sqlite_path(root: Path, relative: str) -> Path:
    for suffix in ("-wal", "-shm", "-journal"):
        safe_path(root, relative + suffix)
    return safe_path(root, relative)


def _code(value, allowed, fallback):
    return value if isinstance(value, str) and value in allowed else fallback


def _number(value) -> int:
    return value if type(value) is int and 0 <= value <= 1_000_000 else 0


def _incident(row) -> dict:
    kind = _code(row["kind"], CATALOG, "runtime_error")
    description, cause = CATALOG[kind]
    return {
        "id": str(uuid.UUID(row["id"])),
        "timestamp": datetime.fromisoformat(row["created"]).isoformat(),
        "last_seen": datetime.fromisoformat(row["seen"]).isoformat(),
        "count": int(row["total"]),
        "component": _code(row["component"], COMPONENTS, "core"),
        "kind": kind, "severity": _code(row["severity"], SEVERITIES, "MEDIUM"),
        "description": description, "probable_cause": cause,
        "context": {key: _number(row[key]) for key in ("line", "level", "attempts", "affected")},
        "action": _code(row["action"], ACTIONS, "none"),
        "result": _code(row["result"], RESULTS, "pending"),
        "status": _code(row["status"], STATES, "open"),
    }


class IncidentLog:
    """A separate database remains usable if jarvis.db is unavailable."""

    def __init__(self, root: Path):
        self.root = Path(root)

    def _open(self, *, write=False):
        path = sqlite_path(self.root, "data/ops/incidents.sqlite3")
        if write:
            path.parent.mkdir(parents=True, exist_ok=True)
        elif not path.exists():
            raise FileNotFoundError
        db = sqlite3.connect(path.as_uri() + ("?mode=rwc" if write else "?mode=ro"),
                             uri=True, timeout=0.4)
        try:
            db.row_factory = sqlite3.Row
            db.execute("PRAGMA trusted_schema=OFF")
            if write:
                db.execute("BEGIN IMMEDIATE")
            app_id = db.execute("PRAGMA application_id").fetchone()[0]
            if write and not app_id and not db.execute("SELECT 1 FROM sqlite_schema").fetchone():
                db.execute(f"PRAGMA application_id={_APP_ID}")
                db.execute("""CREATE TABLE incidents(
                    id TEXT PRIMARY KEY, created TEXT, seen TEXT, total INTEGER,
                    component TEXT, kind TEXT, severity TEXT, line INTEGER, level INTEGER,
                    attempts INTEGER, affected INTEGER, action TEXT, result TEXT, status TEXT)""")
            elif app_id != _APP_ID:
                raise ValueError("Historial de incidencias desconocido.")
            if write:
                db.execute("PRAGMA max_page_count=512")
            return db
        except Exception:
            db.close()
            raise

    @staticmethod
    def _rotate(db):
        count = db.execute("SELECT count(*) FROM incidents").fetchone()[0]
        if count < _MAX_ROWS:
            return 0
        removed = count - _MAX_ROWS // 2
        db.execute("DELETE FROM incidents WHERE rowid IN "
                   "(SELECT rowid FROM incidents ORDER BY seen, rowid LIMIT ?)", (removed,))
        return removed

    def rotate(self) -> int:
        with closing(self._open(write=True)) as db, db:
            return self._rotate(db)

    def record(self, component, kind, severity, *, action="none", result="pending",
               status="open", context=None) -> dict:
        component = _code(component, COMPONENTS, "core")
        kind = _code(kind, CATALOG, "runtime_error")
        severity = _code(severity, SEVERITIES, "MEDIUM")
        action = _code(action, ACTIONS, "none")
        result = _code(result, RESULTS, "pending")
        status = _code(status, STATES, "open")
        numbers = [_number((context or {}).get(key)) for key in ("line", "level", "attempts", "affected")]
        now = datetime.now(timezone.utc)
        stamp = now.isoformat()
        with closing(self._open(write=True)) as db, db:
            existing = db.execute(
                "SELECT id, severity FROM incidents WHERE component=? AND kind=? AND line=? "
                "AND status!='resolved' AND seen>=? ORDER BY seen DESC LIMIT 1",
                (component, kind, numbers[0], (now - timedelta(hours=1)).isoformat())
            ).fetchone()
            if existing:
                ident = existing["id"]
                severity = max(severity, existing["severity"], key=SEVERITIES.index)
                db.execute("UPDATE incidents SET seen=?,total=total+1,severity=?,level=?,attempts=?,"
                           "affected=?,action=?,result=?,status=? WHERE id=?",
                           (stamp, severity, *numbers[1:], action, result, status, ident))
            else:
                self._rotate(db)
                ident = str(uuid.uuid4())
                db.execute("INSERT INTO incidents VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                           (ident, stamp, stamp, 1, component, kind, severity, *numbers, action, result, status))
            return _incident(db.execute("SELECT * FROM incidents WHERE id=?", (ident,)).fetchone())

    def list(self, component=None, severity=None, status=None, kind=None, limit=200) -> list[dict]:
        filters = {"component": component, "severity": severity, "status": status, "kind": kind}
        params = {k: v for k, v in filters.items() if v is not None}
        where = " AND ".join(f"{k}=:{k}" for k in params) or "1"
        params["limit"] = max(0, min(int(limit), _MAX_ROWS))
        try:
            db = self._open()
        except FileNotFoundError:
            return []
        with closing(db):
            rows = db.execute(f"SELECT * FROM incidents WHERE {where} ORDER BY seen DESC,rowid DESC LIMIT :limit",
                              params)
            return [_incident(row) for row in rows]


class IncidentHandler(logging.Handler):
    """Attach to jarvis alongside DiagnosticsService. Never format a message."""

    def __init__(self, root):
        super().__init__(level=logging.ERROR)
        self.log = IncidentLog(root)
        self.dropped = 0

    def emit(self, record):
        try:
            module = record.name.lower().split(".")[-1]
            component = {
                "background_worker": "worker", "autonomous_core": "agents", "brain_router": "models",
                "microphone": "audio", "audio_manager": "audio", "voice_engine": "voice",
                "saas": "payments", "diagnostics": "services",
            }.get(module, module)
            exc = record.exc_info[1] if record.exc_info else None
            kind = "runtime_error"
            if isinstance(exc, (ConnectionError, TimeoutError)):
                kind = "connection_failed"
            elif isinstance(exc, (sqlite3.Error, OSError)):
                kind = "storage_failed"
            elif isinstance(exc, ImportError):
                kind = "dependency_failed"
            self.log.record(component, kind, "CRITICAL" if record.levelno >= logging.CRITICAL else "HIGH",
                            context={"line": record.lineno})
        except Exception:
            # A full or locked volume must not recurse through logging.
            self.dropped += 1
