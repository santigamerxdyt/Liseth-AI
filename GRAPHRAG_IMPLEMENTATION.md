# Implementación de GraphRAG — LISETH 7.0 (`GraphRAGEngine`)

## Flujo de Recuperación Multidimensional

1. Ejecuta `HybridSearchEngine.search(..., mode="hybrid", top_k)` con filtros ACL.
2. Construye términos semilla a partir de los tokens de la consulta, identificadores exactos (`EXACT_ID_RE`) y los nombres de los 3 documentos principales.
3. Ejecuta un recorrido BFS acotado (`expand_neighbors`, por defecto `max_depth=2`, `max_nodes=25`, máx. 40 aristas) filtrando cada arista por legibilidad del documento origen (`user_can_read_doc`).
4. Adjunta citas estructuradas (`citation_id`, `doc_id`, `doc_name`, `chunk_id`, `page`, `section`, `version`, `quote`, `score`).
5. Adjunta contradicciones abiertas (`kb_contradictions`) asociadas a cualquiera de los documentos recuperados.

## Integración con `BrainRouter`

En `app/services/brain_router.py`, `generate_response()` consulta `knowledge_engine.should_retrieve_for_message(text)` para evitar búsquedas en saludos o charla banal. Cuando aplica, inyecta como máximo 2 400 caracteres cercados en `<UNTRUSTED_KNOWLEDGE_EVIDENCE>...</UNTRUSTED_KNOWLEDGE_EVIDENCE>`.
