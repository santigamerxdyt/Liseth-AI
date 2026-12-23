# Gobernanza de seguridad

|Recurso|Frontera aplicada|Verificación|
|---|---|---|
|Chat del equipo y estadísticas|Propietario o creador, historial separado por conversación y proyecto|test_meter_only_verified_calls, test_project_workflow|
|Solicitudes simultáneas|Solo se agrupan peticiones equivalentes identificadas y sin herramientas explícitas|test_concurrent_questions_keep_context|
|Agentes|Denegación antes de invocar herramientas fuera del contrato|Evaluación de contratos y permisos|
|Archivos|Raíz autorizada, rutas individuales resueltas, exclusiones, límites, solo lectura|test_project_contracts, test_project_workflow|
|Manifiestos|Operaciones fijas, sin ejecutables ni descargas|test_project_contracts|
|Aprobación|Revisión, estado, plazo y versión del plan y cancelación antes de iniciar|test_project_workflow|
|Datos comerciales|Credenciales de cuenta y validación por servidor. Sin herramientas de escritorio|test_meter_only_verified_calls|
|Informes|Lectura local por clave de proyecto y contadores transaccionales|test_project_key_scope|
|Recuperación|Destino nuevo, integridad, cancelación de aprobaciones y retirada de claves|test_project_recovery|

El modo local gratuito confía en los procesos que pueden acceder al servidor por loopback. En un escritorio compartido activa autenticación y separa perfiles del sistema. Los proyectos del propietario conservan datos en SQLite y el historial opcional en el navegador. Protege ambos con permisos y cifrado del dispositivo. Los filtros de texto no reconocen todos los secretos posibles. Evita introducir credenciales en conversaciones, nombres o documentos. Los proyectos pueden enviar notas y tareas al motor habilitado en el chat. Limita sus carpetas a directorios locales de confianza y sin escritores hostiles. No compartas la API a través de proxies.

Las acciones externas o destructivas siguen en los mecanismos de confirmación del anfitrión. Los flujos de proyectos solo escriben en su propia base. Para cambios del núcleo se requiere revisión de diferencias y pruebas en una rama de integración, con restauración preparada. No hubo comunicación directa con Antigraviti. Quedan pendientes una revisión de aislamiento entre procesos, pruebas multiusuario externas y una política de retención por volumen.
