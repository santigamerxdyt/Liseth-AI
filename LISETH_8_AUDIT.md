# LISETH 8.0 — Auditoría del Sistema Actual y Firebase (Fase 1)

**Fecha:** 2026-12-22  
**Proyecto Firebase existente detectado:** `liseth-saas-ai` (`.firebaserc`, `firebase.json`, variables web en `.env`: solo nombres verificados, cero secretos expuestos).  
**Entorno verificado:** Python `3.14.5`, `google-auth 2.52.0`, `opentelemetry-api 1.45.1`, `firebase-tools` (`firebase.cmd`) y `node` presentes. **No** están instalados `firebase-admin`, `google-cloud-firestore`, `google-cloud-storage`, `langgraph`, `pydantic-ai`, `litellm` ni `sentry-sdk`.  
**Variables de servidor ausentes:** `GOOGLE_APPLICATION_CREDENTIALS` y `FIREBASE_TOKEN` no están definidas en el entorno actual; las pruebas en la nube y despliegues quedan bloqueados hasta configurarlas fuera del chat.  
**Ensayo 24h aislado:** `reports/estabilidad-86400s-liseth5-20261222.json` (PID `8892`, `samples=60`, `failedSamples=0`, preservado intacto).

---

## 1. Inventario Reutilizable (LISETH 3.0 → 7.0)

| Componente | Estado real | Brecha frente a LISETH 8.0 |
| --- | --- | --- |
| `app/autonomous/` (`AutonomousCore`, `DecisionEngine`, `GoalManager`, `TaskScheduler`) | Funcional (12/12 pruebas) | `DecisionEngine` puntúa eventos simples; carece de matriz de alternativas multicriterio, análisis de escenarios, oportunidades estructuradas y aprendizaje *esperado vs real*. |
| `app/knowledge/` (`KnowledgeIntelligenceEngine`, `GraphRAG`, `ResearchEngine`) | Funcional (4/4 pruebas, `MRR=1.0`) | No alimenta todavía un flujo formal de decisión → plan estratégico → evaluación de resultados. |
| `app/network/` (`IntelligenceNetwork`, `UniversalSyncEngine`) | Funcional (5/5 pruebas reales 2 nodos) | Falta enlazar sincronización selectiva de metadatos hacia Firestore cuando exista credencial Admin. |
| `app/services/projects.py` & `workflows.py` | Funcional | Complementado por `StrategicPlanningEngine` con fases, indicadores y criterios de finalización. |
| `app/services/saas_service.py` & `app/routers/saas_router.py` | **Hallazgo crítico** | Véase §2. |
| `firebase.json` | Solo bloque `auth` | Faltan `firestore.rules`, `storage.rules`, `remoteconfig.template.json`, `functions/` y bloque `emulators` (Java 8 local puede limitar el emulador moderno, que requiere JDK 11/17+). |

---

## 2. Hallazgo Crítico de Seguridad Encontrado en Firebase Auth

En `app/services/saas_service.py` (`authenticate_with_firebase`, líneas ~5090 y ~5202–5219):
- Acepta `firebase_uid` enviado directamente por el cliente y comprueba únicamente `bool(firebase_id_token)` sin verificar firma JWT ni audiencia (`aud = liseth-saas-ai`), emisor (`iss = https://securetoken.google.com/liseth-saas-ai`) ni expiración.
- **Riesgo:** suplantación de identidad y sobrescritura de contraseña local en cuentas no-`CREATOR`.
- **Remediación en LISETH 8.0:** crear `app/integrations/firebase_bridge.py` con verificación real de Firebase ID Tokens vía **`google.oauth2.id_token.verify_firebase_token`** (usando `google-auth 2.52.0` ya instalado, **sin** depender de `firebase-admin`), exigiendo `aud == project_id` y `iss`, y extraer siempre el `uid` desde el token verificado (rechazando tokens ausentes/inválidos en `authenticate_with_firebase` salvo pruebas explícitamente marcadas offline con el token mock verificado).

---

## 3. Estrategia Sin Duplicación

Se añaden dos módulos pequeños y desacoplados:
- **`app/intelligence/`** (`data/intelligence.sqlite3`, SQLite WAL): `PersonalIntelligenceEngine`, `AdvancedDecisionEngine`, `ProactiveOpportunityEngine`, `StrategicPlanningEngine`, `ScenarioAnalysisEngine` y `OutcomeLearningEngine`, reutilizando `knowledge_engine`, `autonomous_core` (`GoalManager`/`TaskScheduler`), `intelligence_network` y `opentelemetry-api` (trazas de `decision_id`).
- **`app/integrations/firebase_bridge.py`**: verificación real JWT Firebase Auth (`google-auth`), REST oficial de Firebase Auth/Remote Config/FCM (honesto: devuelve `requires_credentials` cuando falta token/clave), `remoteconfig.template.json`, `storage.rules`, `firestore.rules` (vía subagente `firestore-rules-author`), y esqueleto `functions/index.js` + `firebase.json` con emuladores.
