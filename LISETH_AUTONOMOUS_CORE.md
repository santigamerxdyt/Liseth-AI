# LISETH 3.0 — Autonomous Core (`app/autonomous/`)

Documentación técnica del núcleo de inteligencia autónoma integrado dentro de **LISETH** (FastAPI + SQLite WAL + Cyber-HUD).

---

## 1. Arquitectura y Flujo de Ejecución

El Autonomous Core transforma a Liseth de una asistente reactiva a una asistente proactiva con autonomía controlada, sin crear una aplicación paralela ni depender de ciclos infinitos de prompts:

```text
Eventos autorizados (EventManager) / Objetivos (GoalManager)
        ↓
Evaluación local de prioridad, riesgo y coste (DecisionEngine)
        ↓
Planificación DAG persistente con idempotencia (AutonomousPlanner)
        ↓
Cola persistente de 9 estados y backoff acotado (TaskScheduler — SQLite WAL)
        ↓
Control de seguridad, autonomía 1–4 y presupuestos (SecurityPermissionManager + BudgetManager)
        ↓
Ejecución bajo demanda por 10 agentes reales sin ciclos (AgentRegistry)
        ↓
Verificación de evidencia + Aprendizaje (EvolutionaryMemory: hechos vs hipótesis)
        ↓
Notificaciones agrupadas / Voz opcional respetando silencio (NotificationManager)
```

---

## 2. Componentes (`app/autonomous/`)

| Archivo | Componente | Responsabilidad |
|---|---|---|
| `store.py` | `AutonomousStore` | Persistencia SQLite WAL en `data/jarvis.db` (o `db_path` aislado en pruebas). Tablas: `auto_config`, `auto_goals`, `auto_tasks`, `auto_task_history`, `auto_events`, `auto_experiences`, `auto_notifications`, `auto_incidents`, `auto_skills`, `auto_projects`, `auto_budgets`, `auto_audit`. |
| `security.py` | `SecurityPermissionManager`, `BudgetManager` | Niveles 1–4 de autonomía, 6 permisos (`READ`, `WRITE`, `EXECUTE`, `NETWORK`, `MONITOR`, `ADMINISTRATIVE`), bloqueo de autoelevación, sanitizador anti prompt-injection y presupuestos diarios/por agente/por tarea/RPM. |
| `goals.py` | `GoalManager` | Objetivos persistentes con 10 objetivos iniciales idempotentes, condiciones de finalización, presupuesto, permisos, pausa/reanudación y revisión periódica (`continue`, `complete`, `pause`, `modify`, `wait_user`). |
| `events.py` | `EventManager` | Suscripciones, filtros, agrupación por `fingerprint` en ventana de enfriamiento, límite por minuto y vigilancia *opt-in* únicamente de carpetas autorizadas (sin captura continua de pantalla, teclado ni micrófono). |
| `planner.py` | `DecisionEngine`, `AutonomousPlanner` | Clasificación local (`URGENT`, `IMPORTANT`, `RECOMMENDED_IMPROVEMENT`, `ROUTINE`, `IRRELEVANT`), priorización de reglas locales (`0 tokens`) y descomposición DAG de objetivos en subtareas con evidencia esperada. |
| `scheduler.py` | `TaskScheduler` | 9 estados (`PENDING`, `READY`, `RUNNING`, `WAITING_APPROVAL`, `PAUSED`, `RETRYING`, `COMPLETED`, `FAILED`, `CANCELLED`), claves de idempotencia, transiciones validadas, log histórico, back-off exponencial acotado, detección de tareas bloqueadas y recuperación tras reinicio. |
| `agents.py` | `AgentRegistry` | 10 agentes cargados bajo demanda (`supervisor`, `developer`, `research`, `file`, `auditor`, `optimizer`, `memory`, `system_monitor`, `task_manager`, `skills_manager`) con herramientas reales locales y prevención de delegación circular/profundidad máxima (`3`). |
| `evolution.py` | `EvolutionaryMemory`, `SelfDiagnostics`, `SkillsManager`, `WorkCompanion`, `NotificationManager` | Memoria verificada vs hipótesis, diagnósticos en 5 severidades (`CRITICAL`–`INFORMATIONAL`), cambios aislados con diff previo sin tocar producción, auditoría de skills locales sin autoinstalación remota, seguimiento *opt-in* de proyectos y notificaciones agrupadas con horas silenciosas. |
| `core.py` | `AutonomousCore` | Supervisor central, ciclo periódico acotado, log rotativo (`data/autonomous_core.log`), parada de emergencia inmediata (`emergency_stop_all`), integración con el ciclo de vida de `app/main.py` y voz opcional vía `LisethAudioManager`. |

---

## 3. Niveles de Autonomía y Seguridad

| Nivel | Nombre | Alcance |
|---|---|---|
| **1** | `OBSERVER` | Solo lectura y monitoreo (`READ`, `MONITOR`). Emite análisis y recomendaciones. |
| **2** | `PROACTIVE_ASSISTANT` | *(Predeterminado)* Planifica, crea tareas, genera informes y ejecuta pruebas/diagnósticos locales seguros. |
| **3** | `SUPERVISED_AUTONOMY` | Coordina agentes y prepara parches en copias aisladas; solicita aprobación para operaciones sensibles. |
| **4** | `AUTONOMOUS_OPERATIONS` | Gestiona objetivos permanentes y mantenimiento recuperable, siempre acotado por workspace, presupuestos y lista de operaciones reservadas. |

Las operaciones destructivas, administrativas, de instalación, envío externo, pagos o modificación de núcleo **siempre** exigen confirmación explícita del propietario (`REQUIRE_APPROVAL`). Todos los endpoints `/api/autonomous/*` están incluidos en `HOST_ONLY_PREFIXES` (`401`/`403` para accesos no propietarios).

---

## 4. API Interna (`/api/autonomous/*`)

- **Estado y control:** `GET /status`, `GET/POST /config`, `POST /folders`, `POST /start`, `POST /stop`, `POST /pause`, `POST /resume`, `POST /emergency-stop`, `POST /cycle`.
- **Objetivos:** `GET /goals`, `POST /goals`, `PATCH /goals/{id}`, `DELETE /goals/{id}`, `POST /goals/{id}/plan`, `POST /goals/{id}/review`.
- **Tareas:** `GET /tasks`, `POST /tasks`, `GET /tasks/{id}/history`, `POST /tasks/{id}/{approve|pause|resume|cancel}`.
- **Eventos, agentes y memoria:** `GET/POST /events`, `GET /agents`, `GET /experiences`, `GET /audit`.
- **Diagnóstico, skills, proyectos y alertas:** `GET /diagnostics`, `GET /incidents`, `POST /incidents/{id}/resolve`, `POST /self-heal`, `GET /skills`, `POST /skills/discover`, `PATCH /skills/{id}`, `GET/POST /projects`, `POST /projects/{id}/scan`, `GET /notifications`, `POST /notifications/{id}/ack`.

---

## 5. Interfaz: Autonomous Control Center

En el Centro de Control lateral (`🩺`) se añadió la pestaña **Autónomo 3.0** (`#liseth-pane-autonomous`) conectada exclusivamente a datos reales:
- Estado real del motor, ciclos completados, nivel de autonomía, presupuesto, incidentes y alertas sin leer.
- Botones: **Actualizar**, **Ejecutar Ciclo**, **Pausar**, **Reanudar** y **Detener Todo** (parada de emergencia).
- Configuración de nivel (1–4), presupuesto diario, carpetas supervisadas autorizadas, silencio de notificaciones y modo ahorro de recursos.
- Gestión de objetivos persistentes (crear y planificar), tareas (aprobar / cancelar) y notificaciones (marcar como leída).

---

## 6. Operación 24/7 y Límites Local vs Externo

- **Capacidades 100% locales (sin Internet):** supervisor, objetivos, eventos, planificador, scheduler SQLite, los 10 agentes locales, memoria evolutiva, autodiagnóstico, auditoría de skills locales y modo compañera de trabajo.
- **Opcionales externas:** razonamiento LLM en la nube, síntesis neural `edge-tts`, Google Workspace OAuth2 y Telegram Bot.
- **Recuperación tras reinicio:** al arrancar `app/main.py`, las tareas huérfanas en `RUNNING` se recuperan automáticamente a `RETRYING` (si restan intentos) o `FAILED` (si agotaron intentos).
- **Respaldo de seguridad previo a LISETH 3.0:** copia en línea de SQLite (`jarvis_20261218_203632.db`) y archivos base almacenada fuera del repositorio en el directorio `scratch/pre_liseth3_backup` de la sesión; el entorno sandbox no permite crear `.git/refs/heads/*.lock`, por lo que las ramas Git deben crearse fuera del sandbox si se desea.

---

## 7. Pruebas y Solución de Problemas

```powershell
.\.venv\Scripts\python.exe -m pytest test\test_autonomous_core.py -v
.\.venv\Scripts\python.exe tools\verify_local.py
.\.venv\Scripts\python.exe tools\verify_local.py --extended
```

- **Si un objetivo no avanza:** revisa en **Autónomo 3.0** si está `paused`, `waiting_user` (presupuesto agotado) o si sus tareas esperan aprobación (`WAITING_APPROVAL`).
- **Si el motor se detuvo por seguridad:** usa `POST /api/autonomous/resume` tras verificar los incidentes en `GET /api/autonomous/incidents` y `data/autonomous_core.log`.
- **Si una carpeta es rechazada en `/api/autonomous/folders`:** debe existir y residir dentro de las raíces autorizadas (`LISETH_WORKSPACE_ROOTS`).

---

## 8. Última Verificación Registrada

- `compileall -q app core tools test`: código 0.
- `pip check`: `No broken requirements found.`
- `tools/sync_jarvis_html.py --check`: interfaz sincronizada (`index.html`, `jarvis.html`, `app/static/index.html` idénticos).
- `pytest test/test_autonomous_core.py test/test_3d_avatar_and_new_modules.py -v`: **22 passed, 0 failed**.
- `pytest test/test_audit_followup.py -v`: **14 passed, 1 skipped** (15/15 dentro de `verify_local.py --extended`).
- `tools/verify_local.py`: **95 passed, 0 failed**.
- `tools/verify_local.py --extended`: **609 passed, 2 failed** (exclusivamente bloqueos del sandbox de Windows: `test_git_sync.py` por MSYS2/git y `test_voice_panel.py` por crashpad de Edge headless).
- `node --test test/suite.js`: **23/23 passed**.
- Sonda HTTP en vivo (`127.0.0.1:18767`): `200 OK` en `/health`, `/api/autonomous/status`, `/goals` (10), `/agents` (10), `/diagnostics`, `/skills`, `/notifications`, `/audit`; ciclo `POST /start -> running=True -> POST /stop -> running=False`.
