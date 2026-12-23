# Ingestión de Conocimiento — LISETH 7.0 (`app/knowledge/ingestion.py`)

## Formatos Soportados

- **Documentos con estructura:** PDF (texto por página vía `pypdf`, fallback OCR vía `document_tools.extract_local`), DOCX (secciones por `Heading` y tablas), XLSX (por hoja, límite 300 filas por hoja), PPTX (por diapositiva), HTML (elimina `<script>`, `<style>`, `<noscript>`), Markdown (por encabezados `#`).
- **Estructurados y texto:** TXT, RST, LOG, CSV, TSV, JSON, YAML/YML, XML.
- **Código fuente:** `.py`, `.js`, `.ts`, `.jsx`, `.tsx`, `.css`, `.sql`, `.java`, `.c`, `.cpp`.
- **OCR / Office legado:** PNG, JPG, JPEG, BMP, TIFF, WEBP, DOC, XLS, PPT (delegados a `app/services/document_tools.py`).

## Pipeline de 12 Etapas

1. Identificación y extensión permitida (`SUPPORTED_EXTENSIONS`).
2. Validación de tamaño (máx. 25 MiB) y frontera `workspace_path` (salvo `validate_workspace=False` en pruebas aisladas).
3. Comprobación de permisos (`owner_id`, `workspace_id`, `project_id`, `is_shared`, `allowed_users`).
4. Extracción por adaptador de formato.
5. Redacción de secretos (`redact_secrets`) y neutralización de directivas maliciosas (`sanitize_untrusted_content`).
6. Clasificación (`source_type`, `fmt`, `is_code`).
7. Fragmentación solapada (`CHUNK_TARGET_CHARS=900`, `CHUNK_OVERLAP_CHARS=140`) preservando `page` y `section`.
8. Deduplicación por SHA-256 del contenido sanitizado (`deduplicated: True` si ya existe).
9. Extracción de relaciones con evidencia literal hacia `kb_relations`.
10. Indexación transaccional en `kb_chunks`, `kb_chunks_fts` (BM25) y `kb_embeddings` (`float32`).
11. Registro de metadatos de procedencia (`provenance_json`; si un metadato no existe se guarda `"unknown"`).
12. Eliminación en cascada (`delete_document`) sobre fragmentos, FTS5, embeddings, símbolos, relaciones y contradicciones.
