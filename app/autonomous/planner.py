"""
Decision Engine (Phase 2.2) & Autonomous Planner (Phase 2.3) for LISETH 3.0.
Uses deterministic local rules first; reserves LLM calls strictly for tasks requiring
open-ended reasoning within configured token budgets.
"""
from __future__ import annotations

import hashlib
import uuid
from dataclasses import dataclass
from typing import Any, Dict, List, Optional

from app.autonomous.security import AutonomyLevel, Permission


@dataclass
class DecisionResult:
    classification: str  # URGENT | IMPORTANT | RECOMMENDED_IMPROVEMENT | ROUTINE | IRRELEVANT
    score: float
    needs_llm: bool
    needs_human: bool
    suggested_agent: str
    estimated_tokens: int
    estimated_seconds: int
    risk: str  # low | medium | high
    success_probability: float
    rationale: str

    def to_dict(self) -> Dict[str, Any]:
        return {
            "classification": self.classification,
            "score": round(self.score, 2),
            "needs_llm": self.needs_llm,
            "needs_human": self.needs_human,
            "suggested_agent": self.suggested_agent,
            "estimated_tokens": self.estimated_tokens,
            "estimated_seconds": self.estimated_seconds,
            "risk": self.risk,
            "success_probability": round(self.success_probability, 2),
            "rationale": self.rationale,
        }


class DecisionEngine:
    """Scores events and objectives locally across importance, cost, risk, and permissions."""

    _AGENT_BY_EVENT = {
        "service_stopped": "system_monitor",
        "resource_high": "optimizer",
        "test_failed": "developer",
        "syntax_error": "developer",
        "file_created": "file",
        "file_modified": "developer",
        "task_interrupted": "task_manager",
        "connection_error": "system_monitor",
        "security_alert": "auditor",
        "skill_missing": "skills_manager",
        "goal_due": "task_manager",
        "research_requested": "research",
    }

    def evaluate_event(
        self,
        event: Dict[str, Any],
        *,
        autonomy_level: AutonomyLevel = AutonomyLevel.PROACTIVE_ASSISTANT,
        budget_remaining: int = 50000,
    ) -> DecisionResult:
        etype = str(event.get("event_type", "unknown")).lower()
        sev = str(event.get("severity", "NORMAL")).upper()
        group_count = int(event.get("group_count", 1))
        agent = self._AGENT_BY_EVENT.get(etype, "supervisor")

        if etype in ("heartbeat_tick", "noop", "debug_trace") and sev == "LOW":
            return DecisionResult(
                classification="IRRELEVANT",
                score=0.05,
                needs_llm=False,
                needs_human=False,
                suggested_agent="supervisor",
                estimated_tokens=0,
                estimated_seconds=0,
                risk="low",
                success_probability=1.0,
                rationale="Evento rutinario de baja señal; ignorado sin invocar modelos.",
            )

        base = {"URGENT": 0.92, "IMPORTANT": 0.72, "NORMAL": 0.45, "LOW": 0.22}.get(sev, 0.4)
        # Mild boost for recurring grouped incidents without runaway amplification
        recurrence_boost = min(0.08, (group_count - 1) * 0.02)
        score = min(1.0, base + recurrence_boost)

        if sev == "URGENT" or etype in ("service_stopped", "security_alert"):
            classification = "URGENT"
            risk = "medium" if etype == "service_stopped" else "high"
            needs_human = autonomy_level == AutonomyLevel.OBSERVER or etype == "security_alert"
            est_sec = 5
            est_tok = 0  # Local diagnostic/recovery first
        elif etype in ("test_failed", "syntax_error", "task_interrupted", "resource_high", "connection_error"):
            classification = "IMPORTANT"
            risk = "low"
            needs_human = False
            est_sec = 10
            est_tok = 0
        elif etype in ("skill_missing", "research_requested", "optimization_opportunity"):
            classification = "RECOMMENDED_IMPROVEMENT"
            risk = "low"
            needs_human = False
            est_sec = 15
            est_tok = 600 if budget_remaining >= 600 else 0
        elif etype in ("file_created", "file_modified", "goal_due", "scheduled_task"):
            classification = "ROUTINE"
            risk = "low"
            needs_human = False
            est_sec = 5
            est_tok = 0
        else:
            classification = "ROUTINE" if score >= 0.35 else "IRRELEVANT"
            risk = "low"
            needs_human = False
            est_sec = 4
            est_tok = 0

        # Reserve LLM strictly for open-ended improvement/research when budget allows
        needs_llm = est_tok > 0 and budget_remaining >= est_tok and classification in ("RECOMMENDED_IMPROVEMENT",)
        rationale = (
            f"Evento '{etype}' ({sev}, repeticiones={group_count}) clasificado como {classification} "
            f"para agente '{agent}' ({'con apoyo LLM' if needs_llm else 'regla local 0 tokens'})."
        )
        return DecisionResult(
            classification=classification,
            score=score,
            needs_llm=needs_llm,
            needs_human=needs_human,
            suggested_agent=agent,
            estimated_tokens=est_tok,
            estimated_seconds=est_sec,
            risk=risk,
            success_probability=0.9 if not needs_llm else 0.78,
            rationale=rationale,
        )


class AutonomousPlanner:
    """Decomposes high-level goals into persistent, ordered task DAGs with evidence expectations."""

    def plan_goal(self, goal: Dict[str, Any]) -> List[Dict[str, Any]]:
        goal_id = goal["id"]
        title = str(goal.get("title", "")).lower()
        prio = int(goal.get("priority", 3))
        proj_id = str(goal.get("project_id", ""))
        budget = max(0, int(goal.get("budget_tokens", 2000)))
        target_dir = str((goal.get("metadata") or {}).get("path", "") or "")

        if any(k in title for k in ("programación", "programacion", "proyecto", "código", "codigo", "asistente", "mejorar")):
            steps = [
                ("Analizar estructura y arquitectura", "developer", "inspect_architecture", "Mapa de lenguajes y dependencias generado."),
                ("Revisar dependencias del entorno", "auditor", "check_dependencies", "Validación pip check / dependencias completada."),
                ("Ejecutar pruebas focalizadas", "developer", "run_focused_tests", "Resultado de pytest registrado."),
                ("Detectar errores de sintaxis y trazas", "auditor", "scan_errors", "Errores o incidencias listadas con severidad."),
                ("Evaluar oportunidades de optimización", "optimizer", "analyze_resources", "Diagnóstico de RAM/CPU/tokens emitido."),
                ("Consolidar recomendaciones e informe", "memory", "record_plan_report", "Informe guardado en memoria operativa."),
            ]
        elif any(k in title for k in ("estable", "salud", "monitor", "errores")):
            steps = [
                ("Comprobar salud de subsistemas", "system_monitor", "diagnostics_check", "Estado de SQLite, voz, RAM y tareas medido."),
                ("Auditar incidencias y tareas fallidas", "auditor", "scan_errors", "Incidencias clasificadas por gravedad."),
                ("Ejecutar recuperación segura acotada", "system_monitor", "safe_watchdog", "Executor verificado y memoria expirada depurada."),
                ("Registrar estado en memoria de experiencias", "memory", "record_plan_report", "Experiencia verificada persistida."),
            ]
        elif any(k in title for k in ("organizar", "archivo", "documento")):
            steps = [
                ("Inventariar archivos en área autorizada", "file", "inventory_files", "Listado de archivos y tamaños dentro del workspace."),
                ("Detectar duplicados o desorden", "file", "check_duplicates", "Candidatos de organización identificados."),
                ("Generar informe de organización", "memory", "record_plan_report", "Propuesta guardada sin borrados automáticos."),
            ]
        elif any(k in title for k in ("investigar", "tecnología", "tecnologia", "herramienta", "skill")):
            steps = [
                ("Evaluar catálogo de skills actuales", "skills_manager", "audit_skills", "Estado de skills y licencias verificado."),
                ("Identificar brechas de capacidad", "research", "evaluate_capabilities", "Lista priorizada de mejoras compatibles locales."),
                ("Registrar propuestas de skills", "memory", "record_plan_report", "Propuestas sin autoinstalación guardadas."),
            ]
        else:
            steps = [
                ("Revisar contexto y memoria del objetivo", "memory", "retrieve_context", "Contexto relevante cargado sin mezclar proyectos."),
                ("Evaluar métricas actuales", "task_manager", "evaluate_goal_progress", "Avance y estado de subtareas calculado."),
                ("Generar resumen ejecutivo", "supervisor", "summarize_goal", "Resumen verificable listo para el usuario."),
            ]

        share_budget = max(0, budget // max(1, len(steps)))
        tasks: List[Dict[str, Any]] = []
        prev_id: Optional[str] = None
        for idx, (step_title, agent_id, action_type, expected) in enumerate(steps, start=1):
            idem = hashlib.sha256(f"{goal_id}::step{idx}::{action_type}".encode("utf-8")).hexdigest()[:24]
            tid = f"atask_{uuid.uuid4().hex[:10]}"
            tasks.append({
                "id": tid,
                "idempotency_key": idem,
                "goal_id": goal_id,
                "title": f"{idx}. {step_title}",
                "description": f"Subtarea planificada para el objetivo '{goal.get('title')}'.",
                "priority": prio,
                "dependencies": [prev_id] if prev_id else [],
                "assigned_agent": agent_id,
                "action_type": action_type,
                "params": {"goal_id": goal_id, "project_id": proj_id, "target_dir": target_dir},
                "expected_outcome": expected,
                "budget_tokens": share_budget,
                "timeout_seconds": 60,
                "requires_approval": False,
            })
            prev_id = tid
        return tasks
