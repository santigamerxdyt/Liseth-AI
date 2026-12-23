"""NDEF records, session metadata and label recognition. Terminal operations are isolated."""

from __future__ import annotations

import hashlib
import hmac
import json
import logging
import re
from urllib.parse import urlsplit
import secrets
import time
import uuid
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

logger = logging.getLogger("jarvis.nfc_core_engine")


class NFCCoreEngine:
    """Prepare inert records without authorizing actions."""

    SUPPORTED_PROTOCOLS = ["NDEF", "Web NFC (NDEFReader)", "Windows Proximity", "PC/SC (inventario)"]

    RATES_TO_COP = {
        "COP": 1.0,
        "USD": 4150.0,
        "EUR": 4520.0,
        "USDT": 4155.0,
        "BTC": 278000000.0,
        "ETH": 10800000.0,
    }

    TAG_CAPACITIES = {
        "NTAG213": 144,
        "NTAG215": 504,
        "NTAG216": 888,
        "MIFARE_1K": 752,
        "DESFIRE_EV2": 4096,
        "DEFAULT": 504,
    }

    def __init__(self):
        self._memory_ledger: List[Dict[str, Any]] = []
        self._registered_tags = {}
        self._dynamic_links = {}
        self._file_transfers = {}
        self._merchant_catalogs = {}
        self._visits = {}
        self._audit_logs: List[Dict[str, Any]] = []

    # =========================================================================
    # 1. HARDWARE & DEVICE CAPABILITY DETECTION
    # =========================================================================

    def detect_device_capabilities(
        self,
        user_agent: str = "",
        client_platform: str = "",
        has_web_nfc: Optional[bool] = None,
    ) -> Dict[str, Any]:
        """
        Analyzes hardware, OS, and browser capabilities to determine available NFC operations,
        limitations, and fallback channels (QR, Universal Links, HTTPS, Bluetooth).
        """
        ua = (user_agent or "").lower()
        plat = (client_platform or "").lower()

        is_android = "android" in ua or "android" in plat
        is_ios = any(i in ua for i in ["iphone", "ipad", "ipod"]) or "ios" in plat
        is_desktop = not is_android and not is_ios
        web_nfc_available = has_web_nfc is True
        limitations = ["La presencia de la API no garantiza permiso, sensor activo ni compatibilidad con la etiqueta."]
        fallbacks = [{"channel": "dynamic_qr_code", "title": "QR para enlaces"},
                     {"channel": "universal_deep_link", "title": "Enlace HTTPS"}]
        if is_desktop:
            fallbacks.append({"channel": "windows_proximity", "title": "Comprobar sensor de Windows"})
        from app.services.terminal_payments import configuration
        return {
            "ok": True,
            "engine": "NFC CORE ENGINE v2.0 (Liseth AI)",
            "client_device": {
                "is_android": is_android,
                "is_ios": is_ios,
                "is_desktop": is_desktop,
                "platform": "Android" if is_android else ("iOS" if is_ios else "Desktop/PWA"),
            },
            "web_nfc_supported": web_nfc_available,
            "capabilities": {
                "ndef_read": web_nfc_available,
                "ndef_write": web_nfc_available,
                "ndef_lock": False,
                "smart_business_cards": True,
                "dynamic_links": True,
                "file_exchange_handshake": True,
                "contactless_checkout_links": False,
                "terminal_pos_hooks": configuration() == "TEST_CONFIGURED",
                "simulated_holographic_tap": False,
            },
            "supported_tag_types": self.SUPPORTED_PROTOCOLS,
            "web_nfc_api_reported": web_nfc_available,
            "limitations": limitations,
            "fallback_matrix": fallbacks,
            "timestamp": datetime.now(timezone.utc).isoformat(),
        }

    # =========================================================================
    # 2. NDEF ENCODING, DECODING & VALIDATION
    # =========================================================================

    def validate_tag_write(
        self,
        records: List[Dict[str, Any]],
        tag_type: str = "NTAG215",
        is_locked: bool = False,
    ) -> Dict[str, Any]:
        """
        Validates payload size against tag memory capacity and verifies write lock permissions.
        """
        if is_locked:
            return {
                "valid": False,
                "error": "La etiqueta NFC está protegida contra escritura (Read-Only / Locked).",
                "can_write": False,
            }

        capacity = self.TAG_CAPACITIES.get(tag_type.upper(), self.TAG_CAPACITIES["DEFAULT"])
        import ndef
        try:
            encoded = []
            for entry in records:
                kind, value = entry.get("recordType", entry.get("type")), entry["data"]
                if kind == "text":
                    encoded.append(ndef.TextRecord(value))
                elif kind == "url":
                    encoded.append(ndef.UriRecord(value))
                elif kind == "mime":
                    encoded.append(ndef.Record(entry["mediaType"], "", value.encode("utf-8")))
                else:
                    raise ValueError
            if not encoded:
                raise ValueError
            size = len(b"".join(ndef.message_encoder(encoded)))
            estimated_bytes = size + (5 if size >= 255 else 3) if tag_type.upper().startswith("NTAG") else size
        except (KeyError, ValueError, TypeError, AttributeError, ndef.EncodeError):
            return {"valid": False, "can_write": False, "error": "Registro NDEF no válido."}

        if estimated_bytes > capacity:
            return {
                "valid": False,
                "error": f"El tamaño del mensaje ({estimated_bytes} bytes) excede la capacidad de la etiqueta {tag_type} ({capacity} bytes).",
                "estimated_bytes": estimated_bytes,
                "capacity_bytes": capacity,
                "can_write": False,
            }

        return {
            "valid": True,
            "can_write": True,
            "estimated_bytes": estimated_bytes,
            "capacity_bytes": capacity,
            "remaining_bytes": capacity - estimated_bytes,
            "tag_type": tag_type,
        }

    def build_ndef_message(
        self,
        records_spec: List[Dict[str, Any]],
    ) -> List[Dict[str, Any]]:
        """
        Constructs standardized W3C NDEFRecord structures.
        Supports: 'text', 'url', 'mime', 'smart_poster'.
        """
        ndef_records = []
        for spec in records_spec:
            rtype = spec.get("type", "text").lower()
            data = spec.get("data", "")

            if rtype == "text":
                ndef_records.append({
                    "recordType": "text",
                    "data": str(data),
                    "lang": spec.get("lang", "es"),
                })
            elif rtype in ("url", "uri"):
                ndef_records.append({
                    "recordType": "url",
                    "data": str(data),
                })
            elif rtype == "mime":
                ndef_records.append({
                    "recordType": "mime",
                    "mediaType": spec.get("mediaType", "application/json"),
                    "data": json.dumps(data) if isinstance(data, (dict, list)) else str(data),
                })
            elif rtype == "smart_poster":
                ndef_records.append({
                    "recordType": "smart_poster",
                    "title": spec.get("title", ""),
                    "url": spec.get("url", ""),
                    "action": spec.get("action", "open"),
                })

        return ndef_records

    # =========================================================================
    # 3. SMART BUSINESS CARDS (vCard 3.0/4.0 & Dynamic Public Profiles)
    # =========================================================================

    def create_vcard_payload(
        self,
        name: str = "Santiago",
        role: str = "Administrador de Empresas / CEO",
        organization: str = "Universidad Nacional de Colombia - Sede Palmira",
        phone: str = "+57 312 237 6474",
        email: str = "santigamerxdyt@gmail.com",
        url: str = "https://github.com/santigamerxdyt/Liseth-AI",
        notes: str = "Contacto asistido por Liseth AI 2.0 / JARVIS",
        socials: Optional[Dict[str, str]] = None,
        commercial_info: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        """
        Creates an enterprise-grade digital business card (vCard 3.0) with configurable fields.
        """
        socials = socials or {}
        social_lines = ""
        for net, handle in socials.items():
            social_lines += f"X-SOCIALPROFILE;TYPE={net.upper()}:{handle}\r\n"

        comm_note = ""
        if commercial_info:
            c_desc = commercial_info.get("company_description", "")
            c_nequi = commercial_info.get("nequi", "+57 312 237 6474")
            c_breb = commercial_info.get("bre_b", "@NEQUISAN243100")
            comm_note = f" Pagos: Nequi {c_nequi} / Bre-B {c_breb}. {c_desc}"

        full_note = (notes + comm_note).strip()

        vcard_text = (
            "BEGIN:VCARD\r\n"
            "VERSION:3.0\r\n"
            f"FN:{name}\r\n"
            f"N:{name};;;;\r\n"
            f"TITLE:{role}\r\n"
            f"ORG:{organization}\r\n"
            f"TEL;TYPE=CELL,VOICE:{phone}\r\n"
            f"EMAIL;TYPE=INTERNET,PREF:{email}\r\n"
            f"URL:{url}\r\n"
            f"{social_lines}"
            f"NOTE:{full_note}\r\n"
            "END:VCARD\r\n"
        )

        ndef_records = [
            {"recordType": "mime", "mediaType": "text/vcard", "data": vcard_text},
            {"recordType": "url", "data": url},
            {"recordType": "text", "data": f"{name} — {role} ({organization})"},
        ]

        tx_id = f"VCARD-{uuid.uuid4().hex[:6].upper()}"
        entry = {
            "id": tx_id,
            "created_at": datetime.now(timezone.utc).isoformat(),
            "type": "vcard",
            "direction": "outgoing",
            "concept": f"Tarjeta Digital de {name}",
            "recipient": "Contacto Externo",
            "sender": name,
            "status": "ready_to_beam",
            "vcard_text": vcard_text,
            "ndef_records": ndef_records,
            "socials": socials,
            "commercial_info": commercial_info or {},
        }
        self._record_in_memory({k: entry[k] for k in ("id", "type", "created_at", "status")})
        return entry

    # =========================================================================
    # 4. SMART LINKS (Dynamic Redirects Managed from Backend)
    # =========================================================================

    def create_dynamic_link(
        self,
        short_code: str,
        title: str,
        destination_url: str,
        destination_type: str = "url",
        tag_id: Optional[str] = None,
        owner_user_id: Optional[str] = None,
        requires_auth: bool = False,
    ) -> Dict[str, Any]:
        """
        Creates or updates a dynamic link associated with NFC tags.
        Can be updated at any time without having to reflash physical hardware!
        """
        clean_code = short_code.strip().lower()
        dest = urlsplit(destination_url)
        if (not re.fullmatch(r"[a-z0-9_-]{1,64}", clean_code) or dest.scheme != "https" or not dest.hostname
                or dest.username is not None or re.search(r"""[\s<>"']""", destination_url)):
            raise ValueError("Enlace NFC no válido.")
        link_id = f"nlnk_{uuid.uuid4().hex[:10]}"

        link_entry = {
            "id": link_id,
            "short_code": clean_code,
            "tag_id": tag_id,
            "owner_user_id": owner_user_id,
            "title": title,
            "destination_url": destination_url,
            "destination_type": destination_type,
            "requires_auth": requires_auth,
            "clicks_count": 0,
            "is_active": True,
            "created_at": datetime.now(timezone.utc).isoformat(),
            "updated_at": datetime.now(timezone.utc).isoformat(),
        }
        self._dynamic_links[clean_code] = link_entry
        return link_entry

    def resolve_dynamic_link(self, short_code: str) -> Optional[Dict[str, Any]]:
        """Resolves dynamic short link and increments click counter."""
        clean_code = short_code.strip().lower()
        link = self._dynamic_links.get(clean_code)
        if not link or not link.get("is_active"):
            return None
        link["clicks_count"] += 1
        link["updated_at"] = datetime.now(timezone.utc).isoformat()
        return link

    # =========================================================================
    # 5. P2P SECURE FILE EXCHANGE (NFC Discovery Handshake + HTTPS Transport)
    # =========================================================================

    def create_file_transfer_intent(
        self,
        sender_user_id: str,
        file_name: str,
        file_url: str,
        file_size_bytes: int = 0,
        file_mime_type: str = "application/octet-stream",
        requires_owner_consent: bool = True,
        ttl_minutes: int = 15,
    ) -> Dict[str, Any]:
        """
        Prepares a safe file exchange handshake:
        NFC beams an ephemeral token with 15-minute TTL; the actual payload
        is downloaded over secure HTTPS, never overloading NFC bandwidth.
        """
        transfer_id = f"nftrans_{uuid.uuid4().hex[:12]}"
        access_token = f"BEAM-{secrets.token_urlsafe(24)}"
        now_dt = datetime.now(timezone.utc)
        expires_at = datetime.fromtimestamp(now_dt.timestamp() + (ttl_minutes * 60), timezone.utc)

        entry = {
            "id": transfer_id,
            "sender_user_id": sender_user_id,
            "file_name": file_name,
            "file_url": file_url,
            "file_size_bytes": file_size_bytes,
            "file_mime_type": file_mime_type,
            "access_token": access_token,
            "requires_owner_consent": requires_owner_consent,
            "consent_granted": not requires_owner_consent,
            "status": "ready_to_beam",
            "expires_at": expires_at.isoformat(),
            "created_at": now_dt.isoformat(),
            "ndef_records": [
                {
                    "recordType": "mime",
                    "mediaType": "application/vnd.liseth.file_exchange+json",
                    "data": json.dumps({
                        "protocol": "LISETH_BEAM_FILE_V1",
                        "transfer_id": transfer_id,
                        "file_name": file_name,
                        "file_size": file_size_bytes,
                        "mime": file_mime_type,
                        "token": access_token,
                        "expires_at": expires_at.isoformat(),
                    }),
                },
                {
                    "recordType": "url",
                    "data": f"/api/nfc/files/download/{access_token}",
                },
            ],
        }
        self._file_transfers[access_token] = entry
        return entry

    def redeem_file_transfer(
        self,
        access_token: str,
        recipient_user_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Validates file token, checks consent and expiration, and delivers download link."""
        entry = self._file_transfers.get(access_token)
        if not entry:
            return {"ok": False, "error": "Token de transferencia no encontrado o inválido."}

        # Check expiration
        exp_dt = datetime.fromisoformat(entry["expires_at"])
        if datetime.now(timezone.utc) > exp_dt:
            entry["status"] = "expired"
            return {"ok": False, "error": "El enlace de transferencia NFC ha expirado."}

        if entry.get("requires_owner_consent") and not entry.get("consent_granted"):
            return {
                "ok": False,
                "requires_consent": True,
                "message": "Se requiere confirmación explícita del propietario del archivo antes de transferirlo.",
            }

        if entry["status"] == "redeemed":
            return {"ok": False, "error": "Referencia ya utilizada."}
        entry["status"] = "redeemed"
        return {
            "ok": True,
            "file_name": entry["file_name"],
            "file_url": entry["file_url"],
            "file_size_bytes": entry["file_size_bytes"],
            "mime_type": entry["file_mime_type"],
            "sender_user_id": entry["sender_user_id"],
            "recipient_user_id": recipient_user_id,
        }

    # =========================================================================
    # 6. AI NFC TRIGGER & SMART AI TAGS
    # =========================================================================

    def create_ai_trigger_payload(
        self,
        agent_id: str = "jarvis_productivity",
        prompt_template: str = "Iniciar sesión de trabajo profundo",
        skill_code: Optional[str] = None,
        context_metadata: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        """
        Creates an NDEF payload that triggers a specific AI Agent or workflow on tap.
        """
        tx_id = f"AITAG-{uuid.uuid4().hex[:8].upper()}"
        payload = {
            "protocol": "LISETH_AI_NFC_TRIGGER_V1",
            "trigger_id": tx_id,
            "agent_id": agent_id,
            "prompt": prompt_template,
            "skill_code": skill_code,
            "context": context_metadata or {},
            "timestamp": datetime.now(timezone.utc).isoformat(),
        }

        ndef_records = [
            {
                "recordType": "mime",
                "mediaType": "application/vnd.liseth.ai_trigger+json",
                "data": json.dumps(payload, ensure_ascii=False),
            },
            {
                "recordType": "text",
                "data": f"Referencia local {tx_id}",
            },
            {
                "recordType": "text",
                "data": f"Asistente IA Liseth: {prompt_template} (Agente: {agent_id})",
            },
        ]

        return {
            "id": tx_id,
            "agent_id": agent_id,
            "prompt": prompt_template,
            "skill_code": skill_code,
            "payload": payload,
            "ndef_records": ndef_records,
            "status": "ready_to_beam",
        }

    # =========================================================================
    # 7. CONTACTLESS PAYMENTS & COMMERCE INFRASTRUCTURE
    # =========================================================================

    def convert_currency(self, amount: float, from_curr: str = "COP", to_curr: str = "USD") -> Dict[str, Any]:
        """Converts between COP, USD, EUR, USDT, BTC, and ETH."""
        f = from_curr.upper().strip()
        t = to_curr.upper().strip()
        if f not in self.RATES_TO_COP or t not in self.RATES_TO_COP:
            raise ValueError("Divisa sin tasa de referencia.")
        f_rate = self.RATES_TO_COP[f]
        t_rate = self.RATES_TO_COP[t]

        amount_cop = amount * f_rate
        converted = amount_cop / t_rate

        return {
            "amount": amount,
            "from_currency": f,
            "to_currency": t,
            "converted_amount": round(converted, 8 if t in ("BTC", "ETH") else 2),
            "source": "static_reference", "live": False,
            "exchange_rate": round(f_rate / t_rate, 6),
            "timestamp": datetime.now(timezone.utc).isoformat(),
        }

    def get_merchant_catalog(self, store_id=""):
        return self._merchant_catalogs.get(store_id)

    def record_merchant_checkin(self, store_id, user_id):
        merchant = self.get_merchant_catalog(store_id)
        if not merchant:
            return {"ok": False, "error": "Comercio sin configurar."}
        key = (store_id, user_id)
        points = int(merchant.get("visit_points", 0))
        self._visits[key] = self._visits.get(key, 0) + points
        return {"ok": True, "points_earned": points, "session_points": self._visits[key]}

    @staticmethod
    def public_tag(tag):
        return {k: tag[k] for k in ("id", "name", "status", "is_active", "tap_count") if k in tag}

    def enroll_security_badge(
        self,
        badge_uid: str,
        label: str = "Credencial de Santiago",
        secret: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Register a label for this session. This does not grant permissions."""
        uid_clean = badge_uid.upper().strip()
        secret_clean = secret or secrets.token_hex(32)
        shash = hashlib.sha256(f"{uid_clean}:{secret_clean}".encode("utf-8")).hexdigest()

        badge_entry = {
            "id": uid_clean,
            "uid": uid_clean,
            "label": label,
            "name": label,
            "category": "security_key",
            "status": "active",
            "created_at": datetime.now(timezone.utc).isoformat(),
            "secret_hash": shash,
            "is_active": True,
            "permissions": [],
        }
        self._registered_tags[uid_clean] = badge_entry
        return badge_entry

    def verify_security_badge(self, badge_uid: str) -> Dict[str, Any]:
        tag = self._registered_tags.get(badge_uid.upper().strip())
        label = tag["name"] if tag else "Etiqueta desconocida"
        return {"authorized": False, "recognized": bool(tag), "message": f"{label}. El UID no autentica al usuario."}

    def generate_tag_challenge(self, tag_id: str) -> Dict[str, Any]:
        """Generates an anti-replay cryptographic challenge nonce for sensitive tag operations."""
        tag = self._registered_tags.get(tag_id)
        if not tag:
            # Fallback by UID
            tag = next((t for t in self._registered_tags.values() if t.get("uid") == tag_id), None)
        if not tag:
            return {"ok": False, "error": "Tag no encontrado."}

        nonce = secrets.token_hex(16)
        tag["last_challenge"] = nonce
        tag["deadline"] = time.monotonic() + 60
        return {
            "ok": True,
            "tag_id": tag["id"],
            "uid": tag["uid"],
            "nonce": nonce,
            "expires_in_seconds": 60,
        }

    def verify_tag_challenge(self, tag_id: str, client_response_hmac: str) -> Dict[str, Any]:
        """Validates that tag or device possesses the cryptographic secret using HMAC-SHA256."""
        tag = self._registered_tags.get(tag_id)
        if not tag:
            tag = next((t for t in self._registered_tags.values() if t.get("uid") == tag_id), None)
        if not tag:
            return {"ok": False, "error": "Tag no encontrado."}

        nonce = tag.pop("last_challenge", None)
        if not nonce or time.monotonic() > tag.get("deadline", 0):
            return {"ok": False, "error": "No hay desafío activo para este tag."}

        secret = tag["secret_hash"]
        expected = hmac.new(secret.encode("utf-8"), nonce.encode("utf-8"), hashlib.sha256).hexdigest()

        if client_response_hmac.isascii() and hmac.compare_digest(expected, client_response_hmac):
            tag["tap_count"] = tag.get("tap_count", 0) + 1
            tag["last_tapped_at"] = datetime.now(timezone.utc).isoformat()
            return {"ok": True, "authenticated": True, "message": "Verificación criptográfica exitosa."}

        return {"ok": False, "authenticated": False, "error": "Firma criptográfica inválida (Posible clonación de tag)."}

    # =========================================================================
    # 9. INCOMING TAP PROCESSING & LEDGER
    # =========================================================================

    def process_incoming_tap(self, serial_number=None, records=None, raw_text=None, simulated=False):
        if simulated or not records or len(records) > 16:
            raise ValueError("Se requieren registros de una lectura NDEF.")
        kind = "ndef"
        if any(r.get("mediaType") == "application/vnd.liseth.payment+json" for r in records):
            kind = "untrusted_payment_request"
        entry = {"type": kind, "status": "READ", "payment_verified": False, "extracted_data": {},
                 "summary": f"{len(records)} registros NDEF. Sin efecto financiero.",
                 "id": uuid.uuid4().hex, "created_at": datetime.now(timezone.utc).isoformat()}
        self._record_in_memory(entry)
        return entry

    def get_ledger(self, limit: int = 50) -> List[Dict[str, Any]]:
        """Returns the most recent transactions from the ledger."""
        return list(reversed(self._memory_ledger[-limit:]))

    def clear_ledger(self) -> Dict[str, Any]:
        """Clears the transaction ledger."""
        count = len(self._memory_ledger)
        self._memory_ledger.clear()
        return {
            "ok": True,
            "message": f"Se limpiaron {count} registros del libro contable NFC.",
            "cleared_count": count,
        }

    def _record_in_memory(self, item: Dict[str, Any]) -> None:
        """Appends item to memory ledger, keeping up to 200 items."""
        self._memory_ledger.append(item)
        if len(self._memory_ledger) > 200:
            self._memory_ledger = self._memory_ledger[-200:]

    # =========================================================================
    # 10. STATUS & CREATOR NFC MANAGEMENT CENTER
    # =========================================================================

    def get_status(self) -> Dict[str, Any]:
        """Returns the operational status and capabilities of the NFC Core Engine."""
        return {
            "engine": "Liseth NFC",
            "supported_protocols": self.SUPPORTED_PROTOCOLS,
            "payment_methods": [],
            "beam_profiles": ["vCard", "Texto", "Enlaces"],
            "hardware_support": "Consultar /api/nfc/hardware y permisos del navegador",
            "status": "ONLINE",
            "total_transactions": len(self._memory_ledger),
            "registered_tags_count": len(self._registered_tags),
            "dynamic_links_count": len(self._dynamic_links),
        }

    def format_status_report(self, st: Dict[str, Any]) -> str:
        """Formats the status report for Señor Santiago."""
        methods = "\n".join([f"  - {m}" for m in st.get("payment_methods", [])])
        profiles = "\n".join([f"  - {p}" for p in st.get("beam_profiles", [])])
        return (
            "### 📶 Ecosistema NFC CORE — Motor Universal de Comunicación Inalámbrica\n"
            f"- **Motor**: `{st.get('engine')}`\n"
            f"- **Estado**: `ONLINE` | **Hardware**: `{st.get('hardware_support')}`\n"
            f"- **Etiquetas Registradas**: `{st.get('registered_tags_count')}` | **Enlaces Dinámicos**: `{st.get('dynamic_links_count')}`\n\n"
            f"**Métodos de Pago Contactless Habilitados**:\n{methods}\n\n"
            f"**Perfiles de Operación y Transmisión**:\n{profiles}\n\n"
            "Servicio de etiquetas activo. La autorización de pagos se verifica por separado."
        )

    def get_creator_dashboard(self) -> Dict[str, Any]:
        """Provides executive telemetry for CREATOR 'NFC Management Center'."""
        active_tags = sum(1 for t in self._registered_tags.values() if t.get("status") == "active")
        revoked_tags = sum(1 for t in self._registered_tags.values() if t.get("status") == "revoked")
        total_taps = sum(t.get("tap_count", 0) for t in self._registered_tags.values())

        return {
            "ok": True,
            "metrics": {
                "total_tags_registered": len(self._registered_tags),
                "active_tags": active_tags,
                "revoked_tags": revoked_tags,
                "total_taps_recorded": total_taps + len(self._memory_ledger),
                "dynamic_links_active": len(self._dynamic_links),
                "file_transfers_active": len(self._file_transfers),
                "merchants_enrolled": len(self._merchant_catalogs),
            },
            "tags": [self.public_tag(t) for t in self._registered_tags.values()],
            "dynamic_links": list(self._dynamic_links.values()),
            "recent_ledger": self.get_ledger(limit=15),
            "timestamp": datetime.now(timezone.utc).isoformat(),
        }


# Global singleton instance & backwards-compatible class alias
nfc_service = NFCCoreEngine()
NFCService = NFCCoreEngine
