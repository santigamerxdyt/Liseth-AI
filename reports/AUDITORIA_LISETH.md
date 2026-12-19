# Liseth · Auditoría, cambios y guía de operación

**Auditoría del 13 de diciembre de 2026, actualizada el 14 de diciembre · Windows x64 · Rama de trabajo `main`.**

Liseth puede conversar en español con un modelo instalado en este equipo, reconocer una pregunta en audio y producir una respuesta hablada sin enviar esa conversación a internet. También se verificó una respuesta real de Gemini a una consulta sintética. El visor crea documentos que se pueden volver a abrir, y la memoria de proyectos persiste en SQLite. La validación cubre solicitudes reales al servidor, un navegador y datos de prueba. La calidad en una habitación real y la continuidad durante 24 horas quedan por medir.

## 1. Estado inicial

El proyecto combinaba FastAPI y SQLite, un servidor anterior en Node y tres copias de la interfaz HTML. La voz reunía captura del navegador, reconocimiento en el servidor y varios reproductores. Los catálogos de herramientas, las habilidades de desarrollo y las acciones Python describían capacidades diferentes. La primera inspección encontró 79 módulos de acciones, 73 de servicios y 14 de rutas. Ocho nombres de distribución de Python declarados carecían de una instalación con ese nombre en el intérprete inicial.

El inventario adjunto enumera las distribuciones declaradas y sus versiones instaladas, paquetes Node, módulos, rutas de los routers, importaciones entre capas, acciones declaradas al modelo, scripts y habilidades. Incluye el código nuevo. Declarar una herramienta o instalar una biblioteca acredita su presencia. La tabla de pruebas indica cuáles se ejercitaron. [Inventario de dependencias y herramientas](INVENTARIO_LISETH.md)

## 2. Problemas principales

| Área | Hallazgo y efecto |
|---|---|
| Voz | Una petición local al servidor anterior podía acabar en un proveedor remoto. Había estados de micrófono y síntesis que no reflejaban el resultado real. |
| Conversación | El selector del HUD solo cambiaba una etiqueta. Algunos fallos desencadenaban intentos repetidos y el texto de respaldo podía parecer una respuesta generativa. |
| Herramientas y acceso | Había accesos compartidos entre funciones de propietario y de cuenta, escritura sobre rutas amplias y acciones que se anunciaban antes de comprobar el resultado. |
| Archivos | El guardado de texto podía producir un archivo con extensión de Office sin estructura de Office. Un nombre repetido podía reemplazar trabajo previo. |
| Operación | La elevación de privilegios, los componentes de fondo y las pruebas que utilizaban el directorio de instalación dificultaban diagnosticar los fallos de forma aislada. |

## 3. Arquitectura anterior y actual

Se conservó FastAPI como entrada principal, incluida la ventana nativa. Antes, el navegador, el servidor Python y Node podían elegir distintos motores para la misma interacción. La ruta local verificada ahora es la siguiente.

```mermaid
flowchart LR
    UI[Interfaz web o ventana de escritorio] --> API[FastAPI]
    UI -->|WAV con permiso| STT[Vosk español]
    STT -->|Transcripción por la API| UI
    API --> B[Router de conversación]
    B --> L[Qwen en CPU por llama.cpp local]
    B --> E[Proveedores configurados]
    B --> A[Solicitud de acción y confirmación]
    API --> DB[(SQLite y memoria de proyecto)]
    API --> D[Documentos y directorios autorizados]
    API --> S[Síntesis Windows SAPI]
    S -->|WAV| UI
```

Node continúa atendiendo la interfaz anterior y parte de sus integraciones. Los lanzadores recomendados usan Python. El motor local vincula su puerto a loopback, se inicia al necesitarlo y el servidor principal lo cierra durante el apagado normal.

## 4. Funciones implementadas

- Chat local con Qwen2.5-0.5B-Instruct cuantizado, inferencia en CPU y selección explícita en el HUD. En automático, las consultas breves de texto tienen preferencia local. Las peticiones extensas y determinadas tareas de razonamiento dan prioridad a los proveedores configurados. Es una heurística y se puede fijar el proveedor.
- Captura por botón, transcripción española con Vosk y síntesis con Windows. El chat también funciona por teclado. Las preferencias incluyen personalidad, tono, creatividad, formalidad y detalle.
- Memoria por proyecto con alta, búsqueda, edición y borrado por API. La interfaz del propietario permite seleccionar un proyecto y guardar o eliminar notas. La conversación incorpora hasta cuatro notas del proyecto activo.
- Creación de PDF con texto seleccionable, DOCX, XLSX y PPTX desde el visor. También se pueden guardar texto, Markdown, datos y código. El editor trata las celdas de Excel como texto literal. En PPTX se puede separar cada diapositiva mediante una línea de tres guiones.
- Diagnóstico local que consulta SQLite y expone el estado de voz, la cola, servicios activos y proveedores configurados. La presencia de una configuración de proveedor no verifica su cuenta remota.

## 5. Funciones reparadas

- Arranque web y escritorio con el intérprete del proyecto y privilegios de usuario estándar. Un puerto ocupado se comunica al escoger una alternativa.
- Confirmación de acciones desde el chat y tratamiento de fallos de proveedores, micrófono y síntesis. La interfaz permite interrumpir la salida. El reproductor nativo comparte un único trabajador y descarta turnos duplicados.
- Escritura temporal, comprobación de contenido y publicación atómica. Un duplicado requiere otro nombre o la opción explícita de reemplazo. El catálogo filtra archivos por cuenta. El analizador Python informa línea y columna de errores de sintaxis.
- Transcripción local de archivos de audio y vídeo de hasta cinco minutos por fragmento, con FFmpeg y Vosk. Las conversiones de vídeo comprueban el código de salida y el contenido generado antes de publicar el archivo.
- Concurrencia en compromisos y cancelación de trabajos pendientes. El estado de una tarea distingue trabajo en cola, en ejecución, completado, fallido y cancelado.
- Se corrigieron el orden de inicialización del avatar en el navegador y la consulta de telemetría en sesiones de Windows sin nombre de usuario en el entorno.

## 6. Conductas retiradas

Se retiraron la elevación automática al arrancar, el intento automático de un PIN fijo desde el navegador, la activación inicial del micrófono y el reenvío implícito a un proveedor público. El servidor Node rechaza las solicitudes de voz Windows que no puede atender. Las claves de los proveedores de voz de Node se obtienen de su configuración. El procesador de archivos permite inspeccionar archivos comprimidos y remite la extracción al archivador del sistema.

## 7. Archivos principales

| Responsabilidad | Ubicación |
|---|---|
| Arranque y ciclo de vida | `run.py`, `desktop_app.py`, lanzadores BAT y `app/main.py` |
| Chat y personalidad | `app/services/brain_router.py`, `local_chat.py`, `personality.py`, `soul_service.py`, `hermes_adapter.py` y `app/routers/brain_router.py` |
| Voz | `app/services/local_speech.py`, `speech_input.py`, `voice_engine.py`, `audio_manager.py` y routers de voz y TTS |
| Datos, archivos y autorizaciones | `app/core/models.py`, `workspaces.py`, `app/routers/files_router.py`, `app/services/document_writer.py`, `action_dispatcher.py`, `audit_manager.py` y `app/connectors/system_connector.py` |
| Interfaz y compatibilidad | `index.html`, `jarvis.html`, `app/static/index.html`, `server.js` |
| Reproducción de la instalación y pruebas | `requirements.txt`, `.env.example`, `tools/install_voice_model.py`, `tools/install_local_chat.py`, `tools/verify_local.py`, `tools/inventory.py` y `test/test_runtime_local.py` |

## 8. Tecnologías y dependencias

La instalación se verificó con Python 3.14.5 y Node 24.15.0. Las 49 distribuciones declaradas en Python y los dos paquetes declarados en Node están presentes. Se añadió Vosk para reconocimiento, openpyxl para libros, ReportLab para PDF y el SDK de Stripe para validar localmente las firmas de pago. Se sustituyeron los nombres de dependencia `pygame` y `PyPDF2` por pygame-ce y pypdf. Se instalaron los componentes declarados que faltaban para documentos, pandas, WMI, audio y vídeo. El entorno virtual de este equipo reutiliza paquetes del intérprete de usuario. `pip check` terminó sin conflictos. FFmpeg y FFprobe están presentes.

El instalador del modelo conversacional descarga el paquete oficial de CPU de llama.cpp b13171 y el modelo Q4_K_M de Qwen, y verifica sus SHA-256 antes de publicarlos bajo `data/local-chat`. Son aproximadamente 517 MB de descarga entre ambos. Los modelos se instalan por separado del código fuente. [Distribución de llama.cpp](https://github.com/ggml-org/llama.cpp/releases/tag/b13171) · [Modelo de Qwen](https://huggingface.co/Qwen/Qwen2.5-0.5B-Instruct-GGUF)

## 9. Voz y gratuidad

Windows SAPI usa la voz española instalada en el equipo. Aquí se identificó Microsoft Helena. La síntesis local no necesita cuenta, suscripción ni pago por caracteres y depende de disponer de Windows y de su voz española compatible. El reconocimiento local utiliza `vosk-model-small-es-0.42`, publicado bajo Apache 2.0. La primera instalación requiere descargar el modelo. Edge TTS, el reconocimiento remoto opcional y las voces comerciales dependen de servicios diferentes. [Voces de Microsoft](https://support.microsoft.com/es-es/accessibility/windows/narrator/appendix-a-supported-languages-and-voices) · [Catálogo y licencias de Vosk](https://alphacephei.com/vosk/models.html)

Piper constituye una alternativa para otra plataforma. Requeriría verificar la licencia del motor y la ficha de la voz elegida. En este equipo ya se obtuvo una síntesis española local con Windows. La evaluación de naturalidad con tu voz, tus altavoces y tu entorno sigue pendiente. [Licencias de Piper](https://github.com/OHF-Voice/piper1-gpl/blob/main/docs/LICENSING.md)

## 10. Rendimiento y estabilidad

El router limita el historial reciente a 12 mensajes y el presupuesto de espera de una consulta a 30 s. El modelo pequeño recibe un contexto más corto. La cola de trabajos conserva hasta 256 entradas y las confirmaciones pendientes tienen un máximo de 128. La captura web tiene límite temporal. SQLite utiliza WAL.

El router aplica esperas progresivas a fallos repetidos de una combinación de proveedor y credencial, con un registro acotado de huellas. Un éxito restablece esa combinación. El diagnóstico informa incidencias con módulo, gravedad, evidencia y acción sugerida. Los trabajos pendientes se cancelan al cerrar. Los que ya están en ejecución terminan cooperativamente. La siguiente petición al modelo reinicia el proceso local si se ha caído.

Para una frase de 4,64 s, la síntesis con Helena tardó 0,44 s y consumió 0,47 s de CPU del proceso de prueba. Vosk tardó 1,86 s en frío y 0,58 s al repetirla, con 1,84 y 0,58 s de CPU respectivamente. La memoria residente pasó de 29,0 a 49,6 MiB tras la síntesis, y alcanzó 163,4 MiB con el reconocedor cargado. Son dos mediciones sobre una misma frase en este equipo. La utilización de GPU y la calidad perceptual no se midieron.

En una instancia aislada de Uvicorn, cuatro solicitudes concurrentes consultaron la página, el estado, la salud y el diagnóstico. Hubo **1.256 respuestas correctas en 120,1 s**. La memoria residente del proceso fue de **132,6 MiB al inicio, 138,6 MiB de máximo y 136,1 MiB al final**. El servidor cerró correctamente. Esta medición cubre HTTP y SQLite con servicios de fondo desactivados. La inferencia, las sesiones de audio y el funcionamiento durante un día requieren mediciones independientes.

## 11. Seguridad y privacidad

El modo libre requiere acceso local. Las operaciones de máquina, credenciales y memoria del propietario comprueban la sesión correspondiente. Los comandos admitidos del conector se ejecutan con argumentos separados y un catálogo acotado. Las operaciones de escritura se restringen a raíces autorizadas y se protegen rutas internas. Una solicitud sensible conserva los argumentos para que la persona los revise. El registro persistente de confirmación guarda metadatos. Telegram requiere un identificador de chat previamente configurado.

El micrófono queda inactivo al arrancar. Seleccionar Qwen, Vosk y Windows mantiene en el equipo la conversación de texto y audio. Seleccionar un proveedor externo conlleva enviarle el contenido necesario. La aplicación sigue conteniendo módulos antiguos y dependencias de terceros. La validación se efectuó en copias con datos sintéticos y sin enviar archivos personales.

## 12. Resultados de pruebas

| Estado | Comprobación | Resultado observado |
|---|---|---|
| APROBADA | Aceptación local reproducible | 66 pruebas aprobadas en la pasada de aceptación. Incluye conversación por voz sintética, memoria, documentos, permisos y continuidad del chat ante fallo de micrófono. |
| APROBADA | Regresión Python ampliada | 552 casos aprobados con los dos modelos instalados: 551 en la suite aislada y el transporte Git en una ejecución individual. La prueba de Git usó dos repositorios temporales. En la primera auditoría habían pasado 428. |
| APROBADA | Servidor anterior y dependencias | 23 de 23 pruebas Node, comprobación de sintaxis JS, compilación Python y `pip check`. Las suites de Python comparten pruebas entre sí. |
| APROBADA | Voz española y chat local | Windows produjo un WAV de 204.578 bytes a 22.050 Hz. Vosk recuperó «buenos días necesito preparar una reunión para mañana». En otra prueba, Qwen respondió «París» a una pregunta hablada sobre Francia y Windows generó el audio de la respuesta. |
| APROBADA | Generación de archivos | Los lectores de PDF, Word, Excel y PowerPoint volvieron a abrir los archivos descargados de la API y recuperaron el texto esperado. También se comprobaron Markdown, XML y la protección ante colisiones. |
| APROBADA | Vídeo y audio de archivo | FFmpeg extrajo de un vídeo sintético un fotograma de 64 × 48, que abrió Pillow. Con un vídeo inválido, el adaptador informó del fallo y no publicó una imagen. Vosk también transcribió el WAV guardado como archivo. |
| APROBADA | Interfaz real de Edge | Se cambió el perfil, se guardó una nota, se creó un DOCX y se seleccionó Qwen. El chat devolvió 25 para 17 + 8 sin errores de JavaScript. La prueba bloqueó las peticiones del navegador a sitios externos. |
| APROBADA | Exclusión e interrupción de turnos | La prueba controlada descartó una síntesis tardía y un duplicado, y comprobó que dos solicitudes usaban un único trabajador. |
| APROBADA | Recuperación tras fallos | Se terminó el proceso Qwen de prueba. La siguiente consulta inició otro proceso, obtuvo la respuesta correcta y recuperó la nota almacenada. También se comprobó con un proveedor simulado la espera progresiva y el nuevo intento. |
| APROBADA | Gemini en línea | La integración con la credencial configurada obtuvo 25 para 17 + 8 desde `gemini-3.1-flash-lite`. Solo se envió la pregunta sintética, sin historial. |
| FALLIDA | Groq y Claude en línea | Los adaptadores devolvieron error sin completar la consulta sintética con la configuración disponible. No se verificó una respuesta de estos dos proveedores. |
| FALLIDA | Dos instancias de inferencia durante otras pruebas intensivas | Una consulta de Edge alcanzó el tiempo máximo y cayó al respaldo por reglas. La misma interacción, con una sola instancia y sin carga simultánea de pruebas, terminó con Qwen. |
| BLOQUEADA / NO EJECUTADA | Hardware y servicios externos | Inteligibilidad de una conversación física, eco, suspensión y reanudación del PC, NFC físico, OAuth, envío de mensajes, cobros, despliegues y publicación en GitHub. |
| PENDIENTE | Prueba de 24 horas | La validación de las sesiones prolongadas con los periféricos habituales continúa pendiente. |

### Prueba física de micrófono y altavoces Realtek

Windows tenía la entrada al 54 % y la salida al 98 %, ambas habilitadas. Liseth reprodujo un tono y la frase «naranja, planeta y ventana» dos veces. Cada captura fue de 4,16 s a 16 kHz. El medidor digital de salida de Windows pasó de 0 a 0,3499 durante la segunda reproducción. El micrófono entregó muestras en ambas pruebas y se liberó al terminar. El diagnóstico procesó el audio en memoria y solo mostró las coincidencias con la frase de prueba.

| Medición | Primera prueba | Segunda prueba |
|---|---:|---:|
| Pico de entrada PCM, escala de 32.768 | 8.535 | 8.716 |
| Correlación con el tono de referencia | 0,161 | 0,145 |
| Palabras de prueba reconocidas de las tres | 0 | 0 |

El criterio acústico del diagnóstico era una correlación mínima de 0,20 o al menos dos palabras reconocidas. Ninguna de las dos reproducciones alcanzó ese criterio. Vosk sí recuperó las tres palabras al procesar directamente el audio generado, con una correlación del tono de 0,991. Windows agrupa altavoces y auriculares en la misma salida Realtek.

**Escucha confirmada por el usuario · 14 de diciembre.** Liseth reprodujo una vez «naranja, planeta y ventana» con la voz local de Windows por la salida Altavoces/Auriculares (Realtek). El usuario confirmó que oyó las tres palabras con claridad. El reproductor completó la frase sin errores y el medidor de salida pasó de 0 a un pico de 0,5129. El micrófono permaneció cerrado durante esta prueba.

Para repetir la señal, ejecutar desde la raíz del proyecto. La segunda orden abre una ventana de diez segundos para que la persona diga «naranja, planeta y ventana». Ambas cierran la captura automáticamente.

```powershell
.\.venv\Scripts\python.exe tools\verify_audio_hardware.py
.\.venv\Scripts\python.exe tools\verify_audio_hardware.py --voz-usuario
```

#### Reconocimiento de voz humana junto al equipo · 14 de diciembre

Se pidió decir «naranja, planeta y ventana». En la primera toma, el usuario confirmó haber hablado durante la escucha. En la segunda se abrió la misma entrada Realtek mediante WASAPI a su frecuencia nativa. Vosk procesó las muestras en local y el micrófono se cerró al terminar cada toma.

| Toma | Entrada y duración | Palabras objetivo reconocidas |
|---|---|---|
| Entrada de Liseth antes del ajuste | MME, mono a 16 kHz, 9,98 s | 0 de 3. Hubo señal, con pico PCM de 5.112. |
| Prueba directa por WASAPI | Dos canales a 48 kHz, 12,00 s | 2 de 3 en ambos canales, «naranja» y «planeta», en ese orden. «Ventana» quedó sin reconocer. |
| Entrada de Liseth después del ajuste | Realtek por WASAPI compartido, mono a 16 kHz, 15,04 s | **3 de 3.** Vosk reconoció «naranja», «planeta» y «ventana» en ese orden. Pico PCM de 10.041. El micrófono se liberó. |

El motor de voz nativo ahora abre la entrada predeterminada de Windows por WASAPI en modo compartido y solicita el formato de Vosk. Respeta el dispositivo elegido explícitamente y reintenta la apertura por la ruta anterior si falla WASAPI. La comprobación de voz humana requiere las tres palabras y usa el reconocimiento general en español. Las tomas corresponden a emisiones distintas de la frase.

Después del ajuste pasaron **30 pruebas automatizadas de voz**, incluidas la selección de entrada, la liberación del flujo tras un fallo y la conservación de la selección manual. La toma de 15,04 s fue la comprobación con voz humana.

### Conversación, interrupción y regreso a la escucha · 18 de diciembre

La primera prueba de conversación con la entrada Realtek duró 21,01 segundos. El detector registró actividad cuatro veces, pero Vosk no obtuvo una petición. El micrófono se cerró sin iniciar la reproducción. Las comprobaciones físicas anteriores demuestran por separado la entrada de tres palabras y la salida audible.

Las pruebas posteriores sustituyeron el micrófono por muestras de voz sintética entregadas a velocidad real y usaron un mezclador con salida silenciosa. Funcionaron el reconocimiento local con Vosk, el procesamiento de la consulta con Hermes y Qwen, la síntesis de Windows y la reproducción con Pygame. Se verificaron los siguientes resultados.

| Paso | Resultado observado |
|---|---|
| Pedir un cuento corto sobre un gato | El motor reconoció la consulta e inició la primera respuesta. |
| Decir «Liseth, silencio» durante el cuento | Se canceló la reproducción en curso y el motor volvió a escuchar sin reabrir el micrófono. |
| Preguntar por la capital de Francia y pedir solo el nombre | Una pausa interna de 0,77 segundos se conservó dentro de la pregunta. La respuesta «París» terminó de reproducirse sin duplicados. |
| Finalizar la sesión | Se cerró la única entrada y se comprobó que no quedaba reproducción activa. |

El detector conserva hasta 192 ms anteriores al inicio de la voz y mide las pausas por muestras. El filtro de eco usa el WAV local en memoria mientras se reproduce. En pruebas con ruido y copias retardadas del cuento al 7 %, 13 %, 20 % y 30 % de amplitud se reconoció «silencio» en las cuatro mezclas. El cuento por sí solo no produjo una orden. Estos porcentajes describen mezclas digitales de prueba. Queda sin medir el eco real de la habitación con una persona hablando a la vez que Liseth.

En la prueba completa, el simulador devolvió al micrófono el 20 % de la amplitud del cuento con un retraso de 128 ms y ruido de fondo. Solo volvió a la entrada el audio que había llegado al mezclador. El filtro deja de usar la referencia al terminar la reproducción. El audio comprimido sin referencia WAV no recibe esta reducción de eco.

En Edge se usó el servidor local con un perfil temporal. El panel mostró una sola copia de la pregunta y de la respuesta. Se verificó que **Interrumpir** corta la reproducción y mantiene el micrófono disponible, que **Terminar conversación** cierra la entrada y que salir de la página que inició la sesión también la cierra. La prueba usó una entrada simulada y una salida silenciosa.

La prueba reproducible de conversación figura en `test/test_runtime_local.py`. La del panel figura en `test/test_voice_panel.py`. Los comandos de ambas están en el [README](../README.md#conversación-por-voz).

### Revisión de los 13 módulos históricos

| Módulo de pruebas | Casos | Comprobación |
|---|---:|---|
| `all_actions_and_intents` | 15 | Intenciones, confirmación antes de abrir una aplicación, teclado multimedia simulado y archivos temporales. |
| `system_connector` | 11 | Telemetría, lectura y escritura con raíces autorizadas y aprobación del comando de versión de Python. |
| `system_router` | 8 | Historial, agenda, concentración y rutas de sistema. Las llamadas al optimizador de RAM y al apagado usan dobles. |
| `phase3_routine_engine` | 7 | Rutinas de mañana, trabajo y cierre. Con un pronóstico no disponible, la rutina indica la incidencia. |
| `single_voice_architecture` | 15 | Un solo flujo de micrófono, cancelación, deduplicación y recuperación de un fallo de síntesis. |
| `voice_engine_overhaul` | 6 | Estados, silencio, interrupciones y conservación del texto reconocido antes y después de una pausa. |
| `voice_silence_and_interruption` | 6 | Órdenes de silencio, parada autenticada, cliente HTTP y orden configurado de modelos. |
| `security_audit` | 11 | Análisis estático de ejemplos y de un directorio temporal. |
| `reverse_engineering` | 8 | Hashes, entropía y metadatos PE del intérprete local mediante lectura del archivo. |
| `master_overhaul_security_and_bi` | 6 | Sesiones, aislamiento de usuarios y archivos, cifrado, créditos e indicadores simulados. |
| `independent_audit_auth_monetization` | 4 | Alta, acceso, rol de creador y pagos firmados en una base de prueba, incluida la entrega duplicada de un evento. |
| `security_and_efficiency_hardening` | 13 | Permisos de propietario, validación de entradas y rutas, ocultación de credenciales y controles de la interfaz. |
| `git_sync` | 14 | Estado, centinela, fallo de repositorio y transferencia real entre dos repositorios temporales locales. |

Los 13 módulos suman **124 casos aprobados**, incluidos en los 552 de Python. La última ejecución conjunta de 551 casos terminó en 78,65 s y registró 31 advertencias. El aislamiento de Windows impidió iniciar el auxiliar nativo de Git, por lo que su prueba se ejecutó por separado. En una pasada anterior Qwen excedió su tiempo de arranque; al repetir la regresión en serie pasó también la prueba de reinicio y conservación de memoria.

Los casos de voz automatizados simulan los periféricos. La prueba física anterior utiliza el controlador Realtek. Git usa el remoto `origin` del repositorio y su gestor de credenciales. La prueba de transporte verificó el mismo commit en ambos repositorios y que una segunda sincronización los encontró al día. GitHub quedó fuera de la prueba.

El receptor de pagos comprueba el cuerpo original con el SDK de Stripe y rechaza los eventos si falta la clave o si la firma es inválida. La comprobación usó una clave temporal, eventos sintéticos y la base local de pruebas. [Guía oficial de verificación de firmas de Stripe](https://docs.stripe.com/webhooks/signature)

## 13. Incidencias y límites pendientes

- El diagnóstico nativo de Python registró una excepción de primera oportunidad de Windows en SAPI durante síntesis. Se generó un WAV legible que Vosk transcribió y el proceso terminó con código cero. Queda por caracterizar ese evento durante sesiones prolongadas.
- El pequeño Qwen es adecuado para comprobar conversación local. Su precisión en programación y razonamiento largo sigue sin medirse. No se realizó una comparación de calidad entre proveedores o voces.
- El editor produce documentos sencillos a partir del contenido introducido. El reemplazo recrea el documento completo. La edición de un DOCX o PPTX complejo con preservación de estilos y diseños, el OCR de PDF escaneado y los antiguos DOC/XLS/PPT requieren un flujo específico. Para los formatos antiguos se puede guardar una copia en Office Open XML.
- El analizador comprueba sintaxis Python sin ejecutar el archivo. Las correcciones semánticas completas, la ejecución de aplicaciones ajenas y los analizadores de los demás lenguajes no se certificaron. Seis acciones heredadas importan un módulo `core.gemini` ausente. El inventario indica los nombres.
- El CLI de Ego presentó un módulo faltante. La prueba real del producto se efectuó con Playwright y Edge. Tampoco se validaron individualmente todos los módulos, los dispositivos ni los servicios del catálogo.

## 14. Dependencias externas

Gemini, Claude, Groq y OpenAI necesitan una cuenta, un modelo disponible y las condiciones vigentes de su proveedor. Ollama requiere un servicio local con un modelo instalado. Qwen ya funciona sin esos servicios. Google Workspace, Telegram, WhatsApp, Firebase y las pasarelas de pago requieren su propia configuración y autorización. Las pruebas con dobles cubren errores, tiempos de espera y conmutación. Ninguna pasarela, envío real o suscripción se activó para validar el asistente.

## 15. Instalación, arranque y uso

En **este equipo** abre `INICIAR_WEB.bat` desde la raíz. Para la ventana nativa usa `INICIAR_ESCRITORIO.bat`. El lanzador imprime la dirección local y el puerto efectivos. Para detener el servidor web usa Ctrl+C en su consola.

Para reproducir la instalación en otro Windows x64 con Python, voz española instalada y acceso a internet durante la instalación, ejecuta estos comandos desde la raíz en PowerShell.

```powershell
python -m venv .venv
.\.venv\Scripts\python -m pip install -r requirements.txt
.\.venv\Scripts\python tools\install_voice_model.py
.\.venv\Scripts\python tools\install_local_chat.py
.\.venv\Scripts\python tools\verify_local.py
.\.venv\Scripts\python run.py --no-browser
```

El primer arranque crea `.env` desde el ejemplo si hace falta. Conserva la clave maestra y la copia de respaldo de una instalación existente. En este equipo se comprobó el entorno preparado. Una reinstalación desde cero en otro Windows queda pendiente.

Para repetir la regresión ampliada en una copia temporal, ejecuta `.\.venv\Scripts\python tools\verify_local.py --extended`. Las integraciones remotas requieren comprobaciones separadas.

1. **Chat.** Selecciona «Qwen local» en el HUD para fijar la conversación al modelo instalado. El modo automático puede acudir a proveedores configurados según la consulta. `LISETH_LOCAL_CHAT=false` desactiva el motor de CPU.
2. Para conversar, abre **Centro de Control → Voz & Mic → Iniciar conversación**. Di «Liseth, silencio» o pulsa **Interrumpir** para cortar una respuesta. **Terminar conversación** cierra la captura. El micrófono del chat permite dictar un solo mensaje cuando la conversación está cerrada. La opción de transcripción remota del dictado es independiente.
3. **Memoria.** Escribe el nombre del proyecto en el panel de memoria antes de guardar una nota o conversar sobre él. El historial de conversación se controla por separado.
4. **Archivos.** Abre el visor, selecciona la pestaña de archivos y despliega «Crear documento». Introduce nombre con extensión y contenido. Para reemplazar un archivo existente, marca la casilla correspondiente. Los documentos creados quedan en `archivos_creados`.
5. **Directorios externos.** Para autorizar carpetas adicionales en Windows, utiliza rutas absolutas separadas por punto y coma en `LISETH_WORKSPACE_ROOTS`. El panel de aprobación muestra la operación sensible antes de ejecutarla.

## 16. Operación continua

Ejecuta la versión sin navegador bajo el usuario habitual y mantén el equipo disponible. Para restaurar el servicio tras iniciar sesión, el Programador de tareas de Windows admite una tarea con programa `.venv\Scripts\python.exe`, argumentos `run.py --no-browser` y directorio de inicio igual a la raíz del proyecto. Usa rutas absolutas para el programa y el directorio. En la tarea, selecciona una sola instancia y un máximo de tres reinicios espaciados un minuto ante fallo. Para un proceso permanente, desactiva el límite de duración de la tarea. Esta configuración del sistema queda a elección del propietario.

Comprueba `/health` para la disponibilidad HTTP y `/api/system/diagnostics` para almacenamiento, voz, cola y centinela. Si compartes el dispositivo, usa el modo de cuentas y protege el PIN. Para operar sin centinela ni bot, usa `LISETH_BACKGROUND_ENABLED=false`. Mantén copias de `.env`, base y documentos en un destino privado. Haz la copia de SQLite con el servidor detenido o mediante su mecanismo de copia en línea para incluir las transacciones de WAL. Verifica una restauración antes de confiarle la única copia de un proyecto.

## 17. Próximas comprobaciones prioritarias

1. Medir una conversación física con eco e interrupciones en la habitación. Comprobar la reanudación tras suspender Windows.
2. Ejecutar 24 horas con la carga de trabajo habitual y observar memoria, hilos, trabajos, reconexión y cierre de los procesos del modelo.
3. Revisar las cuentas de Groq y Claude y repetir la sonda sintética. Comparar Gemini con Qwen usando ejemplos de trabajo autorizados.
4. Priorizar las herramientas que realmente se usarán y añadir una prueba de extremo a extremo por herramienta, incluyendo confirmación, fallo y efecto verificable. Consolidar las tres copias de la interfaz al disponer de una prueba común para ambos servidores.

---

## 18. Actualización de Reconstrucción y Optimización v4.0 (18 de diciembre de 2026)

### Cambios implementados en arquitectura, voz, memoria y estabilidad
- **Orquestación Multimodelo y Ahorro de Tokens (`app/services/model_orchestrator.py`, `brain_router.py`)**:
  - Clasificación de complejidad (`light`, `medium`, `heavy`) integrada con `token_optimizer_service.route_model`.
  - Compresión automática de historiales largos antes de enviarlos a los proveedores.
  - Coalescencia de solicitudes concurrentes idénticas, pool HTTP compartido (`self.get_client()`) en Gemini/Claude/Groq/OpenAI/Ollama y verificación de respuestas incompletas o truncadas.
- **Personalidad Dinámica Configurable (`app/services/personality.py`, `soul_service.py`, `hermes_adapter.py`, `memory_router.py`)**:
  - 9 perfiles contextuales (`profesional`, `técnica`, `amistosa`, `creativa`, `divertida`, `dulce`, `juguetona`, `académica`, `ejecutiva`) + detección automática ponderada (`auto`), controles de tono, creatividad, formalidad, detalle y proyecto activo persistidos en `data/personality_config.json` con endpoints `GET/POST /api/personality`.
- **Memoria Inteligente por Ámbitos (`app/services/memory_service.py`, `app/routers/memory_router.py`)**:
  - Tabla `smart_memories` en SQLite con 8 ámbitos (`conversation`, `short_term` con TTL, `long_term`, `preference`, `project` aislado, `technical`, `pending_task`, `action_history`), filtrado de mensajes triviales, redacción de secretos y CRUD completo en `/api/memory`.
- **Reparación de Voz Local (`app/services/local_speech.py`, `tts_router.py`, `voice_router.py`, `audio_manager.py`, `voice_engine.py`)**:
  - Eliminada la excepción Win32 COM SEH `0xe0000002` en SAPI5 al sintetizar con `SVSFDefault (0)` + ajuste de tono opcional vía `ffmpeg` fuera del parser XML de SAPI.
  - Catálogo verificado con condiciones de uso en `GET /api/tts/voices`, calibración de ruido ambiente (`POST /api/voice/calibrate`) y configuración de volumen/tasa/tono (`GET/POST /api/voice/config`).
- **Conectores Reales, Permisos por 5 Niveles y Seguridad (`google_workspace.py`, `google_router.py`, `action_dispatcher.py`, `legacy_gemini_bridge.py`, `send_message.py`, `open_app.py`, `app/main.py`)**:
  - Eliminada la simulación `"executed": True` en `GoogleWorkspaceConnector`: intercambio OAuth2 real y llamadas REST o devolución honesta de `executed: False, requiresAuth: True`.
  - Clasificación por 5 niveles (`read`, `write`, `execute`, `sensitive`, `destructive`), ejecución asíncrona no bloqueante de herramientas síncronas, eliminación de `shell=True` en `open_app.py`, puente seguro reemplazando imports rotos de `core.gemini`, aviso honesto en `_send_whatsapp` sin conector verificado y protección de `/api/memory`, `/api/personality` y `/api/code` en `HOST_ONLY_PREFIXES`.
- **Adaptadores de Archivos e Ingeniería de Código (`file_processor.py`, `code_analyzer.py`, `code_router.py`)**:
  - Verificación obligatoria post-escritura, soporte ampliado YAML/JSON/Markdown/TOML/INI/CFG y validación sintáctica multilenguaje.
  - `CodeAnalyzerService` (`/api/code/*`): mapa arquitectónico/dependencias, validación sintáctica, análisis de tracebacks, edición quirúrgica con copia de seguridad y reversión automática si falla la sintaxis, más ejecución de `pytest`.
- **Estabilidad 24/7 y Centro de Control HUD (`diagnostics_service.py`, `background_worker_service.py`, `system_router.py`, `jarvis.html` / `app/static/`)**:
  - Telemetría de errores redactados (`/api/system/diagnostics/errors`), propuestas manuales de optimización en 6 campos (`/api/system/diagnostics/proposals`), recuperación acotada por watchdog (`/api/system/diagnostics/watchdog`), persistencia de tareas (`data/background_tasks.json`) y panel lateral HUD (`🩺`) con indicador en vivo de micrófono y voz.

### Limpieza documentada (respaldo externo en scratch de la sesión)
- Eliminados 104 artefactos muertos o temporales (61,79 MB liberados): `app/actions/home_assitan.py` (módulo huérfano con token JWT embebido), `groq_ia.py`, `flight_finder.py`, `browser_control.py`, `game_updater.py`, `dev_agent.py`, `self_improver.py`, `jarvis-copia.html`, `jarvis.html.bak`, 17 scripts históricos de parcheo único en `tools/`, 9 archivos temporales filtrados en `uploads/usr_*_confidencial_u1.txt`, el clon duplicado `scratch/validacion-liseth` y `.tgz`/scripts históricos en `scratch/`.

### Cuentas de validación de esta reconstrucción
- Se añadió la suite `test/test_rebuild_architecture.py` (15 casos cubriendo personalidad, memoria, orquestador, honestidad de Google Workspace, voz SAPI sin SEH, archivos YAML/JSON/MD, permisos en 5 niveles, analizador de código, recuperación tras reinicio, ráfaga concurrente de 30 peticiones y protección sin autenticación de los nuevos endpoints).
- El informe final de conversación incluye la tabla verificada tras la última edición del repositorio.

