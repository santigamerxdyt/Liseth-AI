# Evaluación de Decisiones — LISETH 8.0

- Cada decisión almacena sus 10 pasos (`steps_trace`), pesos de criterios, alternativas descartadas, evidencias citadas (`KnowledgeIntelligenceEngine`) y resultado observable (`OutcomeLearningEngine`).
- Las métricas de `GET /api/intelligence/metrics` calculan `goal_met_rate` y `avg_fulfillment_score` exclusivamente sobre registros reales de `intel_outcomes`.
- Cuando `count < 3`, el sistema responde honestamente `sufficient_data: false` y evita presentar promedios pequeños como tendencias concluyentes.
- El historial se consulta con `decision_id` (y se traza mediante `opentelemetry-api`).
