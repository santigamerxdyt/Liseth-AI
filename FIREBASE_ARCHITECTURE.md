# Arquitectura Firebase — LISETH 8.0 (`liseth-saas-ai`)

| Servicio | Estado real actual | Implementación en repo |
| --- | --- | --- |
| **Authentication** | **Verificador JWT RS256 activo** + REST client | `app/integrations/firebase_bridge.py` (`google-auth`) + corrección crítica en `app/services/saas_service.py` (rechaza tokens forjados / `firebase_uid` spoofeado). |
| **Firestore** | Reglas escritas; nube pendiente de ADC | `firestore.rules` (vía `firestore-rules-author`), esquema `users/{uid}/{subcol}` y `workspaces/{wsId}`. |
| **Cloud Storage** | Reglas escritas; nube pendiente de ADC | `storage.rules` (privado por `users/{uid}/workspaces/{wsId}`, máx. 25 MiB, sin `.env`). |
| **Remote Config** | Defaults locales activos | `remoteconfig.template.json` (7 flags no sensibles, sin secretos). |
| **Cloud Functions v2** | Esqueleto idempotente (no desplegado) | `functions/index.js` (`onGoalCreated` con transacción de idempotencia; requiere plan Blaze). |
| **FCM (Messaging)** | Contrato HTTP v1 listo; requiere ADC | `FirebaseBridge.send_fcm_notification` devuelve `requires_credentials` sin simular entrega. |
| **App Check** | No aplicado (`not_enforced`) | No nativo en escritorio Python sin proveedor custom verificado. |
| **Crashlytics** | No soportado en Python escritorio | Alternativa local: `OpenTelemetry` + `DiagnosticsService`. |
| **Analytics** | Desactivado por defecto (*opt-in*) | Sin envío automático de PII ni conversaciones. |
| **SQL Connect** | No adoptado | Descartado frente a SQLite WAL + FTS5 + Firestore. |
| **Emulator Suite** | Configurado en `firebase.json` | Puertos: Auth `9099`, Firestore `8080`, Storage `9199`, Functions `5001`, UI `4000`. |
