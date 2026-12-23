"""Long-session regressions. All storage, events and jobs are local to the test."""
import datetime
import json
import sqlite3
import threading

import pytest

from app.services.background_worker_service import AutonomousTask, BackgroundWorkerService, TaskStatus
from tools.verify_local import reserve_report, snapshot_digest
from tools.soak_status import assess
from tools.soak_runtime import observe_gap


@pytest.mark.parametrize("kind", ["memory", "autonomous"])
def test_sqlite_closes_after_commit_and_rollback(tmp_path, kind):
    from app.autonomous.store import AutonomousStore
    from app.services.memory_service import SmartMemoryService

    path = tmp_path / "state.db"
    connect = (AutonomousStore(path).connect if kind == "autonomous"
               else SmartMemoryService(path)._connect)
    with connect() as first:
        first.execute("CREATE TABLE records(value INTEGER)")
        first.execute("INSERT INTO records VALUES(1)")
    with pytest.raises(sqlite3.ProgrammingError):
        first.execute("SELECT 1")
    with pytest.raises(RuntimeError, match="cancel"):
        with connect() as second:
            second.execute("INSERT INTO records VALUES(2)")
            raise RuntimeError("cancel")
    with pytest.raises(sqlite3.ProgrammingError):
        second.execute("SELECT 1")
    with connect() as final:
        assert [r[0] for r in final.execute("SELECT value FROM records")] == [1]
        assert final.execute("PRAGMA quick_check").fetchone()[0] == "ok"


def test_quality_gate_rejects_new_unused_imports(tmp_path, monkeypatch):
    from tools import quality_gate

    monkeypatch.setattr(quality_gate, "ROOT", tmp_path)
    folder = tmp_path / "app"
    folder.mkdir()
    source = folder / "check.py"
    source.write_text("import os\n", encoding="utf8")
    with pytest.raises(SystemExit, match="imported but unused"):
        quality_gate.check_pyflakes()
    source.write_text("import os\nplatform = os.name\n", encoding="utf8")
    quality_gate.check_pyflakes()


def test_queue_retains_older_active_jobs_across_two_restarts(tmp_path):
    path = tmp_path / "queue.json"
    worker = BackgroundWorkerService(store_path=path)
    for i in range(110):
        status = {0: TaskStatus.RUNNING, 1: TaskStatus.QUEUED}.get(i, TaskStatus.COMPLETED)
        worker._tasks[str(i)] = AutonomousTask(str(i), "Prueba", status=status, created_at=f"{i:03}")
    worker._save_persisted_tasks()
    assert len(json.loads(path.read_text(encoding="utf-8"))) == 102
    worker.shutdown()
    for _ in range(2):
        worker = BackgroundWorkerService(store_path=path)
        for key in ("0", "1"):
            task = worker.get_task(key)
            assert task.status == TaskStatus.FAILED and task.completed_at and "reinicio" in task.error
        assert worker.list_tasks(limit=1)[0].task_id == "109"
        worker.shutdown()


@pytest.mark.parametrize("broken", [b"[", b"{}", b'[{"title":"abc"}]',
                                    b'[{"task_id":"1"},{"task_id":"1"}]', None])
def test_queue_cannot_start_unpersisted_jobs_or_overwrite_corruption(tmp_path, broken):
    path = tmp_path / "queue.json"
    path.write_bytes(broken or b"file blocking directory")
    worker = BackgroundWorkerService(store_path=path if broken else path / "new")
    invoked = threading.Event()
    with pytest.raises(RuntimeError):
        worker.submit_task("Prueba", invoked.set, notify_user=False)
    worker.shutdown()
    assert worker.persistence_error and not invoked.is_set()
    assert path.read_bytes() == (broken or b"file blocking directory")


def test_queue_shutdown_and_cancellation_release_references(tmp_path, monkeypatch):
    from app.actions import task_delegator
    worker = BackgroundWorkerService(max_workers=1, store_path=tmp_path / "queue.json")
    monkeypatch.setattr(task_delegator, "background_worker", worker)
    executor = worker._executor
    entered, release, unexpected = threading.Event(), threading.Event(), threading.Event()

    def block():
        entered.set()
        assert release.wait(10)

    try:
        first = worker.submit_task("En ejecución", block, notify_user=False)
        assert entered.wait(3)
        queued = [worker.submit_task("En espera", unexpected.set, notify_user=False) for _ in range(5)]
        assert not worker.cancel_task(first.task_id)
        assert "cancelado" in task_delegator.delegate_task({"action": "cancel"})
        assert sum(t.status == TaskStatus.CANCELLED for t in queued) == 1
        pending = next(t for t in queued if t.status == TaskStatus.QUEUED)
        assert worker.cancel_task(pending.task_id)
        assert not worker.cancel_task(pending.task_id)
        worker.shutdown()
        assert all(t.status == TaskStatus.CANCELLED and t.completed_at for t in queued)
    finally:
        release.set()
        executor.shutdown(wait=True, cancel_futures=True)
    assert not worker._futures and not unexpected.is_set()
    assert first.status == TaskStatus.COMPLETED


def test_exclusive_report_reservation(tmp_path):
    original = reserve_report(tmp_path, 86400)
    original.write_bytes(b"original")
    assert original != reserve_report(tmp_path, 86400)
    assert original.read_bytes() == b"original"
    reserve_report(tmp_path, 86400, "actual")
    with pytest.raises(FileExistsError):
        reserve_report(tmp_path, 86400, "actual")
    with pytest.raises(ValueError):
        reserve_report(tmp_path, 86400, "../otra")


def test_digest_excludes_session_credentials_and_caches(tmp_path):
    src = tmp_path / "app.py"
    src.write_bytes(b"1")
    before = snapshot_digest(tmp_path)
    (tmp_path / ".env").write_bytes(b"temporary")
    (tmp_path / "__pycache__").mkdir()
    (tmp_path / "__pycache__" / "temp.pyc").write_bytes(b"cache")
    assert before == snapshot_digest(tmp_path)
    src.write_bytes(b"2")
    assert before != snapshot_digest(tmp_path)


def test_report_gap_and_stale_heartbeat_do_not_count_as_continuous():
    now = datetime.datetime.now(datetime.timezone.utc)
    report = dict(status="running", durationRequested=86400, updated=now.isoformat(),
                  intervalSeconds=60, gaps=[], maxGapSeconds=0, blockers=0)
    assert assess(report, now) == "EN CURSO"
    assert not observe_gap(report, 120, "a", "b")
    assert observe_gap(report, 15879.51, "b", "c")
    assert report["gaps"] == [{"fromUtc": "b", "toUtc": "c", "seconds": 15879.51}]
    assert assess(report, now) == "EN CURSO CON INTERRUPCIONES"
    assert assess(report, now + datetime.timedelta(minutes=5)) == "SIN ACTUALIZACIÓN RECIENTE"
    report.update(status="passed")
    assert assess(report, now) == "INTERRUMPIDA"
    del report["blockers"]
    assert assess(report, now) == "INTERRUMPIDA"


def test_report_rejects_early_success_and_inconsistent_counters():
    now = datetime.datetime.now(datetime.timezone.utc)
    report = dict(status="passed", durationRequested=86400, elapsedSeconds=86400.3, samples=1441,
                  requests=5764, jobs=1441, integrityChecks=97, autonomousJobs=97, maxGapSeconds=61,
                  failedSamples=0, snapshotSha256="test")
    assert assess(report, now) == "APROBADA"
    for key in ("elapsedSeconds", "samples", "jobs", "requests", "integrityChecks", "autonomousJobs"):
        assert assess(dict(report, **{key: 0}), now) == "EVIDENCIA INCOMPLETA"
    assert assess(dict(report, failedSamples=1), now) == "FALLIDA"
