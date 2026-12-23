"""
Firebase Integration Bridge for LISETH 8.0 (existing project: `liseth-saas-ai`).
Uses `google-auth` (already installed, Apache-2.0) to cryptographically verify
Firebase Authentication ID Tokens against Google's public certs (`aud`, `iss`, `exp`, `sub`).
Never exposes secrets or Admin SDK keys to clients, and never fakes cloud delivery
when credentials (`GOOGLE_APPLICATION_CREDENTIALS` / `FIREBASE_API_KEY`) are absent.
"""
from __future__ import annotations

import json
import os
import re
from pathlib import Path
from typing import Any, Dict, List, Optional

import httpx

from app.config import BASE_DIR, settings

SAFE_PATH_SEG_RE = re.compile(r"[^A-Za-z0-9_-]+")


class FirebaseTokenVerificationError(ValueError):
    """Raised when a Firebase ID Token fails signature, audience, issuer, or expiry checks."""


def _clean_segment(raw: str) -> str:
    clean = SAFE_PATH_SEG_RE.sub("_", str(raw or "").strip())
    if not clean:
        raise ValueError("Identificador de ruta Firebase inválido.")
    return clean[:80]


def verify_firebase_id_token(token: str, *, project_id: Optional[str] = None) -> Dict[str, Any]:
    """
    Cryptographically verifies a Firebase Auth JWT ID Token via `google.oauth2.id_token`.
    Validates RS256 signature, issuer (`https://securetoken.google.com/<project_id>`),
    audience (`<project_id>`), expiration, and non-empty `uid`/`sub`.
    """
    raw = (token or "").strip()
    if not raw or raw.count(".") != 2:
        raise FirebaseTokenVerificationError("Formato de Firebase ID Token inválido.")
    target_project = (project_id or settings.FIREBASE_PROJECT_ID or "").strip()
    if not target_project:
        raise FirebaseTokenVerificationError("FIREBASE_PROJECT_ID no configurado.")
    try:
        from google.auth.transport import requests as google_requests
        from google.oauth2 import id_token

        claims = id_token.verify_firebase_token(raw, google_requests.Request(), audience=target_project)
    except Exception as exc:
        raise FirebaseTokenVerificationError(f"Verificación criptográfica de Firebase ID Token fallida: {exc}") from exc

    uid = str(claims.get("uid") or claims.get("sub") or "").strip()
    expected_iss = f"https://securetoken.google.com/{target_project}"
    if not uid:
        raise FirebaseTokenVerificationError("Firebase ID Token sin claim 'sub'/'uid'.")
    if claims.get("iss") != expected_iss:
        raise FirebaseTokenVerificationError("Emisor (iss) de Firebase ID Token no coincide con el proyecto.")
    return {
        "uid": uid,
        "email": str(claims.get("email") or "").strip().lower(),
        "email_verified": bool(claims.get("email_verified", False)),
        "name": str(claims.get("name") or "").strip(),
        "provider": str(((claims.get("firebase") or {}).get("sign_in_provider")) or "unknown"),
        "role_claim": str(claims.get("role") or "USER").upper(),
        "project_id": target_project,
    }


def firestore_user_doc_path(uid: str, collection: str, doc_id: Optional[str] = None) -> str:
    """Builds strict per-UID multi-tenant Firestore paths (`users/{uid}/{collection}/{doc_id}`)."""
    safe_uid = _clean_segment(uid)
    safe_col = _clean_segment(collection)
    if safe_col not in {"profile", "preferences", "devices", "goals", "decisions", "plans", "opportunities", "notifications"}:
        raise ValueError(f"Subcolección Firestore no permitida: {safe_col}")
    base = f"users/{safe_uid}/{safe_col}"
    if doc_id:
        return f"{base}/{_clean_segment(doc_id)}"
    return base


def storage_object_path(owner_uid: str, workspace_id: str, filename: str) -> str:
    """Builds isolated Cloud Storage paths preventing public leakage or traversal."""
    safe_uid = _clean_segment(owner_uid)
    safe_ws = _clean_segment(workspace_id)
    base_name = Path(str(filename or "").replace("\\", "/")).name
    if base_name.lower().startswith(".env"):
        raise PermissionError("No se permite subir archivos .env a Cloud Storage.")
    cleaned = re.sub(r"[^A-Za-z0-9._-]+", "_", base_name).strip("_") or "file"
    if cleaned.lower().startswith(".env"):
        raise PermissionError("No se permite subir archivos .env a Cloud Storage.")
    return f"users/{safe_uid}/workspaces/{safe_ws}/{cleaned[:120]}"


class FirebaseBridge:
    """Unified, honest integration facade for existing Firebase project `liseth-saas-ai`."""

    def __init__(self) -> None:
        self.project_id = settings.FIREBASE_PROJECT_ID
        self.remote_config_template_path = BASE_DIR / "remoteconfig.template.json"
        self.firestore_rules_path = BASE_DIR / "firestore.rules"
        self.storage_rules_path = BASE_DIR / "storage.rules"
        self.firebase_json_path = BASE_DIR / "firebase.json"
        self.functions_dir = BASE_DIR / "functions"

    def load_remote_config_defaults(self) -> Dict[str, Any]:
        """Reads non-sensitive local default parameters from `remoteconfig.template.json`."""
        if not self.remote_config_template_path.is_file():
            return {}
        try:
            tpl = json.loads(self.remote_config_template_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return {}
        out: Dict[str, Any] = {}
        for key, meta in (tpl.get("parameters") or {}).items():
            dv = (meta.get("defaultValue") or {}).get("value")
            if dv is not None:
                out[key] = dv
        return out

    def has_server_credentials(self) -> bool:
        gac = os.getenv("GOOGLE_APPLICATION_CREDENTIALS", "").strip()
        if gac and Path(gac).is_file():
            return True
        if os.getenv("FIREBASE_TOKEN", "").strip():
            return True
        return False

    def verify_id_token(self, token: str) -> Dict[str, Any]:
        return verify_firebase_id_token(token, project_id=self.project_id)

    async def sign_in_email_password_rest(self, email: str, password: str) -> Dict[str, Any]:
        """
        Official Firebase Auth REST client sign-in for Python desktop (NEVER uses Admin SDK as login).
        Honest fallback if `FIREBASE_API_KEY` is missing.
        """
        api_key = settings.FIREBASE_API_KEY.strip()
        if not api_key:
            return {"ok": False, "status": "requires_credentials", "error": "FIREBASE_API_KEY no configurada en .env."}
        url = f"https://identitytoolkit.googleapis.com/v1/accounts:signInWithPassword?key={api_key}"
        async with httpx.AsyncClient(trust_env=False, timeout=15.0) as client:
            resp = await client.post(url, json={"email": email, "password": password, "returnSecureToken": True})
        if not resp.is_success:
            return {"ok": False, "status": "auth_failed", "status_code": resp.status_code, "error": "Credenciales Firebase rechazadas."}
        data = resp.json()
        return {
            "ok": True,
            "uid": data.get("localId"),
            "email": data.get("email"),
            "idToken": data.get("idToken"),
            "expiresIn": data.get("expiresIn"),
        }

    async def send_fcm_notification(self, *, device_token: str, title: str, body: str, data: Optional[Dict[str, str]] = None) -> Dict[str, Any]:
        """Honest FCM HTTP v1 contract — NEVER claims delivered without real server credentials & 200 OK."""
        if not device_token:
            return {"ok": False, "delivered": False, "status": "invalid_token", "error": "Token FCM vacío."}
        if not self.has_server_credentials():
            return {
                "ok": False,
                "delivered": False,
                "status": "requires_credentials",
                "error": "GOOGLE_APPLICATION_CREDENTIALS no configurada; notificación conservada en bandeja local.",
            }
        # Obtain OAuth2 token from ADC when running on an authorized backend
        try:
            import google.auth
            from google.auth.transport.requests import Request as GReq

            creds, _ = google.auth.default(scopes=["https://www.googleapis.com/auth/firebase.messaging"])
            creds.refresh(GReq())
            url = f"https://fcm.googleapis.com/v1/projects/{self.project_id}/messages:send"
            payload = {
                "message": {
                    "token": device_token,
                    "notification": {"title": title[:100], "body": body[:240]},
                    "data": {str(k): str(v) for k, v in (data or {}).items()},
                }
            }
            async with httpx.AsyncClient(trust_env=False, timeout=15.0) as client:
                resp = await client.post(url, json=payload, headers={"Authorization": f"Bearer {creds.token}"})
            return {"ok": resp.is_success, "delivered": resp.is_success, "status_code": resp.status_code, "message_name": resp.json().get("name") if resp.is_success else None}
        except Exception as exc:
            return {"ok": False, "delivered": False, "status": "error", "error": str(exc)[:200]}

    def get_status(self) -> Dict[str, Any]:
        """Zero-secret real status snapshot for Firebase Control Center."""
        server_creds = self.has_server_credentials()
        has_api_key = bool(settings.FIREBASE_API_KEY.strip())
        fb_json_keys: List[str] = []
        if self.firebase_json_path.is_file():
            try:
                fb_json_keys = sorted(json.loads(self.firebase_json_path.read_text(encoding="utf-8")).keys())
            except (OSError, json.JSONDecodeError):
                pass
        return {
            "ok": True,
            "project_id": self.project_id,
            "auth_domain": settings.FIREBASE_AUTH_DOMAIN,
            "storage_bucket": settings.FIREBASE_STORAGE_BUCKET,
            "hosting_enabled": settings.FIREBASE_HOSTING_ENABLED,
            "credentials": {
                "web_api_key_configured": has_api_key,
                "server_admin_credentials_configured": server_creds,
                "secrets_exposed": False,
            },
            "files": {
                "firebase_json": self.firebase_json_path.is_file(),
                "firebase_json_services": fb_json_keys,
                "firestore_rules": self.firestore_rules_path.is_file(),
                "storage_rules": self.storage_rules_path.is_file(),
                "remote_config_template": self.remote_config_template_path.is_file(),
                "functions_codebase": (self.functions_dir / "index.js").is_file(),
            },
            "services": {
                "auth": {
                    "state": "ready_rest_and_jwt" if has_api_key else "jwt_verifier_ready_missing_api_key",
                    "sdk": "google-auth verify_firebase_token (RS256)",
                },
                "firestore": {
                    "state": "rules_authored_pending_cloud_creds" if self.firestore_rules_path.is_file() else "missing_rules",
                    "sdk": "Rules ready; server sync requires firebase-admin / ADC",
                },
                "storage": {
                    "state": "rules_authored_pending_cloud_creds" if self.storage_rules_path.is_file() else "missing_rules",
                    "bucket": settings.FIREBASE_STORAGE_BUCKET,
                },
                "functions": {
                    "state": "skeleton_requires_blaze_plan",
                    "note": "Cloud Functions v2 requiere plan Blaze y confirmación explícita antes de desplegar.",
                },
                "fcm": {
                    "state": "ready_when_creds_present" if server_creds else "requires_credentials",
                    "desktop_note": "Escritorio Python usa notificaciones locales; FCM aplica a web/móvil.",
                },
                "app_check": {
                    "state": "not_enforced",
                    "note": "No aplicable nativamente a escritorio Python sin proveedor custom verificado.",
                },
                "remote_config": {
                    "state": "local_defaults_loaded",
                    "defaults_count": len(self.load_remote_config_defaults()),
                },
                "crashlytics": {
                    "state": "unsupported_python_desktop",
                    "alternative": "OpenTelemetry / DiagnosticsService local",
                },
                "analytics": {
                    "state": "opt_in_disabled_by_default",
                    "note": "Solo métricas agregadas sin PII ni texto de conversaciones.",
                },
                "sql_connect": {
                    "state": "not_adopted",
                    "note": "Descartado por coste innecesario frente a SQLite WAL + Firestore.",
                },
            },
            "remote_config_defaults": self.load_remote_config_defaults(),
        }


firebase_bridge = FirebaseBridge()
