# Monitoreo de Red — LISETH Network Monitor

## Telemetría Real (`GET /api/network/monitor` y Pestaña `Red 2.0`)

- **Nodo local:** `node_id`, huella Ed25519, rol/modo, versión de protocolo, CPU libre, RAM libre/total, disco libre y detección honesta de GPU (`resources`).
- **Estado de nodos:** conteo real de `online`, `offline` (por expiración de `heartbeat_stale_seconds`), `paused` y `revoked`.
- **Sincronización:** ítems totales, cola offline pendiente (`pending_outbox`) y conflictos abiertos (`open_conflicts`).
- **Agentes y transferencias:** tareas activas/completadas/fallidas/canceladas y transferencias verificadas/interrumpidas.
- **Correlación extremo a extremo:** cada solicitud firmada transporta `X-Liseth-Correlation-Id`, registrado tanto en el emisor como en el receptor dentro de `net_audit_events` (`GET /api/network/audit?correlation_id=...`) sin almacenar claves privadas ni contenido sensible.
