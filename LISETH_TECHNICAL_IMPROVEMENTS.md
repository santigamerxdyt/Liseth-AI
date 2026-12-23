# Decisiones técnicas y evidencia

19 de diciembre de 2026 · 4.1.0 con revisión local · base 64058c1

## Qwen en conversación por voz

La [primera prueba](reports/conversacion-google-20261219T191647Z-25f4c6.json) conservó la transcripción «Cuéntame un cuento corto sobre un gato en dos frases». El registro de ejecución mostró `ValueError` y la selección de la respuesta de reserva. No guardó la semilla ni la razón de finalización de aquella generación. Se pudo reproducir el mismo error con el modelo instalado, la transcripción y las instrucciones originales. No es posible determinar retrospectivamente si la primera generación terminó exactamente igual.

El [diagnóstico comparativo](reports/qwen-voz-diagnostico-20261219.json) recoge la búsqueda con 142 semillas de generación. Con Qwen ya cargado, la semilla 142 produjo un bucle. La salida contenía 115 repeticiones de grupos de cuatro palabras y alcanzó los 240 tokens permitidos. El servidor informó `finish_reason=length`. El adaptador rechazó la salida incompleta con un `ValueError` genérico y el enrutador activó `embedded-cognitive`. La misma semilla en el primer turno de un proceso nuevo terminó normalmente. Por eso la regresión conserva el orden de las solicitudes.

| Prueba con la misma entrada de 351 tokens | Antes | Después |
|---|---|---|
| Semilla 142 con proceso recién iniciado | 23 tokens, final normal | 22 tokens, final normal |
| Semilla 106 y después 142, sin compartir historial | 240 tokens, respuesta de reserva | 30 tokens, Qwen completó la respuesta |
| Dos repeticiones adicionales de 142 en el mismo proceso corregido | Sin medición | 30 tokens en cada una, sin grupos de cuatro palabras repetidos |

La versión corregida aplica una penalización de repetición de 1,1 solo a Qwen en modo voz. El primer intento conserva el límite de 240 tokens. Si se agota ese límite o la respuesta final está vacía, Qwen dispone de un único reintento con instrucciones de brevedad, temperatura de 0,15 y hasta 160 tokens. Se mantiene el plazo general del enrutador. Se conserva el historial sin incorporar el borrador descartado. El reintento no vuelve a transcribir audio ni ejecuta herramientas. Si falla, sigue disponible la respuesta de reserva. Los registros de diagnóstico identifican la causa y el recuento de tokens sin incluir el borrador.

La [prueba de recuperación](reports/conversacion-google-20261219T193653Z-ddbbaf.json) limitó deliberadamente la primera generación a un token. La segunda terminó con 29 tokens y la conversación continuó. En las dos pruebas posteriores, [primera](reports/conversacion-google-20261219T193737Z-72e625.json) y [segunda](reports/conversacion-google-20261219T193824Z-eb3e10.json), cada uno de los seis turnos terminó al primer intento. Las tres sesiones sumaron seis interrupciones de voz efectivas, con tiempos entre 889 y 1140 ms. Se usó audio sintético, salida silenciosa, Google sin Vosk y Qwen local. Esta muestra no permite garantizar que nunca volverá a agotarse el límite de generación.

## Conversación con Google sin Vosk

El panel de conversación solicita su propio consentimiento para enviar frases e interrupciones a Google cuando falta el reconocimiento local. La casilla empieza desmarcada y queda bloqueada durante la captura. La API rechaza valores de texto y cambios de permiso durante la sesión. Una interrupción mantiene la escucha. Pausar, cerrar o fallar al abrir el micrófono elimina el permiso. Una grabación pendiente de una sesión anterior se descarta antes de iniciar una nueva transcripción.

En la [primera ejecución](reports/conversacion-google-20261219T191647Z-25f4c6.json), Google reconoció la petición sobre el gato. Qwen produjo un error de valor y la prueba rechazó la respuesta de reserva. En la [segunda ejecución](reports/conversacion-google-20261219T191739Z-a8dcd7.json), los dos cortes funcionaron. La pausa sintética de 448 ms entre «Liseth» y «silencio» excedía el umbral de 250 ms. Google recibió «Li» y «silencio» por separado y se agotó el límite del ensayo de cinco envíos antes de la pregunta final.

Con permiso remoto se esperan 550 ms de silencio si el fragmento inicial ocupa como máximo 750 ms, incluidos los bloques previos al inicio de voz. Se mantienen los 250 ms para fragmentos más largos y para el modo local por defecto. La [primera comprobación tras el ajuste](reports/conversacion-google-20261219T191929Z-bd1563.json) registró «Lizeth silencio» como una sola orden. Los dos cortes se produjeron a los 984 y 1191 ms desde el último bloque con voz. El mezclador confirmó las dos paradas y la reproducción completa de la tercera respuesta. La medición incorpora el procesamiento y el tiempo de red.

En la [segunda comprobación](reports/conversacion-google-20261219T192305Z-f29daa.json), Google volvió a reconocer las cinco frases en cinco envíos. Ambas órdenes detuvieron la reproducción activa, tras 1040 y 1108 ms. El motor volvió a escuchar y contestó «Paris» a la pregunta sobre Francia. Al cerrar, la prueba confirmó que el flujo se liberó y el permiso remoto quedó desactivado. El [diagnóstico posterior de Qwen](#qwen-en-conversación-por-voz) documenta la recuperación ante una respuesta incompleta.

Se ensayó con voz sintética a 16 kHz, eco del mezclador al 20 % con 128 ms de retardo y ruido añadido. El modelo de conversación fue Qwen local. El equipo usó síntesis de Windows en memoria y salida virtual silenciosa. [Procedimiento reproducible](QUALITY_GATES.md#conversación-e-interrupciones-con-google).

En el panel, la consulta del estado de voz podía habilitar el inicio antes de que el chat estuviera suscrito a los eventos. El panel también abre la conexión tras la consulta de voz y espera a que esté disponible antes de iniciar la captura en navegadores con EventSource. La prueba de Edge comprueba el inicio habitual y el fallo de la detección general del servidor, con una única suscripción y sin tráfico hacia Google.

## Transcripción de Google sin Vosk

El 19 de diciembre se verificó el motor de Google de [SpeechRecognition 3.18.0](https://pypi.org/project/SpeechRecognition/3.18.0/) desde Python 3.14 sin paquete Vosk ni modelo local. La voz sintética de Windows produjo 2,93 segundos de audio mono a 22 050 Hz. Google devolvió «naranja planeta y ventana». La llamada de Liseth tardó 1,159 s, incluida la codificación FLAC. Es una observación puntual. El [registro de la prueba](reports/google-stt-sin-vosk-20261219.json) incluye las huellas de los archivos verificados.

El paquete original importaba `aifc` al cargar dos módulos, incluso si el audio solo viajaba desde PCM a FLAC. La edición local `3.18.0+liseth.1` mueve ambas importaciones a las ramas que leen o escriben AIFF. Se conservaron las licencias, los permisos, el codificador y los demás motores. La herramienta [prepare_google_speech.py](tools/prepare_google_speech.py) verifica el SHA-256 del archivo original publicado en PyPI, ajusta la versión y regenera el registro de integridad conforme al [formato Wheel](https://packaging.python.org/en/latest/specifications/binary-distribution-format/). Los filtros de advertencias del programa no cambian.

La edición local reside en `.venv/Lib/liseth-speech-20261219`. La ruta relativa de `.venv/Lib/site-packages/liseth-speech.pth` solo se aplica a nuevos procesos de Liseth. Se compararon 36 archivos con el entorno de prueba sin Vosk. Las sesiones que llevan la biblioteca original ya cargada la conservan.

Liseth usa Vosk cuando está disponible. Si falta el modelo o la biblioteca, requiere permiso de envío antes de cargar el proveedor remoto. La prueba comprobó primero el rechazo sin permiso y luego una única transcripción autorizada con la frase sintética. La consulta utilizó HTTPS y la configuración regional es-CO. La disponibilidad del servicio remoto depende de Google y de la conexión. El resultado no certifica el procesamiento de archivos AIFF ni la captura de voz humana.

## Compatibilidad de Python 3.14

Se reprodujeron cinco advertencias en 643 pruebas antes de la corrección. Los dos casos complementarios repetían dos de ellas. Se comprobó la procedencia de cada diagnóstico en el equipo y se probaron las bibliotecas en un entorno temporal antes de integrarlas.

| Origen | Causa y corrección | Comprobación |
|---|---|---|
| FastAPI y Starlette | El cliente de pruebas de Starlette 1.8.0 recurría a HTTPX 0.28.1 en ausencia de [HTTPX2](https://pypi.org/project/httpx2/). Se añadió HTTPX2 2.18.1 para el cliente de pruebas. Se conserva HTTPX para los conectores existentes. | Se comprobó la clase base real de TestClient y se ejecutaron las rutas de la API. |
| Inicio de sesión | Dos solicitudes enviaban las [cookies por petición](https://www.python-httpx.org/compatibility/#cookies). La sesión usa ahora la cookie recibida al iniciar sesión. La comprobación del token se hace por separado. | Tras cerrar sesión se comprueban la retirada de la cookie y el rechazo de acceso a archivos. |
| Google GenAI | La versión 2.0.1 utilizaba un tipo privado obsoleto en Python 3.14. Se probó [la versión 2.34.0](https://pypi.org/project/google-genai/2.34.0/), de la misma serie principal. | Importación y construcción de partes de texto e imagen sin enviar datos. |
| Voz | SpeechRecognition cargaba AIFF incluso al recibir PCM local. Python retiró [aifc en 3.13](https://docs.python.org/3/library/aifc.html). La ruta Vosk procesa PCM y WAV en memoria. La conversión de frecuencia y canales usa [audioop-lts](https://pypi.org/project/audioop-lts/) en Python 3.13 o posterior. | Se verificaron la conversión estéreo, la frecuencia original, el rechazo de WAV truncados y el permiso de envío. La ruta remota de Google se validó por separado sin cargar AIFF. |
| SQLite | El contexto de [sqlite3](https://docs.python.org/3/library/sqlite3.html#how-to-use-the-connection-context-manager) gestiona la transacción y requiere un cierre adicional. El modo estricto reveló conexiones sin cerrar en memoria y autonomía. | Dos bases temporales verifican confirmación, reversión, cierre efectivo e integridad. |

La batería de pytest sustituye la petición de voz a Google. La prueba en línea independiente solo envió audio sintético. El micrófono físico permaneció cerrado durante ambas comprobaciones. La medición de 24 horas conserva la copia anterior de código y dependencias.

### Aislamiento de esta instalación

En este equipo, `.venv` hereda bibliotecas de usuario. Para conservar el entorno de los procesos abiertos se instalaron seis paquetes verificados mediante SHA-256 en `.venv/Lib/liseth-compat-20261219`. El archivo `.venv/Lib/site-packages/liseth-compat.pth` contiene únicamente una ruta relativa de datos. Los nuevos intérpretes de Liseth cargan HTTPX2 y HTTPCore2 2.18.1, Google GenAI 2.34.0, Google Auth 2.63.7, idna 3.22 y truststore 0.10.5. En instalaciones nuevas se usa `requirements.txt`.

Se comprobó que el intérprete compartido mantiene Google GenAI 2.0.1, Google Auth 2.52.0, idna 3.14, HTTPX 0.28.1 y SpeechRecognition 3.16.1. HTTPX2 solo aparece en los intérpretes de Liseth. El proceso de 24 horas continuó generando muestras durante la integración.

## Limpieza de avisos del 19 de diciembre

Pyflakes 4.1.0 detectó 255 avisos en 105 archivos de `app`. Se revisaron los usos entre módulos antes de retirar los nombres. El control sigue analizando el directorio completo y no incorpora excepciones.

| Categoría | Antes | Después |
|---|---:|---:|
| Importaciones sin uso | 178 | 0 |
| Cadenas con prefijo de interpolación innecesario | 66 | 0 |
| Variables locales sin uso, incluidas dos excepciones sin referencia | 9 | 0 |
| Declaración global innecesaria | 1 | 0 |
| Redefinición del nombre status | 1 | 0 |
| **Total** | **255** | **0** |

Se compararon los árboles sintácticos de 104 archivos, descontando únicamente las importaciones y asignaciones eliminadas, los bloques opcionales sin consumidores y los cambios equivalentes de cadenas y declaraciones. El parámetro público `status` de la consulta de tareas se conserva.

El archivo restante, `app/actions/code_helper.py`, leía dos veces la captura y realizaba una conversión a Base64 que nadie utilizaba. Ahora codifica el PNG una sola vez en memoria. Así evita dejar una imagen en el escritorio si el proveedor no responde. La prueba utiliza una imagen sintética y sustituye tanto la captura como la llamada externa.

## Seguimiento de sesiones largas

- La espera de tres segundos podía vencer con el supervisor aún activo. La parada consulta el estado del hilo después de la espera y mantiene su referencia hasta que termina. Un nuevo arranque durante ese tiempo se rechaza. Se verificó con una tarea retenida mediante eventos y un ciclo que no pudo registrar una incidencia. Véase [Thread.join de Python](https://docs.python.org/3/library/threading.html#threading.Thread.join).
- La cola admite cancelar trabajos en espera. La prueba de cierre bloquea un trabajador, encola cinco tareas y comprueba tanto su cancelación como la liberación de referencias. La cancelación respeta el resultado de [Future.cancel de Python](https://docs.python.org/3/library/concurrent.futures.html#concurrent.futures.Future.cancel). La delegación genérica comunica su alcance de registro de pendientes.
- Se sustituyeron resúmenes truncados por recuentos de SQLite. Los casos cubren 502 cancelaciones, 101 tareas atascadas, 201 tareas de un mismo objetivo y 51 incidencias y avisos. El progreso queda por debajo del 100 % mientras haya trabajo restante, incluso cuando el redondeo podría ocultarlo.
- La medición distingue latidos, fallos e interrupciones. Windows puede pausar las aplicaciones de escritorio durante [el modo de espera moderno](https://learn.microsoft.com/en-us/windows-hardware/design/device-experiences/integrating-apps-with-modern-standby). Se mantuvieron la configuración energética y la suspensión del equipo. La prueba conserva hasta los veinte intervalos anómalos más recientes además del total y del máximo.

## Revisión inicial

| Problema comprobado | Alternativas y decisión | Coste, mantenimiento y validación |
|---|---|---|
| En Edge no existe la API de etiquetas del móvil | Conservar [Web NFC](https://developer.chrome.com/docs/capabilities/nfc) cuando el cliente la expone. En Windows, separar [inventario PC/SC](https://learn.microsoft.com/en-us/windows/win32/api/winscard/nf-winscard-scardlistreadersw) y [proximidad WinRT](https://learn.microsoft.com/en-us/uwp/api/windows.networking.proximity.proximitydevice.getdefault). | Dos dependencias adicionales en el entorno del proyecto, sin cambiar controladores. Se detectaron ambos lectores y se abrió dos veces el sensor. Es necesaria una etiqueta para medir transmisión. |
| El tamaño de JSON no representa el mensaje de la etiqueta | Serializar con [ndeflib](https://ndeflib.readthedocs.io/en/stable/ndef.html) y aplicar sobrecarga de almacenamiento para NTAG. | Compatible con el esquema de registros anterior y Web NFC. Se probaron capacidad, contenido truncado y solo lectura. La capacidad nominal no certifica espacio libre. |
| Se confiaba en aproximaciones, temporizadores y enlaces | Se eligió [Stripe Terminal desde el servidor](https://docs.stripe.com/terminal/payments/collect-card-payment?terminal-sdk-platform=server-driven) con el SDK ya instalado. Se descartó programar aceptación bancaria sobre el lector genérico. | Sin cargos. Requiere cuenta y lector compatibles. Operación regional, comisiones, cumplimiento y homologación requieren validación externa antes de una implantación comercial. |
| Duplicación o respuesta tardía de un pago | Restricción única, clave de [idempotencia](https://docs.stripe.com/api/idempotent_requests), firma del cuerpo original y nueva consulta del estado. | Un archivo SQLite separado y latencia de red al conciliar. Se comprobaron guardas, persistencia y casos negativos. Falta el [sandbox oficial](https://docs.stripe.com/terminal/references/testing). |
| La parada omitía tareas y abría centenares de conexiones | Una [transacción SQLite](https://sqlite.org/lang_transaction.html) inmediata y escrituras agrupadas. Reserva de ejecución condicionada al estado READY. | Sin cambio de esquema del usuario. Reducción de la mediana a 22,71 ms con 502 tareas. Ver [mediciones](LISETH_PERFORMANCE_REPORT.md). |
| El agente podía declarar éxito sin trabajo | Registro en memoria, rechazo del resultado vacío y comprobación de evidencia, herramienta, verificación y resumen. | Datos acotados al catálogo sin argumentos registrados. Los resultados textuales externos requieren una validación específica. Se probaron terminación tardía y operación sin evidencia. |
| La bóveda exponía credenciales por NDEF y la aplicación interpretaba etiquetas como permisos | Retirada de escritura de secretos, de credenciales sembradas y de concesiones por UID. El contenido leído se muestra con textContent. | No se transmitieron secretos ni se borraron datos del usuario. El panel y la prueba estática comprueban que no vuelva el transmisor obsoleto. |
| La documentación y los resultados de pruebas confundían simulación e integración | Inventario generado desde AST, pruebas negativas sin proveedor y [fixtures acotadas de pytest](https://docs.pytest.org/en/stable/how-to/monkeypatch.html) para los escenarios contables. | El tiempo de la suite se mantiene en minutos. El resultado de una fixture no acredita una pasarela. |

## Cambios conservados y limpieza

Se conservan la arquitectura Python, el servidor Node histórico, los saldos previos y los trabajos de otros colaboradores. Se eliminaron los métodos de cobro local no respaldado, el código QR ficticio, el recibo automático, el desbloqueo por identificador, la exposición de contraseñas, los datos precargados del comercio y dos indicadores de éxito incondicionales al procesar archivos y herramientas. Se quitaron entradas Stripe duplicadas de la plantilla. El archivo privado de configuración no se modificó.

La revisión anterior había incorporado un lector de Office antiguo, OCR local, copias de documentos y comprobación de código web. Se mantuvieron estos cambios al integrar el núcleo autónomo. El [inventario](reports/INVENTARIO_LISETH.md) apunta a las implementaciones y rutas.

## Límites

Los documentos, los procesos y los datos de ejemplo de herramientas empresariales requieren comprobar cada caso antes de usarlos para decisiones reales. Las cuentas externas, los certificados de pago, la prueba de etiqueta y los resultados económicos no se sustituyeron con generadores locales. El modo libre sigue deshabilitando la monetización SaaS. No se abrió un servidor público.
