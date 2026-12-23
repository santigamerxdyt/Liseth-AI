# Motor de Grafos de Conocimiento — LISETH 7.0 (`app/knowledge/search.py`)

## Esquema

- **14 tipos de entidad:** `project`, `file`, `document`, `user`, `concept`, `technology`, `model`, `agent`, `skill`, `task`, `decision`, `problem`, `solution`, `event`.
- **11 tipos de relación:** `PERTENECE_A`, `DEPENDE_DE`, `UTILIZA`, `MODIFICA`, `RESUELVE`, `CONTIENE`, `RELACIONADO_CON`, `REEMPLAZA_A`, `DERIVA_DE`, `CONTRADICE`, `GENERADO_POR`.
- **4 niveles de verificación:** `verified`, `probable`, `inferred`, `pending_review`.

## Prevención de Relaciones Falsas

- `add_relation()` exige `evidence` no vacía para permitir `verification_status="verified"`; en caso contrario degrada automáticamente a `pending_review`.
- La extracción automática desde texto (`extract_from_chunk`) utiliza patrones explícitos de verbo (*"utiliza"*, *"depende de"*, *"pertenece a"*, *"resuelve"*, *"reemplaza a"*, *"contradice"*) guardando el fragmento literal como evidencia y marcando el resultado como `probable` / `inferred` / `pending_review`, nunca como `verified` sin revisión o estructura AST.
- Los imports Python detectados por AST en `ProjectKnowledgeEngine` sí se registran como `verified` (`confidence=0.98`) con archivo y línea exacta.
- El usuario puede verificar o eliminar relaciones vía `PATCH/DELETE /api/knowledge/graph/relations/{rel_id}`.
