# Seguridad Firebase — LISETH 8.0

## Remediación Crítica Aplicada (`saas_service.py`)

Anteriormente `authenticate_with_firebase` aceptaba `firebase_uid` del cliente y solo verificaba `bool(firebase_id_token)`, permitiendo potencial toma de cuentas no-`CREATOR`. Ahora:
- Si se suministra `firebase_id_token`, se verifica criptográficamente con `google.oauth2.id_token.verify_firebase_token(token, Request(), audience=project_id)`.
- Cualquier token forjado, expirado o con `iss`/`email` inconsistente devuelve **`401`**.
- `provider="google.com"` en login sin token verificado devuelve **`401`**.
- Jamás se expone `serviceAccountKey.json` ni `FIREBASE_ADMIN` al cliente.

## Reglas de Datos (`firestore.rules` y `storage.rules`)

- `firestore.rules`: *default-deny*, aislamiento estricto por `request.auth.uid`, prohibición de modificar campos privilegiados (`role`, `plan_code`, `is_admin`, `credits`, etc.) desde cliente, verificación por custom claim `request.auth.token.role == 'CREATOR'`, validación de tipos y límites de tamaño.
- `storage.rules`: lectura/escritura privada exclusiva en `users/{uid}/workspaces/{workspaceId}/{fileName}`, límite 25 MiB, tipos MIME seguros y bloqueo de `.env*`.
