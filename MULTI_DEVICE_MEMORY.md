# Memoria Multidispositivo — LISETH Shared Intelligence Memory

## Separación de Ámbitos

| Ámbito (`scope`) | Se replica por red | Permiso exigido | Regla de privacidad |
| --- | --- | --- | --- |
| `device_local` | **No** | Local | Jamás sale del dispositivo donde nació. |
| `owner_personal` | Sí (solo nodos autorizados) | `MEMORY_PERSONAL` | Oculto a otros usuarios en espacios compartidos. |
| `shared_workspace` | Sí | `MEMORY_SHARED` | Filtrado por `allowed_workspaces`. |
| `project` | Sí | `SYNC_READ`/`SYNC_WRITE` | Filtrado por `allowed_projects`. |
| `agent` / `experience` | Sí (verificado) | `SYNC_READ` | Distingue experiencia confirmada de hipótesis local. |

- Toda carga pasa por `_sanitize_payload` usando `contains_sensitive_secret` y `redact_secrets` de `app/services/memory_service.py`: claves API, JWT o bloques privados se reemplazan por `[REDACTED_SECRET]` antes de almacenarse o replicarse.
- El historial de conversación privada y la memoria personal nunca se mezclan con otros miembros de un espacio de trabajo colaborativo (`WorkspaceManager.resume_context`).
