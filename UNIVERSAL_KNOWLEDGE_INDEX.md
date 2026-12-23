# Índice Universal de Conocimiento — LISETH 7.0 (`app/knowledge/store.py`)

## Estructura (`data/knowledge.sqlite3`)

- `kb_bases`: bases de conocimiento con `owner_id`, `workspace_id`, `project_id`, `is_shared`, `allowed_users_json`, `embedding_model` y `embedding_dim`.
- `kb_documents`: metadatos obligatorios, `version`, `content_hash`, `is_current`, `superseded_by`, `deleted`, `modified_at`, `provenance_json`.
- `kb_chunks`: fragmentos con `page`, `section`, `token_estimate`, `is_code`, `symbol_name`.
- `kb_chunks_fts`: tabla virtual **SQLite FTS5** (`tokenize='unicode61 remove_diacritics 2'`) para recuperación BM25 insensible a tildes.
- `kb_embeddings`: vectores `float32` L2-normalizados con columna `model` para reprocesar solo fragmentos obsoletos (`reindex_stale_embeddings`).
- `kb_entities`, `kb_relations`, `kb_code_symbols`, `kb_memories`, `kb_contradictions`, `kb_query_log`, `kb_eval_runs`.

## Indexación Incremental y Bajas

- Un archivo idéntico (mismo `content_hash` dentro de `kb_id`/`owner_id`) se omite en ingestión (`deduplicated: True`).
- Al reindexar un repositorio (`ProjectKnowledgeEngine.index_repository`), solo se procesan archivos cuyo SHA-256 cambió (`skipped_unchanged`); la versión anterior pasa a `is_current=0` y los archivos eliminados del disco se purgan en cascada (`deleted=1`, borrando sus entradas de FTS5, vectores, símbolos y aristas).
- **Proveedor de embeddings actual:** `local-hash-ngram-v2-1024` (1024 dimensiones, `numpy` BLAKE2b feature-hashing con unigramas, bigramas y n-gramas de caracteres 3–4). Es determinista, 100 % local y coste `\$0` (el salto de 256d a 1024d redujo el ruido de colisión coseno en consultas no relacionadas de `0.144` a `0.023`). La interfaz `EmbeddingProvider` permite sustituirlo por un modelo neuronal local o API sin cambiar el índice. *No es un modelo transformer neuronal.*
