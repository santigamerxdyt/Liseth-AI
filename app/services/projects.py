"""Owner-only project state and incremental inspection of authorized folders."""
import ast
import hashlib
import json
import os
from contextlib import contextmanager
from datetime import date, datetime, timezone
from pathlib import Path
import sqlite3
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.config import settings
from app.core.workspaces import WorkspaceScope, workspace_path
from app.services.memory_service import contains_sensitive_secret

NAME = r"^[\p{L}\p{N}][\p{L}\p{N} _.-]{0,79}$"
LIMIT = 500
SCHEMA = """
CREATE TABLE IF NOT EXISTS projects(
 name TEXT PRIMARY KEY, revision INTEGER NOT NULL, body TEXT NOT NULL, updated TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS files(
 project TEXT NOT NULL, path TEXT NOT NULL, mark TEXT NOT NULL, detail TEXT NOT NULL, PRIMARY KEY(project,path));
CREATE TABLE IF NOT EXISTS runs(
 id TEXT PRIMARY KEY, project TEXT NOT NULL, status TEXT NOT NULL, body TEXT NOT NULL, updated TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS ix_runs ON runs(project,updated DESC);
CREATE TABLE IF NOT EXISTS extensions(id TEXT PRIMARY KEY,body TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS events(
 id INTEGER PRIMARY KEY, project TEXT, action TEXT, ref TEXT, at TEXT);
CREATE TABLE IF NOT EXISTS report_keys(
 id TEXT PRIMARY KEY, digest TEXT UNIQUE NOT NULL, project TEXT NOT NULL, expires INTEGER NOT NULL,
 quota INTEGER NOT NULL, used INTEGER DEFAULT 0, minute INTEGER DEFAULT 0, hits INTEGER DEFAULT 0,
 revoked INTEGER DEFAULT 0);
"""


def now():
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


@contextmanager
def store():
    db = sqlite3.connect(settings.DATA_DIR / "projects.sqlite3", timeout=4)
    try:
        db.row_factory = sqlite3.Row
        if db.execute("PRAGMA user_version").fetchone()[0] == 0:
            db.executescript(SCHEMA)
            db.execute("PRAGMA user_version=1")
        if db.execute("PRAGMA user_version").fetchone()[0] != 1:
            raise ValueError("Versión de proyectos incompatible.")
        with db:
            yield db
    finally:
        db.close()


def event(db, project, action, ref):
    db.execute("INSERT INTO events(project,action,ref,at) VALUES(?,?,?,?)", (project, action, ref, now()))


class StrictInput(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class Task(StrictInput):
    title: str = Field(min_length=1, max_length=160)
    status: Literal["open", "done", "blocked"] = "open"
    agent: str = "task_manager"
    due: date | None = None
    after: list[str] = Field(default_factory=list, max_length=20)


class Project(StrictInput):
    name: str = Field(pattern=NAME)
    revision: int = Field(0, ge=0)
    description: str = Field("", max_length=1200)
    status: Literal["active", "paused", "done"] = "active"
    goals: list[str] = Field(default_factory=list, max_length=30)
    decisions: list[str] = Field(default_factory=list, max_length=60)
    issues: list[str] = Field(default_factory=list, max_length=60)
    tasks: list[Task] = Field(default_factory=list, max_length=100)
    root: str | None = Field(None, max_length=512)

    @model_validator(mode="after")
    def validate_graph(self):
        from app.autonomous.agents import build_agent_specs
        agents = build_agent_specs()
        tasks = {t.title: t for t in self.tasks}
        if len(tasks) != len(self.tasks):
            raise ValueError("Tarea duplicada.")
        for item in [*self.goals, *self.decisions, *self.issues]:
            if not item or len(item) > 320:
                raise ValueError("Texto de proyecto vacío o demasiado largo.")
        if contains_sensitive_secret(self.model_dump_json()):
            raise ValueError("Retira las credenciales antes de guardar.")
        visited = set()

        def visit(title, chain):
            if title not in tasks or title in chain:
                raise ValueError("Dependencia circular o inexistente.")
            if title in visited:
                return
            task = tasks[title]
            if task.agent not in agents:
                raise ValueError("Agente desconocido.")
            for dep in task.after:
                visit(dep, chain | {title})
                if task.status == "done" and tasks[dep].status != "done":
                    raise ValueError("Quedan dependencias sin terminar.")
            visited.add(title)

        for title in tasks:
            visit(title, set())
        return self


def authorized_root(value):
    root = Path(value)
    if not root.is_absolute() or root.drive.startswith("\\\\") or str(root).startswith("//"):
        raise ValueError("Selecciona una carpeta local absoluta.")
    if not root.is_dir() or root.is_symlink() or root.is_junction():
        raise ValueError("Selecciona una carpeta absoluta autorizada.")
    target = workspace_path(root)
    allowed = [settings.ARCHIVOS_CREADOS_DIR, settings.UPLOADS_DIR]
    allowed += [Path(p) for p in os.getenv("LISETH_WORKSPACE_ROOTS", "").split(os.pathsep) if p and Path(p).is_absolute()]
    if not any(target.is_relative_to(p.resolve()) for p in allowed):
        raise PermissionError("La carpeta requiere autorización expresa.")
    return target


def get_project(db, name):
    row = db.execute("SELECT * FROM projects WHERE name=?", (name,)).fetchone()
    if not row:
        return None
    data = json.loads(row["body"])
    done = {task["title"] for task in data["tasks"] if task["status"] == "done"}
    ready = [t["title"] for t in data["tasks"] if t["status"] == "open" and set(t["after"]) <= done]
    return dict(data, updated=row["updated"], nextActions=ready if data["status"] == "active" else [])


def chat_state(name):
    if not name or not (settings.DATA_DIR / "projects.sqlite3").is_file():
        return {}
    with store() as db:
        state = get_project(db, name)
        return state if state and state["status"] == "active" else {}


def activity():
    if not (settings.DATA_DIR / "projects.sqlite3").is_file():
        return {}
    try:
        with store() as db:
            return dict(db.execute("SELECT status,count(*) FROM runs GROUP BY status"))
    except (sqlite3.Error, ValueError):
        return {"unavailable": True}


def save_project(db, value):
    data = value.model_dump(mode="json")
    if value.root:
        data["root"] = str(authorized_root(value.root))
    db.execute("BEGIN IMMEDIATE")
    old = get_project(db, value.name)
    if (old or {}).get("revision", 0) != value.revision:
        raise ValueError("El proyecto cambió. Recarga antes de guardar.")
    if old and old["root"] != data["root"]:
        db.execute("DELETE FROM files WHERE project=?", (value.name,))
    data["revision"] += 1
    db.execute("INSERT OR REPLACE INTO projects VALUES(?,?,?,?)",
               (value.name, data["revision"], json.dumps(data), now()))
    event(db, value.name, "save", str(data["revision"]))
    return get_project(db, value.name)


def inspect_file(path):
    with path.open("rb") as handle:
        if os.fstat(handle.fileno()).st_nlink > 1:
            raise ValueError("Archivo con enlace múltiple.")
        raw = handle.read(512 * 1024 + 1)
    if len(raw) > 512 * 1024:
        raise ValueError("Archivo modificado durante la inspección.")
    row = dict(sha256=hashlib.sha256(raw).hexdigest(), size=len(raw), kind=path.suffix.lower(),
               dependencies=[], todos=0, status="read")
    try:
        text = raw.decode("utf-8-sig")
        if contains_sensitive_secret(text):
            return {"status": "excluded", "dependencies": [], "todos": 0}
        row["todos"] = sum("TODO" in line or "FIXME" in line for line in text.splitlines())
        if row["kind"] == ".py":
            tree = ast.parse(text)
            deps = set()
            for node in ast.walk(tree):
                if isinstance(node, ast.Import):
                    deps.update(alias.name for alias in node.names)
                elif isinstance(node, ast.ImportFrom) and node.module:
                    deps.add(node.module)
            row["dependencies"] = sorted(deps)[:80]
        elif row["kind"] == ".json":
            json.loads(text)
    except (ValueError, SyntaxError, RecursionError) as exc:
        row.update(status="invalid", line=getattr(exc, "lineno", None))
    return row


def scan(db, state):
    """Enumerate bounded metadata, read only changed files. Commit only a complete scan."""
    if not state["root"]:
        raise ValueError("Asocia una carpeta antes de analizar.")
    root = authorized_root(state["root"])
    scope = WorkspaceScope()
    name = state["name"]
    previous = {r["path"]: r for r in db.execute("SELECT * FROM files WHERE project=?", (name,))}
    changed, rows, skipped = [], {}, 0
    visits = total = 0
    folders = [root]
    while folders:
        folder = folders.pop()
        with os.scandir(folder) as entries:
            for entry in entries:
                visits += 1
                if visits > 3000 or len(rows) >= LIMIT:
                    raise ValueError("Elige una subcarpeta de menos de 500 archivos y 3000 entradas.")
                path = Path(entry.path)
                if entry.name.startswith(".") or entry.is_symlink() or entry.is_junction():
                    skipped += 1
                    continue
                try:
                    if not scope.validate(path).is_relative_to(root):
                        continue
                except PermissionError:
                    skipped += 1
                    continue
                if entry.is_dir(follow_symlinks=False):
                    if entry.name not in ("__pycache__", "dist", "build", "venv"):
                        folders.append(path)
                    continue
                if not entry.is_file(follow_symlinks=False) or path.suffix.lower() not in {".md", ".txt", ".py", ".json", ".csv", ".js", ".css", ".html"}:
                    skipped += 1
                    continue
                stat = path.stat(follow_symlinks=False)
                if stat.st_size > 512 * 1024 or stat.st_nlink > 1:
                    skipped += 1
                    continue
                key = path.relative_to(root).as_posix()
                mark = f"{stat.st_mtime_ns}-{stat.st_size}-{stat.st_ino}"
                if key in previous and previous[key]["mark"] == mark:
                    rows[key] = json.loads(previous[key]["detail"])
                    continue
                total += stat.st_size
                if total > 16 * 1024 * 1024:
                    raise ValueError("Los cambios superan 16 MiB.")
                row = inspect_file(path)
                if path.stat().st_mtime_ns != stat.st_mtime_ns:
                    raise ValueError("El archivo cambió durante la lectura.")
                rows[key] = row
                changed.append((name, key, mark, json.dumps(row)))
    deleted = sorted(previous.keys() - rows.keys())
    db.executemany("DELETE FROM files WHERE project=? AND path=?", [(name, p) for p in deleted])
    db.executemany("INSERT OR REPLACE INTO files VALUES(?,?,?,?)", changed)
    paths = sorted(r[1] for r in changed)
    modules = {Path(p).stem for p in paths + deleted if p.endswith(".py")}
    affected = [p for p, r in rows.items() if any(d.split(".")[-1] in modules for d in r["dependencies"])]
    return dict(changed=paths, deleted=deleted, affected=sorted(affected), skipped=skipped, files=len(rows),
                bytesRead=total, reused=len(rows)-len(paths), invalid=sorted(k for k, v in rows.items() if v["status"] == "invalid"),
                excluded=sum(v["status"] == "excluded" for v in rows.values()), todos=sum(v["todos"] for v in rows.values()))


def project_report(db, state):
    rows = db.execute("SELECT path,detail FROM files WHERE project=? ORDER BY path", (state["name"],))
    inventory = {r["path"]: json.loads(r["detail"]) for r in rows}
    invalid = [k for k, v in inventory.items() if v["status"] == "invalid"]
    return dict(name=state["name"], revision=state["revision"], status=state["status"], files=len(inventory),
                documentation=[k for k in inventory if k.lower().endswith((".md", ".txt"))],
                dependencies=sorted({d for v in inventory.values() for d in v["dependencies"]})[:100],
                invalid=invalid, todos=sum(v["todos"] for v in inventory.values()),
                nextActions=["Revisar " + k for k in invalid[:10]] + state["nextActions"])
