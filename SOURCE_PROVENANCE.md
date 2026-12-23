# Procedencia y Evidencias — LISETH 7.0 (`KnowledgeStore` + `GraphRAGEngine`)

Cada documento y fragmento conserva:
- `doc_id`, `name`, `fmt`, `owner_id`, `workspace_id`, `project_id`.
- `source_type`, `source_uri` (`"unknown"` si no existe), `modified_at` (`"unknown"` si se desconoce), `ingested_at`.
- `version`, `is_current`, `superseded_by`, `content_hash` (SHA-256).
- `page` (PDF y diapositivas PPTX), `section` (encabezados MD/DOCX, hojas XLSX, título HTML).
- `provenance_json`: banderas `untrusted_content`, `injection_detected`, `injection_patterns`, `secrets_redacted`, `embedder_model`.

## Respuestas Fundamentadas y Contradicciones

- `ContradictionDetector.scan()` detecta afirmaciones divergentes de tipo `sujeto: valor` entre documentos vigentes y las persiste en `kb_contradictions`.
- Cuando no se supera el umbral de evidencia suficiente, tanto `HybridSearchEngine` como `ResearchEngine` devuelven `sufficient_evidence: false` y `references: []`, evitando fabricar citas o números de página.
