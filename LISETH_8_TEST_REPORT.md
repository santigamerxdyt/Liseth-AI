# Informe de Pruebas — LISETH 8.0 (`LISETH_8_TEST_REPORT.md`)

**Fecha:** 2026-12-22  
**Entorno:** Windows 11, Python 3.14.5 (`.venv`), `google-auth 2.52.0`, `opentelemetry-api 1.45.1`, `httpx 0.28.1`, `fastapi 0.143.0`, SQLite `3.50.4` (WAL + FTS5), Node.js v24.15.0.  
**Proyecto Firebase detectado:** `liseth-saas-ai` (sin `GOOGLE_APPLICATION_CREDENTIALS` ni `FIREBASE_TOKEN` en el entorno actual).

## 1. Resultados Verificados (Tras la Última Edición)

| Prueba / Verificación | Alcance real | Resultado | Estado |
| --- | --- | --- | --- |
| `pytest test/test_intelligence_engine.py -v` | Flujo completo de 10 pasos en `AdvancedDecisionEngine` (matriz heurística, aprobación obligatoria en dominio `financial`, aislamiento `owner_id`), `OutcomeLearningEngine` (esperado vs real, desviaciones, guardia de experiencia aislada), `ProactiveOpportunityEngine` (dedup y estados), `StrategicPlanningEngine` (fases incrementales), `ScenarioAnalysisEngine` (4 escenarios marcados `is_estimate`), `firebase_bridge` (rutas seguras por UID, bloqueo `.env`, rechazo JWT forjado, defaults Remote Config sin secretos, estado honesto), presencia `firestore.rules`/`storage.rules`/`functions/index.js`/`firebase.json`, guardias `401`/`200` en `app.main.app` y paridad HTML HUD | **4 passed, 0 failed** (5.06s) | **APROBADA** |
| `tools/quality_gate.py` | Sintaxis AST (364 archivos Python), `pyflakes app` (**0 avisos**), `pip check`, `sync_jarvis_html.py --check`, ausencia de simulaciones NFC, integridad `package-lock.json`, `node --check server.js`, `node --test test/suite.js` (**23/23**) | Código `0` | **APROBADA** |
| `pytest test/test_3d_avatar_and_new_modules.py test/test_accessibility_and_ui.py -q` | Handlers `onclick` (incluyendo **Inteligencia 8.0**), accesibilidad y paridad byte a byte de HTML | **19 passed, 0 failed** (3.74s) | **APROBADA** |
| `tools/verify_local.py --extended -k "test_saas_platform or test_mobile_and_launch_auth"` | Verifica la remediación crítica de `authenticate_with_firebase` (tokens forjados rechazados con `401`, auto-provisión y sincronización solo con token verificado, launch code y RBAC en copia aislada con `FREE_ACCESS=False`) | **16 passed, 872 deselected** (23.29s) | **APROBADA** |
| `tools/verify_local.py` (16 módulos aislados, `FREE_ACCESS=False`) | Incluye `test_autonomous_core`, `test_intelligence_network`, `test_knowledge_engine` y `test_intelligence_engine` | **126 passed, 0 failed** (127.07s) | **APROBADA** |
| Sonda HTTP en vivo (`run.py --no-browser --port 18773`) | `GET /health`, `/api/intelligence/dashboard`, `/metrics`, `/api/firebase/status` (`project=liseth-saas-ai`, `secrets_exposed=False`, `rules=True`), `/api/firebase/remote-config` (`params=7`), `POST /api/firebase/verify-token` con JWT falso (`401`) — ejecutada antes del último ajuste de validación `.env` en `storage_object_path` | `200 OK` / `401` | **APROBADA (pre-ajuste `.env`)** |

## 2. Hallazgos Corregidos Durante las Pruebas

1. **Vulnerabilidad crítica en `app/services/saas_service.py`:** `authenticate_with_firebase` confiaba en `firebase_uid` del cliente y en `bool(firebase_id_token)` sin verificar firma JWT. Corregido mediante `firebase_bridge.verify_id_token` (RS256, `aud`, `iss`, `exp`), rechazando tokens falsos y `google.com` sin token (`401`). También se corrigió el orden de `clean_mode` detectado por Pyflakes.
2. **Evasión de `.env` en `storage_object_path()` (`app/integrations/firebase_bridge.py`):** `.strip("._")` convertía `".env"` en `"env"` antes de comprobar `startswith(".env")`. Corregido comprobando `base_name.lower().startswith(".env")` antes de limpiar el nombre.
3. **Import sin usar en `app/intelligence/store.py`:** eliminado `import json` detectado por Pyflakes.

## 3. Desalineaciones Detectadas en `firestore.rules` (Lectura / Auditoría)

El subagente especialista `firestore-rules-author` alcanzó límite de cuota (`RESOURCE_EXHAUSTED 429`) **después** de escribir `firestore.rules` (1 142 líneas). No se editó `firestore.rules` manualmente fuera del subagente. Se detectaron dos diferencias de enums que conviene alinear en la siguiente pasada antes de desplegar:
- `users/{uid}/opportunities`: las reglas usan `['identified', 'evaluating', 'pursuing', 'won', 'discarded', 'expired', 'archived']`, mientras `app/intelligence/engine.py` usa `DETECTED`, `ANALYZING`, `PROPOSED`, `APPROVED`, `IN_PROGRESS`, `COMPLETED`, `REJECTED`, `EXPIRED`.
- `autonomy_level` en `preferences`: las reglas permiten `0..3`, mientras `app/autonomous/security.py` usa `1..4`.

## 4. Pruebas No Ejecutadas / Bloqueadas / Pendientes

| Escenario | Motivo honesto | Estado |
| --- | --- | --- |
| Compilación/pruebas de `firestore.rules` y `storage.rules` en Firebase Emulator Suite | `firebase.cmd` falla por `EPERM` en `configstore` dentro del sandbox, el entorno tiene Java 8 (JDK 11/17+ requerido) y `firestore-rules-author` agotó cuota (429). | **BLOQUEADA / NO EJECUTADA** |
| Login/FCM/Firestore/Storage en vivo contra `liseth-saas-ai` | Sin `GOOGLE_APPLICATION_CREDENTIALS` ni `FIREBASE_TOKEN` en el entorno y bloqueo saliente hacia `www.googleapis.com` en el sandbox. | **BLOQUEADA / PENDIENTE DE CREDENCIALES** |
| Despliegue de Cloud Functions v2 (`functions/index.js`) | Requiere plan **Blaze** y autorización explícita del propietario. | **NO DESPLEGADA** |
| `tools/verify_local.py --extended` completo (880+ casos) | Se ejecutó `verify_local.py` (126/126) y el filtro SaaS/Firebase (16/16), no la corrida extendida total. | **NO EJECUTADA** |
| Ensayo 24h aislado (`reports/estabilidad-86400s-liseth5-20261222.json`, PID `8892`) | Sigue corriendo sin intervención (`samples=132`, `failedSamples=0`, `elapsedSeconds=7861.46`, `rssMiB=58.28`). | **EN CURSO (AISLADO)** |
