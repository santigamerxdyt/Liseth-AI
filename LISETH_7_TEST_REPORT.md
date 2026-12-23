# Informe de Pruebas — LISETH 7.0 (`LISETH_7_TEST_REPORT.md`)

**Fecha:** 2026-12-22  
**Entorno:** Windows 11, Python 3.14.5 (`.venv`), SQLite `3.50.4` (FTS5 habilitado), `numpy 2.4.4`, `pypdf 7.3.1`, `python-docx 1.2.0`, `openpyxl 3.1.5`, `python-pptx 1.0.2`, `beautifulsoup4 4.14.3`, `pyyaml 6.0.3`, Node.js v24.15.0.

## 1. Resultados Ejecutados Tras la Última Edición (`local-hash-ngram-v2-1024`)

| Prueba / Verificación | Alcance real | Resultado | Estado |
| --- | --- | --- | --- |
| `pytest test/test_knowledge_engine.py -v` | Archivos reales PDF (pág.), DOCX, XLSX, PPTX, HTML (sin `<script>`), JSON, YAML, CSV; dedup SHA-256; eliminación en cascada (chunks/FTS5/embeddings); búsqueda exacta (`AUTH_ERROR_401`), vectorial morfológica, híbrida RRF y GraphRAG 2 saltos; degradación de relación sin evidencia; abstención honesta; memoria temporal encadenada (`supersedes_id`); contradicciones; defensa prompt-injection + redacción de secretos + `<UNTRUSTED_KNOWLEDGE_EVIDENCE>`; aislamiento multiusuario (Bob bloqueado de documento de Alice); indexación AST Python incremental + baja de archivo eliminado; `ResearchEngine`; `KnowledgeEvaluator` (`Recall@5=1.0`, `MRR=1.0`, `abstention=1.0`, `acl_leaks=0`); sync metadata hacia `IntelligenceNetwork`; auth `401`/`200` en `app.main.app`; paridad HTML HUD | **4 passed, 0 failed** (5.71s) | **APROBADA** |
| `tools/quality_gate.py` | Sintaxis AST (357 archivos Python), `pyflakes app` (**0 avisos**), `pip check`, `sync_jarvis_html.py --check`, ausencia de simulaciones NFC, integridad `package-lock.json`, `node --check server.js`, `node --test test/suite.js` (**23/23**) | Código `0` | **APROBADA** |
| `pytest test/test_3d_avatar_and_new_modules.py test/test_accessibility_and_ui.py -q` | Handlers `onclick` (incluyendo pestaña **Conocimiento**), accesibilidad y paridad byte a byte de HTML | **19 passed, 0 failed** (3.77s) | **APROBADA** |
| `tools/verify_local.py` (15 módulos aislados, `FREE_ACCESS=False`) | Incluye `test_autonomous_core`, `test_intelligence_network` y `test_knowledge_engine` | **122 passed, 0 failed** (133.50s) | **APROBADA** |
| Benchmark 50 documentos (`bench_knowledge.py`) | Ingestión `3122.18 ms` (`62.44 ms/doc`), SQLite `504.0 KiB`, RSS `+1.25 MiB`, GraphRAG `28.65 ms` (40 aristas), `hybrid MRR=1.0`, `abstention_accuracy=1.0`, `acl_leaks=0`, `5.35 ms/consulta` | Completado | **APROBADA** |
| Sonda HTTP en vivo (`run.py --no-browser --port 18771`) | `GET /health`, `/api/knowledge/status` (`embedder=local-hash-ngram-v2-1024`, `docs=0`, `storage_mib=0.164`), `/bases`, `/documents`, `/graph`, `/contradictions`, `/memories`, `POST /search` (`sufficient=False`, `4.66 ms`) | `200 OK` | **APROBADA** |

## 2. Hallazgos Corregidos Durante las Pruebas

1. **Ruido coseno en `256d`:** con 50 documentos, `local-hash-ngram-v1` (256d) producía colisiones de hash (`0.1438` en una consulta ajena), dejando `abstention_accuracy=0.0`. Al subir a `local-hash-ngram-v2-1024` (`1024d`) y recalibrar umbrales (`0.10` vector / `0.12` hybrid), el ruido bajó a `0.0231` y la abstención alcanzó **`1.0`**.
2. **Fuga de referencias en `ResearchEngine`:** cuando `sufficient_evidence=False`, `investigate()` aún devolvía fragmentos de baja señal en `references`; corregido para devolver `references=[]`.
3. **Import sin usar en `app/knowledge/search.py`:** eliminado `import json` detectado por Pyflakes (`0` avisos).

## 3. Pruebas No Ejecutadas / Pendientes / Limitaciones

| Área | Motivo honesto | Estado |
| --- | --- | --- |
| Embeddings neuronales densos (ej. `bge-m3`, `sentence-transformers` / `onnxruntime` / Gemini Embeddings) | No instalados en el entorno; se usa feature-hashing `1024d` en `numpy` (`\$0`, determinista, captura morfología pero **no** sinonimia profunda entre palabras totalmente distintas sin raíz compartida). | **IMPLEMENTADA CON LIMITACIONES** |
| Investigación web en vivo dentro de `ResearchEngine` | `ResearchEngine` consulta únicamente fuentes internas indexadas; no incluye scraping web autónomo ni APIs de pago. | **NO IMPLEMENTADA** |
| `tools/verify_local.py --extended` (610+ casos) | No se ejecutó la suite extendida completa en esta pasada (sí las 15 suites críticas de `verify_local.py` y `quality_gate.py`). | **NO EJECUTADA** |
| Ensayo 24h aislado (`reports/estabilidad-86400s-liseth5-20261222.json`, PID `8892`) | Sigue corriendo sin intervención (`samples=46`, `failedSamples=0` al leer); no incluye `app/knowledge/`. | **EN CURSO (AISLADO)** |
