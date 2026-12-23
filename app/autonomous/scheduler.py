"""
Persistent Task Scheduler for LISETH 3.0 (Phase 5).
Supports all 9 required states, append-only transition history, idempotency keys,
DAG dependency resolution, progressive backoff retries, pause/resume/cancel,
stuck-task detection, and crash/restart recovery backed by SQLite WAL.
"""
from __future__ import annotations

import enum
import json
import time
import uuid
from typing import Any, Dict, List, Optional

from app.autonomous.store import AutonomousStore, utc_now_iso


class TaskState(str, enum.Enum):
    PENDING = "PENDING"
    READY = "READY"
    RUNNING = "RUNNING"
    WAITING_APPROVAL = "WAITING_APPROVAL"
    PAUSED = "PAUSED"
    RETRYING = "RETRYING"
    COMPLETED = "COMPLETED"
    FAILED = "FAILED"
    CANCELLED = "CANCELLED"


ALLOWED_TRANSITIONS: Dict[str, set[str]] = {
    "PENDING": {"READY", "WAITING_APPROVAL", "PAUSED", "CANCELLED", "FAILED"},
    "READY": {"RUNNING", "WAITING_APPROVAL", "PAUSED", "CANCELLED"},
    "RUNNING": {"COMPLETED", "RETRYING", "FAILED", "PAUSED", "CANCELLED", "WAITING_APPROVAL"},
    "WAITING_APPROVAL": {"READY", "CANCELLED", "PAUSED", "FAILED"},
    "PAUSED": {"PENDING", "READY", "CANCELLED"},
    "RETRYING": {"READY", "RUNNING", "FAILED", "CANCELLED", "PAUSED"},
    "COMPLETED": set(),
    "FAILED": {"RETRYING", "READY", "CANCELLED"},
    "CANCELLED": set(),
}


class TaskScheduler:
    """SQLite-persisted DAG task queue with idempotency and bounded exponential backoff."""

    def __init__(self, store: AutonomousStore, stuck_after_seconds: int = 300):
        self.store = store
        self.stuck_after_seconds = stuck_after_seconds

    def enqueue(
        self,
        title: str,
        *,
        task_id: Optional[str] = None,
        idempotency_key: Optional[str] = None,
        goal_id: str = "",
        description: str = "",
        priority: int = 3,
        dependencies: Optional[List[str]] = None,
        assigned_agent: str = "supervisor",
        action_type: str = "diagnostics_check",
        params: Optional[Dict[str, Any]] = None,
        expected_outcome: str = "",
        budget_tokens: int = 2000,
        timeout_seconds: int = 60,
        max_attempts: int = 3,
        requires_approval: bool = False,
        delegation_chain: Optional[List[str]] = None,
    ) -> Dict[str, Any]:
        """Inserts a persistent task idempotently; returns existing record if idempotency_key matches."""
        with self.store._lock:
            with self.store.connect() as conn:
                if idempotency_key:
                    existing = conn.execute(
                        "SELECT * FROM auto_tasks WHERE idempotency_key = ?",
                        (idempotency_key,),
                    ).fetchone()
                    if existing:
                        d = self._row_to_dict(existing)
                        d["deduplicated"] = True
                        return d

                deps = list(dependencies or [])
                initial_state = (
                    TaskState.WAITING_APPROVAL.value
                    if requires_approval
                    else (TaskState.PENDING.value if deps else TaskState.READY.value)
                )
                tid = task_id or f"atask_{uuid.uuid4().hex[:10]}"
                now = utc_now_iso()
                conn.execute(
                    """
                    INSERT INTO auto_tasks(
                        id, idempotency_key, goal_id, title, description, priority, state,
                        dependencies_json, assigned_agent, action_type, params_json,
                        expected_outcome, evidence_json, result_summary, error,
                        attempts, max_attempts, next_retry_at, timeout_seconds,
                        budget_tokens, tokens_used, requires_approval, approval_granted,
                        delegation_chain_json, created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, '{}', '', NULL, 0, ?, NULL, ?, ?, 0, ?, 0, ?, ?, ?)
                    """,
                    (
                        tid,
                        idempotency_key,
                        goal_id or "",
                        title.strip()[:200],
                        (description or "").strip()[:2000],
                        max(1, min(5, int(priority))),
                        initial_state,
                        json.dumps(deps, ensure_ascii=False),
                        assigned_agent,
                        action_type,
                        json.dumps(params or {}, ensure_ascii=False),
                        expected_outcome,
                        max(1, min(5, int(max_attempts))),
                        max(5, min(600, int(timeout_seconds))),
                        max(0, int(budget_tokens)),
                        1 if requires_approval else 0,
                        json.dumps(delegation_chain or [], ensure_ascii=False),
                        now,
                        now,
                    ),
                )
                self._record_history(conn, tid, None, initial_state, "Tarea creada")
                conn.commit()
                row = conn.execute("SELECT * FROM auto_tasks WHERE id = ?", (tid,)).fetchone()
                out = self._row_to_dict(row)
                out["deduplicated"] = False
                return out

    def transition(
        self,
        task_id: str,
        to_state: TaskState | str,
        *,
        reason: str = "",
        result_summary: Optional[str] = None,
        evidence: Optional[Dict[str, Any]] = None,
        error: Optional[str] = None,
        tokens_added: int = 0,
        next_retry_at: Optional[float] = None,
        increment_attempt: bool = False,
        approval_granted: Optional[bool] = None,
    ) -> Dict[str, Any]:
        target = to_state.value if isinstance(to_state, TaskState) else str(to_state).upper()
        now = utc_now_iso()
        with self.store._lock:
            with self.store.connect() as conn:
                row = conn.execute("SELECT * FROM auto_tasks WHERE id = ?", (task_id,)).fetchone()
                if not row:
                    raise ValueError(f"Tarea no encontrada: {task_id}")
                current = row["state"]
                if target != current and target not in ALLOWED_TRANSITIONS.get(current, set()):
                    raise ValueError(f"Transición inválida: {current} -> {target}")

                sets = ["state = ?", "updated_at = ?"]
                vals: List[Any] = [target, now]
                if result_summary is not None:
                    sets.append("result_summary = ?")
                    vals.append(result_summary[:4000])
                if evidence is not None:
                    sets.append("evidence_json = ?")
                    vals.append(json.dumps(evidence, ensure_ascii=False, default=str))
                if error is not None:
                    sets.append("error = ?")
                    vals.append(error[:1000])
                if tokens_added > 0:
                    sets.append("tokens_used = tokens_used + ?")
                    vals.append(int(tokens_added))
                if next_retry_at is not None:
                    sets.append("next_retry_at = ?")
                    vals.append(float(next_retry_at))
                if increment_attempt:
                    sets.append("attempts = attempts + 1")
                if approval_granted is not None:
                    sets.append("approval_granted = ?")
                    vals.append(1 if approval_granted else 0)
                if target == TaskState.RUNNING.value:
                    sets.append("started_at = ?")
                    vals.append(now)
                if target in (TaskState.COMPLETED.value, TaskState.FAILED.value, TaskState.CANCELLED.value):
                    sets.append("completed_at = ?")
                    vals.append(now)

                vals.append(task_id)
                conn.execute(f"UPDATE auto_tasks SET {', '.join(sets)} WHERE id = ?", vals)
                self._record_history(conn, task_id, current, target, reason)
                conn.commit()
                updated = conn.execute("SELECT * FROM auto_tasks WHERE id = ?", (task_id,)).fetchone()
                return self._row_to_dict(updated)

    def promote_ready_tasks(self) -> int:
        """Promotes PENDING tasks whose dependencies completed and RETRYING tasks whose backoff elapsed."""
        now_ts = time.time()
        promoted = 0
        with self.store._lock:
            with self.store.connect() as conn:
                rows = conn.execute(
                    "SELECT id, state, dependencies_json, next_retry_at, requires_approval, approval_granted FROM auto_tasks WHERE state IN ('PENDING', 'RETRYING')"
                ).fetchall()
                completed_ids = {
                    r["id"]
                    for r in conn.execute("SELECT id FROM auto_tasks WHERE state = 'COMPLETED'").fetchall()
                }
                failed_ids = {
                    r["id"]
                    for r in conn.execute("SELECT id FROM auto_tasks WHERE state IN ('FAILED', 'CANCELLED')").fetchall()
                }
                now_iso = utc_now_iso()
                for row in rows:
                    tid = row["id"]
                    state = row["state"]
                    if state == "RETRYING":
                        if row["next_retry_at"] is None or float(row["next_retry_at"]) <= now_ts:
                            conn.execute(
                                "UPDATE auto_tasks SET state = 'READY', updated_at = ? WHERE id = ?",
                                (now_iso, tid),
                            )
                            self._record_history(conn, tid, "RETRYING", "READY", "Backoff completado; listo para reintento.")
                            promoted += 1
                    else:
                        deps = json.loads(row["dependencies_json"] or "[]")
                        if any(d in failed_ids for d in deps):
                            conn.execute(
                                "UPDATE auto_tasks SET state = 'FAILED', error = ?, updated_at = ?, completed_at = ? WHERE id = ?",
                                ("Dependencia fallida o cancelada.", now_iso, now_iso, tid),
                            )
                            self._record_history(conn, tid, "PENDING", "FAILED", "Dependencia fallida o cancelada.")
                        elif all(d in completed_ids for d in deps):
                            nxt = "WAITING_APPROVAL" if (row["requires_approval"] and not row["approval_granted"]) else "READY"
                            conn.execute(
                                "UPDATE auto_tasks SET state = ?, updated_at = ? WHERE id = ?",
                                (nxt, now_iso, tid),
                            )
                            self._record_history(conn, tid, "PENDING", nxt, "Dependencias completadas.")
                            if nxt == "READY":
                                promoted += 1
                conn.commit()
        return promoted

    def fail_or_retry(self, task_id: str, error_msg: str) -> Dict[str, Any]:
        """Applies bounded exponential backoff retry instead of infinite loops."""
        task = self.get_task(task_id)
        if not task:
            raise ValueError(f"Tarea no encontrada: {task_id}")
        if task["attempts"] < task["max_attempts"]:
            delay = min(180.0, 5.0 * (2 ** max(0, task["attempts"] - 1)))
            return self.transition(
                task_id,
                TaskState.RETRYING,
                reason=f"Fallo recuperable; reintento en {delay:.0f}s ({task['attempts']}/{task['max_attempts']}).",
                error=error_msg,
                next_retry_at=time.time() + delay,
            )
        return self.transition(
            task_id,
            TaskState.FAILED,
            reason=f"Máximo de intentos alcanzado ({task['attempts']}/{task['max_attempts']}).",
            error=error_msg,
        )

    def recover_after_restart(self) -> int:
        """Recovers orphaned RUNNING tasks cleanly into RETRYING or FAILED after process restart."""
        recovered = 0
        with self.store._lock:
            with self.store.connect() as conn:
                rows = conn.execute("SELECT id, attempts, max_attempts FROM auto_tasks WHERE state = 'RUNNING'").fetchall()
        for row in rows:
            if int(row["attempts"]) < int(row["max_attempts"]):
                self.transition(
                    row["id"],
                    TaskState.RETRYING,
                    reason="Recuperada tras reinicio del servidor.",
                    error="Ejecución interrumpida por reinicio.",
                    next_retry_at=time.time(),
                )
            else:
                self.transition(
                    row["id"],
                    TaskState.FAILED,
                    reason="Interrumpida tras reinicio sin intentos restantes.",
                    error="Ejecución interrumpida por reinicio.",
                )
            recovered += 1
        return recovered

    def detect_stuck_tasks(self) -> List[Dict[str, Any]]:
        from datetime import datetime, timezone
        now = datetime.now(timezone.utc)
        stuck: List[Dict[str, Any]] = []
        with self.store._lock, self.store.connect() as conn:
            running = conn.execute("SELECT * FROM auto_tasks WHERE state='RUNNING'").fetchall()
        for row in running:
            task = self._row_to_dict(row)
            if not task["started_at"]:
                continue
            try:
                started = datetime.fromisoformat(task["started_at"].replace("Z", "+00:00"))
                if started.tzinfo is None:
                    started = started.replace(tzinfo=timezone.utc)
                elapsed = (now - started).total_seconds()
                if elapsed > max(self.stuck_after_seconds, task["timeout_seconds"] * 2):
                    stuck.append({**task, "elapsed_seconds": round(elapsed, 1)})
            except ValueError:
                pass
        return stuck

    def approve(self, task_id: str) -> Dict[str, Any]:
        return self.transition(task_id, TaskState.READY, reason="Aprobada manualmente por el propietario.", approval_granted=True)

    def pause(self, task_id: str) -> Dict[str, Any]:
        return self.transition(task_id, TaskState.PAUSED, reason="Pausada por el usuario.")

    def resume(self, task_id: str) -> Dict[str, Any]:
        task = self.get_task(task_id)
        if not task:
            raise ValueError(f"Tarea no encontrada: {task_id}")
        nxt = TaskState.READY if not task["dependencies"] else TaskState.PENDING
        return self.transition(task_id, nxt, reason="Reanudada por el usuario.")

    def cancel(self, task_id: str) -> Dict[str, Any]:
        return self.transition(task_id, TaskState.CANCELLED, reason="Cancelada por el usuario.")

    def cancel_all_active(self) -> int:
        now = utc_now_iso()
        with self.store._lock, self.store.connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            rows = conn.execute(
                "SELECT id,state FROM auto_tasks WHERE state IN "
                "('PENDING','READY','WAITING_APPROVAL','PAUSED','RETRYING','RUNNING')"
            ).fetchall()
            for row in rows:
                self._record_history(conn, row["id"], row["state"], "CANCELLED", "Parada de emergencia total.")
            conn.executemany("UPDATE auto_tasks SET state='CANCELLED', updated_at=?, completed_at=? WHERE id=?",
                             ((now, now, row["id"]) for row in rows))
            conn.commit()
            return len(rows)

    def claim_ready(self):
        """Serialize the selection and state change across workers sharing this queue."""
        with self.store._lock:
            task = self.next_ready_task()
            if not task:
                return None
            with self.store.connect() as conn:
                now = utc_now_iso()
                claimed = conn.execute(
                    "UPDATE auto_tasks SET state='RUNNING', attempts=attempts+1, started_at=?, updated_at=? "
                    "WHERE id=? AND state='READY'", (now, now, task["id"]))
                if not claimed.rowcount:
                    return None
                self._record_history(conn, task["id"], "READY", "RUNNING", "Asignada a " + task["assigned_agent"])
                conn.commit()
                return self._row_to_dict(conn.execute("SELECT * FROM auto_tasks WHERE id=?", (task["id"],)).fetchone())

    def next_ready_task(self) -> Optional[Dict[str, Any]]:
        self.promote_ready_tasks()
        with self.store._lock:
            with self.store.connect() as conn:
                row = conn.execute(
                    "SELECT * FROM auto_tasks WHERE state = 'READY' ORDER BY priority ASC, created_at ASC LIMIT 1"
                ).fetchone()
        return self._row_to_dict(row) if row else None

    def get_task(self, task_id: str) -> Optional[Dict[str, Any]]:
        with self.store._lock:
            with self.store.connect() as conn:
                row = conn.execute("SELECT * FROM auto_tasks WHERE id = ?", (task_id,)).fetchone()
        return self._row_to_dict(row) if row else None

    def get_history(self, task_id: str) -> List[Dict[str, Any]]:
        with self.store._lock:
            with self.store.connect() as conn:
                rows = conn.execute(
                    "SELECT * FROM auto_task_history WHERE task_id = ? ORDER BY id ASC",
                    (task_id,),
                ).fetchall()
        return [dict(r) for r in rows]

    def counts_by_state(self, goal_id: Optional[str] = None) -> Dict[str, int]:
        """Count every task without materializing a paginated result set."""
        sql = "SELECT state, COUNT(*) FROM auto_tasks"
        params = ()
        if goal_id is not None:
            sql += " WHERE goal_id = ?"
            params = (goal_id,)
        with self.store._lock, self.store.connect() as conn:
            return {row[0]: row[1] for row in conn.execute(sql + " GROUP BY state", params)}

    def goal_progress(self, goal_id: str) -> Dict[str, Any]:
        counts = self.counts_by_state(goal_id)
        total = sum(counts.values())
        done = counts.get("COMPLETED", 0)
        # Goal review treats 100% as final even if the last task is still pending.
        pct = round(100.0 * done / total, 1) if total else 0.0
        return {"completed": done, "total": total, "progress_pct": min(pct, 99.9) if done < total else pct}

    def list_tasks(
        self,
        state: Optional[str] = None,
        goal_id: Optional[str] = None,
        limit: int = 100,
    ) -> List[Dict[str, Any]]:
        sql = "SELECT * FROM auto_tasks WHERE 1=1"
        params: List[Any] = []
        if state:
            sql += " AND state = ?"
            params.append(state.upper())
        if goal_id:
            sql += " AND goal_id = ?"
            params.append(goal_id)
        sql += " ORDER BY priority ASC, updated_at DESC LIMIT ?"
        params.append(max(1, min(int(limit), 500)))
        with self.store._lock:
            with self.store.connect() as conn:
                rows = conn.execute(sql, params).fetchall()
        return [self._row_to_dict(r) for r in rows]

    def _record_history(self, conn: Any, task_id: str, from_state: Optional[str], to_state: str, reason: str) -> None:
        conn.execute(
            "INSERT INTO auto_task_history(task_id, from_state, to_state, reason, timestamp) VALUES (?, ?, ?, ?, ?)",
            (task_id, from_state, to_state, reason[:500], utc_now_iso()),
        )

    def _row_to_dict(self, row: Any) -> Dict[str, Any]:
        return {
            "id": row["id"],
            "idempotency_key": row["idempotency_key"],
            "goal_id": row["goal_id"],
            "title": row["title"],
            "description": row["description"],
            "priority": int(row["priority"]),
            "state": row["state"],
            "dependencies": json.loads(row["dependencies_json"] or "[]"),
            "assigned_agent": row["assigned_agent"],
            "action_type": row["action_type"],
            "params": json.loads(row["params_json"] or "{}"),
            "expected_outcome": row["expected_outcome"],
            "evidence": json.loads(row["evidence_json"] or "{}"),
            "result_summary": row["result_summary"],
            "error": row["error"],
            "attempts": int(row["attempts"]),
            "max_attempts": int(row["max_attempts"]),
            "next_retry_at": row["next_retry_at"],
            "timeout_seconds": int(row["timeout_seconds"]),
            "budget_tokens": int(row["budget_tokens"]),
            "tokens_used": int(row["tokens_used"]),
            "requires_approval": bool(row["requires_approval"]),
            "approval_granted": bool(row["approval_granted"]),
            "delegation_chain": json.loads(row["delegation_chain_json"] or "[]"),
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
            "started_at": row["started_at"],
            "completed_at": row["completed_at"],
        }
