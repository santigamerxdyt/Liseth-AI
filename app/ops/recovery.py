"""Supervision for an existing Liseth process. No remote calls or OS restarts."""
from __future__ import annotations

import asyncio
from datetime import datetime, timezone
import logging
from pathlib import Path
import sys
import time

from .diagnostics import local_db, metrics, runtime_failures, task_counts
from .incidents import IncidentLog, sqlite_path
from .maintenance import jobs, maintain

logger = logging.getLogger("jarvis.recovery")
_RETRY_SAFE = {
    "diagnostics_check", "detect_stuck", "analyze_resources", "audit_skills",
    "evaluate_goal_progress", "budget_audit", "scan_errors",
}


def recover_tasks(root: Path, scheduler) -> int:
    """Startup only, under the installation's exclusive instance lock.

    Never call this from the periodic supervisor. A slow live job is not orphaned.
    """
    store = scheduler.store
    if Path(store.db_path).absolute() != sqlite_path(root, "data/jarvis.db"):
        raise ValueError("Cola ajena a esta instalación.")
    log = IncidentLog(root)
    with store._lock:
        with store.connect() as db:
            rows = db.execute(
                "SELECT id, attempts, max_attempts, action_type, requires_approval "
                "FROM auto_tasks WHERE state='RUNNING'"
            ).fetchall()
        if not rows:
            return 0
        expected = {}
        for key, attempts, limit, action, approval in rows:
            if attempts >= limit:
                expected[key] = "FAILED"
            elif approval or action not in _RETRY_SAFE:
                expected[key] = "PAUSED"
            else:
                expected[key] = "RETRYING"
        context = {"level": 4, "affected": len(rows)}
        log.record("agents", "tasks_interrupted", "MEDIUM", action="recover_tasks", context=context)
        try:
            for key, state in expected.items():
                if state == "PAUSED":
                    scheduler.transition(key, state, reason="Revisar posibles efectos antes de reanudar tras el cierre.")
            scheduler.recover_after_restart()
            with store.connect() as db:
                for key, state in expected.items():
                    row = db.execute("SELECT state FROM auto_tasks WHERE id=?", (key,)).fetchone()
                    if not row or row[0] != state:
                        raise RuntimeError("La cola recuperada no coincide con las transiciones previstas.")
        except Exception:
            log.record("agents", "tasks_interrupted", "CRITICAL", action="recover_tasks",
                       context=context, result="failed", status="escalated")
            raise
        review = any(state != "RETRYING" for state in expected.values())
        log.record("agents", "tasks_interrupted", "HIGH" if review else "MEDIUM",
                   action="recover_tasks", result="verified", context=context,
                   status="escalated" if review else "resolved")
        return len(rows)


def _inspect(root, worker):
    """Gather signals without reading task bodies into the log or probing providers."""
    findings = []
    try:
        m = metrics(root)
        if m["free_mib"] < 512 or m.get("host_ram_used_percent", 0) >= 92:
            findings.append(("resources", "resources_low", 1))
    except Exception:
        findings.append(("files", "storage_failed", 1))
    try:
        tasks = task_counts(root)
        if tasks["stalled"]:
            findings.append(("agents", "stalled", tasks["stalled"]))
    except Exception:
        findings.append(("agents", "storage_failed", 1))
    try:
        queue = jobs(root)
        if queue["old"] or queue["interrupted"]:
            findings.append(("worker", "tasks_interrupted", queue["old"] + queue["interrupted"]))
    except Exception:
        findings.append(("worker", "storage_failed", 1))
    if getattr(worker, "persistence_error", None):
        findings.append(("worker", "storage_failed", 1))
    if getattr(sys.modules.get("app.config"), "BASE_DIR", None) == root:
        failures = runtime_failures(root)
        if failures:
            findings.append(("models", "connection_failed", failures))
        heartbeat = getattr(sys.modules.get("app.services.heartbeat_service"), "heartbeat_service", None)
        if heartbeat is not None:
            thread = heartbeat._thread
            if not thread or not thread.is_alive() or not heartbeat.is_running:
                findings.append(("heartbeat", "service_stopped", 1))
            elif time.time() - heartbeat.last_hardware_check > max(300, heartbeat.check_interval_seconds * 5):
                findings.append(("heartbeat", "stalled", 1))
        core = getattr(sys.modules.get("app.autonomous.core"), "autonomous_core", None)
        if core is not None and (not core._thread or not core._thread.is_alive()):
            findings.append(("agents", "service_stopped", 1))
    return findings


def _db_readable(root):
    from contextlib import closing
    with closing(local_db(root)) as db:
        db.execute("SELECT id FROM user_profiles LIMIT 1").fetchone()


async def _probe_pool(engine):
    async def query():
        async with engine.connect() as conn:
            await conn.exec_driver_sql("SELECT id FROM user_profiles LIMIT 1")

    try:
        await asyncio.wait_for(query(), timeout=2)
        return True
    except Exception:
        return False


def _restart_worker(worker):
    """Invoke the existing idempotent start(), then run a harmless executor probe."""
    worker.start()
    probe = worker._executor.submit(bool, 1)
    try:
        return probe.result(timeout=1) is True
    finally:
        probe.cancel()


class RecoveryEngine:
    """A hard per-process budget includes successful attempts to prevent flapping."""

    def __init__(self, root: Path, *, clock=time.monotonic):
        self.root = Path(root).absolute()
        self.log = IncidentLog(self.root)
        self._clock = clock
        self._attempts = {}
        self._next = {}
        self._guard = asyncio.Lock()

    async def _record(self, component, kind, level, action, result, *, affected=1):
        status = ("resolved" if result == "verified" else "escalated" if level == 5 else "open")
        entry = await asyncio.to_thread(
            self.log.record, component, kind, "CRITICAL" if kind == "storage_failed" else "HIGH",
            action=action, result=result, status=status,
            context={"level": level, "attempts": self._attempts.get(component, 0), "affected": affected})
        if level == 5 and entry["count"] == 1:
            logger.warning("Liseth requiere revisión local de %s (%s).", component, kind)
        return entry

    async def _recover(self, component, kind, level, action, operation, authorized):
        attempts = self._attempts.get(component, 0)
        if authorized is not True:
            return await self._record(component, kind, 5, "review", "blocked")
        if attempts >= 3:
            return await self._record(component, kind, 5, "review", "exhausted")
        if self._clock() < self._next.get(component, 0):
            return await self._record(component, kind, level, "none", "deferred")
        attempts += 1
        self._attempts[component] = attempts
        self._next[component] = self._clock() + 60 * 2 ** (attempts - 1)
        await self._record(component, kind, level, action, "pending")
        try:
            verified = await operation()
        except Exception:
            verified = False
        if not verified and attempts == 3:
            return await self._record(component, kind, 5, action, "exhausted")
        return await self._record(component, kind, level, action, "verified" if verified else "failed")

    async def _pool(self, engine, authorized):
        # A URL override, missing file or damaged schema must never open a new DB.
        try:
            if (engine.url.get_backend_name() != "sqlite" or engine.url.query
                    or Path(engine.url.database).absolute() != sqlite_path(self.root, "data/jarvis.db")):
                return None
            await asyncio.to_thread(_db_readable, self.root)
        except Exception:
            return await self._record("database", "storage_failed", 5, "review", "blocked")
        if await _probe_pool(engine):
            return None

        async def reconnect():
            await asyncio.wait_for(engine.dispose(), timeout=2)
            return await _probe_pool(engine)

        if self._attempts.get("database", 0) == 0:
            return await self._recover("database", "connection_failed", 1, "retry",
                                       lambda: _probe_pool(engine), authorized)
        return await self._recover("database", "connection_failed", 2, "reconnect", reconnect, authorized)

    async def check(self, *, worker, engine=None, authorized=False) -> list[dict]:
        async with self._guard:
            recent = await asyncio.to_thread(self.log.list, status="open", limit=50)
            findings = await asyncio.to_thread(_inspect, self.root, worker)
            for i in recent:
                if i["kind"] in ("runtime_error", "startup_failed") and i["count"] >= 3:
                    elapsed = datetime.now(timezone.utc) - datetime.fromisoformat(i["last_seen"])
                    if elapsed.total_seconds() < 900:
                        findings.append((i["component"], "repeated_errors", i["count"]))
            results = []
            for component, kind, count in dict.fromkeys(findings):
                results.append(await self._record(component, kind, 5, "review", "blocked", affected=count))
            if engine is not None:
                pool = await self._pool(engine, authorized)
                if pool:
                    results.append(pool)
            if worker._executor is None:
                safe = not any(kind in ("resources_low", "storage_failed") for _, kind, _ in findings)
                results.append(await self._recover("worker", "worker_stopped", 3, "restart_worker",
                                                   lambda: asyncio.to_thread(_restart_worker, worker),
                                                   authorized is True and safe))
            elif getattr(worker._executor, "_broken", False) or getattr(worker._executor, "_shutdown", False):
                results.append(await self._record("worker", "stalled", 5, "review", "blocked"))
            return results

    async def supervise(self, stop: asyncio.Event, *, worker, engine, authorized=False):
        """Called once by lifespan. Await shutdown before stopping the worker."""
        next_maintenance = self._clock()
        while not stop.is_set():
            try:
                await asyncio.wait_for(stop.wait(), timeout=60)
                break
            except asyncio.TimeoutError:
                pass
            try:
                if not stop.is_set():
                    await self.check(worker=worker, engine=engine, authorized=authorized)
                if not stop.is_set() and self._clock() >= next_maintenance:
                    next_maintenance = self._clock() + 3600
                    await asyncio.to_thread(maintain, self.root)
            except Exception:
                logger.error("No se pudo completar la supervisión local de Liseth.")
