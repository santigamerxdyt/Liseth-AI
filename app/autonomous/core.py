"""
Central Intelligence Supervisor & Autonomous Core for LISETH 3.0 (Phases 2, 16, 17).
Coordinates:
  Events -> DecisionEngine -> GoalManager -> AutonomousPlanner -> TaskScheduler
         -> On-Demand Multi-Agent Execution -> Verification -> EvolutionaryMemory
         -> Proactive NotificationManager (and optional voice cue via LisethAudioManager)
"""
from __future__ import annotations

import logging
import logging.handlers
import threading
from pathlib import Path
from typing import Any, Dict, List, Optional

from app.autonomous.agents import AgentRegistry
from app.autonomous.events import EventManager
from app.autonomous.evolution import (
    EvolutionaryMemory,
    NotificationManager,
    SelfDiagnostics,
    SkillsManager,
    WorkCompanion,
)
from app.autonomous.goals import GoalManager
from app.autonomous.planner import AutonomousPlanner, DecisionEngine
from app.autonomous.scheduler import TaskScheduler, TaskState
from app.autonomous.security import (
    AUTONOMY_LABELS,
    BudgetManager,
    SecurityPermissionManager,
)
from app.autonomous.store import AutonomousStore, utc_now_iso
from app.config import settings
from app.services.memory_service import SmartMemoryService

logger = logging.getLogger("jarvis.autonomous_core")


def _attach_rotating_log() -> None:
    log_path = settings.DATA_DIR / "autonomous_core.log"
    if any(isinstance(h, logging.handlers.RotatingFileHandler) and getattr(h, "baseFilename", "") == str(log_path) for h in logger.handlers):
        return
    try:
        log_path.parent.mkdir(parents=True, exist_ok=True)
        fh = logging.handlers.RotatingFileHandler(str(log_path), maxBytes=2_000_000, backupCount=3, encoding="utf-8")
        fh.setFormatter(logging.Formatter("%(asctime)s [%(levelname)s] %(name)s: %(message)s"))
        logger.addHandler(fh)
    except OSError:
        pass


class AutonomousCore:
    """Single cohesive autonomous supervisor integrated directly into Liseth."""

    def __init__(self, db_path: Optional[Path] = None, seed_defaults: bool = True):
        self.store = AutonomousStore(db_path=db_path)
        self.security = SecurityPermissionManager(self.store)
        self.budget = BudgetManager(self.store)
        self.goals = GoalManager(self.store, seed_defaults=seed_defaults)
        self.events = EventManager(self.store)
        self.decision_engine = DecisionEngine()
        self.planner = AutonomousPlanner()
        self.scheduler = TaskScheduler(self.store)
        self.mem_service = SmartMemoryService(db_path=db_path) if db_path else None
        self.memory = EvolutionaryMemory(self.store, mem_svc=self.mem_service)
        self.diagnostics = SelfDiagnostics(self.store)
        self.skills = SkillsManager(self.store)
        self.companion = WorkCompanion(self.store)
        self.notifications = NotificationManager(self.store)
        self.agents = AgentRegistry(
            security=self.security,
            budget=self.budget,
            memory=self.memory,
            diagnostics=self.diagnostics,
            skills=self.skills,
            goals=self.goals,
            scheduler=self.scheduler,
        )

        self._lock = threading.RLock()
        self._stop_event = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self._last_tick_at: Optional[str] = None
        self._ticks_completed = 0

        # Subscribe supervisor handler to events
        self.events.subscribe(self._on_event_received)
        if db_path is None:
            _attach_rotating_log()

    # ------------------------------------------------------------------
    # Lifecycle (Phase 16)
    # ------------------------------------------------------------------
    def start(self, interval_seconds: Optional[float] = None) -> Dict[str, Any]:
        with self._lock:
            if self._thread and self._thread.is_alive():
                stopping = self._stop_event.is_set()
                return {"ok": not stopping, "running": True, "already_running": True, "stopping": stopping}
            from app.ops.runtime import ACTIVE
            if ACTIVE:
                from app.ops.recovery import recover_tasks
                recovered = recover_tasks(settings.BASE_DIR, self.scheduler)
            else:
                recovered = self.scheduler.recover_after_restart()
            if recovered:
                logger.info(f"[AutonomousCore] {recovered} tarea(s) interrumpida(s) recuperada(s) tras reinicio.")
            try:
                self.skills.discover_local_skills()
            except Exception as exc:
                logger.debug(f"[AutonomousCore] Descubrimiento inicial de skills omitido: {exc}")
            self._stop_event.clear()
            period = float(interval_seconds or self.store.get_config().get("review_interval_seconds", 60))
            period = max(2.0, min(period, 3600.0))
            self._thread = threading.Thread(
                target=self._run_loop,
                args=(period,),
                name="LisethAutonomousCore",
                daemon=True,
            )
            self._thread.start()
            logger.info("[AutonomousCore] Supervisor autónomo iniciado (intervalo=%.1fs).", period)
            return {"ok": True, "running": True, "recovered_tasks": recovered}

    def stop(self) -> Dict[str, Any]:
        with self._lock:
            self._stop_event.set()
            thread = self._thread
        if thread and thread is not threading.current_thread() and thread.is_alive():
            thread.join(timeout=3.0)
        with self._lock:
            if self._thread and self._thread.is_alive():
                return {"ok": False, "running": True, "stopping": self._stop_event.is_set()}
            self._thread = None
        logger.info("[AutonomousCore] Supervisor autónomo detenido limpiamente.")
        return {"ok": True, "running": False}

    def pause(self) -> Dict[str, Any]:
        self.store.update_config({"paused": True})
        self.store.log_audit("owner", "system", "ADMINISTRATIVE", "pause_core", "autonomous_core", "ALLOW", "Pausa solicitada.")
        return {"ok": True, "paused": True}

    def resume(self) -> Dict[str, Any]:
        self.store.update_config({"paused": False})
        self.store.log_audit("owner", "system", "ADMINISTRATIVE", "resume_core", "autonomous_core", "ALLOW", "Reanudación solicitada.")
        return {"ok": True, "paused": False}

    def emergency_stop_all(self) -> Dict[str, Any]:
        """Immediate kill switch: pauses core and cancels all pending/running queued tasks."""
        self.store.update_config({"paused": True})
        cancelled = self.scheduler.cancel_all_active()
        self.store.log_audit("owner", "system", "ADMINISTRATIVE", "emergency_stop_all", "autonomous_core", "ALLOW",
                             f"Canceladas {cancelled} tarea(s).")
        self.notifications.notify(
            "IMPORTANT",
            "Parada de emergencia ejecutada",
            f"El núcleo autónomo quedó pausado y se cancelaron {cancelled} tareas activas.",
            source="supervisor",
        )
        return {"ok": True, "paused": True, "cancelled_tasks": cancelled}

    def _run_loop(self, interval_seconds: float) -> None:
        while not self._stop_event.is_set():
            try:
                cfg = self.store.get_config()
                if not cfg.get("paused"):
                    self.run_cycle()
            except Exception as exc:
                logger.error(f"[AutonomousCore] Error en ciclo autónomo: {exc}", exc_info=True)
                try:
                    self.diagnostics.record_incident(
                        severity="HIGH",
                        component="autonomous_loop",
                        description=f"Excepción en ciclo autónomo: {exc}",
                        probable_cause=type(exc).__name__,
                        consequence="El ciclo continuará tras la espera programada.",
                        suggested_fix="Revisar autonomous_core.log y Monitor 24/7.",
                    )
                except Exception:
                    logger.exception("[AutonomousCore] No se pudo guardar la incidencia.")
            self._stop_event.wait(interval_seconds)

    # ------------------------------------------------------------------
    # Supervisor Cycle (Phase 2.1)
    # ------------------------------------------------------------------
    def _on_event_received(self, event: Dict[str, Any]) -> None:
        cfg = self.store.get_config()
        if cfg.get("paused"):
            return
        level = self.security.get_autonomy_level()
        budget_rem = self.budget.get_snapshot()["daily_remaining"]
        decision = self.decision_engine.evaluate_event(
            event,
            autonomy_level=level,
            budget_remaining=budget_rem,
        )
        if decision.classification == "IRRELEVANT":
            self.events.mark_status(event["id"], "ignored")
            return

        if decision.needs_human or decision.classification == "URGENT":
            self.notifications.notify(
                "URGENT" if decision.classification == "URGENT" else "IMPORTANT",
                f"Evento {event['event_type']}",
                decision.rationale,
                source="event_manager",
                group_key=f"evt::{event['fingerprint']}",
            )
            if decision.classification == "URGENT" and cfg.get("announce_urgent_by_voice"):
                self._speak_if_allowed(f"Atención. {event['event_type']}: {decision.rationale}")

        # Convert important/urgent events into verifiable local tasks without LLM spam
        action_map = {
            "service_stopped": "safe_watchdog",
            "resource_high": "analyze_resources",
            "test_failed": "scan_errors",
            "syntax_error": "scan_errors",
            "task_interrupted": "detect_stuck",
            "security_alert": "scan_errors",
            "skill_missing": "audit_skills",
        }
        action = action_map.get(event["event_type"])
        if action:
            self.scheduler.enqueue(
                title=f"Atender evento: {event['event_type']}",
                idempotency_key=f"evt_{event['fingerprint']}",
                priority=1 if decision.classification == "URGENT" else 2,
                assigned_agent=decision.suggested_agent,
                action_type=action,
                params={"event_id": event["id"]},
                expected_outcome="Evento evaluado y evidencia registrada.",
                budget_tokens=decision.estimated_tokens,
                requires_approval=decision.needs_human,
            )
            self.events.mark_status(event["id"], "queued")

    def plan_and_enqueue_goal(self, goal_id: str) -> Dict[str, Any]:
        goal = self.goals.get_goal(goal_id)
        if not goal:
            raise ValueError(f"Objetivo no encontrado: {goal_id}")
        planned = self.planner.plan_goal(goal)
        created: List[Dict[str, Any]] = []
        # Map temp ids so dependencies reference actual persisted ids (even if deduplicated)
        id_map: Dict[str, str] = {}
        for step in planned:
            deps = [id_map.get(d, d) for d in step["dependencies"]]
            task = self.scheduler.enqueue(
                title=step["title"],
                task_id=step["id"],
                idempotency_key=step["idempotency_key"],
                goal_id=step["goal_id"],
                description=step["description"],
                priority=step["priority"],
                dependencies=deps,
                assigned_agent=step["assigned_agent"],
                action_type=step["action_type"],
                params=step["params"],
                expected_outcome=step["expected_outcome"],
                budget_tokens=step["budget_tokens"],
                timeout_seconds=step["timeout_seconds"],
                requires_approval=step["requires_approval"],
            )
            id_map[step["id"]] = task["id"]
            created.append(task)
        return {"ok": True, "goal_id": goal_id, "tasks_count": len(created), "tasks": created}

    def execute_next_task(self) -> Optional[Dict[str, Any]]:
        cfg = self.store.get_config()
        if cfg.get("paused"):
            return None
        task = self.scheduler.claim_ready()
        if not task:
            return None

        result = self.agents.execute_task(task)
        current = self.scheduler.get_task(task["id"])
        if current["state"] != TaskState.RUNNING.value:
            return current
        if result.get("ok") and (result.get("verified") is not True or not result.get("evidence")
                                 or not result.get("tools_used") or not result.get("summary")):
            return self.scheduler.fail_or_retry(task["id"], "Resultado sin evidencia verificable.")
        tokens = int(result.get("tokens_used", 0))
        if task.get("goal_id") and tokens > 0:
            self.goals.add_goal_tokens(task["goal_id"], tokens)

        if result.get("ok"):
            updated = self.scheduler.transition(
                task["id"],
                TaskState.COMPLETED,
                reason="Ejecución verificada.",
                result_summary=str(result.get("summary", "Completada")),
                evidence=result.get("evidence") or {},
                tokens_added=tokens,
            )
            self.memory.record_experience(
                task_id=task["id"],
                goal_id=task.get("goal_id", ""),
                project_id=str((task.get("params") or {}).get("project_id", "")),
                objective=task["title"],
                procedure=f"{task['assigned_agent']}:{task['action_type']}",
                tools_used=result.get("tools_used") or [],
                outcome=str(result.get("summary", "Completada")),
                verified=bool(result.get("verified", False)),
                kind="fact" if result.get("verified", False) else "hypothesis",
            )
            if task.get("goal_id"):
                self._refresh_goal_progress(task["goal_id"])
            return updated

        if result.get("requires_approval"):
            updated = self.scheduler.transition(
                task["id"],
                TaskState.WAITING_APPROVAL,
                reason=str(result.get("error", "Requiere autorización.")),
                error=str(result.get("error", "")),
            )
            self.notifications.notify(
                "IMPORTANT",
                f"Autorización requerida: {task['title']}",
                str(result.get("error", "Tarea pendiente de aprobación.")),
                source=task["assigned_agent"],
            )
            return updated

        if result.get("denied") or result.get("budget_blocked"):
            return self.scheduler.transition(
                task["id"],
                TaskState.PAUSED,
                reason=str(result.get("error", "Bloqueada por política o presupuesto.")),
                error=str(result.get("error", "")),
            )

        return self.scheduler.fail_or_retry(task["id"], str(result.get("error", "Error desconocido")))

    def run_cycle(self, max_tasks: int = 3) -> Dict[str, Any]:
        """Runs a single deterministic bounded cycle of observation, planning, and task execution."""
        cfg = self.store.get_config()
        if cfg.get("paused"):
            return {"ok": True, "paused": True, "tasks_executed": 0}

        folder_events = self.events.scan_authorized_folders()
        sys_events = self.events.probe_system_signals()
        self.scheduler.promote_ready_tasks()

        executed: List[Dict[str, Any]] = []
        limit = max(1, min(int(max_tasks), int(cfg.get("max_concurrent_tasks", 3))))
        for _ in range(limit):
            if threading.current_thread() is self._thread and self._stop_event.is_set():
                break
            t = self.execute_next_task()
            if t is None:
                break
            executed.append({"id": t["id"], "title": t["title"], "state": t["state"]})

        self._ticks_completed += 1
        self._last_tick_at = utc_now_iso()
        return {
            "ok": True,
            "tick": self._ticks_completed,
            "folder_events": len(folder_events),
            "system_events": len(sys_events),
            "tasks_executed": len(executed),
            "executed": executed,
        }

    def _refresh_goal_progress(self, goal_id: str) -> None:
        progress = self.scheduler.goal_progress(goal_id)
        if not progress["total"]:
            return
        goal = self.goals.get_goal(goal_id)
        if not goal or goal["status"] in ("paused", "cancelled", "waiting_user"):
            return
        status = "completed" if progress["completed"] == progress["total"] else "active"
        self.goals.update_goal(goal_id, {"progress": progress["progress_pct"], "status": status})

    def _speak_if_allowed(self, text: str) -> None:
        """Integrates optionally with Liseth's single official voice engine (Phase 17)."""
        try:
            from app.services.heartbeat_service import heartbeat_service
            if heartbeat_service.gatekeeper.dnd_mode or heartbeat_service.gatekeeper.is_quiet_hours():
                return
            from app.services.audio_manager import audio_manager
            audio_manager.speak(text[:300], priority="urgent")
        except Exception:
            pass

    # ------------------------------------------------------------------
    # Unified Status Snapshot (Phase 15 — 100% Real Data)
    # ------------------------------------------------------------------
    def get_status(self) -> Dict[str, Any]:
        cfg = self.store.get_config()
        level = int(cfg.get("autonomy_level", 2))
        by_state = self.scheduler.counts_by_state()
        with self.store._lock, self.store.connect() as conn:
            goals, active_goals, open_inc, unack_notif = conn.execute("""
                SELECT (SELECT COUNT(*) FROM auto_goals),
                       (SELECT COUNT(*) FROM auto_goals WHERE status='active'),
                       (SELECT COUNT(*) FROM auto_incidents WHERE status='open'),
                       (SELECT COUNT(*) FROM auto_notifications WHERE acknowledged=0)
            """).fetchone()
        with self._lock:
            running = bool(self._thread and self._thread.is_alive())
            stopping = running and self._stop_event.is_set()
        return {
            "ok": True,
            "running": running,
            "stopping": stopping,
            "paused": bool(cfg.get("paused")),
            "autonomy_level": level,
            "autonomy_label": AUTONOMY_LABELS.get(level, ""),
            "keep_running_on_ui_close": bool(cfg.get("keep_running_on_ui_close", True)),
            "ticks_completed": self._ticks_completed,
            "last_tick_at": self._last_tick_at,
            "local_vs_external": {
                "local_autonomous_ready": ["supervisor", "goals", "events", "planner", "scheduler", "agents", "memory", "diagnostics", "skills_audit", "work_companion"],
                "external_optional": ["cloud_llm_reasoning", "edge_tts", "google_workspace_oauth", "telegram_bot"],
            },
            "goals": {"total": goals, "active": active_goals},
            "tasks": {"total": sum(by_state.values()), "by_state": by_state, "stuck": len(self.scheduler.detect_stuck_tasks())},
            "events_recent": len(self.events.list_events(limit=50)),
            "incidents_open": open_inc,
            "notifications_unread": unack_notif,
            "agents": self.agents.list_agents(),
            "budget": self.budget.get_snapshot(),
            "supervised_folders": cfg.get("supervised_folders", []),
            "allowed_agents": cfg.get("allowed_agents", []),
            "quiet_hours": {"start": cfg.get("quiet_hours_start"), "end": cfg.get("quiet_hours_end")},
            "notifications_muted": bool(cfg.get("notifications_muted", False)),
            "resource_saver_mode": bool(cfg.get("resource_saver_mode", False)),
        }


# Singleton attached to Liseth's main server
autonomous_core = AutonomousCore()
