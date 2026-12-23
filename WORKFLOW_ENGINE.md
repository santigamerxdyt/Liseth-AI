# Flujos de proyectos

Elige un proyecto activo y guarda los cambios. Marca operaciones y selecciona una condición. **Simular** registra un plan sin leer la carpeta. **Preparar para aprobar** crea una solicitud pendiente. Verifica las operaciones, los permisos y la revisión, después aprueba o cancela. Cada cambio se registra con identificador y hora UTC. Una aprobación cerrada no puede repetirse.

En la ruta `/api/suite/work/projects/{nombre}` envía `POST /runs` con una especificación como esta

```json
{"revision":1,"steps":["scan","review","report"],"condition":"changed","simulate":false,"approval":true,"delaySeconds":0}
```

`POST /runs/{id}/approve` ejecuta y `POST /runs/{id}/cancel` cancela solicitudes pendientes. Los retrasos de hasta 86400 segundos fijan la primera hora de aprobación manual. Para ejecución inmediata de estas operaciones locales se admiten `approval=false` y `simulate=false` sin demora. No hay tareas invisibles en espera. Un plan siempre valida versión, proyecto y estado antes de ejecutar.

Solo se admite una instancia de cada operación. `scan` va primero y habilita `changed` para cambios o eliminaciones e `issues` para errores o TODO. Si falla la condición, el índice se conserva y los siguientes pasos se omiten. Si falla un paso controlado se revierte el índice con un punto de restauración SQL y se registra el tipo de error. No hay cambios sobre los archivos fuente. El flujo está acotado y la cancelación solo opera antes del inicio. Las pruebas cubren simulación, cambio, dependencias, cancelación, límites temporales, revisión obsoleta y segunda aprobación.
