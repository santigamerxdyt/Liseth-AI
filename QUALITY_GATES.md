# Controles de calidad

19 de diciembre de 2026 · revisión sobre 4.1.0

## Ejecución local

Desde la raíz del proyecto con el entorno Python del proyecto y Node disponibles.

```powershell
.\.venv\Scripts\python.exe tools\quality_gate.py
.\.venv\Scripts\python.exe tools\quality_gate.py --full
```

El primer comando comprueba la sintaxis de Python en app, tools y test. También ejecuta Pyflakes sobre app, comprueba las dependencias, la sincronización de HTML, los patrones retirados de NFC, los campos de integridad del archivo de dependencias de Node y la sintaxis y las pruebas del servidor. El segundo añade la regresión de Python en una copia temporal. Se propaga el código de error. Si cambia index.html, las dos copias se actualizan con `tools\sync_jarvis_html.py` y se comprueban con `--check`.

Para repetir exclusivamente el análisis de los 255 avisos originales, ejecutar `.\.venv\Scripts\python.exe -X utf8 -m pyflakes app`. El resultado esperado es una salida vacía con código 0. El control muestra cada diagnóstico y se detiene ante cualquier aviso o fallo de ejecución. El caso `test_quality_gate_rejects_new_unused_imports` comprueba ambos resultados con un módulo temporal antes y después de corregir una importación.

## Detectar advertencias de compatibilidad

El verificador admite `--strict-warnings`. La opción pasa `-W error` a pytest y permite detectar advertencias de compatibilidad y recursos sin cerrar. Se puede ejecutar con todos los casos o con la selección de `-k`. Para repetir la verificación completa en el entorno de Liseth se necesitan los modelos locales y Edge.

```powershell
.\.venv\Scripts\python.exe tools\verify_local.py --extended --strict-warnings
```

El modo habitual sigue mostrando los diagnósticos de pytest. Los dos modos usan una copia temporal, salida de audio silenciada y datos sintéticos.

## Validación separada de Google sin Vosk

En una instalación nueva, tras instalar los requisitos, ejecutar `.\.venv\Scripts\python.exe tools\prepare_google_speech.py` dentro del proyecto. Para trabajar sin red, `--source` admite el archivo original `speechrecognition-3.18.0-py3-none-any.whl` de PyPI. La instalación de este equipo ya tiene preparada la edición local.

Las pruebas de pytest sustituyen la petición de red y comprueban los permisos, el tratamiento de errores y la conservación de la frecuencia. El verificador en línea está separado. `--online` autoriza el envío a Google de la frase sintética fija «naranja, planeta y ventana». Se requiere Windows con voz española y otro entorno virtual sin acceso a los paquetes del usuario. Para repetirlo con una carpeta nueva de prueba en PowerShell

```powershell
.\.venv\Scripts\python.exe -m venv scratch\google-sin-vosk
.\scratch\google-sin-vosk\Scripts\python.exe -m pip install SpeechRecognition==3.18.0
.\scratch\google-sin-vosk\Scripts\python.exe tools\prepare_google_speech.py
.\.venv\Scripts\python.exe tools\verify_google_speech.py --online --python-no-vosk scratch\google-sin-vosk\Scripts\python.exe
```

El intérprete de prueba recibe únicamente el adaptador y el audio sintético. Rechaza el ensayo si puede localizar Vosk. Las advertencias se convierten en errores y la validación exige las tres palabras en orden, la denegación previa al consentimiento y la ausencia del módulo `aifc` en memoria.

## Conversación e interrupciones con Google

El modo `--google-conversation` se ejecuta por separado. Requiere Windows con una voz española, Qwen en `data/local-chat` y un Python con las dependencias de Liseth y de pytest salvo Vosk. El intérprete de QA de este equipo contiene la edición de SpeechRecognition preparada para Liseth. Desde la raíz de la instalación se puede repetir con este comando.

```powershell
.\scratch\google-conversation-20261219\qa\Scripts\python.exe tools\verify_local.py --google-conversation
```

Esta opción autoriza hasta cinco envíos de voz sintética a Google en español de Colombia. La copia temporal recibe una configuración de prueba, sin credenciales del usuario. El flujo de entrada simulado mezcla las interrupciones con eco de la voz de Windows y ruido generado. SDL reproduce en silencio. Se comprueban dos cortes durante la reproducción, el regreso a la escucha tras cada corte, la respuesta a la pregunta sobre Francia y el cierre del flujo y del permiso. Cada intento genera su propio archivo `reports/conversacion-google-*.json`. La latencia se mide desde la entrega del último bloque de 64 ms que supera el umbral de voz hasta la notificación de parada del mezclador.

El ensayo se excluye de la selección normal de pytest y del modo `--extended`. La prueba física de conversación simultánea sigue pendiente.

## Repetición y recuperación de Qwen

Para repetir el caso local sin acceso a Google, el entorno necesita el modelo instalado en `data/local-chat`. La prueba reproduce el texto que recibió Qwen durante la primera conversación. Comparte el proceso del modelo entre las semillas 106 y 142, inicia cada turno con el historial vacío y exige dos finalizaciones normales. Los casos unitarios también comprueban las salidas vacías, las respuestas truncadas y la exclusión de filtros y llamadas a herramientas del reintento.

```powershell
.\.venv\Scripts\python.exe tools\verify_local.py --extended --strict-warnings -k 'test_qwen'
```

El siguiente ensayo envía las mismas cinco intervenciones sintéticas de la prueba de Google. La opción adicional reduce solo el primer intento de Qwen a un token en la copia temporal. El informe debe registrar `forcedFirstTruncation` activado, `length` seguido de `stop` en el primer turno, tres respuestas completas y dos interrupciones. En el ensayo normal se omite esa opción. Cada elemento de `voiceAttempts` contiene los intentos de un turno, con el motivo de finalización, los tokens generados y el límite aplicado.

```powershell
.\scratch\google-conversation-20261219\qa\Scripts\python.exe tools\verify_local.py --google-conversation --truncate-first-qwen
```

## Comprobar la continuidad

Para consultar las mediciones existentes sin iniciar procesos de Liseth ni escribir en los informes, ejecutar desde la raíz del proyecto

```powershell
.\.venv\Scripts\python.exe tools\soak_status.py
```

Una ejecución de 24 horas toma una muestra por minuto. Un intervalo superior a 120 segundos invalida la continuidad. Tres minutos sin actualización activan el aviso de informe desactualizado. Un nuevo latido permite volver a evaluar el informe. Un fallo de una muestra permanece registrado aunque el servicio se recupere. La aprobación exige una ejecución finalizada, duración suficiente, muestras sin error, contadores coherentes y ausencia de interrupciones.

Para iniciar una medición separada cuando se necesite, usar un identificador nuevo. La reserva exclusiva impide sobrescribir un informe con la misma etiqueta.

```powershell
.\.venv\Scripts\python.exe tools\verify_local.py --soak-seconds 86400 --soak-label revision-siguiente
```

La prueba se hace en un directorio temporal con datos sintéticos, audio silenciado y prioridades reducidas en Windows. Evalúa solicitudes en proceso, tareas de cola y del agente de optimización, integridad de SQLite e inferencia local si existe el modelo. La huella SHA-256 identifica los archivos copiados, excluidas las credenciales temporales y las cachés. Los controladores físicos, proveedores y procesos de usuario quedan fuera de la medición.

## Criterios de integración

| Control | Automatización y decisión |
|---|---|
| Cambios concurrentes | Revisar estado, ramas, historial y diferencia de cada archivo con la base aprobada. No integrar una colisión sin revisar los dos cambios. |
| Sintaxis y referencias | Detener ante errores de sintaxis o cualquier aviso de Pyflakes en app, incluidas las importaciones y las variables sin uso. |
| Estilo y tipos | Revisar el diff con `git diff --check`. Los modelos de entrada validan tipos en ejecución. No hay un verificador global de tipos ni formateador obligatorio ya configurado. No se reformateó en bloque código de terceros. |
| Dependencias | `pip check` y verificación estructural del lock. Son controles de compatibilidad. Sin escaneo de CVE en línea en este corte. El inventario no prueba que cada componente sea seguro. |
| Pruebas | No aceptar fallos, omisiones no justificadas ni archivos HTML distintos. El caso de navegador usa Edge, Playwright y audio silenciado. Git usa dos repositorios locales temporales. |
| Privacidad | Solo datos desechables en QA. No versionar secretos, números de tarjeta, grabaciones o registros con contenido privado. Las pruebas de voz no deben tomar el micrófono real inadvertidamente. |
| Datos y migraciones | Verificar respaldo y restauración antes de una migración. En este cambio solo se ajustan valores iniciales del modelo y se crea un registro separado del terminal. No se reescriben filas existentes. |
| Agentes | Verificar exclusividad, cancelación, reintentos acotados, permisos y evidencia antes de completar. No confundir una autorización con una ejecución. |
| NFC y pagos | Prohibir confirmaciones locales. Exigir correspondencia de importe, moneda, entorno, operación y proveedor. Bloquear uso comercial mientras falten sandbox, hardware y homologación. |
| Resistencia | Medir tareas, latencia, hilos, consumo y fallos. Separar pruebas cortas y pruebas de 24 h por versión. |

El script local está preparado para un ejecutor Windows con los modelos y dependencias disponibles. No se publicó ni se activó una automatización remota. La comprobación del SDK de pagos y del sensor requiere distinguir la prueba del contrato local de una operación en el entorno oficial.
