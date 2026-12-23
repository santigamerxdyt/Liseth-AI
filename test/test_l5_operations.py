"""Only temporary installations, synthetic data and in-process services."""
import asyncio
from contextlib import closing
from concurrent.futures import ThreadPoolExecutor
import importlib.util
import json
import logging
from pathlib import Path
import sqlite3
import sys
from types import SimpleNamespace
import zipfile

import pytest

from app.ops import diagnostics, incidents, maintenance, recovery


SECRET = "do-not-copy-sensitive-value"


@pytest.fixture
def root(tmp_path, monkeypatch):
    (tmp_path / "data/ops").mkdir(parents=True)
    (tmp_path / "app").mkdir()
    (tmp_path / "app/main.py").write_text("# synthetic")
    (tmp_path / "skills/test").mkdir(parents=True)
    (tmp_path / "skills/test/SKILL.md").write_text(SECRET)
    (tmp_path / "requirements.txt").write_text("pytest>=1\n")
    (tmp_path / ".env").write_text(f"OPENAI_API_KEY={SECRET}\nPASSWORD={SECRET}")
    (tmp_path / "data/ops/profile.json").write_text(json.dumps({
        "profile": "offline", "voice": "off", "paths": [SECRET], "email": SECRET, "tools": False,
    }))
    (tmp_path / "data/ops/secrets.dpapi").write_text(SECRET)
    with closing(sqlite3.connect(tmp_path / "data/jarvis.db")) as db, db:
        db.executescript("""
            CREATE TABLE user_profiles(id INTEGER);
            CREATE TABLE smart_memories(content TEXT);
            CREATE TABLE auto_tasks(id INTEGER, state TEXT, started_at TEXT, updated_at TEXT, timeout_seconds INTEGER);
        """)
        db.execute("INSERT INTO smart_memories VALUES(?)", (SECRET,))
    monkeypatch.setattr("app.services.nfc_hardware.inventory", lambda: {"readers": [{"name": SECRET}]})
    monkeypatch.setattr(recovery, "metrics", lambda _: {"free_mib": 1024, "host_ram_used_percent": 20})
    return tmp_path


def _parts(result):
    return {item["component"]: item for item in result["checks"]}


def test_support_package_is_minimal_and_offline(root, monkeypatch):
    def prohibited(*args):
        raise AssertionError("Unexpected network access")

    monkeypatch.setattr("socket.socket.connect", prohibited)
    log = incidents.IncidentLog(root)
    log.record("core", "startup_failed", "HIGH", context={"line": 10, "prompt": SECRET})
    target = diagnostics.export_support(root, root / "review.zip")
    with zipfile.ZipFile(target) as archive:
        assert archive.namelist() == ["diagnostic.json"]
        raw = archive.read("diagnostic.json").decode()
    assert SECRET not in raw and root.name not in raw
    report = json.loads(raw)
    checks = _parts(report)
    assert len(checks) == 16
    assert all(c["checked_at"] and c["result"] and c["evidence"] and c["recommendation"]
               and isinstance(c["problems"], list) for c in checks.values())
    assert checks["database"]["status"] == checks["memory"]["status"] == "ok"
    assert checks["payments"]["status"] != "ok"
    assert checks["models"]["status"] == checks["connections"]["status"] == "unverified"
    assert checks["automation"]["status"] == checks["voice"]["status"] == "not_configured"
    assert report["incidents"][0]["kind"] == "startup_failed"
    assert report["config"]["profile"] == "offline"
    with pytest.raises(FileExistsError):
        diagnostics.export_support(root, target)


def test_corrupt_config_and_missing_database_are_not_created(root):
    profile = root / "data/ops/profile.json"
    profile.write_text(json.dumps({"profile": SECRET}))
    db = root / "data/jarvis.db"
    db.rename(root / "offline.db")
    checks = _parts(diagnostics.diagnose(root))
    assert checks["core"]["status"] == "error"
    assert checks["database"]["status"] == checks["agents"]["status"] == "error"
    assert SECRET not in json.dumps(checks)
    assert not db.exists()
    db.write_text("not-a-db")
    assert _parts(diagnostics.diagnose(root))["database"]["status"] == "error"
    assert db.read_text() == "not-a-db"


def test_history_grouping_rotation_and_logger_privacy(root, monkeypatch):
    log = incidents.IncidentLog(root)
    handler = incidents.IncidentHandler(root)
    record = logging.LogRecord("jarvis.background_worker", logging.ERROR, SECRET, 27, SECRET, (), None)
    handler.emit(record)
    handler.emit(record)
    item, = log.list(component="worker", severity="HIGH", kind="runtime_error", status="open")
    assert item["count"] == 2 and item["context"]["line"] == 27
    assert item["id"] == log.record("worker", "runtime_error", "LOW", result="verified",
                                   status="resolved", context={"line": 27})["id"]
    assert log.list(status="open") == []
    log.record(SECRET, SECRET, SECRET, action=SECRET, context={"line": SECRET})
    assert SECRET not in json.dumps(log.list())
    assert SECRET.encode() not in (root / "data/ops/incidents.sqlite3").read_bytes()
    monkeypatch.setattr(incidents, "_MAX_ROWS", 6)
    for index in range(10):
        log.record("core", "runtime_error", "LOW", context={"line": index})
    assert 3 <= len(log.list()) <= 6
    assert log.list(limit=1)[0]["context"]["line"] == 9
    assert log.list(component="worker") == []


def test_concurrent_incidents_have_no_lost_counts(root):
    def add(_):
        return incidents.IncidentLog(root).record("database", "storage_failed", "HIGH")
    with ThreadPoolExecutor(max_workers=3) as pool:
        entries = list(pool.map(add, range(12)))
    assert len({entry["id"] for entry in entries}) == 1
    assert incidents.IncidentLog(root).list()[0]["count"] == 12


def test_unrelated_storage_is_not_replaced(root):
    path = root / "data/ops/incidents.sqlite3"
    with closing(sqlite3.connect(path)) as db:
        db.execute("CREATE TABLE user_data(data TEXT)")
    before = path.read_bytes()
    with pytest.raises(ValueError):
        incidents.IncidentLog(root).record("worker", "runtime_error", "MEDIUM")
    assert path.read_bytes() == before


def test_maintenance_detects_stale_jobs_dependency_and_storage(root, monkeypatch):
    path = root / "data/background_tasks.json"
    content = json.dumps([{"status": "running", "title": SECRET, "created_at": "2020-01-01T00:00:00"}])
    path.write_text(content)
    (root / "requirements.txt").write_text("fastapi>=999999\nliseth-synthetic-missing>=1\n")
    monkeypatch.setattr(maintenance, "metrics", lambda _: {"free_mib": 3})
    cache = {"expired": {"expires_at": 1}, "valid": {"expires_at": 4_000_000_000}}
    monkeypatch.setitem(sys.modules, "app.config", SimpleNamespace(BASE_DIR=root))
    monkeypatch.setitem(sys.modules, "app.services.token_optimizer_service",
                        SimpleNamespace(token_optimizer_service=SimpleNamespace(_cache=cache)))
    result = maintenance.maintain(root)
    assert result["requirements"]["missing"] == result["requirements"]["incompatible"] == 1
    assert result["jobs"]["old"] == 1
    assert result["cache_expired"] == 1 and list(cache) == ["valid"]
    assert {"jobs", "storage", "requirements"} <= set(result["issues"])
    assert SECRET not in json.dumps(result)
    assert path.read_text() == content


def _service(monkeypatch, root, relative, name):
    # Load the real leaf classes against a temporary settings module. Importing
    # the singleton packages normally would initialize the developer's database.
    monkeypatch.setitem(sys.modules, "app.config", SimpleNamespace(
        BASE_DIR=root, settings=SimpleNamespace(DATA_DIR=root / "data")))
    spec = importlib.util.spec_from_file_location(name, Path(__file__).parents[1] / "app" / relative)
    module = importlib.util.module_from_spec(spec)
    monkeypatch.setitem(sys.modules, name, module)
    spec.loader.exec_module(module)
    return module


def test_level_four_reuses_scheduler_and_preserves_interrupted_tasks(root, monkeypatch):
    (root / "data/jarvis.db").rename(root / "initial.db")
    store = _service(monkeypatch, root, "autonomous/store.py", "app.autonomous.store")
    scheduler = _service(monkeypatch, root, "autonomous/scheduler.py", "synthetic_scheduler")
    db = store.AutonomousStore(db_path=root / "data/jarvis.db")
    queue = scheduler.TaskScheduler(db)
    for title, action, attempts in (("safe", "diagnostics_check", 2),
                                   ("uncertain", "write_file", 2), ("spent", "scan_errors", 1)):
        row = queue.enqueue(title, task_id=title, action_type=action, max_attempts=attempts, description=SECRET)
        queue.transition(row["id"], "RUNNING", increment_attempt=True)
    restarted = scheduler.TaskScheduler(store.AutonomousStore(db_path=db.db_path))
    assert recovery.recover_tasks(root, restarted) == 3
    assert recovery.recover_tasks(root, restarted) == 0
    assert restarted.counts_by_state() == {"RETRYING": 1, "FAILED": 1, "PAUSED": 1}
    assert restarted.get_task("safe")["description"] == SECRET
    assert restarted.get_history("uncertain")[-1]["to_state"] == "PAUSED"
    assert SECRET not in json.dumps(incidents.IncidentLog(root).list())


def test_worker_restart_authorization_verification_shutdown(root, monkeypatch):
    module = _service(monkeypatch, root, "services/background_worker_service.py", "synthetic_worker")
    worker = module.background_worker
    worker.shutdown()

    async def run():
        supervisor = recovery.RecoveryEngine(root)
        await supervisor.check(worker=worker)
        assert worker._executor is None
        rows = await supervisor.check(worker=worker, authorized=True)
        assert rows[-1]["result"] == "verified" and rows[-1]["context"]["level"] == 3
        assert worker._executor.submit(str, 42).result(timeout=2) == "42"
        stop = asyncio.Event()
        task = asyncio.create_task(supervisor.supervise(stop, worker=worker, engine=None, authorized=True))
        await asyncio.sleep(0)
        stop.set()
        await asyncio.wait_for(task, timeout=1)

    try:
        asyncio.run(run())
    finally:
        worker.shutdown()


def test_worker_restart_budget_and_no_retry_with_low_disk(root, monkeypatch):
    attempts = []
    worker = SimpleNamespace(_executor=None, start=lambda: attempts.append(1))
    clock = [0]
    supervisor = recovery.RecoveryEngine(root, clock=lambda: clock[0])

    async def run():
        for now in (0, 1, 60, 180, 480, 1000):
            clock[0] = now
            result = await supervisor.check(worker=worker, authorized=True)
        assert result[-1]["result"] == "exhausted"
        assert len(attempts) == 3
        monkeypatch.setattr(recovery, "metrics", lambda _: {"free_mib": 10})
        result = await recovery.RecoveryEngine(root).check(worker=worker, authorized=True)
        assert result[-1]["result"] == "blocked"
        assert len(attempts) == 3

    asyncio.run(run())


def test_disconnect_retry_rebuild_real_sqlite_pool_and_missing_storage(root, monkeypatch):
    from sqlalchemy.ext.asyncio import create_async_engine
    db = root / "data/jarvis.db"
    engine = create_async_engine("sqlite+aiosqlite:///" + db.as_posix())
    worker = SimpleNamespace(_executor=object())
    clock = [0]
    supervisor = recovery.RecoveryEngine(root, clock=lambda: clock[0])
    old_pool = engine.sync_engine.pool
    original = engine.sync_engine.connect

    def broken():
        if engine.sync_engine.pool is old_pool:
            raise ConnectionError(SECRET)
        return original()

    monkeypatch.setattr(engine.sync_engine, "connect", broken)

    async def run():
        try:
            rows = await supervisor.check(worker=worker, engine=engine, authorized=True)
            assert rows[-1]["action"] == "retry" and rows[-1]["result"] == "failed"
            clock[0] += 60
            rows = await supervisor.check(worker=worker, engine=engine, authorized=True)
            assert rows[-1]["action"] == "reconnect" and rows[-1]["result"] == "verified"
            async with engine.connect() as conn:
                assert (await conn.exec_driver_sql("SELECT content FROM smart_memories")).scalar() == SECRET
        finally:
            await engine.dispose()
        db.rename(root / "unavailable.db")
        rows = await supervisor.check(worker=worker, engine=engine, authorized=True)
        assert any(r["kind"] == "storage_failed" for r in rows)
        assert not db.exists()
        assert SECRET not in json.dumps(incidents.IncidentLog(root).list())

    asyncio.run(run())
