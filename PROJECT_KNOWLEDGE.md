# Conocimiento de Proyectos e Inteligencia sobre Código — LISETH 7.0

## Indexación Estructural Incremental (`ProjectKnowledgeEngine`)

- Escanea carpetas autorizadas (validando frontera `workspace_path`) ignorando `.git`, `.venv`, `venv`, `node_modules`, `__pycache__`, `dist`, `build`, `scratch`.
- **Incremental por hash SHA-256:** omite archivos sin cambios (`skipped_unchanged`), reemplaza versiones modificadas (`supersedes_doc_id` + `is_current=0` en la versión anterior) y purga en cascada los archivos eliminados del disco.
- **Análisis sintáctico real (`kb_code_symbols`):**
  - Python (`ast`): archivos, clases, funciones, funciones `test_*`, endpoints FastAPI/APIRouter e imports (`DEPENDE_DE` con `verification_status="verified"` y evidencia `archivo:línea`).
  - JavaScript / TypeScript: declaraciones `function` y `class` (regex acotada; sin ejecutar código).
- **Consulta de impacto:** `GET /api/knowledge/projects/{project_id}/symbols?q=...` localiza símbolos, ubicaciones y líneas exactas.
