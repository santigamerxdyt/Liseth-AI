# Estabilidad de Liseth 5.0.0 beta en Windows

El [primer ensayo](estabilidad-86400s-liseth5-20261220.json) se cerró el 22 de diciembre de 2026 a las 21:11 UTC−5. Quedó interrumpido. Hubo 78 muestras, 392 solicitudes, 78 respuestas de chat y ocho comprobaciones de SQLite, de inventario y de copias. Ninguna muestra falló. Se observaron tres pausas de 1 099, 14 405 y 162 236 segundos. El registro no permite determinar la causa. El apagado ordenado quedó confirmado.

El [segundo ensayo](estabilidad-86400s-liseth5-20261222.json) parte de una instalación nueva del mismo paquete. El informe se actualiza automáticamente en la carpeta de trabajo principal. La aprobación exige un ciclo continuo completo.

| Dato | Valor |
| --- | --- |
| Inicio del primer ensayo | 20 de diciembre de 2026, 18:35:01 UTC−5 |
| Inicio del segundo ensayo | 22 de diciembre de 2026, 21:17:06 UTC−5 |
| Primer fin previsto | 23 de diciembre de 2026, 21:17:06 UTC−5, sujeto a continuidad y cierre |
| Plazo del segundo ensayo | 24 horas desde el inicio del último tramo continuo. El informe muestra la hora UTC prevista en expectedEndUtc. |
| Candidata | Liseth-5.0.0-beta-Windows-x64.zip |
| SHA-256 | `439395b7e4af0f1587226e8cc49ee9a11136b4539ae25850a62b8a0a11a2cf2a` |
| Segunda instalación de prueba | scratch/l5-estabilidad-20261222/installed |
| Entorno | Windows 11 x64, Python 3.14, prioridad por debajo de la normal |
| Configuración | Perfil sin conexión, motor básico, voz desactivada, un hilo de cálculo y copias programadas |

## Qué está en ejecución

Se contrastaron el ZIP y su índice con los de la [aceptación inicial](liseth5-acceptance-20261220.json). Se instaló una copia nueva en un entorno virtual independiente. El proceso utiliza el servidor gestionado de Liseth con un puerto libre de bucle local. Solo emplea una conversación sintética. No abre una ventana, no usa el micrófono, no ejecuta herramientas del propietario y no llama a servicios de IA externos.

Cada minuto se comprueban identidad y versión, permisos, diagnóstico del servidor, lectura del historial y una respuesta de chat. Hay dos solicitudes adicionales para comprobar que el historial está vacío e insertar el dato ficticio de control. Al inicio, aproximadamente cada quince minutos y al final se revisan la integridad SQLite, la tabla de tareas, el inventario y la copia disponible. Las copias programadas se rigen por la fecha UTC, que cambia durante la prueba.

Se registran latencia, memoria residente, CPU del proceso, hilos, identificadores de recursos, fallos e interrupciones. El máximo inicial de CPU puede superar el 100 % porque se mide respecto a un núcleo. El monitor no cambia la suspensión ni el plan de energía de Windows.

## Cómo se determina el resultado

El monitor cierra su propia instancia y guarda el estado. La lectura puede hacerse en la raíz del proyecto con `py -3.14 -I -B tools\soak_status.py --installed-24h`. No inicia ni detiene servicios.

Para exigir una prueba concluida de 24 horas y comprobar que pertenece al archivo que se va a distribuir, ejecuta desde la raíz del proyecto la comprobación opcional.

```powershell
py -3.14 -I -B tools\soak_status.py --require-pass "dist\Liseth-5.0.0-beta-Windows-x64.zip"
```

El código de salida 0 exige un informe aprobado y la misma huella SHA-256. El código 1 indica que falta el informe. El código 2 indica que la evidencia o la identidad del paquete es insuficiente, incluso si la prueba aún sigue activa. Este control no firma ni publica el ZIP.

- Un informe activo sin actualización durante más de tres minutos requiere revisión. Un salto entre muestras superior a dos minutos se registra como interrupción. El tiempo de suspensión no demuestra disponibilidad continua.
- Desde el segundo ensayo, el monitor conserva cada tramo incompleto en priorWindows, comprueba el historial anterior y vuelve a contar 24 horas desde cero sin reiniciar el servicio. Se permiten hasta seis tramos interrumpidos dentro de un horizonte de siete días. Si ya había fallos o no cabe otro tramo, se conserva el resultado fallido o interrumpido. Los contadores del tramo nuevo excluyen los intervalos anteriores.
- Los errores de solicitud, chat, integridad o cierre impiden aprobar. El lector también contrasta duración continua, muestras, solicitudes, conversaciones, copias, huellas e inventario. La indicación de evidencia incompleta exige revisar el informe.
- El [ensayo breve de cierre](estabilidad-12s-liseth5-cierre5.json) utilizó otra instalación. Terminó con siete muestras, 37 solicitudes, dos verificaciones de respaldo y cierre ordenado. Sus doce segundos no se suman a las 24 horas.
- Para futuros ensayos, tools/start_installed_soak.py prepara otra carpeta con nombre único, verifica el ZIP de esta versión y ejecuta el monitor hasta el final. El inicio de un nuevo ensayo no reanuda uno interrumpido.

## Correcciones evaluadas por separado

La prueba larga conserva el paquete de origen. Las siguientes correcciones pertenecen al código posterior y se contrastan con [un ensayo independiente](liseth5-maintenance-20261220.json).

1. El lector de informes reconoce las comprobaciones HTTP de la versión instalada y mantiene la lectura de los ensayos anteriores.
2. La configuración valida el perfil y las rutas antes de consultar proveedores. Ante un error al guardar los ajustes o el canal, intenta recuperar los archivos anteriores de preferencias, canal y almacén cifrado. Esto cubre excepciones de escritura y no garantiza atomicidad conjunta ante pérdida de energía.
3. El respaldo programado recupera el estado de programación si el marcador se dañó. Si falla la integridad de la cadena al crear la próxima copia, conserva los archivos dañados, genera una copia completa nueva y registra la incidencia. Las incrementales manuales siguen rechazando una cadena corrupta.
4. El diagnóstico del motor básico ejecuta una consulta sintética local. Si se elige Qwen, comprueba la presencia del servidor y del modelo. El diagnóstico de archivos no acredita inferencia de Qwen.

Las comprobaciones posteriores a los cambios pasaron en 83 casos de Python con advertencias estrictas, un caso adicional de enlaces de Windows y 23 pruebas de Node. Tras actualizar el monitor el 22 de diciembre, pasaron 12 casos incluidos los de reanudación acotada. Hay solapamiento entre esas ejecuciones.

## Segunda revisión del 22 de diciembre

Pasaron 101 pruebas seleccionadas de Python con advertencias estrictas, una prueba adicional de enlaces de Windows y 23 pruebas de Node. La instalación temporal superó el arranque, el reinicio, la restauración de historial, tareas y memoria, la actualización de ensayo, la reversión y la retirada con conservación de datos. La comprobación de mantenimiento revisó 125 archivos sin detectar ausencias ni incompatibilidades.

El ensayo prolongado sigue asociado al ZIP original. El [resultado de continuidad](liseth5-continuidad-20261222.json) identifica una compilación temporal distinta, sin distribución. Se verificaron por separado los cambios siguientes.

- El panel comprueba de nuevo la identidad al consultar el estado y conserva la identidad validada al pedir el apagado. Si otra instancia sustituye a la anterior, el cierre se cancela o avisa del cambio. Si el navegador falla, el servicio sigue atendiendo solicitudes de cierre. Si no puede registrar su identidad al arrancar, el servidor inicia el apagado.
- Durante la revisión del respaldo diario se comprueba la presencia y tamaño de sus bloques. Si se detectan modificaciones posteriores a la publicación, se vuelven a validar los datos protegidos. Una copia inválida se conserva y se intenta crear otra completa. La revisión ligera no sustituye la verificación integral antes de restaurar.
- El lector de estabilidad muestra la duración del tramo continuo. Para aprobar contrasta el comienzo, la fecha prevista de fin, la última medición, la fecha UTC de la copia, los contadores y el apagado. La ejecución interrumpida del 20 de diciembre queda excluida.

El alcance de este ensayo excluye hardware NFC, micrófono y altavoces físicos, proveedores remotos, pagos y el comportamiento en otro equipo. No hay certificados de distribución ni claves de publicación creadas por la prueba.
