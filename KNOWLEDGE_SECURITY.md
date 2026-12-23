# Seguridad y Aislamiento Multiusuario — LISETH 7.0

## Controles Obligatorios en Backend

1. **ACL antes del ranking:** `KnowledgeStore.user_can_read_doc(doc, user_id)` evalúa `deleted`, `owner_id`, `is_shared` y `allowed_users` **antes** de devolver fragmentos BM25, embeddings vectoriales, coincidencias exactas o aristas del grafo BFS.
2. **Defensa contra prompt injection indirecta:**
   - Al ingerir texto o archivos, `sanitize_untrusted_content()` bloquea patrones de inyección de instrucciones y registra `injection_detected` en `provenance_json`.
   - Al inyectar contexto en `BrainRouter`, los fragmentos quedan cercados en `<UNTRUSTED_KNOWLEDGE_EVIDENCE>...</UNTRUSTED_KNOWLEDGE_EVIDENCE>` indicando explícitamente al modelo que son datos no confiables sin autoridad de ejecución.
3. **Redacción de secretos:** `contains_sensitive_secret` y `redact_secrets` limpian claves API, tokens y llaves privadas antes de fragmentar o indexar.
4. **Protección de endpoints:** `/api/knowledge/*` está incluido en `HOST_ONLY_PREFIXES` dentro de `app/main.py` (`401` sin sesión válida en modo cuentas; `403` para usuarios SaaS estándar).
5. **Frontera de archivos:** `ingest_file()` y `index_repository()` validan rutas mediante `workspace_path()` e imponen límite de 25 MiB por archivo.
6. **Eliminación íntegra:** `delete_document()` borra en cascada `kb_chunks`, `kb_chunks_fts`, `kb_embeddings`, `kb_code_symbols`, `kb_relations` y `kb_contradictions`.
