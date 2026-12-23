# Espacios de Trabajo y Continuidad — LISETH Universal Workspace

## Continuidad entre Dispositivos

1. Identificar el espacio (`workspace_id`) y verificar pertenencia (`check_access`) en `net_workspace_members` (roles: `owner`, `editor`, `viewer`, `device`).
2. Recuperar mediante `GET /api/network/workspaces/{id}/resume` los proyectos, objetivos, tareas, conversaciones seleccionadas, memorias autorizadas y bloqueos activos — ocultando `owner_personal` de terceros.
3. Impedir edición destructiva simultánea mediante bloqueos optimistas con TTL (`POST /api/network/workspaces/{id}/locks`), que rechazan (`409`) intentos concurrentes de otro nodo hasta expiración o liberación.
4. Garantizar idempotencia en tareas: las tareas en estado `completed`/`cancelled` no se re-ejecutan ni regresan a `pending`.
