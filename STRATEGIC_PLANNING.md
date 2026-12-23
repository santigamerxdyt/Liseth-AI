# Planificación Estratégica (`StrategicPlanningEngine`)

Transforma objetivos en planes persistentes por fases (`intel_plans`):
- Campos: `name`, `objective`, `justification`, `priority`, `scope`, `budget_tokens`, `risks`, `phases`, `indicators`, `completion_criteria`, `status`, `progress`, `version`.
- **Actualización incremental:** `PATCH /api/intelligence/plans/{id}/phases/{num}` actualiza una fase sin reiniciar fases ya completadas y recalcula `progress` y `version`.
- **Ejecución integrada:** `POST /api/intelligence/plans/{id}/enqueue` encola únicamente las fases pendientes en `autonomous_core.scheduler` usando claves idempotentes (`plan_id:phN:vV`).
