# Ciclo de Vida de la Memoria — LISETH 7.0 (`MemoryLifecycleManager`)

## 7 Niveles de Memoria (`kb_memories`)

| Nivel (`tier`) | Propósito | Persistencia |
| --- | --- | --- |
| `working` | Estado efímero de la tarea en curso | Recomendado con `ttl_seconds` |
| `episodic` | Actividades y resultados concretos pasados | Histórica |
| `semantic` | Conceptos y hechos verificados | Vigente hasta sustitución |
| `procedural` | Procedimientos que demostraron funcionar | Vigente |
| `project` | Decisiones, hitos y problemas por `project_id` | Aislada por proyecto |
| `preference` | Preferencias explícitamente autorizadas | Vigente |
| `temporal` | Hechos que cambian con el tiempo (`subject_key`) | Sustitución encadenada |

## Vigencia, Sustitución y Privacidad

- Cuando se registra un nuevo recuerdo con el mismo `(owner_id, project_id, subject_key)`, el registro previo pasa automáticamente a `status='superseded'` y el nuevo guarda `supersedes_id`, conservando la trazabilidad histórica sin contaminar `recall()` actual (`include_history=False` por defecto).
- Los recuerdos con `expires_at <= now` se marcan como `expired` al consultar.
- Antes de persistir, `redact_secrets` de `app/services/memory_service.py` elimina claves API, tokens y llaves privadas.
- No se ingiere automáticamente cada turno conversacional como memoria permanente.
