"""
Zero-Trust Cryptography, Node Identity, Pairing & Authorization for LISETH Intelligence Network.
Uses standard primitives from `cryptography` (Ed25519, X25519, HKDF-SHA256, AES-256-GCM)
and existing AES-256-GCM envelope storage (`app.core.crypto`) for private keys at rest.
"""
from __future__ import annotations

import base64
import hashlib
import json
import os
import secrets
import threading
import time
import uuid
from collections import deque
from dataclasses import dataclass
from typing import Any, Deque, Dict, List, Optional, Set
from urllib.parse import quote

from cryptography.exceptions import InvalidSignature, InvalidTag
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey
from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey, X25519PublicKey
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

from app.core.crypto import decrypt as crypto_decrypt, encrypt as crypto_encrypt
from app.network.store import NetworkStore, utc_now_iso

PROTOCOL_VERSION = 1
MAX_TIMESTAMP_SKEW_SECONDS = 300
CODE_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"  # Unambiguous base32-like human alphabet

NODE_TYPES = ("desktop", "laptop", "server", "mobile", "compute", "agent_node", "viewer")
NODE_MODES = ("full", "compute", "sync", "mobile_client", "viewer")

ALL_PERMISSIONS: Set[str] = {
    "SYNC_READ",
    "SYNC_WRITE",
    "MEMORY_PERSONAL",
    "MEMORY_SHARED",
    "FILE_TRANSFER",
    "TASK_EXECUTE_TYPED",
    "WORKSPACE_COLLAB",
    "NOTIFY_RECEIVE",
    "APPROVAL_GRANT",
    "ADMINISTRATIVE",
}

MOBILE_FORBIDDEN_PERMISSIONS: Set[str] = {"ADMINISTRATIVE"}
ALWAYS_APPROVAL_ACTIONS: Set[str] = {
    "delete_file",
    "overwrite_file",
    "revoke_node",
    "rotate_keys",
    "grant_permission",
    "system_shutdown",
    "modify_core",
}


def _b64e(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")


def _b64d(text: str) -> bytes:
    pad = "=" * ((4 - len(text) % 4) % 4)
    return base64.urlsafe_b64decode(text + pad)


def compute_fingerprint(ed25519_public_b64: str) -> str:
    """Human-verifiable short SHA-256 fingerprint (8 grouped hex blocks)."""
    digest = hashlib.sha256(_b64d(ed25519_public_b64)).hexdigest().upper()
    return "-".join(digest[i : i + 4] for i in range(0, 32, 4))


def derive_node_id(ed25519_public_b64: str) -> str:
    return "node_" + hashlib.sha256(_b64d(ed25519_public_b64)).hexdigest()[:16]


def canonical_signing_bytes(
    *,
    method: str,
    path: str,
    timestamp: str,
    nonce: str,
    node_id: str,
    token_version: int,
    body_bytes: bytes,
    correlation_id: str,
) -> bytes:
    body_hash = hashlib.sha256(body_bytes or b"").hexdigest()
    material = "\n".join(
        [
            method.upper(),
            path,
            str(timestamp),
            nonce,
            node_id,
            str(int(token_version)),
            body_hash,
            correlation_id,
        ]
    )
    return material.encode("utf-8")


@dataclass
class AuthResult:
    ok: bool
    reason: str
    node: Optional[Dict[str, Any]] = None
    correlation_id: str = ""
    session_id: str = ""


class NodeIdentity:
    """Persistent asymmetric identity (Ed25519 signing + X25519 E2E key exchange)."""

    def __init__(self, store: NetworkStore, encryption_secret: Optional[str] = None):
        self.store = store
        self._secret = encryption_secret
        self._lock = threading.RLock()
        self.node_id: str = ""
        self.fingerprint: str = ""
        self.ed25519_public_b64: str = ""
        self.x25519_public_b64: str = ""
        self._ed_priv: Optional[Ed25519PrivateKey] = None
        self._x_priv: Optional[X25519PrivateKey] = None
        self._load_or_create()

    def _load_or_create(self) -> None:
        with self._lock:
            with self.store.connect() as conn:
                row = conn.execute("SELECT * FROM net_identity WHERE id = 1").fetchone()
            if row:
                ed_raw = crypto_decrypt(row["ed25519_private_enc"], secret=self._secret)
                x_raw = crypto_decrypt(row["x25519_private_enc"], secret=self._secret)
                if not ed_raw or not x_raw:
                    raise RuntimeError("No se pudo descifrar la identidad criptográfica local del nodo.")
                self._ed_priv = Ed25519PrivateKey.from_private_bytes(_b64d(ed_raw))
                self._x_priv = X25519PrivateKey.from_private_bytes(_b64d(x_raw))
                self.node_id = row["node_id"]
                self.ed25519_public_b64 = row["ed25519_public_b64"]
                self.x25519_public_b64 = row["x25519_public_b64"]
                self.fingerprint = row["fingerprint"]
                return

            ed_priv = Ed25519PrivateKey.generate()
            x_priv = X25519PrivateKey.generate()
            ed_pub_b64 = _b64e(ed_priv.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw))
            x_pub_b64 = _b64e(x_priv.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw))
            ed_priv_b64 = _b64e(ed_priv.private_bytes(serialization.Encoding.Raw, serialization.PrivateFormat.Raw, serialization.NoEncryption()))
            x_priv_b64 = _b64e(x_priv.private_bytes(serialization.Encoding.Raw, serialization.PrivateFormat.Raw, serialization.NoEncryption()))
            node_id = derive_node_id(ed_pub_b64)
            fp = compute_fingerprint(ed_pub_b64)
            now = utc_now_iso()
            with self.store.connect() as conn:
                conn.execute(
                    "INSERT INTO net_identity(id, node_id, ed25519_private_enc, ed25519_public_b64, "
                    "x25519_private_enc, x25519_public_b64, fingerprint, protocol_version, created_at) "
                    "VALUES (1, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (
                        node_id,
                        crypto_encrypt(ed_priv_b64, secret=self._secret),
                        ed_pub_b64,
                        crypto_encrypt(x_priv_b64, secret=self._secret),
                        x_pub_b64,
                        fp,
                        PROTOCOL_VERSION,
                        now,
                    ),
                )
                conn.commit()
            self._ed_priv = ed_priv
            self._x_priv = x_priv
            self.node_id = node_id
            self.ed25519_public_b64 = ed_pub_b64
            self.x25519_public_b64 = x_pub_b64
            self.fingerprint = fp

    def public_descriptor(self) -> Dict[str, Any]:
        """Safe public identity payload — NEVER exposes private key bytes."""
        return {
            "node_id": self.node_id,
            "ed25519_public_b64": self.ed25519_public_b64,
            "x25519_public_b64": self.x25519_public_b64,
            "fingerprint": self.fingerprint,
            "protocol_version": PROTOCOL_VERSION,
        }

    def sign_request_headers(
        self,
        *,
        method: str,
        path: str,
        body_bytes: bytes = b"",
        token_version: int = 1,
        correlation_id: Optional[str] = None,
        nonce: Optional[str] = None,
        timestamp: Optional[int] = None,
    ) -> Dict[str, str]:
        assert self._ed_priv is not None
        ts = str(int(timestamp if timestamp is not None else time.time()))
        nc = nonce or secrets.token_urlsafe(18)
        cid = correlation_id or f"corr_{uuid.uuid4().hex[:12]}"
        payload = canonical_signing_bytes(
            method=method,
            path=path,
            timestamp=ts,
            nonce=nc,
            node_id=self.node_id,
            token_version=token_version,
            body_bytes=body_bytes,
            correlation_id=cid,
        )
        sig_b64 = _b64e(self._ed_priv.sign(payload))
        return {
            "X-Liseth-Node-Id": self.node_id,
            "X-Liseth-Protocol": str(PROTOCOL_VERSION),
            "X-Liseth-Timestamp": ts,
            "X-Liseth-Nonce": nc,
            "X-Liseth-Token-Version": str(int(token_version)),
            "X-Liseth-Correlation-Id": cid,
            "X-Liseth-Signature": sig_b64,
        }

    def _derive_shared_key(self, peer_x25519_public_b64: str, context: str) -> bytes:
        assert self._x_priv is not None
        peer_pub = X25519PublicKey.from_public_bytes(_b64d(peer_x25519_public_b64))
        shared = self._x_priv.exchange(peer_pub)
        hkdf = HKDF(
            algorithm=hashes.SHA256(),
            length=32,
            salt=None,
            info=f"liseth-net-e2e-v1::{context}".encode("utf-8"),
        )
        return hkdf.derive(shared)

    def encrypt_for_peer(self, peer_x25519_public_b64: str, plaintext: bytes, context: str = "sync") -> Dict[str, str]:
        """X25519 ECDH + HKDF-SHA256 + AES-256-GCM authenticated E2E envelope."""
        key = self._derive_shared_key(peer_x25519_public_b64, context)
        nonce = os.urandom(12)
        aad = f"{self.node_id}::{context}::v{PROTOCOL_VERSION}".encode("utf-8")
        ct = AESGCM(key).encrypt(nonce, plaintext, aad)
        return {
            "alg": "X25519-HKDF-SHA256-AES256GCM",
            "sender_node_id": self.node_id,
            "sender_x25519_b64": self.x25519_public_b64,
            "context": context,
            "nonce_b64": _b64e(nonce),
            "ciphertext_b64": _b64e(ct),
        }

    def decrypt_from_peer(self, peer_node_id: str, peer_x25519_public_b64: str, envelope: Dict[str, str]) -> bytes:
        if envelope.get("alg") != "X25519-HKDF-SHA256-AES256GCM":
            raise ValueError("Algoritmo E2E no soportado.")
        if envelope.get("sender_node_id") != peer_node_id:
            raise ValueError("Identidad emisora del sobre E2E no coincide.")
        context = str(envelope.get("context") or "sync")
        key = self._derive_shared_key(peer_x25519_public_b64, context)
        nonce = _b64d(envelope["nonce_b64"])
        ct = _b64d(envelope["ciphertext_b64"])
        aad = f"{peer_node_id}::{context}::v{PROTOCOL_VERSION}".encode("utf-8")
        try:
            return AESGCM(key).decrypt(nonce, ct, aad)
        except InvalidTag as exc:
            raise ValueError("Integridad E2E inválida o clave no autorizada.") from exc


class NetworkSecurityManager:
    """Zero-trust mutual auth, replay defense, rate limiting, pairing, rotation & revocation."""

    def __init__(self, store: NetworkStore, identity: NodeIdentity):
        self.store = store
        self.identity = identity
        self._lock = threading.RLock()
        self._rate_buckets: Dict[str, Deque[float]] = {}
        self._revocation_hooks: List[Any] = []

    def on_revoked(self, callback: Any) -> None:
        self._revocation_hooks.append(callback)

    # ------------------------------------------------------------------
    # Pairing (Phase 3 — single-use, short-lived, no permanent keys)
    # ------------------------------------------------------------------
    def issue_pairing_code(
        self,
        *,
        intended_name: str = "Nuevo Dispositivo",
        intended_node_type: str = "desktop",
        intended_permissions: Optional[List[str]] = None,
        ttl_seconds: Optional[int] = None,
        hub_hint_url: str = "",
    ) -> Dict[str, Any]:
        if intended_node_type not in NODE_TYPES:
            raise ValueError(f"Tipo de nodo inválido: {intended_node_type}")
        cfg = self.store.get_config()
        ttl = max(60, min(int(ttl_seconds or cfg.get("pairing_ttl_seconds", 300)), 900))
        raw_chars = "".join(secrets.choice(CODE_ALPHABET) for _ in range(12))
        code = f"{raw_chars[:4]}-{raw_chars[4:8]}-{raw_chars[8:]}"
        code_hash = hashlib.sha256(code.replace("-", "").upper().encode("utf-8")).hexdigest()
        code_id = f"pair_{uuid.uuid4().hex[:12]}"
        perms = self._sanitize_permissions(intended_permissions or ["SYNC_READ", "NOTIFY_RECEIVE"], intended_node_type)
        expires_at = time.time() + ttl
        now = utc_now_iso()
        with self.store._lock:
            with self.store.connect() as conn:
                conn.execute(
                    "INSERT INTO net_pairing_codes("
                    "code_id, code_hash, status, intended_name, intended_node_type, intended_permissions_json, expires_at, created_at"
                    ") VALUES (?, ?, 'issued', ?, ?, ?, ?, ?)",
                    (code_id, code_hash, intended_name[:120], intended_node_type, json.dumps(perms), expires_at, now),
                )
                conn.commit()
        self.store.log_audit(
            actor="owner",
            event_type="pairing_code_issued",
            decision="ALLOW",
            resource=code_id,
            detail=f"Código temporal emitido para '{intended_name}' ({intended_node_type}), expira en {ttl}s.",
        )
        qr_uri = (
            f"liseth-pair://v{PROTOCOL_VERSION}?code={quote(code)}"
            f"&hub={quote(self.identity.node_id)}"
            f"&fp={quote(self.identity.fingerprint[:19])}"
            + (f"&url={quote(hub_hint_url)}" if hub_hint_url else "")
        )
        return {
            "code_id": code_id,
            "pairing_code": code,
            "qr_uri": qr_uri,
            "hub_node_id": self.identity.node_id,
            "hub_fingerprint": self.identity.fingerprint,
            "expires_at": expires_at,
            "ttl_seconds": ttl,
            "single_use": True,
        }

    def claim_pairing_code(
        self,
        *,
        pairing_code: str,
        device_name: str,
        node_type: str,
        os_name: str,
        liseth_version: str,
        node_mode: str,
        capabilities: List[str],
        ed25519_public_b64: str,
        x25519_public_b64: str,
        endpoint_url: str = "",
        protocol_version: int = PROTOCOL_VERSION,
    ) -> Dict[str, Any]:
        """Step 2-4: Candidate device submits its public identity with a single-use code."""
        if int(protocol_version) != PROTOCOL_VERSION:
            raise ValueError(f"Versión de protocolo incompatible: {protocol_version} (esperada {PROTOCOL_VERSION}).")
        if node_type not in NODE_TYPES:
            raise ValueError(f"Tipo de nodo no válido: {node_type}")
        if node_mode not in NODE_MODES:
            raise ValueError(f"Modo de nodo no válido: {node_mode}")
        # Validate public keys parse properly
        Ed25519PublicKey.from_public_bytes(_b64d(ed25519_public_b64))
        X25519PublicKey.from_public_bytes(_b64d(x25519_public_b64))
        fp = compute_fingerprint(ed25519_public_b64)
        normalized = (pairing_code or "").replace("-", "").replace(" ", "").upper()
        if len(normalized) != 12:
            raise ValueError("Formato de código de vinculación inválido.")
        code_hash = hashlib.sha256(normalized.encode("utf-8")).hexdigest()
        now = time.time()
        now_iso = utc_now_iso()
        pending_audit = None
        with self.store._lock:
            with self.store.connect() as conn:
                row = conn.execute("SELECT * FROM net_pairing_codes WHERE code_hash = ?", (code_hash,)).fetchone()
                if not row:
                    pending_audit = ("DENY", "", "Código inválido.")
                    err_msg = "Código de vinculación inválido o inexistente."
                elif row["status"] != "issued":
                    pending_audit = ("DENY", row["code_id"], f"Estado={row['status']}")
                    err_msg = "El código de vinculación ya fue utilizado, expiró o fue rechazado."
                elif float(row["expires_at"]) < now:
                    conn.execute("UPDATE net_pairing_codes SET status = 'expired' WHERE code_id = ?", (row["code_id"],))
                    conn.commit()
                    pending_audit = ("DENY", row["code_id"], "Expirado")
                    err_msg = "El código de vinculación ha expirado."
                else:
                    err_msg = ""
                    conn.execute(
                        "UPDATE net_pairing_codes SET status='pending', requested_by_name=?, requested_node_type=?, "
                        "requested_os=?, requested_version=?, requested_mode=?, requested_capabilities_json=?, "
                        "requested_ed25519_b64=?, requested_x25519_b64=?, requested_fingerprint=?, requested_endpoint=?, consumed_at=? "
                        "WHERE code_id = ? AND status = 'issued'",
                        (
                            device_name[:120],
                            node_type,
                            os_name[:80],
                            liseth_version[:40],
                            node_mode,
                            json.dumps([str(c)[:60] for c in capabilities[:40]]),
                            ed25519_public_b64,
                            x25519_public_b64,
                            fp,
                            endpoint_url[:240],
                            now_iso,
                            row["code_id"],
                        ),
                    )
                    conn.commit()
        if pending_audit:
            self.store.log_audit(actor="peer", event_type="pairing_claim", decision=pending_audit[0], resource=pending_audit[1], detail=pending_audit[2])
            raise PermissionError(err_msg)
        self.store.log_audit(
            actor="peer",
            event_type="pairing_claim_pending",
            decision="PENDING",
            resource=row["code_id"],
            detail=f"Solicitud pendiente de '{device_name}' ({node_type}) fp={fp[:19]}.",
        )
        return {
            "ok": True,
            "code_id": row["code_id"],
            "status": "pending_owner_approval",
            "candidate_fingerprint": fp,
            "hub_node_id": self.identity.node_id,
            "hub_ed25519_public_b64": self.identity.ed25519_public_b64,
            "hub_x25519_public_b64": self.identity.x25519_public_b64,
            "hub_fingerprint": self.identity.fingerprint,
        }

    def approve_pairing(
        self,
        code_id: str,
        *,
        name: Optional[str] = None,
        permissions: Optional[List[str]] = None,
        allowed_workspaces: Optional[List[str]] = None,
        allowed_projects: Optional[List[str]] = None,
        transport_kind: str = "private_http",
        budget_tokens_daily: int = 25000,
    ) -> Dict[str, Any]:
        """Owner approves pending pairing; single-use code becomes permanently consumed."""
        now_iso = utc_now_iso()
        with self.store._lock:
            with self.store.connect() as conn:
                row = conn.execute("SELECT * FROM net_pairing_codes WHERE code_id = ?", (code_id,)).fetchone()
                if not row:
                    raise ValueError("Solicitud de vinculación no encontrada.")
                if row["status"] != "pending":
                    raise ValueError(f"La solicitud no está pendiente de aprobación (estado={row['status']}).")
                if float(row["expires_at"]) < time.time():
                    conn.execute("UPDATE net_pairing_codes SET status = 'expired' WHERE code_id = ?", (code_id,))
                    conn.commit()
                    raise ValueError("La solicitud de vinculación ha expirado.")
                ed_pub = row["requested_ed25519_b64"]
                x_pub = row["requested_x25519_b64"]
                node_id = derive_node_id(ed_pub)
                node_type = row["requested_node_type"] or row["intended_node_type"]
                if node_type == "mobile":
                    default_perms = ["SYNC_READ", "NOTIFY_RECEIVE", "APPROVAL_GRANT"]
                else:
                    default_perms = json.loads(row["intended_permissions_json"] or '["SYNC_READ"]')
                final_perms = self._sanitize_permissions(permissions if permissions is not None else default_perms, node_type)
                final_name = (name or row["requested_by_name"] or row["intended_name"])[:120]
                fp = row["requested_fingerprint"] or compute_fingerprint(ed_pub)
                ws_list = list(allowed_workspaces if allowed_workspaces is not None else ["default"])
                proj_list = list(allowed_projects if allowed_projects is not None else [])
                endpoint = row["requested_endpoint"] or ""
                if endpoint.startswith(("http://127.0.0.1", "http://localhost")) and transport_kind == "private_http":
                    transport_kind = "local"

                conn.execute(
                    "INSERT INTO net_nodes("
                    "node_id, name, node_type, node_mode, os_name, liseth_version, protocol_version, "
                    "ed25519_public_b64, x25519_public_b64, fingerprint, capabilities_json, permissions_json, "
                    "allowed_workspaces_json, allowed_projects_json, endpoint_url, transport_kind, status, "
                    "token_version, budget_tokens_daily, created_at, updated_at"
                    ") VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'online', 1, ?, ?, ?) "
                    "ON CONFLICT(node_id) DO UPDATE SET "
                    "name=excluded.name, node_type=excluded.node_type, node_mode=excluded.node_mode, "
                    "ed25519_public_b64=excluded.ed25519_public_b64, x25519_public_b64=excluded.x25519_public_b64, "
                    "fingerprint=excluded.fingerprint, capabilities_json=excluded.capabilities_json, "
                    "permissions_json=excluded.permissions_json, allowed_workspaces_json=excluded.allowed_workspaces_json, "
                    "allowed_projects_json=excluded.allowed_projects_json, endpoint_url=excluded.endpoint_url, "
                    "transport_kind=excluded.transport_kind, revoked_at=NULL, revoked_reason='', paused=0, "
                    "token_version=net_nodes.token_version+1, status='online', updated_at=excluded.updated_at",
                    (
                        node_id,
                        final_name,
                        node_type,
                        row["requested_mode"] or "full",
                        row["requested_os"] or "",
                        row["requested_version"] or "",
                        PROTOCOL_VERSION,
                        ed_pub,
                        x_pub,
                        fp,
                        row["requested_capabilities_json"] or "[]",
                        json.dumps(final_perms),
                        json.dumps(ws_list),
                        json.dumps(proj_list),
                        endpoint,
                        transport_kind,
                        max(0, int(budget_tokens_daily)),
                        now_iso,
                        now_iso,
                    ),
                )
                conn.execute(
                    "UPDATE net_pairing_codes SET status = 'consumed', approved_node_id = ? WHERE code_id = ?",
                    (node_id, code_id),
                )
                conn.commit()
        self.store.log_audit(
            actor="owner",
            node_id=node_id,
            event_type="pairing_approved",
            decision="ALLOW",
            resource=code_id,
            detail=f"Dispositivo '{final_name}' ({node_type}) aprobado con permisos={final_perms}.",
        )
        return self.get_node(node_id) or {}

    def reject_pairing(self, code_id: str) -> Dict[str, Any]:
        with self.store._lock:
            with self.store.connect() as conn:
                cur = conn.execute(
                    "UPDATE net_pairing_codes SET status = 'rejected' WHERE code_id = ? AND status IN ('issued', 'pending')",
                    (code_id,),
                )
                conn.commit()
                if not cur.rowcount:
                    raise ValueError("Solicitud de vinculación no encontrada o ya procesada.")
        self.store.log_audit(actor="owner", event_type="pairing_rejected", decision="DENY", resource=code_id)
        return {"ok": True, "code_id": code_id, "status": "rejected"}

    def list_pairing_requests(self) -> List[Dict[str, Any]]:
        self.store.prune_expired_security_state()
        with self.store._lock:
            with self.store.connect() as conn:
                rows = conn.execute(
                    "SELECT code_id, status, intended_name, intended_node_type, requested_by_name, "
                    "requested_node_type, requested_os, requested_version, requested_mode, "
                    "requested_fingerprint, requested_endpoint, approved_node_id, expires_at, created_at, consumed_at "
                    "FROM net_pairing_codes ORDER BY created_at DESC LIMIT 50"
                ).fetchall()
        return [dict(r) for r in rows]

    # ------------------------------------------------------------------
    # Trusted Peer Verification (Mutual Auth, Replay Defense, Rate Limit)
    # ------------------------------------------------------------------
    def _sanitize_permissions(self, perms: List[str], node_type: str) -> List[str]:
        clean = []
        for p in perms:
            val = str(p).strip().upper()
            if val not in ALL_PERMISSIONS:
                continue
            if node_type == "mobile" and val in MOBILE_FORBIDDEN_PERMISSIONS:
                continue
            if val not in clean:
                clean.append(val)
        return clean

    def _row_to_node(self, row: Any) -> Dict[str, Any]:
        d = dict(row)
        d["capabilities"] = json.loads(d.pop("capabilities_json", "[]") or "[]")
        d["permissions"] = json.loads(d.pop("permissions_json", "[]") or "[]")
        d["allowed_workspaces"] = json.loads(d.pop("allowed_workspaces_json", "[]") or "[]")
        d["allowed_projects"] = json.loads(d.pop("allowed_projects_json", "[]") or "[]")
        d["resources"] = json.loads(d.pop("resources_json", "{}") or "{}")
        d["paused"] = bool(d.get("paused"))
        return d

    def get_node(self, node_id: str) -> Optional[Dict[str, Any]]:
        with self.store._lock:
            with self.store.connect() as conn:
                row = conn.execute("SELECT * FROM net_nodes WHERE node_id = ?", (node_id,)).fetchone()
        return self._row_to_node(row) if row else None

    def register_trusted_hub_or_peer(
        self,
        *,
        name: str,
        ed25519_public_b64: str,
        x25519_public_b64: str,
        node_type: str = "server",
        node_mode: str = "full",
        endpoint_url: str = "",
        transport_kind: str = "local",
        permissions: Optional[List[str]] = None,
        allowed_workspaces: Optional[List[str]] = None,
        capabilities: Optional[List[str]] = None,
    ) -> Dict[str, Any]:
        """Registers a peer after pairing approval on the node side (e.g., secondary trusting hub)."""
        Ed25519PublicKey.from_public_bytes(_b64d(ed25519_public_b64))
        X25519PublicKey.from_public_bytes(_b64d(x25519_public_b64))
        node_id = derive_node_id(ed25519_public_b64)
        fp = compute_fingerprint(ed25519_public_b64)
        perms = self._sanitize_permissions(permissions or ["SYNC_READ", "SYNC_WRITE", "MEMORY_SHARED"], node_type)
        now = utc_now_iso()
        with self.store._lock:
            with self.store.connect() as conn:
                conn.execute(
                    "INSERT INTO net_nodes("
                    "node_id, name, node_type, node_mode, protocol_version, ed25519_public_b64, x25519_public_b64, "
                    "fingerprint, capabilities_json, permissions_json, allowed_workspaces_json, endpoint_url, "
                    "transport_kind, status, token_version, created_at, updated_at"
                    ") VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'online', 1, ?, ?) "
                    "ON CONFLICT(node_id) DO UPDATE SET "
                    "name=excluded.name, endpoint_url=excluded.endpoint_url, transport_kind=excluded.transport_kind, "
                    "permissions_json=excluded.permissions_json, allowed_workspaces_json=excluded.allowed_workspaces_json, "
                    "revoked_at=NULL, updated_at=excluded.updated_at",
                    (
                        node_id,
                        name[:120],
                        node_type,
                        node_mode,
                        PROTOCOL_VERSION,
                        ed25519_public_b64,
                        x25519_public_b64,
                        fp,
                        json.dumps(capabilities or []),
                        json.dumps(perms),
                        json.dumps(allowed_workspaces or ["default"]),
                        endpoint_url[:240],
                        transport_kind,
                        now,
                        now,
                    ),
                )
                conn.commit()
        return self.get_node(node_id) or {}

    def verify_signed_request(
        self,
        *,
        method: str,
        path: str,
        headers: Dict[str, str],
        body_bytes: bytes = b"",
        client_ip: str = "",
    ) -> AuthResult:
        """Strictly validates protocol version, Ed25519 signature, skew, nonce replay, token_version, revocation, and rate limit."""
        h = {k.lower(): v for k, v in headers.items()}
        node_id = (h.get("x-liseth-node-id") or "").strip()
        proto = (h.get("x-liseth-protocol") or "").strip()
        ts_raw = (h.get("x-liseth-timestamp") or "").strip()
        nonce = (h.get("x-liseth-nonce") or "").strip()
        tok_ver_raw = (h.get("x-liseth-token-version") or "").strip()
        cid = (h.get("x-liseth-correlation-id") or "").strip() or f"corr_{uuid.uuid4().hex[:10]}"
        sig_b64 = (h.get("x-liseth-signature") or "").strip()

        if not all([node_id, proto, ts_raw, nonce, tok_ver_raw, sig_b64]):
            return AuthResult(False, "Cabeceras de autenticación mutua incompletas.", correlation_id=cid)
        if proto != str(PROTOCOL_VERSION):
            return AuthResult(False, f"Protocolo incompatible: {proto}", correlation_id=cid)
        try:
            ts = int(ts_raw)
            tok_ver = int(tok_ver_raw)
        except ValueError:
            return AuthResult(False, "Timestamp o versión de credencial inválidos.", correlation_id=cid)
        now = time.time()
        if abs(now - ts) > MAX_TIMESTAMP_SKEW_SECONDS:
            self.store.log_audit(actor="peer", node_id=node_id, event_type="auth_rejected", decision="DENY", detail="Timestamp fuera de ventana.", correlation_id=cid)
            return AuthResult(False, "Solicitud expirada o reloj desfasado.", correlation_id=cid)

        node = self.get_node(node_id)
        if not node:
            self.store.log_audit(actor="peer", node_id=node_id, event_type="auth_rejected", decision="DENY", detail="Dispositivo no registrado.", correlation_id=cid)
            return AuthResult(False, "Dispositivo no autorizado.", correlation_id=cid)
        if node.get("revoked_at"):
            self.store.log_audit(actor="peer", node_id=node_id, event_type="auth_revoked", decision="DENY", detail="Nodo revocado.", correlation_id=cid)
            return AuthResult(False, "Dispositivo revocado.", correlation_id=cid)
        if node.get("paused"):
            return AuthResult(False, "Dispositivo en pausa por el propietario.", correlation_id=cid)
        if tok_ver != int(node.get("token_version", 1)):
            self.store.log_audit(actor="peer", node_id=node_id, event_type="auth_stale_token", decision="DENY", detail="token_version obsoleta.", correlation_id=cid)
            return AuthResult(False, "Credencial rotada o revocada.", correlation_id=cid)

        # Sliding-window rate limit per node
        rpm = max(10, int(self.store.get_config().get("node_rate_limit_rpm", 120)))
        with self._lock:
            bucket = self._rate_buckets.setdefault(node_id, deque(maxlen=500))
            cutoff = now - 60.0
            while bucket and bucket[0] < cutoff:
                bucket.popleft()
            if len(bucket) >= rpm:
                self.store.log_audit(actor="peer", node_id=node_id, event_type="rate_limited", decision="DENY", detail=f"RPM>{rpm}", correlation_id=cid)
                return AuthResult(False, "Límite de tráfico por nodo excedido.", correlation_id=cid)
            bucket.append(now)

        # Verify Ed25519 signature BEFORE recording nonce to avoid nonce DoS by spoofers
        payload = canonical_signing_bytes(
            method=method,
            path=path,
            timestamp=ts_raw,
            nonce=nonce,
            node_id=node_id,
            token_version=tok_ver,
            body_bytes=body_bytes,
            correlation_id=cid,
        )
        try:
            pub = Ed25519PublicKey.from_public_bytes(_b64d(node["ed25519_public_b64"]))
            pub.verify(_b64d(sig_b64), payload)
        except (InvalidSignature, ValueError):
            self.store.log_audit(actor="peer", node_id=node_id, event_type="bad_signature", decision="DENY", detail="Firma Ed25519 inválida.", correlation_id=cid)
            return AuthResult(False, "Firma criptográfica inválida.", correlation_id=cid)

        # Persist single-use nonce (replay defense)
        replayed = False
        sid = ""
        with self.store._lock:
            with self.store.connect() as conn:
                conn.execute("DELETE FROM net_nonces WHERE expires_at < ?", (now,))
                existing = conn.execute(
                    "SELECT 1 FROM net_nonces WHERE nonce_id = ? AND node_id = ?",
                    (nonce, node_id),
                ).fetchone()
                if existing:
                    replayed = True
                    conn.commit()
                else:
                    conn.execute(
                        "INSERT INTO net_nonces(nonce_id, node_id, expires_at) VALUES (?, ?, ?)",
                        (nonce, node_id, now + MAX_TIMESTAMP_SKEW_SECONDS * 2),
                    )
                    sid = f"nsess_{uuid.uuid4().hex[:12]}"
                    now_iso = utc_now_iso()
                    conn.execute(
                        "UPDATE net_nodes SET status = 'online', last_seen_at = ?, last_seen_ts = ?, updated_at = ? WHERE node_id = ?",
                        (now_iso, now, now_iso, node_id),
                    )
                    conn.execute(
                        "INSERT INTO net_sessions(session_id, node_id, token_version, last_ip, created_at, last_used_at, expires_at) "
                        "VALUES (?, ?, ?, ?, ?, ?, ?)",
                        (sid, node_id, tok_ver, client_ip[:64], now_iso, now_iso, now + 3600),
                    )
                    conn.commit()
        if replayed:
            self.store.log_audit(actor="peer", node_id=node_id, event_type="replay_blocked", decision="DENY", detail=f"Nonce repetido {nonce[:8]}", correlation_id=cid)
            return AuthResult(False, "Repetición de solicitud bloqueada (replay).", correlation_id=cid)
        return AuthResult(True, "ok", node=self.get_node(node_id), correlation_id=cid, session_id=sid)

    def authorize_node_action(
        self,
        node: Optional[Dict[str, Any]],
        permission: str,
        *,
        workspace_id: Optional[str] = None,
        project_id: Optional[str] = None,
        action: str = "",
        explicit_approval: bool = False,
        correlation_id: str = "",
    ) -> Dict[str, Any]:
        """Default-deny authorization gate evaluated on the executing node."""
        perm = permission.upper()
        if not node:
            return {"allowed": False, "decision": "DENY", "reason": "Nodo desconocido."}
        nid = node["node_id"]
        if node.get("revoked_at"):
            return {"allowed": False, "decision": "DENY", "reason": "Nodo revocado."}
        if node.get("paused"):
            return {"allowed": False, "decision": "DENY", "reason": "Nodo en pausa."}
        if action in ALWAYS_APPROVAL_ACTIONS and not explicit_approval:
            self.store.log_audit(actor=nid, node_id=nid, event_type="authz_approval_req", decision="REQUIRE_APPROVAL", resource=action, correlation_id=correlation_id)
            return {"allowed": False, "decision": "REQUIRE_APPROVAL", "reason": f"La acción '{action}' exige aprobación explícita del propietario."}
        if node.get("node_type") == "mobile" and perm in MOBILE_FORBIDDEN_PERMISSIONS:
            self.store.log_audit(actor=nid, node_id=nid, event_type="authz_mobile_deny", decision="DENY", resource=perm, correlation_id=correlation_id)
            return {"allowed": False, "decision": "DENY", "reason": "Dispositivos móviles no tienen privilegios administrativos."}
        if perm not in set(node.get("permissions") or []):
            self.store.log_audit(actor=nid, node_id=nid, event_type="authz_denied", decision="DENY", resource=perm, detail=action, correlation_id=correlation_id)
            return {"allowed": False, "decision": "DENY", "reason": f"El nodo '{nid}' carece del permiso '{perm}'."}
        if workspace_id:
            allowed_ws = set(node.get("allowed_workspaces") or [])
            if allowed_ws and workspace_id not in allowed_ws:
                self.store.log_audit(actor=nid, node_id=nid, event_type="authz_ws_denied", decision="DENY", resource=workspace_id, correlation_id=correlation_id)
                return {"allowed": False, "decision": "DENY", "reason": f"Sin acceso al espacio de trabajo '{workspace_id}'."}
        if project_id:
            allowed_projs = set(node.get("allowed_projects") or [])
            if allowed_projs and project_id not in allowed_projs:
                self.store.log_audit(actor=nid, node_id=nid, event_type="authz_proj_denied", decision="DENY", resource=project_id, correlation_id=correlation_id)
                return {"allowed": False, "decision": "DENY", "reason": f"Sin acceso al proyecto '{project_id}'."}
        return {"allowed": True, "decision": "ALLOW", "reason": "Autorizado."}

    def rotate_node_credentials(self, node_id: str) -> Dict[str, Any]:
        now = utc_now_iso()
        with self.store._lock:
            with self.store.connect() as conn:
                row = conn.execute("SELECT token_version, revoked_at FROM net_nodes WHERE node_id = ?", (node_id,)).fetchone()
                if not row:
                    raise ValueError(f"Nodo no encontrado: {node_id}")
                if row["revoked_at"]:
                    raise ValueError("No se puede rotar credencial de un nodo revocado.")
                new_ver = int(row["token_version"]) + 1
                conn.execute("UPDATE net_nodes SET token_version = ?, updated_at = ? WHERE node_id = ?", (new_ver, now, node_id))
                conn.execute("UPDATE net_sessions SET revoked_at = ? WHERE node_id = ? AND revoked_at IS NULL", (now, node_id))
                conn.commit()
        self.store.log_audit(actor="owner", node_id=node_id, event_type="credentials_rotated", decision="ALLOW", detail=f"token_version={new_ver}")
        return {"ok": True, "node_id": node_id, "token_version": new_ver}

    def revoke_node(self, node_id: str, reason: str = "Revocado por el propietario.") -> Dict[str, Any]:
        now = utc_now_iso()
        with self.store._lock:
            with self.store.connect() as conn:
                row = conn.execute("SELECT token_version FROM net_nodes WHERE node_id = ?", (node_id,)).fetchone()
                if not row:
                    raise ValueError(f"Nodo no encontrado: {node_id}")
                new_ver = int(row["token_version"]) + 1
                conn.execute(
                    "UPDATE net_nodes SET revoked_at = ?, revoked_reason = ?, status = 'revoked', "
                    "token_version = ?, updated_at = ? WHERE node_id = ?",
                    (now, reason[:240], new_ver, now, node_id),
                )
                conn.execute("UPDATE net_sessions SET revoked_at = ? WHERE node_id = ? AND revoked_at IS NULL", (now, node_id))
                conn.execute("DELETE FROM net_nonces WHERE node_id = ?", (node_id,))
                conn.commit()
        self.store.log_audit(actor="owner", node_id=node_id, event_type="node_revoked", decision="DENY", detail=reason)
        for hook in self._revocation_hooks:
            try:
                hook(node_id, reason)
            except Exception:
                pass
        return {"ok": True, "node_id": node_id, "status": "revoked", "token_version": new_ver}
