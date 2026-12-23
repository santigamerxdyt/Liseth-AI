# LISETH AI · 5.0.0 beta para Windows

La candidata local se instala desde el ZIP completo con **INSTALAR_LISETH.bat**. Abre **LISETH.bat** en la carpeta instalada. La sección de desarrollo describe el árbol de fuentes y mantiene las rutas de trabajo previas.

[Instalación](INSTALLATION_GUIDE.md) · [Primer inicio](USER_ONBOARDING.md) · [Operación](OPERATIONS_MANUAL.md) · [Recuperación](BACKUP_AND_RECOVERY.md) · [Estado de la versión](LISETH_PRODUCTION_READINESS.md)

> **Asistente personal de IA modular en Python (FastAPI) y JS/HTML** con orquestación multimodelo resiliente, personalidad contextual configurable, sistema de voz local/híbrido de un único canal activo, automatización con permisos por niveles, memoria inteligente aislada por proyectos, analizador de código y telemetría 24/7 con recuperación acotada.

---

## Arquitectura Principal (`app/`)

| Subsistema | Módulos clave | Responsabilidad |
|---|---|---|
| **Orquestador Multimodelo & IA** | `app/services/brain_router.py`, `model_orchestrator.py`, `token_optimizer_service.py`, `omniroute_gateway.py`, `local_chat.py`, `embedded_brain.py` | Enrutamiento por complejidad (`light`/`medium`/`heavy`), compresión de historial, detección de respuestas truncadas, coalescencia de llamadas concurrentes idénticas, pool HTTP reutilizable, conmutación ante fallos y respaldo local offline (`qwen-local` + motor embebido). |
| **Personalidad Dinámica** | `app/services/personality.py`, `soul_service.py`, `app/routers/memory_router.py` | 9 perfiles contextuales (`profesional`, `técnica`, `amistosa`, `creativa`, `divertida`, `dulce`, `juguetona`, `académica`, `ejecutiva`) más detección `auto` ponderada por contexto, con controles de tono, creatividad, formalidad, detalle y proyecto activo. |
| **Sistema de Voz y Audio** | `app/services/audio_manager.py`, `voice_engine.py`, `microphone_manager.py`, `local_speech.py`, `tts_service.py`, `speech_input.py` | Máquina de estados de 16 estados, singleton de audio sin superposiciones, deduplicación por hash, Barge-In / interrupción instantánea, calibración de ruido ambiente (`POST /api/voice/calibrate`) y síntesis offline Windows SAPI5 sin excepciones XML (`Microsoft Helena Desktop`). |
| **Memoria Inteligente** | `app/services/memory_service.py`, `app/routers/memory_router.py` | Persistencia SQLite separada en 8 ámbitos (`conversation`, `short_term` con TTL, `long_term`, `preference`, `project` aislado, `technical`, `pending_task`, `action_history`), filtrado de relleno, búsqueda, actualización, borrado y redacción automática de secretos. |
| **Automatización y Permisos** | `app/services/action_dispatcher.py`, `audit_manager.py`, `app/connectors/system_connector.py` | Política explícita de 5 niveles (`read`, `write`, `execute`, `sensitive`, `destructive`), confirmación previa del propietario para escritura/ejecución/borrado, ejecución en `ThreadPoolExecutor` sin bloquear el bucle asyncio y raíces autorizadas por `LISETH_WORKSPACE_ROOTS`. |
| **Google Workspace Real** | `app/connectors/google_workspace.py`, `app/routers/google_router.py` | Intercambio real de códigos OAuth 2.0 y llamadas HTTP REST para Gmail, Calendar, Tasks y Drive. Nunca simula éxito si falta un token OAuth válido (`executed: False, requiresAuth: True`). |
| **Gestión Universal de Archivos** | `app/actions/file_processor.py`, `app/services/document_writer.py`, `app/routers/files_router.py` | Lectura, creación y conversión con verificación post-escritura para PDF, DOCX, XLSX, PPTX, CSV/TSV, JSON, YAML, XML, TOML/INI/CFG, Markdown, código fuente, imágenes, audio/vídeo (FFmpeg) y listado de archivos comprimidos. |
| **Ingeniería de Código** | `app/services/code_analyzer.py`, `app/routers/code_router.py` | Mapa de arquitectura y dependencias internas, validación sintáctica multilenguaje, análisis de tracebacks con localización en código fuente, edición controlada con respaldo automático en `data/backups/code/` y reversión si falla la sintaxis, más ejecución segura de `pytest`. |
| **Estabilidad 24/7 y Monitor** | `app/services/diagnostics_service.py`, `background_worker_service.py`, `heartbeat_service.py`, `app/main.py` | Buffer acotado de errores con redacción de secretos, cola de tareas persistida en disco (`data/background_tasks.json`) con detección honesta tras reinicios, watchdog con back-off exponencial acotado y propuestas de auto-optimización sujetas a autorización manual. |
| **Interfaz Cyber-HUD** | `jarvis.html`, `index.html`, `app/static/` | Centro de Control lateral (`Monitor 24/7`, `Personalidad`, `Memoria`, `Voz & Mic`, `Código`, `Autónomo 3.0`), selector de modelos y personalidad, e indicador visual permanente cuando el micrófono o la voz están activos. |
| **Autonomous Core (LISETH 3.0)** | `app/autonomous/`, `app/routers/autonomous_router.py`, [`LISETH_AUTONOMOUS_CORE.md`](LISETH_AUTONOMOUS_CORE.md) | Supervisor central proactivo, `DecisionEngine`, planificador DAG idempotente, 10 objetivos persistentes, cola de 9 estados en SQLite WAL, 10 agentes especializados reales sin ciclos, memoria evolutiva (hechos vs hipótesis), autodiagnóstico con parches aislados, auditoría de skills locales, modo compañera de trabajo, notificaciones agrupadas, niveles de autonomía 1–4, presupuestos y parada de emergencia. |
| **Intelligence Network** | `app/network/`, `app/routers/network_router.py`, [`LISETH_NETWORK_ARCHITECTURE.md`](LISETH_NETWORK_ARCHITECTURE.md) | Red privada multidispositivo confianza cero (Ed25519 + X25519/AES-256-GCM, pairing un solo uso, anti-replay, revocación inmediata, sync E2E incremental, transferencias por bloques SHA-256, agentes tipados distribuidos y pestaña **Red 2.0**). |
| **Knowledge Intelligence Engine (7.0)** | `app/knowledge/`, `app/routers/knowledge_router.py`, [`LISETH_7_KNOWLEDGE_ARCHITECTURE.md`](LISETH_7_KNOWLEDGE_ARCHITECTURE.md) | Ingestión multiformato de 12 etapas, SQLite FTS5 BM25 + embeddings locales `1024d` (`\$0`), búsqueda híbrida `RRF k=60`, grafo con evidencia obligatoria, GraphRAG, contradicciones, memoria de 7 niveles, indexación AST incremental, evaluación IR y pestaña **Conocimiento**. |
| **Personal Intelligence & Firebase (8.0)** | `app/intelligence/`, `app/integrations/firebase_bridge.py`, [`LISETH_8_ARCHITECTURE.md`](LISETH_8_ARCHITECTURE.md) | Motor de decisiones de 10 pasos con matriz heurística, oportunidades proactivas (8 estados), planificación estratégica por fases, análisis de escenarios, aprendizaje esperado vs real, verificación criptográfica RS256 de Firebase ID Tokens (`liseth-saas-ai`), reglas `firestore.rules`/`storage.rules`, plantilla Remote Config, esqueleto Functions v2 y pestaña **Inteligencia 8.0**. |

---

## Sistema de Voz y Condiciones de Uso Verificadas

| Motor / Voz | Modo | Coste / Licencia verificada | Estado |
|---|---|---|---|
| `windows` (`Microsoft Helena Desktop`, es-ES) | **100% Local Offline** | Incluida con licencia de escritorio Windows SAPI5 (uso local gratuito sin API ni suscripción; no redistribuible). | **Activa y verificada** |
| `es-MX-DaliaNeural` / `es-CO-SalomeNeural` (`edge-tts`) | Online (Internet) | Cliente `edge-tts` (LGPL-3.0) sobre endpoints Web Read Aloud de Microsoft; sin coste de tarifa, pero sin SLA comercial ni funcionamiento sin internet. | **Activa (opcional online)** |
| `kokoro-onnx` (`ef_dora`) / `piper-tts` | Local Offline opcional | Open-source (`Kokoro-82M` Apache 2.0; `piper1-gpl` GPL-3.0 + licencia por voz). Requiere descarga externa de modelos `.onnx`. | **Evaluada / No preinstalada** |

---

## Instalación y Puesta en Marcha (Windows 10/11 64-bit)

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
copy .env.example .env
```

Configura en `.env` al menos `JARVIS_ACCESS_PIN`, `MASTER_ENCRYPTION_KEY`, y opcionalmente `GEMINI_API_KEY` / `GROQ_API_KEY` / `ANTHROPIC_API_KEY` / `OPENAI_API_KEY` o instala los modelos locales opcionales (`tools/install_voice_model.py`, `tools/install_local_chat.py`).

### Arranque Local
- **Servidor Web (sin bloqueo de consola):**
  ```powershell
  .\.venv\Scripts\python.exe run.py --no-browser
  ```
  O haz doble clic en `INICIAR_WEB.bat` (abre `http://127.0.0.1:8000` por defecto).
- **Aplicación de Escritorio:** `INICIAR_ESCRITORIO.bat` o `iniciar_liseth.bat`.

---

## Operación Continua 24/7 en Windows

1. **Programador de Tareas de Windows (`schtasks`):**
   - Programa: ruta absoluta a `.venv\Scripts\python.exe`
   - Argumentos: `run.py --no-browser`
   - Directorio de inicio: ruta absoluta del proyecto (`c:\Users\Usuario\Desktop\MI LISEHT`)
   - Configura **No iniciar una nueva instancia**, **Reiniciar si falla (máx. 3 veces cada 1 minuto)** y desactiva la detención automática por duración.
2. **Endpoints de Salud y Supervisión:**
   - `GET /health` -> disponibilidad HTTP básica
   - `GET /api/system/diagnostics` -> estado de SQLite, RAM (`processRssMiB`), proveedores en cooldown, estado de voz/micrófono, tareas y anomalías detectadas
   - `GET /api/system/diagnostics/errors` -> registro reciente de errores redactado
   - `POST /api/system/diagnostics/watchdog` -> verificación y recuperación controlada del pool en segundo plano y limpieza de memoria temporal expirada
3. **Dependencias externas documentadas:** Gemini, Groq, Claude, OpenAI, Edge TTS, Google Workspace OAuth2 y Telegram dependen de red y credenciales activas; si faltan o caen, Liseth mantiene operativas las herramientas locales, los archivos, el analizador de código y el respaldo offline (`qwen-local` / motor embebido).

---

## Pruebas Automatizadas Reales

```powershell
.\.venv\Scripts\python.exe -m pytest test\test_autonomous_core.py -v
.\.venv\Scripts\python.exe -m pytest test\test_rebuild_architecture.py -v
.\.venv\Scripts\python.exe tools\verify_local.py
.\.venv\Scripts\python.exe tools\verify_local.py --extended
node --test test/suite.js
```

### Conversación por voz

En el **Centro de Control**, abre **Voz & Mic** y pulsa **Iniciar conversación**. El micrófono del equipo queda disponible entre turnos. Di **«Liseth, silencio»** o pulsa **Interrumpir** para cortar la respuesta y seguir hablando. **Terminar conversación** cierra el micrófono. El motor se pausa tras 90 segundos de inactividad. El botón del micrófono en el chat sirve para dictar un único mensaje cuando la conversación está cerrada.

La prueba automática usa voz de Windows, Vosk y Qwen locales, simula una entrada con eco y ruido y dirige la reproducción a una salida silenciosa. La prueba del panel usa Playwright y Microsoft Edge con un perfil temporal.

~~~powershell
.\.venv\Scripts\python.exe tools\verify_local.py -k test_voice_conversation_interrupt_and_resume
.\.venv\Scripts\python.exe tools\verify_local.py --extended -k test_voice_panel_controls_and_closes_capture
~~~

Para comprobar por separado el micrófono y los altavoces físicos, las siguientes pruebas requieren estar junto al equipo.
```powershell
.\.venv\Scripts\python.exe tools\verify_audio_hardware.py
.\.venv\Scripts\python.exe tools\verify_audio_hardware.py --voz-usuario
```

## Modo de Uso Libre

Controlado en `access-mode.js` (`freeAccess: true` permite uso local directo sin registro ni pagos SaaS; cambia a `false` y reinicia el servidor si deseas reactivar multiusuario y facturación).
