# Registro de Cambios (Changelog)

Todos los cambios notables en este proyecto serán documentados en este archivo.
El formato se basa en [Keep a Changelog](https://keepachangelog.com/es-ES/1.0.0/) y este proyecto se adhiere a [Semantic Versioning](https://semver.org/lang/es/).

---

## [Sin publicar] - 2026-12-19

- Qwen reduce las repeticiones durante el diálogo de voz. Si la respuesta queda vacía o se corta por longitud, Liseth intenta generarla una vez más sin reenviar el audio. Las pruebas incluyen el caso de repetición con el modelo ya cargado y un corte deliberado con audio sintético.
- El panel de conversación permite autorizar Google durante una sola sesión si falta el reconocimiento local. El permiso se borra al pausar o cerrar. Se ajustó la detección de pausas tras nombres cortos y se añadió una prueba separada de conversación con dos interrupciones, eco y voz sintética.
- La ruta de Google sin Vosk usa HTTPS y la edición local de SpeechRecognition que carga AIFF bajo demanda. Se añadió un ensayo en línea separado con voz sintética y control de consentimiento.
- Compatibilidad verificada con Python 3.14, HTTPX2 y Google GenAI 2.34.0. El modo `--strict-warnings` detecta regresiones de compatibilidad en pytest.
- El reconocimiento local y la referencia de eco trabajan con audio PCM. Las conexiones de SQLite para memoria y autonomía se cierran al salir de cada transacción.
- Corregidos los 255 avisos de Pyflakes en 105 archivos de la aplicación. El control local detecta cualquier aviso nuevo en `app`.
- Las capturas de diagnóstico de código se procesan en memoria, sin crear archivos PNG en el escritorio.
- La cola conserva trabajos activos aunque haya más de cien registros recientes. Protege el historial ilegible y rechaza nuevas operaciones que no puede guardar.
- El supervisor comprueba que el hilo anterior haya terminado antes de iniciarse otra vez. Los contadores de objetivos, incidencias y avisos incluyen todas las filas.
- El panel distingue una parada en curso, un ciclo omitido por pausa y un guardado parcial. Una carpeta inválida conserva la configuración anterior de carpetas.
- Las mediciones aisladas tienen nombre exclusivo, huella del código, intervalos registrados y comprobaciones de la cola, SQLite y el agente de optimización. Se pueden consultar con `tools/soak_status.py`.

## [Sin publicar] - 2026-12-18

- Conexión de Windows Proximity a lectura NDEF y escritura de vCard. Inventario PC/SC, cierre por cancelación, control de tamaño y tiempo de espera.
- Eliminación de recibos automáticos, desbloqueo por UID, claves de ejemplo, transmisión de contraseñas por NFC y aparentes validaciones fiscales. Borradores locales identificados como tales.
- Adaptador de pruebas de Stripe Terminal con referencia única, eventos firmados y conciliación. Faltan credenciales para validar el sandbox. Se bloquea el otorgamiento de beneficios y reembolsos sin confirmación.
- Cola autónoma con reserva exclusiva y cancelación transaccional sin tope de 500. Rechazo de resultados sin evidencia. Catálogo de capacidades y controles locales.
- Se preservan los datos y saldos previos. Para comprobar alcance, advertencias y pruebas véanse [TEST_REPORT.md](TEST_REPORT.md) y [NFC_PAYMENT_DIAGNOSTIC.md](NFC_PAYMENT_DIAGNOSTIC.md).

## [8.0.0-intelligence] - 2026-12-22

### Añadido y Corregido — LISETH 8.0 Personal Intelligence, Decision Engine y Firebase
- **Motor de Inteligencia Personal y Decisiones (`app/intelligence/`, `app/routers/intelligence_router.py`)**:
  - Persistencia aislada en `data/intelligence.sqlite3` (SQLite WAL) y trazas `opentelemetry-api`.
  - Procedimiento estructurado de 10 pasos con matriz heurística configurable, aprobación humana obligatoria en dominios de alto impacto, oportunidades proactivas deduplicadas (8 estados), planificación estratégica incremental enlazada a `TaskScheduler`, análisis de 4 escenarios marcado como estimación y aprendizaje esperado vs real sin auto-modificar producción.
- **Integración Firebase Segura (`app/integrations/firebase_bridge.py`, `firestore.rules`, `storage.rules`, `remoteconfig.template.json`, `functions/index.js`, `firebase.json`)**:
  - **Corrección crítica de seguridad en `app/services/saas_service.py`:** `authenticate_with_firebase` ahora verifica criptográficamente `firebase_id_token` con `google.oauth2.id_token.verify_firebase_token` (RS256, `aud=liseth-saas-ai`, `iss`, `exp`), derivando siempre el UID del token verificado y rechazando tokens forjados o `firebase_uid` spoofeado (`401`).
  - `firestore.rules` (autorada vía `firestore-rules-author`), `storage.rules` (privado por usuario/workspace, máx. 25 MiB, sin `.env`), `remoteconfig.template.json` sin secretos, esqueleto idempotente `functions/index.js` (no desplegado, requiere plan Blaze) y configuración de `emulators` en `firebase.json`.
- **Interfaz, pruebas y documentación**:
  - Pestaña **Inteligencia 8.0** (`#liseth-pane-intelligence`) en `index.html` (sincronizada con `jarvis.html` y `app/static/index.html`), suite `test/test_intelligence_engine.py`, actualización de `test_saas_platform.py`, auditoría, roadmap tecnológico y 13 documentos técnicos.

---

## [7.0.0-knowledge] - 2026-12-22

### Añadido — LISETH 7.0 Knowledge Intelligence Engine (`app/knowledge/`)
- **Ingestión, índice FTS5 + vectorial y búsqueda híbrida (`store.py`, `embeddings.py`, `ingestion.py`, `search.py`)**:
  - Pipeline de 12 etapas sobre `data/knowledge.sqlite3` (SQLite WAL + FTS5 BM25 `unicode61 remove_diacritics 2` + vectores `numpy float32` `local-hash-ngram-v2-1024`, coste `\$0`).
  - Adaptadores para PDF (`pypdf` + OCR local fallback), DOCX, XLSX, PPTX, HTML (sin `<script>/<style>`), Markdown, CSV/TSV, JSON, YAML, XML, código fuente e imágenes/Office legado.
  - Redacción de secretos, sanitización anti prompt-injection, dedup SHA-256, versionado, eliminación en cascada y fusión híbrida `RRF k=60` con impulso para identificadores exactos y abstención calibrada.
- **Grafo de conocimiento, GraphRAG, contradicciones y memoria evolutiva (`search.py`, `lifecycle.py`, `engine.py`)**:
  - 14 tipos de entidad, 11 relaciones con evidencia obligatoria (`verified`, `probable`, `inferred`, `pending_review`), recorrido BFS acotado filtrado por ACL, `ContradictionDetector`, memoria de 7 niveles con sustitución histórica (`supersedes_id`), `ProjectKnowledgeEngine` (AST Python incremental + símbolos JS/TS), `ResearchEngine` y `KnowledgeEvaluator` (`Recall@K`, `Precision@K`, `MRR`, abstención, `acl_leaks`).
- **Integración, API, UI y documentación**:
  - Router `/api/knowledge/*` (`HOST_ONLY_PREFIXES`), inyección segura `<UNTRUSTED_KNOWLEDGE_EVIDENCE>` en `BrainRouter`, sincronización de metadatos hacia `IntelligenceNetwork`, pestaña **Conocimiento** (`#liseth-pane-knowledge`) con explorador SVG real en `index.html` (sincronizada con `jarvis.html` y `app/static/index.html`), suite `test/test_knowledge_engine.py`, auditoría, coordinación y 14 documentos técnicos.

---

## [5.1.0-network] - 2026-12-22

### Añadido — LISETH Intelligence Network (`app/network/`)
- **Red privada multidispositivo confianza cero (`store.py`, `security.py`, `transport.py`, `hub.py`, `app/routers/network_router.py`)**:
  - Identidad criptográfica asimétrica por nodo (Ed25519 + X25519) cifrada en reposo con AES-256-GCM en `data/network.sqlite3` (SQLite WAL).
  - Vinculación segura de un solo uso (`liseth-pair://v1`), firma mutua canónica, defensa anti-replay persistente, rotación de `token_version`, revocación inmediata con cancelación de tareas y límite de tráfico por nodo.
  - Adaptadores de transporte intercambiables (`local`, `private_http` con TLS obligatorio fuera de loopback salvo red privada explícita, y `relay` honesto no configurado).
- **Sincronización incremental E2E, memoria multidispositivo y workspaces (`sync.py`)**:
  - Delta incremental por `seq`, 11 políticas de conflicto por entidad (sin LWW global ciego), redacción de secretos, exclusión de `device_local`, cola offline duradera (`outbox`), RBAC colaborativo y bloqueos optimistas con TTL.
- **Transferencias seguras y agentes distribuidos (`transfer.py`, `distributed.py`)**:
  - Transferencias por bloques con `zlib` opcional, verificación SHA-256 por bloque y total, reanudación, no sobrescritura por defecto y bloqueo de ejecutables/credenciales.
  - Ejecución remota exclusivamente de herramientas tipadas permitidas (sin shell arbitraria), selección inteligente por recursos/frescura/coste local, prevención de ciclos, cancelación e idempotencia.
- **UI, instalador de nodos, pruebas y documentación**:
  - Pestaña **Red 2.0** (`#liseth-pane-network`) en `index.html` (sincronizada con `jarvis.html` y `app/static/index.html`), CLI `tools/install_node.py`, suite real de dos nodos Uvicorn (`test/test_intelligence_network.py`), auditoría (`LISETH_NETWORK_AUDIT.md`), coordinación (`LISETH_NETWORK_AGENT_COORDINATION.md`) y 12 documentos técnicos.

---

## [4.1.0] - 2026-12-18

### Añadido — LISETH 3.0 Autonomous Core (`app/autonomous/`)
- **Núcleo autónomo integrado y persistente (`store.py`, `core.py`, `app/routers/autonomous_router.py`)**:
  - 12 tablas SQLite WAL (`auto_config`, `auto_goals`, `auto_tasks`, `auto_task_history`, `auto_events`, `auto_experiences`, `auto_notifications`, `auto_incidents`, `auto_skills`, `auto_projects`, `auto_budgets`, `auto_audit`) integradas al ciclo de vida de `app/main.py` con log rotativo (`data/autonomous_core.log`), parada de emergencia inmediata y recuperación automática de tareas huérfanas tras reinicio.
- **Coordinación, objetivos, eventos, planificación y scheduler (`goals.py`, `events.py`, `planner.py`, `scheduler.py`)**:
  - 10 objetivos iniciales acotados e idempotentes con revisión periódica (`continue`, `complete`, `pause`, `modify`, `wait_user`).
  - Detección de eventos *opt-in* en carpetas autorizadas con agrupación por `fingerprint`, enfriamiento y límite de tasa (sin captura continua de pantalla, teclado ni micrófono).
  - `DecisionEngine` determinista local (`0 tokens`) y `AutonomousPlanner` DAG idempotente conectado a un `TaskScheduler` de 9 estados con back-off exponencial acotado y detección de tareas bloqueadas.
- **10 agentes reales, seguridad 1–4 y presupuestos (`agents.py`, `security.py`)**:
  - `supervisor`, `developer`, `research`, `file`, `auditor`, `optimizer`, `memory`, `system_monitor`, `task_manager` y `skills_manager` cargados bajo demanda con prevención de delegación circular y profundidad máxima `3`.
  - Niveles de autonomía `OBSERVER` (1) a `AUTONOMOUS_OPERATIONS` (4), 6 permisos (`READ`, `WRITE`, `EXECUTE`, `NETWORK`, `MONITOR`, `ADMINISTRATIVE`), bloqueo de autoelevación, sanitizador anti prompt-injection y control de presupuestos diarios/por agente/por tarea/RPM.
- **Memoria evolutiva, autodiagnóstico, skills, proyectos y alertas (`evolution.py`)**:
  - Distinción explícita entre hechos verificados e hipótesis (solo conocimiento verificado entra a largo plazo), 5 severidades (`CRITICAL`–`INFORMATIONAL`), recuperación segura, flujo de parche aislado con diff sin modificar producción, auditoría de skills locales sin autoinstalación remota, `WorkCompanion` *opt-in* y notificaciones agrupadas con horas silenciosas y silencio.
- **Panel Autonomous Control Center (`index.html`, `jarvis.html`, `app/static/index.html`)**:
  - Nueva pestaña **Autónomo 3.0** (`#liseth-pane-autonomous`) conectada a datos reales bajo `HOST_ONLY_PREFIXES`.
- **Documentación y pruebas (`LISETH_AUTONOMOUS_CORE.md`, `test/test_autonomous_core.py`, `tools/verify_local.py`)**:
  - Suite de 12 pruebas que cubren los 22 escenarios de aceptación de LISETH 3.0, además de la corrección de Allowlist de Nivel 2/3 en `security.py` y detección de `erroneous_end_tag` en `code_analyzer.py`.

---

## [4.0.0] - 2026-12-18

### Añadido y Reconstruido (Auditoría Integral, Modularización, Estabilidad 24/7 y Seguridad)
- **Orquestador Multimodelo (`app/services/model_orchestrator.py`, `brain_router.py`)**:
  - Clasificación de consultas por complejidad (`light` / `medium` / `heavy`) y compresión automática de historiales largos mediante `token_optimizer_service`.
  - Coalescencia de solicitudes concurrentes idénticas, reutilización del cliente HTTP compartido (`self.get_client()`) en todos los proveedores (Gemini, Claude, Groq, OpenAI, Ollama) y verificación de respuestas incompletas/truncadas (`max_tokens`, `length`, bloques de código sin cerrar).
- **Personalidad Dinámica Configurable (`app/services/personality.py`, `soul_service.py`, `hermes_adapter.py`, `app/routers/memory_router.py`)**:
  - Perfiles contextuales completos (`auto`, `profesional`, `técnica`, `amistosa`, `creativa`, `divertida`, `dulce`, `juguetona`, `académica`, `ejecutiva`) con detección automática ponderada, persistencia en `data/personality_config.json`, control de temperatura y endpoints `GET/POST /api/personality`.
- **Memoria Inteligente por Ámbitos (`app/services/memory_service.py`, `app/routers/memory_router.py`)**:
  - Almacenamiento SQLite separado en 8 ámbitos (`conversation`, `short_term` con TTL, `long_term`, `preference`, `project`, `technical`, `pending_task`, `action_history`), aislamiento estricto entre proyectos, filtrado de relleno y redacción automática de secretos (`API keys`, `JWT`, claves privadas).
- **Reparación Crítica del Sistema de Voz (`app/services/local_speech.py`, `audio_manager.py`, `voice_engine.py`, `tts_router.py`, `voice_router.py`)**:
  - Eliminada la excepción Win32 COM SEH `0xe0000002` en Windows SAPI5 reemplazando el parser XML `<pitch>` por `SVSFDefault (0)` + ajuste de tono opcional seguro vía `ffmpeg` subproceso.
  - Exposición honesta de voces verificadas y sus licencias en `GET /api/tts/voices`, calibración real de ruido ambiente (`POST /api/voice/calibrate`) y control de volumen/tasa/tono (`GET/POST /api/voice/config`).
- **Seguridad y Conectores Reales (`app/connectors/google_workspace.py`, `google_router.py`, `action_dispatcher.py`, `legacy_gemini_bridge.py`, `send_message.py`, `open_app.py`)**:
  - Eliminada la simulación falsa `"executed": True` en Google Workspace: intercambio OAuth2 real y llamadas REST a Gmail/Calendar/Tasks/Drive o reporte honesto `requiresAuth: True` si falta autorización.
  - Política de permisos de 5 niveles (`read`, `write`, `execute`, `sensitive`, `destructive`) en `ActionDispatcher`, ejecución asíncrona no bloqueante de herramientas síncronas mediante `run_in_executor`, eliminación de `shell=True` en `open_app.py` y puente seguro reemplazando imports rotos de `core.gemini`.
  - WhatsApp offline sin driver verificado ya no simula envío por pulsaciones ciegas; devuelve aviso explícito.
- **Gestión Universal de Archivos y Analizador de Código (`app/actions/file_processor.py`, `app/services/code_analyzer.py`, `app/routers/code_router.py`)**:
  - Soporte ampliado y verificación post-escritura para YAML (`to_json`), JSON (`to_yaml`), Markdown (`to_html`, `to_docx`, `to_pdf`), TOML/INI/CFG y validación sintáctica multilenguaje.
  - Nuevo servicio `CodeAnalyzerService` (`/api/code/*`): arquitectura/dependencias internas, sintaxis, análisis de tracebacks, parcheo quirúrgico con respaldo y reversión automática si rompe sintaxis, y ejecución controlada de `pytest`.
- **Estabilidad 24/7, Telemetría y Watchdog (`app/services/diagnostics_service.py`, `background_worker_service.py`, `system_router.py`, `app/main.py`)**:
  - Buffer centralizado de errores redactado (`GET/DELETE /api/system/diagnostics/errors`), informes estructurados de 8 campos, propuestas de mejora de 6 campos con aprobación manual obligatoria y recuperación acotada por watchdog (`POST /api/system/diagnostics/watchdog`).
  - Persistencia de tareas en segundo plano (`data/background_tasks.json`) con detección honesta de trabajos interrumpidos tras reinicio.
- **Interfaz Cyber-HUD Actualizada (`jarvis.html`, `index.html`, `app/static/`)**:
  - Nuevo Centro de Control lateral (`🩺`) con pestañas `Monitor 24/7`, `Personalidad`, `Memoria`, `Voz & Mic` y `Código`, además de selector de personalidad e indicador visual en vivo de micrófono activo / liseth hablando vía SSE.

### Eliminado y Limpiado (con respaldo previo en scratch fuera del repositorio)
- Eliminado `app/actions/home_assitan.py` (módulo huérfano con token JWT embebido en texto plano).
- Eliminados módulos huérfanos no referenciados (`app/actions/groq_ia.py`, `flight_finder.py`, `browser_control.py`, `game_updater.py`, `dev_agent.py`, `self_improver.py`), copias HTML obsoletas (`jarvis-copia.html`, `jarvis.html.bak`), 17 scripts históricos de parcheo único en `tools/`, 9 artefactos temporales de pruebas filtrados en `uploads/` y 61+ MB de clones/temporales duplicados en `scratch/`.

---

## [3.0.0] - 2026-11-15

### Añadido (Arquitectura de Voz Única, Seguridad 2FA de Inicio, Optimización Móvil, Obsidian Vault y SaaS Firebase)
- **Arquitectura de Voz Única Oficial (`app/services/audio_manager.py`)**:
  - Implementación de `LisethAudioManager` singleton con control de concurrencia y Mutex de reproducción.
  - Asignación de la voz oficial inmutable `es-CO-SalomeNeural` (Edge-TTS) con acústica cálida y melodiosa colombiana.
  - Eliminación y neutralización de rutas redundantes en frontend (`window.speechSynthesis` y Windows SAPI).
  - Deduplicación algorítmica por hash MD5 en ventana de 2.0 segundos para impedir locuciones dobles o ecos.
  - Integración de `LisethMicrophoneManager` con posesión exclusiva del hardware y supresión de colisiones de captura.
- **Sincronización Silenciosa de Hermes AI (`app/services/hermes_orchestrator.py`)**:
  - Hermes Agent y sus 8 Named Bots razonan en segundo plano en silencio absoluto, delegando la síntesis vocal a Liseth.
  - Secuencia de estados de 16 fases (`IDLE` -> `SPEAKING`) con Barge-In ultra-rápido (< 40ms) ante la voz del usuario.
- **Seguridad de Inicio (2FA) & Código de Verificación Obligatorio (`app/routers/auth_router.py`)**:
  - Incorporación de campo obligatorio `launch_code` en inicio de sesión y registro para comprobar la identidad del operador al iniciar.
  - Validación en tiempo constante contra `JARVIS_ACCESS_PIN` para el Creador (Señor Santiago) y contra código personal para usuarios.
  - Endpoint público exento `POST /api/auth/verify-launch-code`.
  - Supresión del auto-login silencioso: la app y la web siempre exigen autenticación y código de inicio al arrancar.
- **Optimización Integral para Celulares Inteligentes (`index.html`)**:
  - Viewport dinámico adaptativo (`interactive-widget=resizes-content`) para teclado virtual en smartphones.
  - Prevención de auto-zoom en iOS Safari mediante `font-size: 16px !important;` en todos los inputs y controles.
  - Diseño responsivo de 1 columna vertical en pantallas de 320px a 480px, eliminando desbordamientos horizontales.
  - Touch targets ergonómicos de al menos 44px (estándares Apple/Google).
  - Desbloqueo proactivo de `AudioContext` en el primer toque de pantalla y salvaguardas amigables de permisos para micrófono en redes locales.
- **Bóveda Inteligente de Conocimiento Obsidian (`Knowledge/` y `.obsidian/`)**:
  - Conversión del proyecto en un Vault estructurado con Centro de Mando en `Knowledge/00 - HOME/PROJECT COMMAND CENTER.md`.
  - MOCs especializados (Architecture, AI Ecosystem, Business & Revenue, Security & Privacy) y protocolo de contexto progresivo de 5 niveles para Antigravity.
- **Plataforma SaaS Multi-Tenant y Vinculación Soberana Firebase (`app/services/saas_service.py`)**:
  - Portal Onboarding Gate con vinculación obligatoria al proyecto Google Firebase del Creador (`liseth-saas-ai`).
  - Protección Soberana CREATOR: solo el Señor Santiago puede editar la configuración de Firebase con su PIN maestro.
  - API Keys de IA propias por usuario (Google Gemini, Groq, OpenAI, Claude) cifradas en reposo con AES-256-GCM.
  - Jerarquía de planes comerciales activos (STARTER, PRO, BUSINESS, ENTERPRISE) y pasarelas de pago (Stripe, Wompi, Bold, Nequi, Daviplata, PSE, Cripto).
- **Manual Ejecutivo PDF v3.0 (`tools/generate_manual_pdf.py` y `Manual_Liseth.pdf`)**:
  - Expansión a 43 secciones ejecutivas cubriendo todos los nuevos motores y arquitecturas de vanguardia.

---

## [2.4.0] - 2026-10-12

### Añadido (Fase 4 — Control de Costes, Modelos y Límites de Tokens)
- **Control y Bloqueo de Límite Diario de Tokens (`lib/ai/BrainRouter.js`)**:
  - Bloqueo preventivo de consultas cuando el consumo acumulado de hoy supera `DAILY_TOKEN_LIMIT` (por defecto 100,000 tokens, configurable en `.env` o en tiempo de ejecución).
  - Emisión de alerta preventiva inmediata vía WhatsApp/Telegram al alcanzar el umbral porcentual (`ALERT_THRESHOLD_PCT`, por defecto 80%).
  - Rollover diario automático (`checkDailyRollover`) que reinicia los contadores diarios (`input`, `output`, `costEstimate`) al cambiar la fecha, evitando acumulaciones interdiarias.
  - Excepción para llamadas críticas del sistema mediante bandera `bypassLimit`.
- **Parametrización Dinámica de Modelos**:
  - Modelo de Google Gemini configurable vía variable de entorno `GEMINI_MODEL` (soporte nativo para `gemini-2.0-flash`, `gemini-1.5-flash`, `gemini-1.5-pro`).
  - Modelo de Anthropic Claude configurable vía variable de entorno `ANTHROPIC_MODEL` (soporte nativo para `claude-3-5-sonnet-20241022`, `claude-3-5-haiku-20241022`, `claude-3-haiku-20240307`).
  - Posibilidad de anular o especificar modelo por llamada en las opciones del enrutador (`options.model`).
- **Estimación y Desglose Financiero de Costes (USD)**:
  - Tarifas de API oficiales integradas por 1,000 tokens (`DEFAULT_RATES`) con posibilidad de ajuste fino mediante variables de entorno (`GEMINI_INPUT_COST_PER_1K`, etc.).
  - Registro de costes en microdólares en cada invocación (`costEstimate`), acumulado en el día y en el mes.
  - Desglose contable independiente por cerebro (`byBrain.gemini` y `byBrain.claude`).
- **Servidor y Endpoints REST (`server.js`)**:
  - `GET /api/brain/status` y `GET /api/stats`: Devuelve informe unificado con cerebro activo, modelos, estadísticas de tokens, límites y estimación de costos en USD.
  - `POST /api/brain/limits`: Permite ajustar el límite diario y umbral de alerta en tiempo real.
  - Manejo de error `429 Too Many Requests` en `/api/brain/chat` al superar la cuota diaria, devolviendo métricas y aviso descriptivo.
- **Interfaz Gráfica (`jarvis.html`)**:
  - Modal de Cerebro actualizado con indicadores en vivo de los modelos activos de Gemini y Claude.
  - Monitor de costes en USD (día y mes) con desglose por cada IA.
  - Barra de progreso de consumo con cambios de color contextuales (azul cian normal, amarillo ámbar al 80%, rojo carmesí al 100%).
  - Alerta visual destacada cuando se supera el límite diario.
- **Suite de Pruebas Unitarias (`test/suite.js`)**:
  - 4 nuevas pruebas unitarias añadidas (22 pruebas en total, 100% de éxito) cubriendo rechazo 429 por límite diario, parametrización de modelos, cálculo exacto de costes por cerebro y rollover de medianoche.

---

## [2.3.0] - 2026-10-12

### Añadido (Fase 3 — Programador de Tareas y Mensajería WhatsApp/Telegram)
- **Programador de Tareas Persistente (`lib/scheduler/TaskScheduler.js`)**:
  - Motor de ejecución en segundo plano (`ticker` cada 30 segundos) con persistencia garantizada en disco (`data/scheduled_tasks.json`).
  - Tareas recurrentes preconfiguradas que sobreviven a reinicios del servidor:
    - *Resumen Matutino Ejecutivo*: Diario a las 08:00 AM con agenda, eventos y tareas pendientes vía WhatsApp/Telegram.
    - *Revisión Estratégica Semanal*: Lunes a las 08:30 AM con balance de metas y proyección semanal.
    - *Monitor de Eventos Próximos*: Cada 15 minutos alertando 15 min antes de cualquier cita de Google Calendar.
    - *Reporte de Salud y Conectividad*: Cada 60 minutos verificando estado de cerebro, tokens y conectividad.
  - Endpoints REST protegidos para gestión del programador en `server.js`:
    - `GET /api/scheduler/tasks`: Listado de tareas activas con su próxima fecha y hora de ejecución.
    - `POST /api/scheduler/tasks/update`: Creación o modificación de tareas programadas.
    - `POST /api/scheduler/tasks/delete`: Eliminación controlada de tareas.
    - `POST /api/scheduler/tasks/trigger`: Disparo manual inmediato de cualquier tarea.
- **Mensajería Proactiva e Interactiva (`lib/notifications/NotificationManager.js`)**:
  - **Cumplimiento Estricto de Política Meta WhatsApp (Ventana 24h)**:
    - Registro de marcas de tiempo en mensajes entrantes (`recordIncomingWhatsApp`).
    - Verificación automática de ventana de 24 horas (`isWithinWhatsApp24hWindow`).
    - Bloqueo preventivo de mensajes proactivos en texto libre fuera de la ventana de 24h, indicando el requisito de plantillas (*Message Templates*) pre-aprobadas para evitar penalizaciones en la API de Meta.
  - **Bot Interactivo de Telegram**:
    - Sondeo de mensajes sin dependencias externas (`_pollTelegramUpdates`).
    - Comandos nativos interactivos:
      - `/start`: Presentación del asistente Liseth y guía de comandos disponibles.
      - `/estado`: Reporte en vivo del cerebro activo, consumo de tokens de hoy, estado de Google Workspace y uptime.
      - `/resumen`: Consulta inmediata de agenda y eventos de Google Calendar.
    - Conversación libre bidireccional: Cualquier mensaje que no sea comando es procesado a través de `BrainRouter` respondiendo con la calidez y precisión de Liseth en el mismo chat.
  - **Webhooks en `server.js`**:
    - `GET /api/webhook/whatsapp`: Verificación estándar de webhook de Meta (`hub.mode`, `hub.challenge`, `hub.verify_token`).
    - `POST /api/webhook/whatsapp`: Recepción de eventos y mensajes entrantes de WhatsApp con actualización de ventana de 24 horas.
- **Suite de Pruebas Unitarias (`test/suite.js`)**:
  - 4 nuevas pruebas unitarias añadidas (18 pruebas en total) validando persistencia y cálculo cron de `TaskScheduler`, operaciones CRUD, política de 24 horas de Meta y comandos interactivos de Telegram con mock de `BrainRouter`.

---

## [2.2.0] - 2026-10-12

### Añadido (Fase 2 — Google Workspace Completo & Function Calling)
- **Expansión Completa de Google Workspace (`lib/connectors/GoogleWorkspaceConnector.js`)**:
  - Ampliación del catálogo de 7 a 28 herramientas disponibles para Function Calling de IA.
  - **Gmail**: Búsqueda avanzada (`google_search_emails`), lectura detallada de mensajes (`google_read_email`), respuestas automáticas en hilo (`google_reply_email`), archivado (`google_archive_email`), gestión de etiquetas (`google_label_email`) y eliminación a papelera (`google_delete_email`).
  - **Calendar**: Edición y reprogramación de eventos (`google_update_event`) y eliminación de eventos (`google_delete_event`).
  - **Tasks**: Marcar tareas como completadas (`google_complete_task`) y eliminación permanente (`google_delete_task`).
  - **Drive**: Búsqueda avanzada por texto/MIME (`google_search_drive_files`), lectura/exportación de archivos a texto o CSV (`google_read_drive_file`), subida de archivos multipart (`google_upload_drive_file`) y traslado de carpetas (`google_move_drive_file`).
  - **Docs**: Lectura de documentos (`google_read_doc`), creación (`google_create_doc`) y adición de texto (`google_append_doc`).
  - **Sheets**: Lectura de celdas y tablas (`google_read_sheet`), creación de libros (`google_create_sheet`) y adición de filas (`google_append_sheet_row`).
  - **Slides**: Lectura de diapositivas (`google_read_slides`), creación de presentaciones (`google_create_slides`) y creación de nuevas diapositivas (`google_add_slide`).
  - **Contacts (People API)**: Búsqueda rápida de contactos por nombre, email o teléfono (`google_search_contacts`) con fallback a conexiones de libreta.
  - **YouTube Data API v3**: Búsqueda de videos (`google_search_youtube`), listado de videos del canal autenticado (`google_list_my_youtube_videos`) y consulta de estadísticas de vistas, likes y comentarios (`google_get_youtube_video_stats`).
- **Seguridad en Acciones Sensibles (`AuditManager`)**:
  - Todas las operaciones destructivas o que envían/modifican datos de terceros (`send_email`, `reply_email`, `delete_email`, `create_event`, `update_event`, `delete_event`, `delete_task`, `upload_drive_file`, `move_drive_file`, `create_doc`, `append_doc`, `create_sheet`, `append_sheet_row`, `create_slides`, `add_slide`) marcadas estrictamente con `sensitive: true`.
  - Exigen confirmación interactiva en pantalla mediante `AuditManager.createPendingConfirmation` antes de su ejecución real.
- **Function Calling Permanente & Resiliente**:
  - Todas las herramientas se exponen permanentemente a Gemini y Claude independientemente de si Google está conectado o no.
  - Si el usuario solicita una acción de Google y no está vinculado, el sistema responde guiando al usuario a conectar su cuenta en el Dashboard de Servicios en lugar de fallar o quedarse mudo.
- **Pruebas Automatizadas en `test/suite.js`**:
  - 4 nuevas pruebas unitarias añadidas (14 pruebas en total) cubriendo catálogo de acciones, validación de marcas `sensitive`, comportamiento desconectado, URL OAuth con scopes mínimos y simulación de llamadas HTTP a YouTube y Docs.

---

## [2.1.0] - 2026-10-12

### Añadido (Fase 1 — Seguridad & Hardening)
- **Módulo de Autenticación (`lib/auth.js`)**:
  - Hashing seguro de PIN con `crypto.scrypt` (salt aleatorio de 16 bytes y clave derivada de 64 bytes).
  - Verificación en tiempo constante con `crypto.timingSafeEqual` para prevenir ataques de temporización.
  - Generación y verificación de tokens de sesión criptográficos firmados con HMAC-SHA256 (`sessionId.expiresAt.signature`).
  - Rate limiting en memoria por IP para mitigar ataques de fuerza bruta (máximo 5 intentos fallidos cada 15 minutos con cabecera `Retry-After`).
  - Helper `parseCookies` para procesar cabeceras `Cookie` en peticiones HTTP nativas.
- **Rutas de Autenticación en `server.js`**:
  - `POST /api/auth/login`: Autenticación por PIN y emisión de cookie segura `jarvis_session` (`HttpOnly; SameSite=Strict; Path=/; Max-Age=86400`).
  - `GET /api/auth/status`: Verificación del estado de sesión activa.
  - `POST /api/auth/logout`: Invalidación de sesión y revocación de cookie.
- **Middleware Global de Autenticación**:
  - Interceptación y protección de todas las rutas `/api/*` en `server.js`, bloqueando peticiones no autorizadas con código `401 Unauthorized` y bandera `authRequired: true`.
- **Validación Estricta de Claves en Tiempo de Arranque**:
  - Bloqueo preventivo (`process.exit(1)`) si `JARVIS_ACCESS_PIN` o `MASTER_ENCRYPTION_KEY` conservan valores inseguros o por defecto del `.env.example`.
- **Suite de Pruebas Automatizadas (`test/suite.js`)**:
  - Pruebas completas con `node:test` y `node:assert` cubriendo autenticación `scrypt`, sesiones HMAC, rate limiting, parser de cookies, cifrado AES-256-GCM, detección de manipulación de payloads, enrutamiento y failover con mocks en `BrainRouter`, y políticas de claves prohibidas.
- **Interfaz Gráfica (`jarvis.html`)**:
  - Pantalla modal de desbloqueo seguro con PIN (`#auth-modal`) con teclado numérico, feedback de errores y bloqueo en vivo.
  - Botón de bloqueo de sesión inmediato (`#btn-session-lock`) en la barra superior.
  - Manejo automático de re-autenticación cuando un endpoint responde con `401`.

### Cambiado
- **Política de CORS Restringida**:
  - Eliminado el comodín `Access-Control-Allow-Origin: *` de todos los endpoints y servido de archivos estáticos.
  - Origen restringido a coincidencia estricta con el host del usuario (`localhost`, `127.0.0.1` o IP de red local autorizada) con cabeceras `Access-Control-Allow-Credentials: true`.
- **Enlace de Red por Defecto**:
  - El servidor ahora escucha exclusivamente en `127.0.0.1` (`HOST`) para impedir accesos no autorizados desde la red local, permitiendo acceso externo solo si el usuario configura explícitamente `HOST=0.0.0.0` en `.env`.
- **Dependencias en `package.json`**:
  - Declaración explícita de campos `dependencies`, `optionalDependencies` (`edge-tts-universal`) y script `npm test`.
