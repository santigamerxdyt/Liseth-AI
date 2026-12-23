# Advanced Decision Engine (`AdvancedDecisionEngine`)

## Procedimiento Estructurado de 10 Pasos

1. `identification` · 2. `comprehension` · 3. `evidence_retrieval` · 4. `alternatives` · 5. `evaluation` · 6. `selection` · 7. `authorization` · 8. `execution` · 9. `verification` · 10. `post_evaluation`.

- **Matriz multicriterio configurable (10 factores normalizados `[0, 1]`):** beneficio, menor esfuerzo, menor tiempo, menor coste, menor riesgo, ajuste a recursos, compatibilidad, reversibilidad, probabilidad de éxito y evidencia disponible.
- **Honestidad metodológica:** cada alternativa incluye `"score_note": "Índice heurístico orientativo (no certeza matemática)."`.
- **Autorización estricta:** dominios de alto impacto (`financial`, `legal`, `contract`, `billing`, `security_policy`, `infrastructure_paid`) o riesgo `>= 0.7` / sin evidencia quedan en `pending_approval` hasta aprobación explícita del propietario (`POST /api/intelligence/decisions/{id}/decide`).
- **Trazabilidad:** versión incremental, historial de alternativas descartadas, citas recuperadas y aislamiento estricto por `owner_id`.
