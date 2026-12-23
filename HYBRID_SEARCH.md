# Búsqueda Híbrida Avanzada — LISETH 7.0 (`app/knowledge/search.py`)

## Estrategias Combinadas (`mode`)

| Modo | Mecanismo | Uso ideal |
| --- | --- | --- |
| `bm25` | SQLite FTS5 `bm25(kb_chunks_fts)` con `unicode61 remove_diacritics 2` | Términos exactos y palabras clave léxicas. |
| `vector` | Similitud coseno `numpy` sobre `local-hash-ngram-v2-1024` (1024d, n-gramas 3–4) | Variaciones morfológicas en español/inglés (*"creacion cuenta errores"* ↔ *"crear cuentas"*). |
| `exact` | Coincidencia literal e impulso fuerte para IDs técnicos (`AUTH_ERROR_401`, `SYS-12`) | Códigos de error, constantes y símbolos exactos. |
| `hybrid` | **Reciprocal Rank Fusion (`RRF k=60`)** sobre `bm25` + `vector` + `1.35 * exact`, con boost `1.08x` a documentos vigentes (`is_current=1`) | Modo predeterminado de producción. |

## Filtros y Abstención Honesta

- Filtros obligatorios evaluados **antes del ranking**: `user_id` (ACL), `kb_id`, `project_id`, `workspace_id`, `fmt`, `include_superseded`.
- Umbrales calibrados de evidencia suficiente (`sufficient_evidence`):
  - `vector`: `top_score >= 0.10`.
  - `bm25`: `top_score > 0.0`.
  - `exact`: `top_score >= 1.0`.
  - `hybrid`: coincidencia BM25 (`> 0`), exacta (`> 0`) o vectorial (`>= 0.12`).
- Si no supera el umbral, LISETH declara explícitamente evidencia insuficiente en lugar de inventar respuestas.
