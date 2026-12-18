"""
Google Workspace Connector for JARVIS / Liseth.
Integrates Gmail, Calendar, Tasks, Drive, and Docs via OAuth 2.0 + Google REST APIs.
Strictly enforces AuditManager confirmation checks before executing modifying actions
and never simulates successful API execution when OAuth credentials/tokens are absent.
"""
import base64
import logging
import time
from email.message import EmailMessage
from typing import Any, Dict, List, Optional

import httpx

from app.config import settings
from app.connectors.base import BaseConnector
from app.services.audit_manager import audit_manager

logger = logging.getLogger("jarvis.google_connector")


class GoogleWorkspaceConnector(BaseConnector):
    def __init__(self):
        super().__init__(
            connector_id="google_workspace",
            name="Google Workspace",
            description="Integración con Gmail, Google Calendar, Google Tasks, Drive y Docs",
        )
        self.client_id = settings.GOOGLE_CLIENT_ID
        self.client_secret = settings.GOOGLE_CLIENT_SECRET
        self.redirect_uri = settings.GOOGLE_REDIRECT_URI
        self.access_token: Optional[str] = None
        self.refresh_token: Optional[str] = None
        self.token_expiry: float = 0.0
        self.connected = False

        # Register execution handlers in audit_manager
        for act in self.list_actions():
            if act["sensitive"]:
                audit_manager.register_handler(
                    act["name"],
                    lambda p, a=act["name"]: self._perform_confirmed_action(a, p),
                )

    async def authenticate(self, credentials: Dict[str, Any]) -> bool:
        """Stores OAuth tokens and updates live connection state."""
        if "access_token" in credentials and credentials["access_token"]:
            self.access_token = str(credentials["access_token"])
        if "refresh_token" in credentials and credentials["refresh_token"]:
            self.refresh_token = str(credentials["refresh_token"])
        expires_in = credentials.get("expires_in")
        if expires_in:
            self.token_expiry = time.time() + max(60, int(expires_in)) - 30
        self.connected = bool(self.access_token)
        return self.connected

    async def exchange_code(self, code: str) -> Dict[str, Any]:
        """Exchanges an OAuth 2.0 authorization code for real Google access/refresh tokens."""
        client_id = self.client_id or settings.GOOGLE_CLIENT_ID
        client_secret = self.client_secret or settings.GOOGLE_CLIENT_SECRET
        redirect_uri = self.redirect_uri or settings.GOOGLE_REDIRECT_URI
        if not client_id or not client_secret:
            raise ValueError("GOOGLE_CLIENT_ID y GOOGLE_CLIENT_SECRET no están configurados.")

        payload = {
            "code": code,
            "client_id": client_id,
            "client_secret": client_secret,
            "redirect_uri": redirect_uri,
            "grant_type": "authorization_code",
        }
        async with httpx.AsyncClient(timeout=15.0) as client:
            resp = await client.post("https://oauth2.googleapis.com/token", data=payload)
            data = resp.json() if resp.content else {}
            if resp.status_code != 200 or "access_token" not in data:
                err_desc = data.get("error_description") or data.get("error") or f"HTTP {resp.status_code}"
                raise RuntimeError(f"Error intercambiando código OAuth2 con Google: {err_desc}")

        await self.authenticate(data)
        return {"ok": True, "expires_in": data.get("expires_in", 3600), "scope": data.get("scope", "")}

    async def _ensure_access_token(self) -> Optional[str]:
        """Refreshes expired access_token via refresh_token when available."""
        if self.access_token and (self.token_expiry == 0.0 or time.time() < self.token_expiry):
            return self.access_token
        client_id = self.client_id or settings.GOOGLE_CLIENT_ID
        client_secret = self.client_secret or settings.GOOGLE_CLIENT_SECRET
        if self.refresh_token and client_id and client_secret:
            try:
                async with httpx.AsyncClient(timeout=12.0) as client:
                    resp = await client.post(
                        "https://oauth2.googleapis.com/token",
                        data={
                            "client_id": client_id,
                            "client_secret": client_secret,
                            "refresh_token": self.refresh_token,
                            "grant_type": "refresh_token",
                        },
                    )
                    if resp.status_code == 200:
                        data = resp.json()
                        if data.get("access_token"):
                            await self.authenticate(data)
                            return self.access_token
            except Exception as exc:
                logger.warning(f"[GOOGLE_OAUTH] Falló refresh_token: {exc}")
        return self.access_token

    def list_actions(self) -> List[Dict[str, Any]]:
        """Lists available Google Workspace actions with sensitivity metadata."""
        return [
            {
                "name": "google_list_emails",
                "description": "Lista los correos más recientes en Gmail (asunto, remitente, snippet)",
                "parameters": {"maxResults": {"type": "integer", "description": "Número máximo de correos"}},
                "sensitive": False,
            },
            {
                "name": "google_search_emails",
                "description": "Busca correos en Gmail por consulta (ej. from:persona, subject:reunion)",
                "parameters": {"query": {"type": "string", "description": "Término de búsqueda"}},
                "sensitive": False,
            },
            {
                "name": "google_read_email",
                "description": "Lee el contenido completo y cuerpo de un correo por su messageId",
                "parameters": {"messageId": {"type": "string", "description": "ID del mensaje"}},
                "sensitive": False,
            },
            {
                "name": "google_inbox_summary",
                "description": "Filtra inteligentemente la bandeja de entrada de Gmail y genera resumen ejecutivo",
                "parameters": {"maxResults": {"type": "integer", "description": "Máximo de correos a analizar"}},
                "sensitive": False,
            },
            {
                "name": "google_send_email",
                "description": "Envía un nuevo correo electrónico a través de Gmail",
                "parameters": {
                    "to": {"type": "string", "description": "Destinatario"},
                    "subject": {"type": "string", "description": "Asunto"},
                    "body": {"type": "string", "description": "Cuerpo del correo"},
                },
                "sensitive": True,
            },
            {
                "name": "google_reply_email",
                "description": "Responde a un correo existente en Gmail",
                "parameters": {
                    "messageId": {"type": "string", "description": "ID del mensaje"},
                    "body": {"type": "string", "description": "Respuesta"},
                },
                "sensitive": True,
            },
            {
                "name": "google_delete_email",
                "description": "Mueve un correo a la papelera de Gmail",
                "parameters": {"messageId": {"type": "string", "description": "ID del mensaje"}},
                "sensitive": True,
            },
            {
                "name": "google_list_events",
                "description": "Consulta los próximos eventos y reuniones en Google Calendar",
                "parameters": {"maxResults": {"type": "integer", "description": "Máximo de eventos"}},
                "sensitive": False,
            },
            {
                "name": "google_create_event",
                "description": "Agenda un nuevo evento en Google Calendar",
                "parameters": {
                    "summary": {"type": "string", "description": "Título del evento"},
                    "startDateTime": {"type": "string", "description": "Inicio ISO 8601"},
                    "endDateTime": {"type": "string", "description": "Fin ISO 8601"},
                    "description": {"type": "string", "description": "Notas o descripción"},
                },
                "sensitive": True,
            },
            {
                "name": "google_update_event",
                "description": "Modifica o reprograma un evento en Google Calendar",
                "parameters": {
                    "eventId": {"type": "string", "description": "ID del evento"},
                    "summary": {"type": "string", "description": "Nuevo título"},
                },
                "sensitive": True,
            },
            {
                "name": "google_delete_event",
                "description": "Elimina un evento de Google Calendar",
                "parameters": {"eventId": {"type": "string", "description": "ID del evento"}},
                "sensitive": True,
            },
            {
                "name": "google_list_tasks",
                "description": "Consulta las tareas pendientes en Google Tasks",
                "parameters": {},
                "sensitive": False,
            },
            {
                "name": "google_create_task",
                "description": "Crea una nueva tarea en Google Tasks",
                "parameters": {
                    "title": {"type": "string", "description": "Título de la tarea"},
                    "notes": {"type": "string", "description": "Notas adicionales"},
                },
                "sensitive": True,
            },
            {
                "name": "google_complete_task",
                "description": "Marca una tarea como completada en Google Tasks",
                "parameters": {"taskId": {"type": "string", "description": "ID de la tarea"}},
                "sensitive": True,
            },
            {
                "name": "google_delete_task",
                "description": "Elimina una tarea de Google Tasks",
                "parameters": {"taskId": {"type": "string", "description": "ID de la tarea"}},
                "sensitive": True,
            },
            {
                "name": "google_upload_file",
                "description": "Crea/sube un archivo a Google Drive",
                "parameters": {"name": {"type": "string", "description": "Nombre del archivo"}},
                "sensitive": True,
            },
            {
                "name": "google_delete_file",
                "description": "Elimina un archivo de Google Drive",
                "parameters": {"fileId": {"type": "string", "description": "ID del archivo"}},
                "sensitive": True,
            },
        ]

    async def execute_action(
        self,
        action_name: str,
        params: Dict[str, Any],
        force_unconfirmed: bool = False,
    ) -> Dict[str, Any]:
        """
        Executes an action. If sensitive, pauses and requests explicit user approval.
        """
        is_sensitive, _service_name, reason = audit_manager.describe_action(self.id, action_name, params)

        if is_sensitive and not force_unconfirmed:
            logger.info(f"[CONFIRMATION_REQUIRED] {action_name} requiere aprobación previa del usuario.")
            conf_item = await audit_manager.create_pending_confirmation(
                connector=self.id,
                action=action_name,
                params=params,
                reason=reason,
            )
            return {
                "ok": True,
                "requiresConfirmation": True,
                "confirmation": conf_item,
                "message": reason,
                "action": action_name,
            }

        return await self._perform_confirmed_action(action_name, params)

    async def _perform_confirmed_action(self, action_name: str, params: Dict[str, Any]) -> Dict[str, Any]:
        """Performs the real Google REST API call once confirmed, or reports unconfigured OAuth honestly."""
        token = await self._ensure_access_token()
        if not token:
            res = {
                "success": False,
                "ok": False,
                "executed": False,
                "requiresAuth": True,
                "error": "google_not_connected",
                "action": action_name,
                "message": (
                    "Google Workspace no tiene una sesión OAuth2 autorizada en este momento. "
                    "Configura GOOGLE_CLIENT_ID y GOOGLE_CLIENT_SECRET y completa la autorización en /api/google/auth-url."
                ),
            }
            await audit_manager.log_action(
                connector=self.id,
                action=action_name,
                params=params,
                status="unconfigured",
                result=res,
                sensitive=True,
            )
            return res

        headers = {"Authorization": f"Bearer {token}"}
        async with httpx.AsyncClient(timeout=15.0) as client:
            data = await self._dispatch_google_http(client, headers, action_name, params)

        res = {
            "success": True,
            "ok": True,
            "action": action_name,
            "executed": True,
            "data": data,
            "message": f"Acción '{action_name}' ejecutada en Google Workspace.",
        }
        await audit_manager.log_action(
            connector=self.id,
            action=action_name,
            params=params,
            status="executed",
            result=res,
            sensitive=True,
        )
        return res

    async def _dispatch_google_http(
        self,
        client: httpx.AsyncClient,
        headers: Dict[str, str],
        action_name: str,
        params: Dict[str, Any],
    ) -> Any:
        if action_name == "google_inbox_summary":
            text = await self.get_smart_inbox_summary(max_results=int(params.get("maxResults", 10)))
            return {"summary": text}

        if action_name == "google_list_emails":
            resp = await client.get(
                "https://gmail.googleapis.com/gmail/v1/users/me/messages",
                params={"maxResults": int(params.get("maxResults", 10))},
                headers=headers,
            )
            resp.raise_for_status()
            return resp.json()

        if action_name == "google_search_emails":
            resp = await client.get(
                "https://gmail.googleapis.com/gmail/v1/users/me/messages",
                params={"q": params.get("query", ""), "maxResults": int(params.get("maxResults", 10))},
                headers=headers,
            )
            resp.raise_for_status()
            return resp.json()

        if action_name == "google_read_email":
            msg_id = params.get("messageId", "")
            resp = await client.get(
                f"https://gmail.googleapis.com/gmail/v1/users/me/messages/{msg_id}",
                headers=headers,
            )
            resp.raise_for_status()
            return resp.json()

        if action_name == "google_send_email":
            msg = EmailMessage()
            msg["To"] = params["to"]
            msg["Subject"] = params.get("subject", "(Sin asunto)")
            msg.set_content(params.get("body", ""))
            raw = base64.urlsafe_b64encode(msg.as_bytes()).decode("ascii")
            resp = await client.post(
                "https://gmail.googleapis.com/gmail/v1/users/me/messages/send",
                json={"raw": raw},
                headers=headers,
            )
            resp.raise_for_status()
            return resp.json()

        if action_name == "google_reply_email":
            msg = EmailMessage()
            msg["To"] = params.get("to", "")
            msg["Subject"] = params.get("subject", "Re:")
            msg.set_content(params.get("body", ""))
            raw = base64.urlsafe_b64encode(msg.as_bytes()).decode("ascii")
            resp = await client.post(
                "https://gmail.googleapis.com/gmail/v1/users/me/messages/send",
                json={"raw": raw, "threadId": params.get("threadId", "")},
                headers=headers,
            )
            resp.raise_for_status()
            return resp.json()

        if action_name == "google_delete_email":
            msg_id = params["messageId"]
            resp = await client.post(
                f"https://gmail.googleapis.com/gmail/v1/users/me/messages/{msg_id}/trash",
                headers=headers,
            )
            resp.raise_for_status()
            return resp.json()

        if action_name == "google_list_events":
            resp = await client.get(
                "https://www.googleapis.com/calendar/v3/calendars/primary/events",
                params={"maxResults": int(params.get("maxResults", 10)), "singleEvents": "true"},
                headers=headers,
            )
            resp.raise_for_status()
            return resp.json()

        if action_name == "google_create_event":
            body = {
                "summary": params.get("summary", "Evento Liseth"),
                "description": params.get("description", ""),
                "start": {"dateTime": params["startDateTime"]},
                "end": {"dateTime": params["endDateTime"]},
            }
            resp = await client.post(
                "https://www.googleapis.com/calendar/v3/calendars/primary/events",
                json=body,
                headers=headers,
            )
            resp.raise_for_status()
            return resp.json()

        if action_name == "google_update_event":
            event_id = params["eventId"]
            resp = await client.patch(
                f"https://www.googleapis.com/calendar/v3/calendars/primary/events/{event_id}",
                json={k: v for k, v in params.items() if k != "eventId"},
                headers=headers,
            )
            resp.raise_for_status()
            return resp.json()

        if action_name == "google_delete_event":
            event_id = params["eventId"]
            resp = await client.delete(
                f"https://www.googleapis.com/calendar/v3/calendars/primary/events/{event_id}",
                headers=headers,
            )
            resp.raise_for_status()
            return {"deleted": True, "eventId": event_id}

        if action_name == "google_list_tasks":
            resp = await client.get(
                "https://tasks.googleapis.com/tasks/v1/lists/@default/tasks",
                headers=headers,
            )
            resp.raise_for_status()
            return resp.json()

        if action_name == "google_create_task":
            resp = await client.post(
                "https://tasks.googleapis.com/tasks/v1/lists/@default/tasks",
                json={"title": params.get("title", "Nueva tarea"), "notes": params.get("notes", "")},
                headers=headers,
            )
            resp.raise_for_status()
            return resp.json()

        if action_name == "google_complete_task":
            task_id = params["taskId"]
            resp = await client.patch(
                f"https://tasks.googleapis.com/tasks/v1/lists/@default/tasks/{task_id}",
                json={"status": "completed"},
                headers=headers,
            )
            resp.raise_for_status()
            return resp.json()

        if action_name == "google_delete_task":
            task_id = params["taskId"]
            resp = await client.delete(
                f"https://tasks.googleapis.com/tasks/v1/lists/@default/tasks/{task_id}",
                headers=headers,
            )
            resp.raise_for_status()
            return {"deleted": True, "taskId": task_id}

        if action_name == "google_upload_file":
            resp = await client.post(
                "https://www.googleapis.com/drive/v3/files",
                json={"name": params.get("name", "archivo_liseth.txt")},
                headers=headers,
            )
            resp.raise_for_status()
            return resp.json()

        if action_name == "google_delete_file":
            file_id = params["fileId"]
            resp = await client.delete(
                f"https://www.googleapis.com/drive/v3/files/{file_id}",
                headers=headers,
            )
            resp.raise_for_status()
            return {"deleted": True, "fileId": file_id}

        raise ValueError(f"Acción Google Workspace no soportada: {action_name}")

    async def get_smart_inbox_summary(self, max_results: int = 10, emails: Optional[List[dict]] = None) -> str:
        """
        Retrieves recent unread emails, classifies them as urgent vs promo/newsletters,
        and generates an executive voice/text summary for Santiago.
        """
        raw_emails = emails
        if raw_emails is None:
            token = await self._ensure_access_token()
            if not token:
                return (
                    "Su cuenta de Google Workspace no está vinculada aún, señor Santiago. "
                    "Puede iniciar sesión desde el menú de integraciones o configurar GOOGLE_CLIENT_ID en el archivo .env."
                )
            try:
                headers = {"Authorization": f"Bearer {token}"}
                async with httpx.AsyncClient(timeout=8.0) as client:
                    list_res = await client.get(
                        f"https://gmail.googleapis.com/gmail/v1/users/me/messages?q=is:unread&maxResults={max_results}",
                        headers=headers,
                    )
                    if list_res.status_code == 200:
                        msg_items = list_res.json().get("messages", [])
                        raw_emails = []
                        for m in msg_items[:max_results]:
                            detail_res = await client.get(
                                f"https://gmail.googleapis.com/gmail/v1/users/me/messages/{m['id']}?format=metadata",
                                headers=headers,
                            )
                            if detail_res.status_code == 200:
                                d = detail_res.json()
                                headers_list = d.get("payload", {}).get("headers", [])
                                subj = next((h["value"] for h in headers_list if h["name"].lower() == "subject"), "(Sin asunto)")
                                sender = next((h["value"] for h in headers_list if h["name"].lower() == "from"), "(Remitente desconocido)")
                                snip = d.get("snippet", "")
                                raw_emails.append({"id": m["id"], "subject": subj, "from": sender, "snippet": snip})
            except Exception as e:
                logger.error(f"[Gmail] Error al consultar Gmail API: {e}")
                return f"No fue posible consultar su bandeja de Gmail en este momento: {e}"

        if not raw_emails:
            return "No tiene correos no leídos en su bandeja de entrada de Gmail en este momento, señor Santiago."

        urgent: List[dict] = []
        promos: List[dict] = []
        regular: List[dict] = []

        promo_patterns = [
            "noreply", "no-reply", "newsletter", "marketing", "promo",
            "oferta", "descuento", "update", "digest", "linkedin", "amazon",
            "news", "noticias", "invitacion",
        ]
        urgent_patterns = [
            "urgente", "urgent", "asap", "importante", "factura",
            "reunión", "reunion", "pago", "contrato", "deadline",
            "atención", "atencion", "alerta", "prioridad",
        ]

        for em in raw_emails:
            subj = em.get("subject", "").lower()
            sender = em.get("from", "").lower()
            snip = em.get("snippet", "").lower()
            full_text = f"{subj} {sender} {snip}"

            if any(p in full_text for p in urgent_patterns):
                urgent.append(em)
            elif any(p in full_text for p in promo_patterns):
                promos.append(em)
            else:
                regular.append(em)

        lines = [f"Resumen de su bandeja Gmail ({len(raw_emails)} no leídos):"]

        if urgent:
            lines.append(f"\n🚨 Requieren su atención ({len(urgent)}):")
            for u in urgent:
                lines.append(f"- De {u.get('from', '')}: '{u.get('subject', '')}'")

        if regular:
            lines.append(f"\n📨 Mensajes generales ({len(regular)}):")
            for r in regular:
                lines.append(f"- {r.get('from', '')}: '{r.get('subject', '')}'")

        if promos:
            lines.append(f"\n📢 Boletines y promociones ignorados: {len(promos)} correo(s).")

        return "\n".join(lines)


google_connector = GoogleWorkspaceConnector()
