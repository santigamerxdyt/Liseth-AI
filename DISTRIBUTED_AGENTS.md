# Ejecución Distribuida de Agentes — LISETH

## Principios

1. **Herramientas tipadas exclusivamente:** no existe endpoint de terminal remota arbitraria. Las únicas operaciones remotas admitidas (`TYPED_REMOTE_ACTIONS` en `app/network/distributed.py`) son: `echo_verify`, `ping_capabilities`, `diagnostics_snapshot`, `analyze_code_stats`, `memory_search_shared` y `project_summary`.
2. **Validación local en destino:** `execute_typed_local` re-comprueba permisos, espacio de trabajo, proyecto, estado de revocación, cancelación previa, profundidad máxima (`MAX_DELEGATION_DEPTH = 3`) y ciclos en `delegation_chain`.
3. **Preferencia por coste local:** `ResourceManager.select_best_node` evita enviar tareas ligeras (`local_cost_ms <= 20`) por red cuando el coste supera el beneficio, salvo selección explícita de `target_node_id`.
4. **Criterios de planificación remota:** frescura real de heartbeat (`heartbeat_stale_seconds`), capacidad anunciada, espacio/proyecto autorizado, presupuesto diario disponible, CPU/RAM libres y latencia medida.
5. **Idempotencia, cancelación y trazabilidad:** cada tarea posee `task_id`, `idempotency_key` (evita doble ejecución), `correlation_id` compartido en auditoría de ambos nodos y cancelación propagada (`POST /peer/tasks/cancel`).
