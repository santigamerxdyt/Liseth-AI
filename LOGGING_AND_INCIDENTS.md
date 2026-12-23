# Incidencias y registros

En Diagnóstico abre Incidencias. La CLI permite filtrar por componente y gravedad, por ejemplo `incidents --component core --severity HIGH`. Se usan CRITICAL, HIGH, MEDIUM, LOW e INFORMATIONAL.

El registro operativo data/ops/incidents.sqlite3 es independiente de la base principal. Mantiene identificador, momentos de aparición, componente, tipo, gravedad, contador, contexto acotado, causa probable, acción, resultado y estado. El catálogo usa códigos y descripciones controladas. Agrupa recurrencias próximas, conserva el nivel más alto y rota el historial al alcanzar 512 filas. La aplicación puede seguir fallando si se agota el disco o no se puede escribir en la carpeta.

Identifica el primer suceso y revisa las recurrencias. Comprueba el resultado de la recuperación antes de repetir tareas. Guarda el informe de diagnóstico con acceso restringido. Los registros técnicos heredados y la consola pueden contener texto libre. No los adjuntes sin revisión. El historial de cambios de versión reside en .liseth-updates.
