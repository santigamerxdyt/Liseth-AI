# Informe técnico final de LISETH

19 de diciembre de 2026, hora del equipo · Windows 11 x64 · base de trabajo 64058c1, changelog 4.1.0 · correcciones locales sin publicación

**Qwen completó las tres conversaciones sintéticas tras la corrección.** Se reprodujo el `ValueError` con la transcripción del primer incidente. El modelo repitió texto hasta llegar al límite de 240 tokens. La semilla y el motivo exacto del incidente inicial no se conservaron. El [diagnóstico comparativo](reports/qwen-voz-diagnostico-20261219.json) distingue la observación original del fallo reproducido. En tres repeticiones de la secuencia problemática, el modelo corregido terminó la respuesta en 30 tokens.

La [prueba con un corte deliberado](reports/conversacion-google-20261219T193653Z-ddbbaf.json) confirmó que Qwen descartó el borrador y completó el primer turno sin volver a pedir audio a Google. En [otra conversación](reports/conversacion-google-20261219T193737Z-72e625.json) y [su repetición](reports/conversacion-google-20261219T193824Z-eb3e10.json), los seis turnos normales terminaron al primer intento. Los tres ensayos utilizaron entrada simulada, salida silenciada y Google sin Vosk, con seis interrupciones efectivas en total. [Procedimiento y controles de calidad](QUALITY_GATES.md#repetición-y-recuperación-de-qwen).

**Conversación sintética con Google sin Vosk aprobada dos veces tras el ajuste.** Liseth recibió tres consultas por ejecución. «Liseth, silencio» y «Basta ya» cortaron las dos primeras respuestas y la tercera se reprodujo completa. Google transcribió el audio, Qwen local respondió y Windows sintetizó la voz con salida silenciada. La entrada fue simulada. La [primera comprobación](reports/conversacion-google-20261219T191929Z-bd1563.json) y la [repetición](reports/conversacion-google-20261219T192305Z-f29daa.json) incluyen los tiempos por frase. Los [detalles técnicos](LISETH_TECHNICAL_IMPROVEMENTS.md#conversación-con-google-sin-vosk) documentan los dos intentos previos, el ajuste de las pausas y los límites del ensayo.

**Google sin Vosk verificado en línea.** En un entorno sin Vosk ni modelo local, Liseth bloqueó el intento sin consentimiento. Con permiso, Google reconoció «naranja planeta y ventana» en una frase sintética de 2,93 s. La solicitud por HTTPS tardó 1,159 s. El módulo AIFF permaneció sin cargar y las advertencias estaban configuradas como errores. [Registro de la prueba](reports/google-stt-sin-vosk-20261219.json) y [método de reproducción](QUALITY_GATES.md).

**Compatibilidad de la revisión `94703c4`.** Se corrigieron las advertencias detectadas por pytest. Las 650 pruebas Python se ejecutaron con las advertencias convertidas en errores. Se comprobaron por separado los paquetes de la instalación y los del Python compartido. La [prueba breve de API, cola y SQLite](reports/estabilidad-12s-compat-20261219.json) terminó sin fallos y sin volver a cargar el modelo. La medición de 24 horas sigue ligada a la copia anterior.

**Prueba de 24 horas en curso.** El [informe de la revisión del 19 de diciembre](reports/estabilidad-86400s-revision-20261219.json) se actualiza cada minuto en la instalación principal. La ejecución corresponde al código de `cccbecb` y empezó a las 09:20:57 UTC−5. El cierre previsto es el 20 de diciembre a la misma hora. La clasificación de resistencia sigue pendiente hasta el cierre. Las dos ejecuciones anteriores registraron intervalos sin muestras durante la suspensión del equipo.

**Seguimiento de Pyflakes.** La revisión `b308656` corrigió los [255 avisos en 105 archivos](LISETH_TECHNICAL_IMPROVEMENTS.md). La comprobación de la carpeta principal también se cerró con código 0. La medición de 24 horas conserva su copia de `cccbecb` y no incluye estas correcciones. A las 09:30:58 registraba 11 muestras, 44 consultas, 11 tareas de cola y un intervalo máximo de 60 segundos, sin fallos ni interrupciones.

## 1. Estado inicial

El núcleo de Python ya iniciaba y existían mejoras de voz, archivos y autonomía. El historial anterior de 13 módulos se revisó en [la auditoría previa](reports/AUDITORIA_LISETH.md). Las cuentas y los pagos SaaS están desactivados en modo libre. Edge no exponía por sí solo el sensor del PC.

## 2. Problemas encontrados

Había confirmaciones financieras sin evidencia, un UID privilegiado, campos NFC enviados con nombres que no aceptaba el servidor y una ruta que preparaba contraseñas como texto. La parada de emergencia procesaba como máximo 500 tareas y el supervisor podía dar por bueno un resultado sin pruebas.

## 3. Simulaciones encontradas

Se detectaron cobros locales, recibos de éxito tras un temporizador, tarjetas de ejemplo, desbloqueo por UID, un CUFE y una verificación visual de factura sin respuesta fiscal. También había mensajes de ejecución exitosa para acciones sin resultado. La clasificación detallada se encuentra en [la auditoría funcional](LISETH_FUNCTIONALITY_AUDIT.md).

## 4. Reparaciones

Se conectó WinRT, se separó la lectura de etiquetas del terminal y se protegió el flujo de cobro. Se eliminaron salidas ficticias, se corrigió la anidación de pestañas y se añadieron [controles de regresión](QUALITY_GATES.md). Los formatos desconocidos dejan de enviarse de forma automática a un modelo. La consolidación conserva la base de datos del usuario.

## 5. NFC y pagos

El sensor Broadcom y el servicio de Windows se verificaron directamente. El navegador local mostró los cinco paneles y un borrador sin validación fiscal. Faltan una etiqueta de práctica y credenciales válidas del sandbox. Ver [diagnóstico NFC y pagos](NFC_PAYMENT_DIAGNOSTIC.md). No se realizó operación bancaria alguna.

## 6. Agentes

Se ensayaron la cola real de SQLite, la planificación, la ejecución local, la entrega de evidencia al supervisor, la separación de memoria, los permisos y la recuperación tras reinicio. El control de evidencia no garantiza por sí solo la corrección semántica de toda tarea.

## 7. Rendimiento

Con tres ensayos de 502 tareas la mediana de la parada de emergencia pasó de 2037,62 a 22,71 ms. La variante actual canceló las 502 en cada ensayo. La [medición completa](LISETH_PERFORMANCE_REPORT.md) distingue el rendimiento de la cola de la estabilidad de toda la aplicación.

## 8. Seguridad

Se retiraron el envío de contraseñas por NFC, las credenciales maestras preinstaladas y las concesiones por UID. Se restringieron los enlaces y sus permisos. Una firma de webhook válida por sí sola no acredita un pago por el importe correcto. Los eventos de prueba no habilitan beneficios de cuentas comerciales. Los saldos históricos no se alteraron.

## 9. Pruebas

**668 pruebas Python aprobadas en dos ejecuciones complementarias y 23 pruebas Node aprobadas.** La revisión `63883b0` completó 665 casos en 149,70 s y tres casos de Edge y Git en 42,87 s, con las advertencias de pytest convertidas en errores. Los ensayos en línea de Google se registraron por separado.

| Prueba | Resultado | Evidencia |
|---|---|---|
| Inicio | APROBADA | Servidor Uvicorn local, apertura en Edge y consultas de estado, almacenamiento y voz. |
| Voz automatizada | APROBADA | Vosk local, voz de Windows, Qwen y secuencia de interrupción y reanudación. En Edge se verificaron un flujo, parada y cierre al salir. |
| Qwen en voz | APROBADA | Nueve respuestas completadas. Un único reintento local tras el corte deliberado. Sin activación del motor de reserva en los tres diálogos. |
| Google sin Vosk | APROBADA | Prueba real con Windows SAPI en memoria y Google Speech en es-CO. Las tres palabras se reconocieron en orden sin usar el micrófono. |
| Conversación con Google sin Vosk | APROBADA | Dos ejecuciones consecutivas con cinco transcripciones cada una. Cuatro interrupciones de cuatro, entre 984 y 1191 ms. Tras cada conversación se cerró el flujo y se borró el permiso. |
| Panel de conversación | APROBADA | Edge con inicio normal y con la consulta general de estado bloqueada. Una suscripción, una pregunta y una respuesta en pantalla. Permiso desactivado al volver a abrir. |
| Diálogo humano simultáneo | BLOQUEADA | En una prueba física previa se reconocieron tres palabras y el usuario confirmó los altavoces. No se validó una conversación humana completa con interrupción. |
| NFC en el equipo | APROBADA | PC/SC detectó dos lectores. WinRT abrió y cerró dos escuchas de un segundo. NDEF en memoria y cancelación probados. |
| Lectura y escritura de etiqueta física | BLOQUEADA | Sin etiqueta presente durante la comprobación. No se escribió contenido en hardware. |
| Pagos sandbox oficial | BLOQUEADA | Sin credencial y lector Stripe de prueba disponibles. No se enviaron solicitudes financieras. |
| Guardas de pago | APROBADA | Estados locales, clave única, importe distinto, UID y etiquetas sin privilegios, firma inválida y bloqueo de beneficios. |
| Agentes | APROBADA | Supervisor rechaza éxito sin evidencia. Pruebas de diez perfiles y permisos de delegación. |
| Archivos | APROBADA | Documentos nativos, copias, formatos UTF-8, listado ZIP, restricciones de acceso, vídeo y modelos locales. |
| Autonomía | APROBADA | Reserva exclusiva, cierre con 502 tareas, progreso sobre 201, arranque bloqueado hasta terminar una parada lenta y recuperación ante un fallo de registro. |
| Cola persistente | APROBADA | Las tareas activas antiguas sobreviven al recorte del historial. Se identifican los trabajos interrumpidos tras dos reinicios. El diagnóstico informa de errores de almacenamiento. |
| Panel autónomo | APROBADA | En Edge se verificaron la pausa, el rechazo de un ciclo durante la pausa y la reanudación. |
| Resistencia de 90 s | APROBADA | [Registro de 13 muestras](reports/estabilidad-90s.json), 39 solicitudes, 13 tareas y cero muestras fallidas. |
| Prueba previa de la revisión del 19 de diciembre | APROBADA | [7 muestras](reports/estabilidad-12s-revision-20261219.json), 28 solicitudes, 7 tareas de cola, dos ejecuciones autónomas, dos comprobaciones de SQLite y una inferencia local. |
| Resistencia de 24 h en la revisión del 19 de diciembre | EN CURSO | [Informe en vivo](reports/estabilidad-86400s-revision-20261219.json) con la misma huella que la prueba previa. |
| Continuidad de las dos copias del 18 de diciembre | INTERRUMPIDA | La [medición de las 22:39](reports/estabilidad-86400s-actual-20261218.json) y la [anterior](reports/estabilidad-86400s.json) se reanudaron tras la suspensión del equipo. El intervalo máximo superó las cuatro horas en ambas. |
| Node | APROBADA | 23 de 23 casos de test/suite.js. |
| Controles estáticos | APROBADA | Sintaxis de 299 archivos Python comprobada. Pyflakes en app pasó de 255 avisos a cero. pip check sin conflictos. |
| Regresiones de la limpieza | APROBADA | Filtro de tareas por status, captura sintética con y sin respuesta del proveedor y rechazo de un módulo de prueba con una importación sin uso. |
| Compatibilidad | APROBADA | Cookies de sesión y token independientes, cliente HTTPX2, Google GenAI 2.34.0, entrada PCM local, consentimiento remoto, conversión estéreo y cierre de SQLite en éxito y error. |
| Verificación breve posterior | APROBADA | 12,2 s, 7 muestras, 28 consultas, 7 trabajos de cola y dos comprobaciones de autonomía e integridad, sin proveedores de red ni micrófono real. |

Como referencia histórica, la revisión anterior `94703c4` corrigió cinco advertencias de pytest y pasó 650 pruebas. La revisión de Google añadió dos casos de regresión. Se cubrieron los 13 módulos históricos. Véanse [los detalles y límites de compatibilidad](LISETH_TECHNICAL_IMPROVEMENTS.md).

En los casos de contabilidad, la fixture explícita offline_accounting sustituye la condición de liquidación y el formato de evento histórico para probar los registros posteriores. No demuestra una transacción ni se carga en producción. Los casos de test_verified_operations.py ejercen por separado las protecciones reales sin esa fixture. Se sustituyeron expectativas obsoletas que exigían éxito falso por comprobaciones de rechazo, privacidad y ausencia de efectos. Los resultados de esas pruebas ya no significan lo mismo que antes.

## 10. Pendientes

Cerrar el ciclo físico de etiqueta, el sandbox del proveedor, el diálogo humano simultáneo y la resistencia de 24 horas de la copia en ejecución. Siguen pendientes las cuentas externas con errores, la comprobación de cada efecto de escritorio, las integraciones comerciales regionales y una revisión independiente de saldos anteriores. El análisis local no equivale a un escaneo completo de vulnerabilidades de dependencias.

## 11. Instalación, uso y reproducción

En PowerShell desde la carpeta MI LISEHT, para una instalación nueva con Python compatible y Node.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe tools\prepare_google_speech.py
npm ci
.\.venv\Scripts\python.exe run.py --no-browser
```

En este equipo ya existe el entorno y se instalaron los dos paquetes de NFC. Para iniciar basta el último comando y abrir la URL local que anuncia el servidor. Los accesos directos de arranque de Windows se conservan. En el panel NFC elegir Leer, Escribir, Historial, Borrador o Terminal de prueba. Una instancia arrancada antes de la integración necesita reinicio para cargar los módulos de Python nuevos. No se interrumpieron procesos activos.

Para consultar los informes existentes basta el primer comando. Los demás repiten las pruebas con los modelos locales y Microsoft Edge instalados.

```powershell
.\.venv\Scripts\python.exe tools\soak_status.py
.\.venv\Scripts\python.exe tools\quality_gate.py
.\.venv\Scripts\python.exe tools\verify_local.py --extended --strict-warnings -k "not test_voice_panel_controls_and_closes_capture and not test_sync_uses_configured_local_origin"
.\.venv\Scripts\python.exe tools\verify_local.py --extended --strict-warnings -k "test_voice_panel_controls_and_closes_capture or test_sync_uses_configured_local_origin"
.\.venv\Scripts\python.exe tools\verify_local.py --soak-seconds 90
```

La verificación genera copias temporales con secretos desechables y salida de audio silenciosa. Durante el trabajo en la rama se indicaron las carpetas de modelos de la instalación mediante LISETH_TEST_CHAT_DIR y LISETH_VOSK_MODEL. Las pruebas de Edge y Git necesitaron ejecutarse fuera de las restricciones del entorno aislado, con red de navegador limitada al servidor local y repositorios temporales.

## 12. Estado general

**OPERATIVO CON LIMITACIONES.** Esta clasificación cubre las funciones y el entorno probados. La validación de un terminal de pago, una etiqueta o un servicio externo exige evidencia propia.
