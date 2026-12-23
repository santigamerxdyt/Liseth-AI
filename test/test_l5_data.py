"""Isolated resilience tests. No services, real profiles or provider credentials."""
from contextlib import closing
import json
from pathlib import Path
import sqlite3
import subprocess
import sys

import pytest
from sqlalchemy import URL, create_engine
from sqlalchemy.orm import Session

from app.core.models import ChatMessage, ScheduledTask, UserProfile
from app.ops import backup, migrations
from app.ops.backup import BackupManager
from app.ops.locks import instance_lock, operation_lock
from app.ops.migrations import migrate


pytestmark = pytest.mark.skipif(sys.platform != "win32" or sys.version_info < (3, 14),
                                reason="Operación gestionada en Windows con Python 3.14")


@pytest.fixture
def root(tmp_path, monkeypatch):
    monkeypatch.delenv("DATABASE_URL", raising=False)
    base = tmp_path / "instalación de prueba"
    (base / "data").mkdir(parents=True)
    return base


def _file(root, relative, text):
    path = root / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def _child(root, script):
    return subprocess.run([sys.executable, "-B", "-c", script, str(root)], timeout=30, check=False,
                          cwd=Path(__file__).resolve().parents[1], capture_output=True)


def test_full_restore_wal_with_application_models(root, tmp_path):
    _file(root, ".env", "DATABASE_URL=sqlite+aiosqlite:///data/jarvis.db\nPIN=fake-credential")
    _file(root, "data/ops/profile.json", '{"mode":"offline"}')
    _file(root, "data/ops/secrets.dpapi", "opaque")
    _file(root, "data/memories/USER.md", "dato privado")
    _file(root, "tokens/test.json", '{"token":"fake-credential"}')
    _file(root, "skills/mias/SKILL.md", "Función local")
    _file(root, ".agents/skills/prueba/SKILL.md", "Función compartida")
    _file(root, "uploads/prueba.txt", "texto")
    _file(root, "archivos_creados/informe.md", "informe")
    _file(root, "data/background_tasks.json", '[{"task_id":"t1","status":"queued"}]')
    for name in ("data/logs/secret.log", "data/ops/running.json", "data/backups/other.dat",
                 "data/ops/stop.request", "data/local-chat/model.gguf", ".liseth-updates/build.json",
                 "data/models/test.bin", "data/downloads/test.bin", ".liseth-install.json"):
        _file(root, name, "no incluir")
    manager = BackupManager(root)
    with instance_lock(root):
        assert migrate(root)["status"] == "applied"
        assert migrate(root)["status"] == "current"
        assert len(manager.list()) == 1
        assert manager.list()[0]["reason"] == "pre-migration"
        with closing(sqlite3.connect(root / "data/jarvis.db")) as db:
            assert db.execute("PRAGMA journal_mode=WAL").fetchone() == ("wal",)
            db.execute("INSERT INTO scheduled_tasks(id, title, type, schedule) VALUES ('t1','pendiente','a','b')")
            db.execute("INSERT INTO chat_messages(id, role, parts) VALUES (1,'user','[\"conversación privada\"]')")
            db.commit()
            assert (root / "data/jarvis.db-wal").stat().st_size > 0
            item = manager.create(reason="pre-update")
    assert item["status"] == "verified"
    assert manager.verify(item["id"])["components"] == ["config", "data", "database", "documents", "skills", "tokens"]
    folder = Path(item["location"])
    assert item["size"] == sum(file.stat().st_size for file in folder.iterdir())
    for file in folder.iterdir():
        raw = file.read_bytes()
        assert b"fake-credential" not in raw and b"USER.md" not in raw and b"SQLite format" not in raw
    dest = tmp_path / "recuperación"
    result = manager.restore(item["id"], dest)
    assert result["databases"] == {"data/jarvis.db": "ok"}
    assert result["files"] == 11
    assert not (dest / "data/ops/running.json").exists()
    assert (dest / "data/ops/secrets.dpapi").read_bytes() == b"opaque"
    assert (dest / "data/background_tasks.json").read_bytes() == (root / "data/background_tasks.json").read_bytes()
    assert migrate(dest)["status"] == "current"
    engine = create_engine(URL.create("sqlite", database=str(dest / "data/jarvis.db")))
    try:
        with Session(engine) as session:
            assert session.get(ChatMessage, 1).parts == ["conversación privada"]
            task = session.get(ScheduledTask, "t1")
            assert task.title == "pendiente"
            task.enabled = True
            session.commit()
        with Session(engine) as session:
            assert session.get(ScheduledTask, "t1").enabled
    finally:
        engine.dispose()
    partial = tmp_path / "perfil"
    subset = manager.restore(item["id"], partial, components=["config"])
    assert subset["files"] == 3 and not (partial / "data/jarvis.db").exists()
    assert (partial / ".env").read_bytes() == (root / ".env").read_bytes()


def test_incremental_references_changes_deletion_and_corruption(root, tmp_path, monkeypatch):
    monkeypatch.setattr(backup, "_CHUNK", 16)
    manager = BackupManager(root)
    old = _file(root, "uploads/old.txt", "archivo de prueba")
    _file(root, "uploads/persist.txt", "archivo que no cambia" * 3)
    _file(root, ".env", "FOO=A")
    first = manager.create("incremental", "scheduled")
    assert first["kind"] == "full"
    old.unlink()
    _file(root, ".env", "FOO=B")
    second = manager.create("incremental", "scheduled")
    assert second["depends_on"] == [first["id"]]
    dest = tmp_path / "new"
    manager.restore(second["id"], dest)
    assert not (dest / "uploads/old.txt").exists()
    assert (dest / ".env").read_bytes() == b"FOO=B"
    assert (dest / "uploads/persist.txt").read_bytes() == (root / "uploads/persist.txt").read_bytes()
    block = next(Path(first["location"]).glob("*.3"))
    block.write_bytes(b"damaged")
    with pytest.raises(ValueError):
        manager.verify(second["id"])
    with pytest.raises(ValueError):
        manager.restore(second["id"], tmp_path / "broken")
    assert not (tmp_path / "broken").exists()
    assert not list(tmp_path.glob(".recovery-*"))
    with pytest.raises(ValueError):
        manager.create("incremental")
    assert len(manager.list()) == 2
    assert manager.create("full")["depends_on"] == []


def test_legacy_migration_rollback_and_recovery(root, tmp_path, monkeypatch):
    path = root / "data/jarvis.db"
    with closing(sqlite3.connect(path)) as db:
        db.execute("""CREATE TABLE user_profiles (id INTEGER PRIMARY KEY, name TEXT, nickname TEXT,
                    created_at DATETIME, memory_facts JSON, preferences JSON)""")
        db.execute("INSERT INTO user_profiles(id, name, memory_facts) VALUES (1,'Prueba','[\"dato\"]')")
        db.commit()

    def fail(_db):
        raise RuntimeError("injected failure")

    with monkeypatch.context() as patch:
        patch.setattr(migrations, "validate_schema", fail)
        with pytest.raises(RuntimeError, match="injected"):
            migrate(root)
    journal = json.loads((root / "data/ops/migration.json").read_text())
    assert journal["status"] == "failed"
    with closing(sqlite3.connect(path)) as db:
        assert db.execute("PRAGMA user_version").fetchone() == (0,)
        assert db.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall() == [("user_profiles",)]
        assert "pin_hash" not in migrations._columns(db, "user_profiles")
        assert db.execute("SELECT name FROM user_profiles").fetchone() == ("Prueba",)
    restore = BackupManager(root).restore(journal["backup_id"], tmp_path / "before")
    assert restore["databases"]["data/jarvis.db"] == "requires_migration"
    assert migrate(root)["status"] == "applied"
    engine = create_engine(URL.create("sqlite", database=str(path)))
    try:
        with Session(engine) as session:
            user = session.get(UserProfile, 1)
            assert user.memory_facts == ["dato"] and user.pin_hash is None
    finally:
        engine.dispose()


def test_crash_during_ddl_and_after_commit(root):
    script = """
from app.ops import migrations
from app.ops.locks import instance_lock
import sys, os
migrations.validate_schema = lambda db: os._exit(43)
with instance_lock(sys.argv[1]):
    migrations.migrate(sys.argv[1])
"""
    child = _child(root, script)
    assert child.returncode == 43, child.stderr
    journal = root / "data/ops/migration.json"
    assert json.loads(journal.read_bytes())["status"] == "applying"
    with instance_lock(root):
        applied = migrate(root)
        assert applied["status"] == "applied"
        # Simulate the missing external receipt after a successful SQLite commit.
        journal.write_text(json.dumps({**applied, "status": "applying"}))
        assert migrate(root)["status"] == "current"
        assert json.loads(journal.read_bytes())["status"] == "applied"
        assert len(BackupManager(root).list()) == 2


def test_instance_and_operation_locks(root):
    script = """
from app.ops.locks import instance_lock
import sys
try:
    with instance_lock(sys.argv[1]):
        sys.exit(11)
except RuntimeError:
    sys.exit(42)
"""
    with instance_lock(root):
        with pytest.raises(RuntimeError), instance_lock(root):
            pytest.fail("se aceptó una instancia duplicada")
        assert _child(root, script).returncode == 42
        with operation_lock(root):
            with pytest.raises(RuntimeError):
                migrate(root)
            with pytest.raises(RuntimeError):
                BackupManager(root).create()
    assert _child(root, script).returncode == 11


def test_navigation_and_destination_guards(root, tmp_path):
    manager = BackupManager(root)
    _file(root, "data/private", "prueba")
    item = manager.create()
    for invalid in ("../..", "C:/invalid", ".", item["id"] + "/x"):
        with pytest.raises(ValueError):
            manager.verify(invalid)
    with pytest.raises(FileExistsError):
        manager.restore(item["id"], root)
    with pytest.raises(ValueError):
        manager.restore(item["id"], root / "data/restore")
    with pytest.raises(ValueError):
        manager.restore(item["id"], tmp_path / "new", ["config"])
    with pytest.raises(ValueError):
        manager.restore(item["id"], tmp_path / "new", [])
    folder = Path(item["location"])
    manifest = manager._manifest(item["id"])
    manifest["files"]["data/../../escape"] = manifest["files"].pop("data/private")
    (folder / "manifest.dpapi").write_bytes(backup._protect(json.dumps(manifest).encode()))
    with pytest.raises(ValueError):
        manager.restore(item["id"], tmp_path / "new")
    assert manager.list()[0]["status"] == "unreadable"
    assert not (tmp_path / "escape").exists()


def test_reparse_and_hard_link_rejected(root, tmp_path):
    other = _file(tmp_path, "foreign/dato.txt", "externo")
    manager = BackupManager(root)
    (root / "data/local").hardlink_to(other)
    with pytest.raises(ValueError):
        manager.create()
    (root / "data/local").unlink()
    item = manager.create()
    try:
        (root / "uploads").symlink_to(other.parent, target_is_directory=True)
    except OSError as exc:
        pytest.skip(f"Windows no permite enlaces de prueba ({exc.winerror})")
    with pytest.raises(ValueError):
        manager.create()
    with pytest.raises(ValueError):
        manager.restore(item["id"], root / "uploads/out")
    assert other.read_text() == "externo"


def test_failures_do_not_publish_or_migrate(root, monkeypatch):
    manager = BackupManager(root)
    _file(root, "data/demo.txt", "datos")

    def no_space(*args):
        raise OSError(28, "disk full")

    with monkeypatch.context() as patch:
        patch.setattr(backup, "_write", no_space)
        with pytest.raises(OSError):
            migrate(root)
    assert not manager.list()
    assert not list(manager.directory.glob(".pending-*"))
    assert not (root / "data/jarvis.db").exists()
    _file(root, ".env", "DATABASE_URL=sqlite+aiosqlite:///../foreign.db")
    with pytest.raises(ValueError):
        manager.create()
    with pytest.raises(ValueError):
        migrate(root)
    assert not (root.parent / "foreign.db").exists()
    _file(root, ".env", "")
    _file(root, "data/jarvis.db", "corrupt sqlite")
    with pytest.raises(sqlite3.DatabaseError):
        migrate(root)
    with pytest.raises(sqlite3.DatabaseError):
        manager.create()
    assert not manager.list()


def test_schema_and_input_inconsistency(root):
    path = root / "data/jarvis.db"
    with closing(sqlite3.connect(path)) as db:
        db.execute("PRAGMA user_version=987")
    with pytest.raises(ValueError):
        migrate(root)
    assert not BackupManager(root).list()
    with closing(sqlite3.connect(path)) as db:
        assert db.execute("PRAGMA user_version").fetchone() == (987,)
        db.execute("PRAGMA user_version=0")
    _file(root, "data/scheduled_tasks.json", '[{"id": "dup"}, {"id": "dup"}]')
    with pytest.raises(ValueError):
        migrate(root)
    _file(root, "data/scheduled_tasks.json", '[{"id":"ok"}]')
    migrate(root)
    with closing(sqlite3.connect(path)) as db:
        db.execute("DROP TABLE scheduled_tasks")
    with pytest.raises(ValueError):
        migrate(root)
    path.rename(root / "data/untouched.db")
    with pytest.raises(ValueError):
        migrate(root)
    assert not path.exists()
