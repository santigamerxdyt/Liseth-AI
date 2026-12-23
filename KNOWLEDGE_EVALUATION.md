# Evaluación de Recuperación — LISETH 7.0 (`KnowledgeEvaluator`)

## Métricas Reproducibles (`POST /api/knowledge/evaluate`)

Evalúa de forma comparable los tres modos (`bm25`, `vector`, `hybrid`) sobre conjuntos explícitos de casos `{query, expected_doc_ids, forbidden_doc_ids, user_id, expect_abstain}`:

- **`recall_at_k`:** proporción de documentos esperados recuperados en el top-`K`.
- **`precision_at_k`:** proporción de resultados en el top-`K` que pertenecen a los documentos esperados.
- **`mrr` (Mean Reciprocal Rank):** posición media inversa del primer documento correcto.
- **`abstention_accuracy`:** proporción de consultas sin evidencia (o prohibidas por ACL) en las que `sufficient_evidence` devuelve `False`.
- **`acl_leaks`:** número de documentos prohibidos devueltos al usuario (objetivo obligatorio: **`0`**).
- **`avg_latency_ms`:** latencia media por consulta en milisegundos.

Cada ejecución se persiste en `kb_eval_runs` para auditar regresiones. Ningún agente ni modelo altera artificialmente los puntajes.
