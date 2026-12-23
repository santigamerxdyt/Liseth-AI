# Coordinación de Agentes — LISETH Intelligence Network (Fase 19)

Este documento coordina las responsabilidades entre **Codex** y **Antigraviti** para evitar colisiones sobre el repositorio `MI LISETH`, dado que no existe canal directo de mensajería ni sincronización automática entre ambos agentes.

## 1. Estado Base Verificado (2026-12-22)

- Último commit observado en `main`: `64058c1`, con cambios locales extensos de LISETH 5.0 (beta) y prueba de estabilidad 24h activa (`reports/estabilidad-86400s-liseth5-20261222.json`, PID `8892`).
- Restricción preservada: **no modificar** `app/ops/*`, `reports/estabilidad-86400s-liseth5-20261222.json`, `scratch/l5-estabilidad-20261222`, ni credenciales (`.env`, `config/api_keys.json`, `tokens/`).
- Restricción de entorno Windows sandbox: comandos `git branch` / `git worktree` pueden fallar si `.git/*.lock` está bloqueado; cuando se trabaje fuera del sandbox, usar ramas y worktrees separados.

## 2. Asignación de Propiedad de Archivos

| Agente | Rama sugerida | Responsabilidad y rutas reservadas | Estado |
| --- | --- | --- | --- |
| **Codex** | `codex/network-core-audit` | Revisión de arquitectura, integración final, seguridad de `app/ops/*`, instalador Windows, validación en equipo secundario y aceptación prolongada. | Pendiente de revisión cruzada |
| **Antigraviti** | `antigravity/intelligence-network` | Nuevo paquete `app/network/*`, router `app/routers/network_router.py`, enlace mínimo en `app/main.py`, pestaña `Red 2.0` en `index.html` (sincronizada con `tools/sync_jarvis_html.py`), `tools/install_node.py`, suite `test/test_intelligence_network.py` y documentación de red (`LISETH_NETWORK_AUDIT.md`, 12 guías técnicas). | Implementación activa |

## 3. Reglas de Integración sin Colisiones

1. No editar simultáneamente los mismos archivos. Los cambios de red viven aislados en `app/network/` y `data/network.sqlite3`.
2. Las modificaciones en archivos compartidos (`app/main.py`, `index.html` y copias sincronizadas, `tools/verify_local.py`) son mínimas y localizadas.
3. Antes de fusionar cambios a `main`, ejecutar:
   - `.\.venv\Scripts\python.exe tools\quality_gate.py` (0 avisos Pyflakes en `app`, paridad HTML, `pip check`, `node --test test/suite.js`).
   - `.\.venv\Scripts\python.exe -m pytest test\test_intelligence_network.py -v`.
   - `.\.venv\Scripts\python.exe tools\verify_local.py`.
4. Confirmación pendiente: sin canal directo con Codex; revisar `NETWORK_TEST_REPORT.md` y `git diff` antes de publicar o desplegar.
