# Auditoría funcional de LISETH

19 de diciembre de 2026 · base Git 64058c1 · versión documental 4.1.0 con correcciones locales

**OPERATIVO CON LIMITACIONES**. Funcionan la aplicación Python local, la cola de tareas, el registro de capacidades y los flujos probados de voz y archivos. El sensor de proximidad responde. No se verificó el intercambio físico con una etiqueta ni la aceptación de un pago externo.

## Evidencia y alcance

Se revisaron el estado de Git, 615 rutas de la base, las dependencias, el historial de auditoría y los cambios del núcleo autónomo. El [inventario regenerado](reports/INVENTARIO_LISETH.md) incluye 72 módulos de acciones, 89 servicios, 17 enrutadores, 3 conectores, 11 componentes de núcleo y 9 módulos autónomos, sin contar inicializadores. Se comprobaron 77 declaraciones al modelo y la resolución de los 241 nombres del registro síncrono, incluidos alias. Los recuentos se solapan. La inspección de código no implica haber ejecutado todas las acciones.

El mapa de ejecución para el propietario se consulta en `GET /api/system/capabilities`. Incluye servicio, dependencias, permiso base, conexión, limitaciones, última comprobación, ejecución y resultado observado en el proceso. REGISTERED refleja registro. RESPONSE indica que se recibió una respuesta y no certifica un efecto externo. El permiso se recalcula con los parámetros de cada acción. El diagnóstico de almacenamiento, proveedores y voz está en `GET /api/system/diagnostics`.

```mermaid
flowchart LR
    UI[Interfaz local] --> API[FastAPI y permisos]
    API --> VOZ[Micrófono y síntesis]
    API --> IA[Orquestador de modelos]
    IA --> A[Despachador y confirmaciones]
    A --> F[Archivos y aplicaciones]
    API --> C[Cola y supervisor]
    C --> DB[(SQLite de LISETH)]
    API --> N[WinRT o Web NFC]
    API --> T[Stripe Terminal de prueba]
    T --> L[(Registro separado)]
    T --> P[Stripe si está configurado]
```

## Estado por recorrido

| Módulo | Función | Estado real | Problema | Acción |
|---|---|---|---|---|
| Inicio | Web local con FastAPI | FUNCIONAL Y VERIFICADO | Tres entradas HTML podían divergir | Una fuente y dos copias verificadas por bytes. Edge abrió la interfaz con servidor aislado. |
| Node | Rutas históricas | FUNCIONAL CON LIMITACIONES | No tiene los nuevos servicios de hardware | Se conserva la compatibilidad. Usar Python para el recorrido completo. |
| Voz | Entrada, diálogo, parada y reanudación | FUNCIONAL CON LIMITACIONES | Falló una escucha espontánea | WASAPI y Realtek probados antes. Vosk, diálogo automatizado, interrupción y cierre en Edge. Pendiente conversación humana simultánea. |
| IA local | Qwen | FUNCIONAL CON LIMITACIONES | Prueba anterior de precisión de 1/3 | Inferencia y reinicio comprobados. Usar verificación adicional para razonamiento. |
| IA externa | Gemini, Groq, Claude, OpenAI, Ollama | PARCIALMENTE FUNCIONAL | Prueba anterior de Gemini 2/3. Groq respondió 401 y Claude indicó saldo insuficiente | Se conserva la selección de proveedor y el diagnóstico. Sin llamadas comerciales nuevas. OpenAI y Ollama sin confirmación actual. |
| Herramientas | Ejecución y auditoría | FUNCIONAL CON LIMITACIONES | Un resultado vacío podía anunciar éxito | Fallo explícito. Aprobación sin controlador queda sin ejecución. Los registros omiten parámetros y contenido. |
| Escritorio | Acciones sobre ventanas, teclado y procesos | PARCIALMENTE FUNCIONAL | Efectos externos dependen del programa y permisos | Casos con dobles y comandos locales de prueba. No se interrumpió el escritorio del usuario. |
| Autonomous Core | Plan, cola, memoria, reintento y cancelación | FUNCIONAL Y VERIFICADO | Doble toma posible y parada limitada a una página | Reserva condicional, rechazo de resultados sin evidencia y cancelación transaccional. La parada no mata procesos externos ya iniciados. |
| Agentes | Diez perfiles y herramientas locales | FUNCIONAL CON LIMITACIONES | No todos tienen proveedores o acciones externas probados | Se comprobaron permisos, herramientas, trazas, presupuesto y memoria. El supervisor comprueba presencia de evidencia, sin validación semántica universal. |
| Memoria y SQLite | Separación de usuarios, experiencias, recuperación | FUNCIONAL Y VERIFICADO | Riesgo de mezclar hipótesis y hechos | Casos de aislamiento y reinicio. Integridad en bases temporales. Sin migrar datos del propietario. |
| Código | Análisis, edición controlada y pruebas | FUNCIONAL CON LIMITACIONES | La sintaxis no cubre todos los fallos de negocio | Se verificaron Python, análisis web, respaldos y pruebas aisladas. Sin autoaplicar propuestas al entorno activo. |
| Archivos | Crear, leer y producir copias | FUNCIONAL CON LIMITACIONES | OCR, diseño complejo y formatos binarios dependen del entorno | Matriz inferior, rechazo de formato desconocido sin remitir su contenido a servicios externos. |
| NFC | Enumeración y suscripción de Windows | FUNCIONAL Y VERIFICADO | Navegador de escritorio sin Web NFC | PC/SC y WinRT reales. Dos aperturas y cierres. |
| NFC | Leer/escribir una etiqueta | NO VERIFICADO | Ninguna etiqueta disponible en el ensayo | Se conectó WinRT y Web NFC. Ver [diagnóstico](NFC_PAYMENT_DIAGNOSTIC.md). |
| Credencial | Acceso por UID | DEFECTUOSO en la base | Clave maestra precargada y autorización por identificador | Se retiró. Se conserva identificación sin privilegios. |
| Intercambio | URL temporal | FUNCIONAL CON LIMITACIONES | El token no transfería un archivo por sí mismo | Consulta HTTPS con aprobación y canje único. Alcance de sesión. |
| Pagos | Cobros de proximidad locales | SIMULADO en la base | Se generaban comprobantes sin proveedor | Se retiraron el temporizador, los enlaces inventados y el falso recibo. |
| Terminal | Intentos y conciliación externa | BLOQUEADO POR DEPENDENCIA EXTERNA | Faltan cuenta y lector de pruebas compatibles | Adaptador solo de prueba, control de estados y firma. |
| SaaS | Planes, recargas, reembolsos | FUNCIONAL CON LIMITACIONES | Antes se concedían beneficios desde el cliente | Sin confirmación se rechazan. Checkout comercial externo y efectos económicos pendientes de integración autorizada. |
| Facturación | Borrador local | FUNCIONAL Y VERIFICADO | Aparecía una validación fiscal inventada | Borrador probado en Edge sin CUFE ni validación DIAN. |
| HCE y tarjetas guardadas | Emulación y asociación a cuentas | NO IMPLEMENTADO | Sin integración de emisor o adquirente | Se mantienen fuera del flujo de etiquetas. |
| Mensajería, Spotify, YouTube y Google | Servicios de terceros | NO VERIFICADO | Dependen de cuenta y autorizaciones | Se probaron adaptadores locales. No se enviaron mensajes ni se usaron cuentas reales. |
| Ego | Automatización con su CLI | DESCONECTADO | Instalación anterior con módulo ausente | Playwright y Edge funcionaron para el panel. |
| Estabilidad | Servicio continuo | PARCIALMENTE FUNCIONAL | Dos ejecuciones interrumpidas por suspensión y una [medición de la revisión del 19](reports/estabilidad-86400s-revision-20261219.json) aún sin finalizar | Los informes distinguen la recuperación de una ejecución continua. |

## Archivos

| Tipo | Operación comprobada y límite |
|---|---|
| TXT, MD, CSV, TSV, JSON, XML, YAML, HTML, CSS, JavaScript, TypeScript, Python, Java, C, C++ | Escritura y lectura UTF-8 de prueba. No garantiza validez de un programa o de un esquema de datos. |
| DOCX y PPTX | Generación y sustitución de texto en copia. La prueba conserva el original. Sin certificación de fidelidad para todo diseño complejo. |
| XLSX | Libro sencillo con datos de texto. Las fórmulas introducidas como texto se conservan como texto. |
| PDF e imágenes | Documento, extracción y OCR en páginas sin texto. Límite local de 25 MB, 250 páginas y 20 páginas para OCR por documento. |
| DOC, XLS y PPT | Extracción con filtros de Windows, condicionada a los filtros instalados. |
| Audio y vídeo | WAV de prueba, transcripción y extracción real de fotograma MP4 con FFmpeg. Otros códecs pendientes de validación individual. |
| ZIP | Listado del contenido de un archivo temporal. No se ejecutan sus entradas ni se declara extracción universal. |

## Priorización y deuda

- **P0**. Se cerraron los falsos positivos comprobados en pago, identificación, confirmaciones, facturas y salida de contraseñas por NFC. Los registros históricos requieren revisión individual antes de tomar decisiones económicas. No se alteraron.
- **P1**. Quedan por verificar la etiqueta física, el proveedor en sandbox oficial, la conversación humana completa y las integraciones externas. El [informe anterior](reports/AUDITORIA_LISETH.md) conserva las mediciones físicas y la lista de los 13 módulos, incluidos en la regresión.
- **P2**. Completar una resistencia de 24 horas sobre la misma revisión, medir GPU si existe telemetría y validar recuperación de una caída real de red con el proveedor.
- **P3**. Revisar los módulos de negocio restantes. Se resolvieron los [255 avisos de Pyflakes en app](LISETH_TECHNICAL_IMPROVEMENTS.md). Se conservaron las simulaciones explícitas de cálculo como Monte Carlo. La búsqueda de TODO, FIXME, mock, fake, demo, placeholder, NotImplementedError y variantes de simulación genera falsos positivos en español, pruebas y campos de formulario. No se certifica ausencia universal de simulaciones.

Las versiones difieren por componente. La base del changelog es 4.1.0 y la API y package.json conservan 2.0.0. No se publicó una versión nueva.
