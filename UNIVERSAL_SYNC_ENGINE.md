# LISETH Universal Sync Engine

## Diseño Incremental y Selectivo

- Cada mutación local en `net_sync_items` incrementa `version` y registra una entrada en `net_sync_changelog` con cursor secuencial `seq`.
- Los pares consultan únicamente cambios posteriores a su `last_pulled_seq` (`net_sync_cursors`), filtrados por permisos (`MEMORY_PERSONAL`, `MEMORY_SHARED`), `allowed_workspaces`, `allowed_projects`, `default_sync_scopes` y exclusión total de `scope="device_local"`.
- Antes de replicar o escribir cualquier carga, `_sanitize_payload` aplica `contains_sensitive_secret` y `redact_secrets` de `app.services.memory_service` para impedir la fuga de claves API o tokens.

## Políticas de Conflicto por Entidad

| Entidad | Política | Comportamiento ante divergencia concurrente |
| --- | --- | --- |
| `preference` | `merge_dict` | Fusiona claves distintas; si la misma clave difiere, conserva ambas como conflicto. |
| `memory` | `keep_both_or_conflict` | Nunca sobrescribe silenciosamente memorias divergentes. |
| `conversation` | `merge_by_id` | Combina listas `messages` por `id` sin duplicar. |
| `task` | `monotonic_state` | Una tarea `completed` o `cancelled` nunca vuelve a `pending`. |
| `skill_meta` | `version_monotonic` | Acepta versión estrictamente superior; en empate divergente crea conflicto. |
| `config`, `permission` | `hub_authoritative` | Un nodo secundario **no** puede sobrescribir permisos ni configuración global del hub. |
| `project`, `goal`, `document_meta`, `agent_meta` | `manual_conflict` | Conserva ambas versiones en `net_sync_conflicts` hasta resolución (`local`, `remote` o `merged`). |

## Modo Sin Conexión

Las mutaciones locales se persisten de forma idempotente en `net_sync_outbox`. Al restablecer conectividad, `sync_with_peer(node_id)` ejecuta: autenticación mutua → descarga incremental E2E → aplicación con políticas de conflicto → envío de cola pendiente → actualización del cursor y `last_sync_at`.
