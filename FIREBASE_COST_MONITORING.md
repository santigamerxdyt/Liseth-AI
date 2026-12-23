# Supervisión de Costes Firebase — LISETH 8.0

- **No se habilitó facturación de pago ni se desplegaron recursos nube** durante esta implementación.
- **Plan actual del proyecto `liseth-saas-ai`:** no verificable offline sin `GOOGLE_APPLICATION_CREDENTIALS`/`FIREBASE_TOKEN` (confirmar en la consola de Firebase antes de habilitar Blaze).

| Servicio | Impacto de coste | Control aplicado en LISETH 8.0 |
| --- | --- | --- |
| Auth (email/Google) | Incluido dentro de cuotas estándar del plan Spark | Validación local JWT gratuita (`google-auth`). |
| Firestore | Lecturas/escrituras/almacenamiento | **No** guardar bases de conocimiento completas ni archivos grandes en Firestore; solo metadatos, perfiles, objetivos y estados paginados. |
| Cloud Storage | GB almacenados y egress | Límite explícito `25 MiB` por archivo en `storage.rules`. |
| Cloud Functions v2 | **Requiere plan Blaze** | Guardado como esqueleto idempotente; **no desplegado**. |
| FCM / Remote Config | Sin cargo adicional por uso básico | `remoteconfig.template.json` local por defecto; FCM no se invoca sin ADC. |
| SQL Connect | Coste fijo Cloud SQL | **Descartado** para evitar gasto recurrente. |

> Las alertas de presupuesto en Google Cloud avisan sobre el gasto pero **no** actúan automáticamente como tope duro de facturación.
