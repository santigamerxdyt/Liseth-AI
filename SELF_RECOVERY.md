# Liseth Self-Recovery Engine

Activa supervisión en segundo plano y, si lo deseas, recuperación en Permisos. El monitor se ejecuta dentro del proceso de Liseth. Examina señales de tareas, consumo, almacenamiento y trabajadores aproximadamente cada minuto. Realiza mantenimiento cada hora. Los intentos se limitan por componente y usan espera creciente. Los fallos se registran con su resultado.

| Nivel | Actuación |
| --- | --- |
| 1 | Reintentar la consulta de conexión y comprobar el resultado. |
| 2 | Renovar la conexión de base cuando el archivo es legible. |
| 3 | Recuperar el trabajador local cuando es seguro y comprobar una operación mínima. |
| 4 | Al iniciar el agente, revisar tareas interrumpidas. Solo trabajos reconocidos como seguros, con intentos restantes y sin aprobación pendiente pueden reintentarse. |
| 5 | Solicitar revisión ante falta de recursos, datos ilegibles, operaciones sensibles o fallos reiterados. |

Si se detiene el proceso completo, abre LISETH.bat y consulta Diagnóstico. El monitor interno deja de ejecutarse al cerrarse el proceso. No hay reinicios automáticos de Windows, servicios externos ni repetición automática de envíos o cobros. Verifica el efecto real de una tarea interrumpida antes de autorizar su repetición.
