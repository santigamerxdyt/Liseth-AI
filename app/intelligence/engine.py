"""
LISETH 8.0 Personal Intelligence & Decision Engine (Phases 2–7, 9, 10, 15).
Reuses `knowledge_engine`, `autonomous_core`, `intelligence_network`, and
`opentelemetry-api` (already installed) without duplicating core subsystems.
"""
from __future__ import annotations

import hashlib
import json
import uuid
from typing import Any, Dict, List, Optional

from opentelemetry import trace

from app.intelligence.store import IntelligenceStore, utc_now_iso

_TRACER = trace.get_tracer("liseth.intelligence")

OPPORTUNITY_STATES = (
    "DETECTED", "ANALYZING", "PROPOSED", "APPROVED",
    "IN_PROGRESS", "COMPLETED", "REJECTED", "EXPIRED",
)
HIGH_CONSEQUENCE_DOMAINS = {"financial", "legal", "contract", "billing", "security_policy", "infrastructure_paid"}
DEFAULT_CRITERIA_WEIGHTS: Dict[str, float] = {
    "benefit": 0.25,
    "effort_inverse": 0.10,
    "time_inverse": 0.08,
    "cost_inverse": 0.12,
    "risk_inverse": 0.15,
    "resources_fit": 0.07,
    "compatibility": 0.06,
    "reversibility": 0.05,
    "success_probability": 0.07,
    "evidence_strength": 0.05,
}
CRITERIA_LABELS = {
    "benefit": "beneficio esperado",
    "effort_inverse": "menor esfuerzo",
    "time_inverse": "menor tiempo",
    "cost_inverse": "menor coste",
    "risk_inverse": "menor riesgo",
    "resources_fit": "ajuste a recursos",
    "compatibility": "compatibilidad",
    "reversibility": "reversibilidad",
    "success_probability": "probabilidad de éxito",
    "evidence_strength": "evidencia disponible",
}


class AdvancedDecisionEngine:
    """10-step structured decision engine with configurable matrix & honest caveats."""

    def __init__(self, store: IntelligenceStore):
        self.store = store

    def _score_alternative(self, alt: Dict[str, Any], weights: Dict[str, float]) -> Dict[str, Any]:
        # Normalize inputs strictly to [0, 1] and label output honestly as heuristic guidance
        def _clamp(v: Any, default: float = 0.5) -> float:
            try:
                return max(0.0, min(1.0, float(v)))
            except (TypeError, ValueError):
                return default

        factors = {
            "benefit": _clamp(alt.get("benefit", 0.5)),
            "effort_inverse": 1.0 - _clamp(alt.get("effort", 0.5)),
            "time_inverse": 1.0 - _clamp(alt.get("time_cost", 0.5)),
            "cost_inverse": 1.0 - _clamp(alt.get("cost", 0.3)),
            "risk_inverse": 1.0 - _clamp(alt.get("risk", 0.4)),
            "resources_fit": _clamp(alt.get("resources_fit", 0.7)),
            "compatibility": _clamp(alt.get("compatibility", 0.7)),
            "reversibility": _clamp(alt.get("reversibility", 0.6)),
            "success_probability": _clamp(alt.get("success_probability", 0.6)),
            "evidence_strength": _clamp(alt.get("evidence_strength", 0.3)),
        }
        w_sum = sum(max(0.0, float(weights.get(k, 0.0))) for k in factors) or 1.0
        total = sum(factors[k] * (max(0.0, float(weights.get(k, 0.0))) / w_sum) for k in factors)
        return {
            **alt,
            "id": str(alt.get("id") or f"opt_{uuid.uuid4().hex[:6]}"),
            "heuristic_score": round(total, 3),
            "factors_normalized": {k: round(v, 3) for k, v in factors.items()},
            "score_note": "Índice heurístico orientativo (no certeza matemática).",
        }

    def create_decision(
        self,
        *,
        owner_id: str = "owner",
        project_id: str = "",
        title: str,
        situation: str,
        decision_kind: str = "operational",
        alternatives: List[Dict[str, Any]],
        criteria_weights: Optional[Dict[str, float]] = None,
        context_snapshot: Optional[Dict[str, Any]] = None,
        evidence: Optional[List[Dict[str, Any]]] = None,
        risk_level: str = "medium",
    ) -> Dict[str, Any]:
        if not alternatives:
            raise ValueError("Se requiere al menos una alternativa para evaluar la decisión.")
        weights = dict(DEFAULT_CRITERIA_WEIGHTS)
        if criteria_weights:
            for k, v in criteria_weights.items():
                if k in weights:
                    weights[k] = max(0.0, float(v))

        decision_id = f"dec_{uuid.uuid4().hex[:12]}"
        with _TRACER.start_as_current_span("liseth.decision.create") as span:
            span.set_attribute("liseth.decision_id", decision_id)
            span.set_attribute("liseth.decision_kind", decision_kind)

            scored = [self._score_alternative(a, weights) for a in alternatives]
            scored.sort(key=lambda a: a["heuristic_score"], reverse=True)
            best = scored[0]
            discarded = [a.get("title") or a["id"] for a in scored[1:]]
            ev_list = list(evidence or [])
            high_risk = risk_level == "high" or decision_kind in HIGH_CONSEQUENCE_DOMAINS or float(best.get("risk", 0.4)) >= 0.7
            auto_allowed = (not high_risk) and decision_kind not in HIGH_CONSEQUENCE_DOMAINS and float(best.get("risk", 0.4)) <= 0.35 and bool(ev_list)
            auth_status = "authorized_low_risk" if auto_allowed else "pending_approval"
            steps = [
                {"step": 1, "name": "identification", "status": "done", "detail": title},
                {"step": 2, "name": "comprehension", "status": "done", "detail": situation[:160]},
                {"step": 3, "name": "evidence_retrieval", "status": "done", "detail": f"{len(ev_list)} cita(s) recuperadas"},
                {"step": 4, "name": "alternatives", "status": "done", "detail": f"{len(scored)} opciones"},
                {"step": 5, "name": "evaluation", "status": "done", "detail": "Matriz multicriterio heurística"},
                {"step": 6, "name": "selection", "status": "done", "detail": f"Seleccionada: {best.get('title', best['id'])}"},
                {"step": 7, "name": "authorization", "status": "done" if auto_allowed else "waiting_human", "detail": auth_status},
                {"step": 8, "name": "execution", "status": "pending"},
                {"step": 9, "name": "verification", "status": "pending"},
                {"step": 10, "name": "post_evaluation", "status": "pending"},
            ]
            rationale = (
                f"Propuesta '{best.get('title', best['id'])}' (índice heurístico={best['heuristic_score']}, "
                f"descartadas={discarded or ['ninguna']}, evidencias={len(ev_list)}). "
                + ("Aprobación humana obligatoria por riesgo/dominio." if not auto_allowed else "Bajo riesgo con evidencia.")
            )
            now = utc_now_iso()
            with self.store._lock:
                with self.store.connect() as conn:
                    conn.execute(
                        "INSERT INTO intel_decisions("
                        "decision_id, owner_id, project_id, title, situation, decision_kind, "
                        "context_json, evidence_json, criteria_weights_json, alternatives_json, "
                        "selected_option_id, rationale, authorization_status, risk_level, steps_trace_json, "
                        "status, version, created_at, updated_at"
                        ") VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1, ?, ?)",
                        (
                            decision_id, owner_id, project_id, title[:180], situation[:1200], decision_kind,
                            json.dumps(context_snapshot or {}, ensure_ascii=False),
                            json.dumps(ev_list, ensure_ascii=False),
                            json.dumps(weights, ensure_ascii=False),
                            json.dumps(scored, ensure_ascii=False),
                            best["id"], rationale, auth_status, risk_level,
                            json.dumps(steps, ensure_ascii=False),
                            "approved" if auto_allowed else "proposed",
                            now, now,
                        ),
                    )
                    conn.commit()
        return self.get_decision(decision_id, owner_id=owner_id) or {}

    def get_decision(self, decision_id: str, owner_id: str = "owner") -> Optional[Dict[str, Any]]:
        with self.store._lock:
            with self.store.connect() as conn:
                row = conn.execute("SELECT * FROM intel_decisions WHERE decision_id=?", (decision_id,)).fetchone()
        if not row:
            return None
        if owner_id != "owner" and row["owner_id"] != owner_id:
            raise PermissionError("No autorizado para consultar esta decisión.")
        d = dict(row)
        for fld in ("context", "evidence", "criteria_weights", "alternatives", "steps_trace"):
            d[fld] = json.loads(d.pop(f"{fld}_json", "{}" if fld in ("context", "criteria_weights") else "[]"))
        return d

    def approve_or_reject(self, decision_id: str, action: str, owner_id: str = "owner") -> Dict[str, Any]:
        if action not in ("approve", "reject"):
            raise ValueError("Acción inválida. Usa 'approve' o 'reject'.")
        dec = self.get_decision(decision_id, owner_id=owner_id)
        if not dec:
            raise ValueError("Decisión no encontrada.")
        steps = dec["steps_trace"]
        for s in steps:
            if s["step"] == 7:
                s["status"] = "done" if action == "approve" else "rejected"
                s["detail"] = "approved_by_owner" if action == "approve" else "rejected_by_owner"
        new_status = "approved" if action == "approve" else "rejected"
        with self.store._lock:
            with self.store.connect() as conn:
                conn.execute(
                    "UPDATE intel_decisions SET status=?, authorization_status=?, steps_trace_json=?, version=version+1, updated_at=? WHERE decision_id=?",
                    (new_status, "approved_by_owner" if action == "approve" else "rejected_by_owner", json.dumps(steps, ensure_ascii=False), utc_now_iso(), decision_id),
                )
                conn.commit()
        return self.get_decision(decision_id, owner_id=owner_id) or {}

    def link_execution(self, decision_id: str, *, task_id: Optional[str] = None, plan_id: Optional[str] = None, owner_id: str = "owner") -> Dict[str, Any]:
        dec = self.get_decision(decision_id, owner_id=owner_id)
        if not dec:
            raise ValueError("Decisión no encontrada.")
        if dec["status"] not in ("approved", "in_progress"):
            raise PermissionError("La decisión debe estar aprobada antes de ejecutarse.")
        steps = dec["steps_trace"]
        for s in steps:
            if s["step"] == 8:
                s["status"] = "in_progress"
                s["detail"] = f"task={task_id or ''} plan={plan_id or ''}".strip()
        with self.store._lock:
            with self.store.connect() as conn:
                conn.execute(
                    "UPDATE intel_decisions SET linked_task_id=COALESCE(?, linked_task_id), linked_plan_id=COALESCE(?, linked_plan_id), "
                    "status='in_progress', steps_trace_json=?, version=version+1, updated_at=? WHERE decision_id=?",
                    (task_id, plan_id, json.dumps(steps, ensure_ascii=False), utc_now_iso(), decision_id),
                )
                conn.commit()
        return self.get_decision(decision_id, owner_id=owner_id) or {}


class ProactiveOpportunityEngine:
    """Detects, deduplicates, filters, and tracks improvement opportunities (8 states)."""

    def __init__(self, store: IntelligenceStore):
        self.store = store

    def register(
        self,
        *,
        title: str,
        description: str,
        evidence: str,
        potential_benefit: str,
        recommended_action: str,
        owner_id: str = "owner",
        project_id: str = "",
        effort: str = "low",
        cost_estimate: str = "$0",
        risk_level: str = "low",
        priority: int = 3,
    ) -> Dict[str, Any]:
        fp = hashlib.sha256(f"{owner_id}:{project_id}:{title.lower().strip()}".encode("utf-8")).hexdigest()[:24]
        now = utc_now_iso()
        with self.store._lock:
            with self.store.connect() as conn:
                existing = conn.execute("SELECT * FROM intel_opportunities WHERE fingerprint=?", (fp,)).fetchone()
                if existing:
                    d = dict(existing)
                    d["deduplicated"] = True
                    return d
                oid = f"opp_{uuid.uuid4().hex[:12]}"
                initial_state = "PROPOSED" if risk_level != "low" else "DETECTED"
                conn.execute(
                    "INSERT INTO intel_opportunities("
                    "opp_id, fingerprint, owner_id, project_id, title, description, evidence, potential_benefit, "
                    "effort, cost_estimate, risk_level, priority, recommended_action, status, created_at, updated_at"
                    ") VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (
                        oid, fp, owner_id, project_id, title[:180], description[:1000], evidence[:500],
                        potential_benefit[:400], effort, cost_estimate, risk_level,
                        max(1, min(5, int(priority))), recommended_action[:400], initial_state, now, now,
                    ),
                )
                conn.commit()
                row = conn.execute("SELECT * FROM intel_opportunities WHERE opp_id=?", (oid,)).fetchone()
        return dict(row)

    def transition(self, opp_id: str, new_status: str, owner_id: str = "owner") -> Dict[str, Any]:
        st = new_status.upper()
        if st not in OPPORTUNITY_STATES:
            raise ValueError(f"Estado inválido: {new_status}")
        with self.store._lock:
            with self.store.connect() as conn:
                row = conn.execute("SELECT owner_id FROM intel_opportunities WHERE opp_id=?", (opp_id,)).fetchone()
                if not row:
                    raise ValueError("Oportunidad no encontrada.")
                if owner_id != "owner" and row["owner_id"] != owner_id:
                    raise PermissionError("No autorizado.")
                conn.execute("UPDATE intel_opportunities SET status=?, updated_at=? WHERE opp_id=?", (st, utc_now_iso(), opp_id))
                conn.commit()
                updated = conn.execute("SELECT * FROM intel_opportunities WHERE opp_id=?", (opp_id,)).fetchone()
        return dict(updated)


class StrategicPlanningEngine:
    """Converts objectives into phased, updatable strategic plans connected to TaskScheduler."""

    def __init__(self, store: IntelligenceStore):
        self.store = store

    def create_plan(
        self,
        *,
        name: str,
        objective: str,
        owner_id: str = "owner",
        project_id: str = "",
        goal_id: Optional[str] = None,
        decision_id: Optional[str] = None,
        justification: str = "",
        priority: int = 3,
        scope: str = "",
        budget_tokens: int = 5000,
        risks: Optional[List[str]] = None,
        phases: Optional[List[Dict[str, Any]]] = None,
        indicators: Optional[List[str]] = None,
        completion_criteria: str = "Todas las fases completadas y verificadas.",
    ) -> Dict[str, Any]:
        plan_id = f"plan_{uuid.uuid4().hex[:12]}"
        default_phases = phases or [
            {"phase": 1, "name": "Diagnóstico actual", "agent": "auditor", "status": "pending", "tasks": ["Revisar estado y bloqueos"]},
            {"phase": 2, "name": "Diseño de mejoras", "agent": "supervisor", "status": "pending", "tasks": ["Priorizar acciones de mayor impacto"]},
            {"phase": 3, "name": "Ejecución controlada", "agent": "developer", "status": "pending", "tasks": ["Implementar cambios autorizados"]},
            {"phase": 4, "name": "Verificación y métricas", "agent": "system_monitor", "status": "pending", "tasks": ["Comprobar resultados observables"]},
        ]
        now = utc_now_iso()
        with self.store._lock:
            with self.store.connect() as conn:
                conn.execute(
                    "INSERT INTO intel_plans("
                    "plan_id, owner_id, project_id, goal_id, decision_id, name, objective, justification, "
                    "priority, scope, budget_tokens, risks_json, phases_json, indicators_json, "
                    "completion_criteria, status, progress, version, created_at, updated_at"
                    ") VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'draft', 0.0, 1, ?, ?)",
                    (
                        plan_id, owner_id, project_id, goal_id, decision_id, name[:180], objective[:800],
                        justification[:600], max(1, min(5, int(priority))), scope[:400], max(0, int(budget_tokens)),
                        json.dumps(risks or [], ensure_ascii=False),
                        json.dumps(default_phases, ensure_ascii=False),
                        json.dumps(indicators or ["fases_completadas", "errores_detectados"], ensure_ascii=False),
                        completion_criteria[:400], now, now,
                    ),
                )
                conn.commit()
        return self.get_plan(plan_id, owner_id=owner_id) or {}

    def get_plan(self, plan_id: str, owner_id: str = "owner") -> Optional[Dict[str, Any]]:
        with self.store._lock:
            with self.store.connect() as conn:
                row = conn.execute("SELECT * FROM intel_plans WHERE plan_id=?", (plan_id,)).fetchone()
        if not row:
            return None
        if owner_id != "owner" and row["owner_id"] != owner_id:
            raise PermissionError("No autorizado.")
        d = dict(row)
        d["risks"] = json.loads(d.pop("risks_json", "[]"))
        d["phases"] = json.loads(d.pop("phases_json", "[]"))
        d["indicators"] = json.loads(d.pop("indicators_json", "[]"))
        return d

    def update_phase(self, plan_id: str, phase_num: int, status: str, owner_id: str = "owner") -> Dict[str, Any]:
        """Updates one phase incrementally without resetting completed phases."""
        plan = self.get_plan(plan_id, owner_id=owner_id)
        if not plan:
            raise ValueError("Plan no encontrado.")
        phases = plan["phases"]
        found = False
        for ph in phases:
            if int(ph.get("phase", 0)) == int(phase_num):
                ph["status"] = status
                found = True
        if not found:
            raise ValueError(f"Fase {phase_num} no existe en el plan.")
        done = sum(1 for ph in phases if ph.get("status") == "completed")
        progress = round((done / max(1, len(phases))) * 100.0, 1)
        plan_status = "completed" if done == len(phases) else "in_progress"
        with self.store._lock:
            with self.store.connect() as conn:
                conn.execute(
                    "UPDATE intel_plans SET phases_json=?, progress=?, status=?, version=version+1, updated_at=? WHERE plan_id=?",
                    (json.dumps(phases, ensure_ascii=False), progress, plan_status, utc_now_iso(), plan_id),
                )
                conn.commit()
        return self.get_plan(plan_id, owner_id=owner_id) or {}

    def enqueue_in_scheduler(self, plan_id: str, owner_id: str = "owner") -> Dict[str, Any]:
        plan = self.get_plan(plan_id, owner_id=owner_id)
        if not plan:
            raise ValueError("Plan no encontrado.")
        from app.autonomous.core import autonomous_core
        created = []
        prev_id = None
        for ph in plan["phases"]:
            if ph.get("status") == "completed":
                continue
            idem = hashlib.sha256(f"{plan_id}:ph{ph.get('phase')}:v{plan['version']}".encode("utf-8")).hexdigest()[:24]
            task = autonomous_core.scheduler.enqueue(
                title=f"[{plan['name']}] Fase {ph.get('phase')}: {ph.get('name')}",
                idempotency_key=idem,
                goal_id=plan.get("goal_id") or "",
                priority=plan["priority"],
                dependencies=[prev_id] if prev_id else [],
                assigned_agent=ph.get("agent", "supervisor"),
                action_type="diagnostics_check",
                params={"plan_id": plan_id, "project_id": plan["project_id"]},
                budget_tokens=max(0, plan["budget_tokens"] // max(1, len(plan["phases"]))),
            )
            created.append(task["id"])
            prev_id = task["id"]
        with self.store._lock:
            with self.store.connect() as conn:
                conn.execute("UPDATE intel_plans SET status='in_progress', updated_at=? WHERE plan_id=?", (utc_now_iso(), plan_id))
                conn.commit()
        return {"ok": True, "plan_id": plan_id, "enqueued_task_ids": created}


class ScenarioAnalysisEngine:
    """Compares current, optimized, conservative, and alternative scenarios honestly."""

    def __init__(self, store: IntelligenceStore):
        self.store = store

    def analyze(
        self,
        *,
        title: str,
        domain: str = "technical",
        verified_facts: Optional[List[str]] = None,
        scenarios: Optional[List[Dict[str, Any]]] = None,
        owner_id: str = "owner",
        project_id: str = "",
    ) -> Dict[str, Any]:
        default_scenarios = scenarios or [
            {"kind": "current", "name": "Escenario actual", "assumptions": ["Sin cambios de arquitectura"], "estimated_cost": "Bajo", "expected_benefit": "Estabilidad base", "risks": ["Deuda técnica acumulada"], "limitations": ["No escala sin automatización"], "is_estimate": True},
            {"kind": "optimized", "name": "Escenario optimizado", "assumptions": ["Reutiliza módulos existentes"], "estimated_cost": "Medio", "expected_benefit": "Mayor eficiencia", "risks": ["Requiere pruebas de regresión"], "limitations": ["Dependiente de recursos locales"], "is_estimate": True},
            {"kind": "conservative", "name": "Escenario conservador", "assumptions": ["Solo mejoras reversibles"], "estimated_cost": "Muy bajo", "expected_benefit": "Riesgo mínimo", "risks": ["Avance más lento"], "limitations": ["Impacto gradual"], "is_estimate": True},
            {"kind": "alternative", "name": "Escenario alternativo", "assumptions": ["Servicios gestionados externos"], "estimated_cost": "Variable / pago", "expected_benefit": "Menor operación propia", "risks": ["Coste recurrente y lock-in"], "limitations": ["Requiere credenciales y facturación"], "is_estimate": True},
        ]
        # Force explicit label distinguishing estimates from verified facts
        normalized = [{**s, "is_estimate": True} for s in default_scenarios]
        needs_human = domain.lower() in HIGH_CONSEQUENCE_DOMAINS or True
        disclaimer = "Comparación analítica basada en estimaciones y supuestos explícitos; no sustituye revisión humana ni constituye un resultado real garantizado."
        aid = f"scen_{uuid.uuid4().hex[:12]}"
        with self.store._lock:
            with self.store.connect() as conn:
                conn.execute(
                    "INSERT INTO intel_scenarios("
                    "analysis_id, owner_id, project_id, title, domain, verified_facts_json, scenarios_json, requires_human_review, disclaimer, created_at"
                    ") VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (
                        aid, owner_id, project_id, title[:180], domain,
                        json.dumps(verified_facts or [], ensure_ascii=False),
                        json.dumps(normalized, ensure_ascii=False),
                        1 if needs_human else 0, disclaimer, utc_now_iso(),
                    ),
                )
                conn.commit()
        return {
            "ok": True,
            "analysis_id": aid,
            "title": title,
            "domain": domain,
            "verified_facts": verified_facts or [],
            "scenarios": normalized,
            "requires_human_review": needs_human,
            "disclaimer": disclaimer,
        }


class OutcomeLearningEngine:
    """Compares expected vs real observable outcomes; never alters production rules autonomously."""

    def __init__(self, store: IntelligenceStore, decisions: AdvancedDecisionEngine):
        self.store = store
        self.decisions = decisions

    def record_outcome(
        self,
        *,
        decision_id: str,
        expected_summary: str,
        actual_summary: str,
        goal_met: bool,
        fulfillment_score: float,
        owner_id: str = "owner",
        time_estimated_min: Optional[float] = None,
        time_actual_min: Optional[float] = None,
        cost_estimated: Optional[float] = None,
        cost_actual: Optional[float] = None,
        errors: Optional[List[str]] = None,
        lesson_candidate: str = "",
    ) -> Dict[str, Any]:
        dec = self.decisions.get_decision(decision_id, owner_id=owner_id)
        if not dec:
            raise ValueError("Decisión no encontrada.")
        deviations: List[str] = []
        if not goal_met:
            deviations.append("El objetivo no se cumplió completamente.")
        if time_estimated_min is not None and time_actual_min is not None and time_actual_min > time_estimated_min * 1.25:
            deviations.append(f"Desviación de tiempo: estimado={time_estimated_min}m vs real={time_actual_min}m.")
        if cost_estimated is not None and cost_actual is not None and cost_actual > cost_estimated * 1.15:
            deviations.append(f"Desviación de coste: estimado={cost_estimated} vs real={cost_actual}.")
        if errors:
            deviations.append(f"{len(errors)} error(es) observados durante la ejecución.")

        oid = f"out_{uuid.uuid4().hex[:12]}"
        score = max(0.0, min(1.0, float(fulfillment_score)))
        now = utc_now_iso()
        steps = dec["steps_trace"]
        for s in steps:
            if s["step"] in (9, 10):
                s["status"] = "done"
                s["detail"] = f"fulfillment={score:.2f} goal_met={goal_met}"
        with self.store._lock:
            with self.store.connect() as conn:
                conn.execute(
                    "INSERT INTO intel_outcomes("
                    "outcome_id, decision_id, owner_id, expected_summary, actual_summary, goal_met, fulfillment_score, "
                    "time_estimated_min, time_actual_min, cost_estimated, cost_actual, deviations_json, errors_json, "
                    "lesson_candidate, status, created_at"
                    ") VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'candidate_observation', ?)",
                    (
                        oid, decision_id, owner_id, expected_summary[:500], actual_summary[:500],
                        1 if goal_met else 0, score, time_estimated_min, time_actual_min, cost_estimated, cost_actual,
                        json.dumps(deviations, ensure_ascii=False),
                        json.dumps(errors or [], ensure_ascii=False),
                        lesson_candidate[:400], now,
                    ),
                )
                conn.execute(
                    "UPDATE intel_decisions SET status=?, steps_trace_json=?, version=version+1, updated_at=? WHERE decision_id=?",
                    ("completed" if goal_met else "reviewed_partial", json.dumps(steps, ensure_ascii=False), now, decision_id),
                )
                conn.commit()
        return {
            "ok": True,
            "outcome_id": oid,
            "decision_id": decision_id,
            "goal_met": goal_met,
            "fulfillment_score": score,
            "deviations": deviations,
            "policy_note": "Observación registrada como candidata; una experiencia aislada no altera reglas de producción.",
        }

    def metrics_summary(self, owner_id: str = "owner") -> Dict[str, Any]:
        rows = self.store.list_rows("intel_outcomes", owner_id=owner_id, limit=200)
        if not rows:
            return {"count": 0, "sufficient_data": False, "note": "Sin suficientes resultados registrados para emitir tendencias."}
        met = sum(1 for r in rows if r["goal_met"])
        avg_score = sum(float(r["fulfillment_score"]) for r in rows) / len(rows)
        return {
            "count": len(rows),
            "sufficient_data": len(rows) >= 3,
            "goal_met_rate": round(met / len(rows), 3),
            "avg_fulfillment_score": round(avg_score, 3),
        }


class PersonalIntelligenceEngine:
    """Unified context & orchestration facade connecting Knowledge, Autonomous, Network & Firebase."""

    def __init__(self, db_path: Optional[Any] = None):
        self.store = IntelligenceStore(db_path=db_path)
        self.decisions = AdvancedDecisionEngine(self.store)
        self.opportunities = ProactiveOpportunityEngine(self.store)
        self.plans = StrategicPlanningEngine(self.store)
        self.scenarios = ScenarioAnalysisEngine(self.store)
        self.outcomes = OutcomeLearningEngine(self.store, self.decisions)

    def gather_context(self, query: str, *, owner_id: str = "owner", project_id: str = "") -> Dict[str, Any]:
        """Selectively gathers verified facts vs active state without dumping entire memory."""
        evidence: List[Dict[str, Any]] = []
        goals_summary: List[Dict[str, Any]] = []
        nodes_online = 0
        try:
            from app.knowledge.engine import knowledge_engine
            rag = knowledge_engine.graphrag.retrieve(query, user_id=owner_id, project_id=project_id or None, top_k=4, max_hops=1)
            if rag["sufficient_evidence"]:
                evidence = rag["citations"]
        except Exception:
            pass
        try:
            from app.autonomous.core import autonomous_core
            goals_summary = [
                {"id": g["id"], "title": g["title"], "status": g["status"], "progress": g["progress"]}
                for g in autonomous_core.goals.list_goals()[:5]
            ]
        except Exception:
            pass
        try:
            from app.network.hub import intelligence_network
            nodes_online = intelligence_network.get_monitor()["nodes_summary"]["online"]
        except Exception:
            pass
        return {
            "confirmed_facts": {
                "knowledge_citations_count": len(evidence),
                "active_goals_sampled": len(goals_summary),
                "online_network_nodes": nodes_online,
            },
            "inferences": [],
            "assumptions": ["Contexto limitado al proyecto y propietario solicitados."],
            "evidence": evidence,
            "goals": goals_summary,
        }

    def scan_opportunities_from_system(self, owner_id: str = "owner") -> List[Dict[str, Any]]:
        """Generates real evidence-backed opportunities from local diagnostics & knowledge state."""
        detected: List[Dict[str, Any]] = []
        try:
            from app.knowledge.engine import knowledge_engine
            obs = knowledge_engine.get_observability(owner_id)
            if obs["counts"]["open_contradictions"] > 0:
                detected.append(
                    self.opportunities.register(
                        owner_id=owner_id,
                        title="Resolver contradicciones abiertas en la base de conocimiento",
                        description=f"Se detectaron {obs['counts']['open_contradictions']} contradicción(es) entre documentos vigentes.",
                        evidence=f"kb_contradictions={obs['counts']['open_contradictions']}",
                        potential_benefit="Respuestas fundamentadas consistentes",
                        recommended_action="Abrir pestaña Conocimiento y revisar los conflictos.",
                        effort="low",
                        risk_level="low",
                        priority=2,
                    )
                )
        except Exception:
            pass
        try:
            from app.integrations.firebase_bridge import firebase_bridge
            fb = firebase_bridge.get_status()
            if not fb["credentials"]["server_admin_credentials_configured"]:
                detected.append(
                    self.opportunities.register(
                        owner_id=owner_id,
                        title="Configurar credenciales de servidor Firebase para sincronización nube",
                        description="Las reglas de Firestore y Storage están listas; falta GOOGLE_APPLICATION_CREDENTIALS para pruebas/operaciones en servidor.",
                        evidence="server_admin_credentials_configured=false",
                        potential_benefit="Sincronización cloud segura y FCM",
                        recommended_action="Configurar ADC o probar primero en Firebase Emulator Suite.",
                        effort="medium",
                        risk_level="medium",
                        priority=3,
                    )
                )
        except Exception:
            pass
        return detected

    def get_dashboard(self, owner_id: str = "owner") -> Dict[str, Any]:
        from app.integrations.firebase_bridge import firebase_bridge
        counts = self.store.count_summary(owner_id=owner_id)
        return {
            "ok": True,
            "checked_at": utc_now_iso(),
            "counts": counts,
            "learning_metrics": self.outcomes.metrics_summary(owner_id=owner_id),
            "decisions": [self.decisions.get_decision(r["decision_id"], owner_id=owner_id) for r in self.store.list_rows("intel_decisions", owner_id, 15)],
            "opportunities": self.store.list_rows("intel_opportunities", owner_id, 15),
            "plans": [self.plans.get_plan(r["plan_id"], owner_id=owner_id) for r in self.store.list_rows("intel_plans", owner_id, 15)],
            "scenarios": self.store.list_rows("intel_scenarios", owner_id, 10),
            "firebase": firebase_bridge.get_status(),
        }


personal_intelligence = PersonalIntelligenceEngine()
