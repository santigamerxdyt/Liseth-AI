# Aprendizaje por Resultados (`OutcomeLearningEngine`)

Registra comparaciones observables **esperado vs real** (`intel_outcomes`) tras ejecutar una decisión:
- Calcula desviaciones automáticas cuando `goal_met=False`, el tiempo real supera en `>25%` al estimado, el coste real supera en `>15%` al estimado o se reportan errores.
- Actualiza los pasos `9` (`verification`) y `10` (`post_evaluation`) de la decisión vinculada.
- **Guardia contra sobreajuste:** cada observación se guarda como `candidate_observation`; una experiencia aislada **nunca** modifica parámetros de producción ni políticas autónomas automáticamente.
- `metrics_summary()` declara `sufficient_data: false` mientras existan menos de 3 resultados registrados.
