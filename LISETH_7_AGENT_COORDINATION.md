# Coordinación de Agentes — LISETH 7.0 (`LISETH_7_AGENT_COORDINATION.md`)

**Fecha:** 2026-12-22  
Mantiene el protocolo de separación establecido en `AGENT_COORDINATION.md` y `LISETH_NETWORK_AGENT_COORDINATION.md` (sin canal directo entre Codex y Antigraviti).

| Agente | Rama sugerida | Propiedad exclusiva | Estado |
| --- | --- | --- | --- |
| **Codex** | `codex/knowledge-audit-l5` | Auditoría cruzada, `app/ops/*`, empaquetado Windows, ensayo 24h aislado (`PID 8892`) y validación en segundo equipo físico. | Pendiente de revisión |
| **Antigraviti** | `antigravity/liseth-7-knowledge` | Nuevo paquete `app/knowledge/*`, router `app/routers/knowledge_router.py`, enlace mínimo en `app/main.py` y `app/services/brain_router.py`, pestaña `Conocimiento` en `index.html` (sincronizada con `tools/sync_jarvis_html.py`), `test/test_knowledge_engine.py`, `tools/verify_local.py`, y los 14 documentos de LISETH 7.0. | Activa |

## Contratos y Reglas

1. **No tocar** `app/ops/*`, `reports/estabilidad-86400s-liseth5-20261222.json`, `scratch/l5-estabilidad-20261222`, ni credenciales.
2. **Módulos aislados:** todo el almacenamiento de conocimiento vive en `data/knowledge.sqlite3` (SQLite WAL + FTS5).
3. **Verificación previa a fusión:** `tools/quality_gate.py` (`0` avisos Pyflakes en `app`), `pytest test/test_knowledge_engine.py -v`, y `tools/verify_local.py`.
