"""
Goal Manager for LISETH 3.0 (Phase 3).
Maintains persistent, bounded, reviewable goals with clear completion conditions,
budgets, permissions, priorities, due dates, progress tracking, and lifecycle controls.
"""
from __future__ import annotations

import json
import uuid
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from app.autonomous.store import AutonomousStore, utc_now_iso

VALID_GOAL_STATUSES = {"active", "paused", "completed", "waiting_user", "cancelled"}

INITIAL_GOALS: List[Dict[str, Any]] = [
    {
        "id": "goal_liseth_stability",
        "title": "Mantener LISETH estable",
        "description": "Supervisar salud de SQLite, RAM, CPU, tareas y servicios sin incidencias críticas abiertas.",
        "priority": 1,
        "completion_condition": "0 incidencias CRITICAL abiertas y servicios esenciales en estado ready tras revisión.",
        "budget_tokens": 1000,
        "permissions": ["READ", "MONITOR"],
        "review_interval_seconds": 1800,
    },
    {
        "id": "goal_improve_assistant",
        "title": "Mejorar el proyecto de la asistente",
        "description": "Identificar deuda técnica, advertencias o cuellos de botella y generar propuestas revisables.",
        "priority": 3,
        "completion_condition": "Informe actualizado con hallazgos priorizados y pruebas verificadas.",
        "budget_tokens": 5000,
        "permissions": ["READ", "MONITOR"],
        "review_interval_seconds": 86400,
    },
    {
        "id": "goal_supervise_projects",
        "title": "Supervisar proyectos de programación autorizados",
        "description": "Vigilar únicamente carpetas/proyectos activados por el usuario en busca de errores de sintaxis.",
        "priority": 2,
        "completion_condition": "Proyectos autorizados revisados y sin errores sintácticos sin reportar.",
        "budget_tokens": 2000,
        "permissions": ["READ", "MONITOR"],
        "review_interval_seconds": 3600,
    },
    {
        "id": "goal_detect_active_errors",
        "title": "Detectar errores en trabajos activos",
        "description": "Rastrear excepciones recientes y tareas interrumpidas para proponer recuperación controlada.",
        "priority": 2,
        "completion_condition": "Todas las tareas fallidas o errores recientes clasificados y reportados.",
        "budget_tokens": 1500,
        "permissions": ["READ", "MONITOR"],
        "review_interval_seconds": 1800,
    },
    {
        "id": "goal_organize_docs",
        "title": "Organizar proyectos y documentos autorizados",
        "description": "Detectar duplicados o documentos desordenados en rutas autorizadas y sugerir orden.",
        "priority": 4,
        "completion_condition": "Mapa de organización generado dentro de carpetas permitidas.",
        "budget_tokens": 1500,
        "permissions": ["READ"],
        "review_interval_seconds": 86400,
    },
    {
        "id": "goal_activity_reports",
        "title": "Preparar informes de actividad",
        "description": "Resumir tareas completadas, incidencias, uso de presupuesto y aprendizajes verificados.",
        "priority": 3,
        "completion_condition": "Informe periódico generado con métricas reales de SQLite.",
        "budget_tokens": 1000,
        "permissions": ["READ", "WRITE"],
        "review_interval_seconds": 43200,
    },
    {
        "id": "goal_research_tech",
        "title": "Investigar tecnologías útiles",
        "description": "Evaluar mejoras compatibles con Windows/Python locales (ej. TTS offline, optimización).",
        "priority": 5,
        "completion_condition": "Ficha de evaluación con licencias, RAM estimada y riesgos documentados.",
        "budget_tokens": 4000,
        "permissions": ["READ"],
        "review_interval_seconds": 604800,
    },
    {
        "id": "goal_recommend_tools",
        "title": "Recomendar nuevas herramientas",
        "description": "Detectar brechas funcionales reales y redactar propuestas de skills sin auto-instalarlas.",
        "priority": 4,
        "completion_condition": "Catálogo de propuestas con procedencia, licencia y pruebas sugeridas.",
        "budget_tokens": 3000,
        "permissions": ["READ"],
        "review_interval_seconds": 604800,
    },
    {
        "id": "goal_optimization_opps",
        "title": "Identificar oportunidades de optimización",
        "description": "Analizar consumo de RAM, CPU, tokens y latencia para reducir costes y carga.",
        "priority": 3,
        "completion_condition": "Lista de recomendaciones concretas basada en telemetría real.",
        "budget_tokens": 2000,
        "permissions": ["READ", "MONITOR"],
        "review_interval_seconds": 21600,
    },
    {
        "id": "goal_keep_docs_updated",
        "title": "Mantener actualizada la documentación técnica",
        "description": "Detectar desalineaciones entre módulos reales, routers API y archivos Markdown.",
        "priority": 4,
        "completion_condition": "Verificación de coherencia entre routers/servicios y documentación.",
        "budget_tokens": 2000,
        "permissions": ["READ"],
        "review_interval_seconds": 86400,
    },
]


class GoalManager:
    """Manages persistent autonomous goals with strict bounds, budgets, and reviews."""

    def __init__(self, store: AutonomousStore, seed_defaults: bool = True):
        self.store = store
        if seed_defaults:
            self.seed_initial_goals()

    def seed_initial_goals(self) -> int:
        now = utc_now_iso()
        inserted = 0
        with self.store._lock:
            with self.store.connect() as conn:
                for g in INITIAL_GOALS:
                    cur = conn.execute(
                        """
                        INSERT OR IGNORE INTO auto_goals(
                            id, title, description, priority, status, project_id, due_date,
                            completion_condition, budget_tokens, tokens_used, permissions_json,
                            review_interval_seconds, last_reviewed_at, progress, created_at, updated_at, metadata_json
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            g["id"],
                            g["title"],
                            g["description"],
                            int(g["priority"]),
                            "active",
                            "",
                            None,
                            g["completion_condition"],
                            int(g["budget_tokens"]),
                            0,
                            json.dumps(g["permissions"], ensure_ascii=False),
                            int(g["review_interval_seconds"]),
                            None,
                            0.0,
                            now,
                            now,
                            json.dumps({"seeded": True}, ensure_ascii=False),
                        ),
                    )
                    inserted += int(cur.rowcount or 0)
                conn.commit()
        return inserted

    def create_goal(
        self,
        title: str,
        description: str = "",
        priority: int = 3,
        project_id: str = "",
        due_date: Optional[str] = None,
        completion_condition: str = "Criterio definido por el usuario.",
        budget_tokens: int = 5000,
        permissions: Optional[List[str]] = None,
        review_interval_seconds: int = 3600,
        metadata: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        if not title or not title.strip():
            raise ValueError("El título del objetivo es obligatorio.")
        goal_id = f"goal_{uuid.uuid4().hex[:10]}"
        now = utc_now_iso()
        clamped_prio = max(1, min(5, int(priority)))
        perms = permissions or ["READ", "MONITOR"]
        with self.store._lock:
            with self.store.connect() as conn:
                conn.execute(
                    """
                    INSERT INTO auto_goals(
                        id, title, description, priority, status, project_id, due_date,
                        completion_condition, budget_tokens, tokens_used, permissions_json,
                        review_interval_seconds, last_reviewed_at, progress, created_at, updated_at, metadata_json
                    ) VALUES (?, ?, ?, ?, 'active', ?, ?, ?, ?, 0, ?, ?, NULL, 0.0, ?, ?, ?)
                    """,
                    (
                        goal_id,
                        title.strip()[:200],
                        (description or "").strip()[:2000],
                        clamped_prio,
                        (project_id or "").strip()[:100],
                        due_date,
                        (completion_condition or "").strip()[:500],
                        max(0, int(budget_tokens)),
                        json.dumps(perms, ensure_ascii=False),
                        max(60, int(review_interval_seconds)),
                        now,
                        now,
                        json.dumps(metadata or {}, ensure_ascii=False),
                    ),
                )
                conn.commit()
        return self.get_goal(goal_id)  # type: ignore[return-value]

    def get_goal(self, goal_id: str) -> Optional[Dict[str, Any]]:
        with self.store._lock:
            with self.store.connect() as conn:
                row = conn.execute("SELECT * FROM auto_goals WHERE id = ?", (goal_id,)).fetchone()
        return self._row_to_dict(row) if row else None

    def list_goals(self, status: Optional[str] = None, project_id: Optional[str] = None) -> List[Dict[str, Any]]:
        sql = "SELECT * FROM auto_goals WHERE 1=1"
        params: List[Any] = []
        if status:
            sql += " AND status = ?"
            params.append(status)
        if project_id is not None:
            sql += " AND project_id = ?"
            params.append(project_id)
        sql += " ORDER BY priority ASC, updated_at DESC"
        with self.store._lock:
            with self.store.connect() as conn:
                rows = conn.execute(sql, params).fetchall()
        return [self._row_to_dict(r) for r in rows]

    def update_goal(self, goal_id: str, updates: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        existing = self.get_goal(goal_id)
        if not existing:
            return None
        fields: Dict[str, Any] = {}
        for key in ("title", "description", "project_id", "due_date", "completion_condition"):
            if key in updates and updates[key] is not None:
                fields[key] = updates[key]
        if "priority" in updates and updates["priority"] is not None:
            fields["priority"] = max(1, min(5, int(updates["priority"])))
        if "budget_tokens" in updates and updates["budget_tokens"] is not None:
            fields["budget_tokens"] = max(0, int(updates["budget_tokens"]))
        if "review_interval_seconds" in updates and updates["review_interval_seconds"] is not None:
            fields["review_interval_seconds"] = max(60, int(updates["review_interval_seconds"]))
        if "progress" in updates and updates["progress"] is not None:
            fields["progress"] = max(0.0, min(100.0, float(updates["progress"])))
        if "status" in updates and updates["status"] in VALID_GOAL_STATUSES:
            fields["status"] = updates["status"]
        if "permissions" in updates and isinstance(updates["permissions"], list):
            fields["permissions_json"] = json.dumps(updates["permissions"], ensure_ascii=False)
        if not fields:
            return existing
        fields["updated_at"] = utc_now_iso()
        assignments = ", ".join(f"{k} = ?" for k in fields)
        values = list(fields.values()) + [goal_id]
        with self.store._lock:
            with self.store.connect() as conn:
                conn.execute(f"UPDATE auto_goals SET {assignments} WHERE id = ?", values)
                conn.commit()
        return self.get_goal(goal_id)

    def pause_goal(self, goal_id: str) -> Optional[Dict[str, Any]]:
        return self.update_goal(goal_id, {"status": "paused"})

    def resume_goal(self, goal_id: str) -> Optional[Dict[str, Any]]:
        return self.update_goal(goal_id, {"status": "active"})

    def delete_goal(self, goal_id: str) -> bool:
        with self.store._lock:
            with self.store.connect() as conn:
                cur = conn.execute("DELETE FROM auto_goals WHERE id = ?", (goal_id,))
                conn.commit()
                return cur.rowcount > 0

    def add_goal_tokens(self, goal_id: str, tokens: int) -> None:
        if not goal_id or tokens <= 0:
            return
        with self.store._lock:
            with self.store.connect() as conn:
                conn.execute(
                    "UPDATE auto_goals SET tokens_used = tokens_used + ?, updated_at = ? WHERE id = ?",
                    (int(tokens), utc_now_iso(), goal_id),
                )
                conn.commit()

    def review_goal(self, goal_id: str) -> Dict[str, Any]:
        """
        Determines whether a goal should continue, complete, pause, modify, or wait_user.
        Prevents goals from turning into infinite unmonitored loops.
        """
        goal = self.get_goal(goal_id)
        if not goal:
            raise ValueError(f"Objetivo no encontrado: {goal_id}")

        now_iso = utc_now_iso()
        decision = "continue"
        reason = "Objetivo activo dentro de límites y presupuesto."

        if goal["status"] in ("paused", "cancelled"):
            decision = "pause"
            reason = f"Objetivo en estado '{goal['status']}'."
        elif goal["progress"] >= 100.0 or goal["status"] == "completed":
            decision = "complete"
            reason = "Condición de finalización alcanzada (progreso 100%)."
        elif goal["budget_tokens"] > 0 and goal["tokens_used"] >= goal["budget_tokens"]:
            decision = "wait_user"
            reason = f"Presupuesto agotado ({goal['tokens_used']}/{goal['budget_tokens']} tokens)."
            self.update_goal(goal_id, {"status": "waiting_user"})
        elif goal["due_date"]:
            try:
                due_dt = datetime.fromisoformat(goal["due_date"].replace("Z", "+00:00"))
                if due_dt.tzinfo is None:
                    due_dt = due_dt.replace(tzinfo=timezone.utc)
                if datetime.now(timezone.utc) > due_dt and goal["progress"] < 100.0:
                    decision = "modify"
                    reason = "Fecha objetivo vencida sin alcanzar 100%; requiere reprogramar o cerrar."
            except ValueError:
                pass

        with self.store._lock:
            with self.store.connect() as conn:
                conn.execute(
                    "UPDATE auto_goals SET last_reviewed_at = ?, updated_at = ? WHERE id = ?",
                    (now_iso, now_iso, goal_id),
                )
                conn.commit()

        return {
            "goal_id": goal_id,
            "decision": decision,
            "reason": reason,
            "reviewed_at": now_iso,
            "goal": self.get_goal(goal_id),
        }

    def _row_to_dict(self, row: Any) -> Dict[str, Any]:
        return {
            "id": row["id"],
            "title": row["title"],
            "description": row["description"],
            "priority": int(row["priority"]),
            "status": row["status"],
            "project_id": row["project_id"],
            "due_date": row["due_date"],
            "completion_condition": row["completion_condition"],
            "budget_tokens": int(row["budget_tokens"]),
            "tokens_used": int(row["tokens_used"]),
            "permissions": json.loads(row["permissions_json"] or "[]"),
            "review_interval_seconds": int(row["review_interval_seconds"]),
            "last_reviewed_at": row["last_reviewed_at"],
            "progress": float(row["progress"]),
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
            "metadata": json.loads(row["metadata_json"] or "{}"),
        }
