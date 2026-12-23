"""
Pluggable Transport Adapters for LISETH Intelligence Network (Phase 4).
Separates network transport (loopback, private LAN/VPN HTTP, future relay)
from protocol logic, mutual Ed25519 signing, and E2E encryption.
"""
from __future__ import annotations

import ipaddress
import json
import time
from abc import ABC, abstractmethod
from typing import Any, Dict, Optional
from urllib.parse import urlparse

import httpx

from app.network.security import NodeIdentity, PROTOCOL_VERSION
from app.network.store import NetworkStore


class RelayNotConfiguredError(RuntimeError):
    """Raised honestly when relay transport is requested without a real relay server."""


def _is_loopback_host(host: Optional[str]) -> bool:
    if not host:
        return False
    if host.lower() == "localhost":
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def validate_peer_endpoint(endpoint_url: str, *, allow_insecure_private: bool = False) -> str:
    clean = (endpoint_url or "").strip().rstrip("/")
    parsed = urlparse(clean)
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        raise ValueError(f"Endpoint de nodo inválido: {endpoint_url}")
    if parsed.scheme == "http" and not _is_loopback_host(parsed.hostname) and not allow_insecure_private:
        raise ValueError(
            "Los nodos fuera de loopback requieren HTTPS (TLS) salvo que autorices explícitamente una red privada cifrada (allow_insecure_private_http)."
        )
    return clean


class TransportAdapter(ABC):
    """Abstract interface allowing transport swap without rewriting network logic."""

    kind: str = "abstract"

    @abstractmethod
    async def send_signed(
        self,
        peer: Dict[str, Any],
        *,
        method: str,
        path: str,
        payload: Optional[Dict[str, Any]] = None,
        correlation_id: Optional[str] = None,
        timeout: float = 15.0,
    ) -> Dict[str, Any]:
        raise NotImplementedError

    @abstractmethod
    async def probe(self, peer: Dict[str, Any], timeout: float = 5.0) -> Dict[str, Any]:
        raise NotImplementedError

    async def close(self) -> None:
        return None


class HttpPrivateNetworkTransport(TransportAdapter):
    """Real signed HTTP/HTTPS transport for private LAN, WireGuard/Tailscale overlay, or loopback."""

    kind = "private_http"

    def __init__(self, identity: NodeIdentity, store: NetworkStore, ca_bundle: Optional[str] = None):
        self.identity = identity
        self.store = store
        self.ca_bundle = ca_bundle
        self._client: Optional[httpx.AsyncClient] = None

    def _get_client(self) -> httpx.AsyncClient:
        if self._client is None or self._client.is_closed:
            verify: Any = self.ca_bundle if self.ca_bundle else True
            self._client = httpx.AsyncClient(trust_env=False, verify=verify, timeout=20.0)
        return self._client

    async def send_signed(
        self,
        peer: Dict[str, Any],
        *,
        method: str,
        path: str,
        payload: Optional[Dict[str, Any]] = None,
        correlation_id: Optional[str] = None,
        timeout: float = 15.0,
    ) -> Dict[str, Any]:
        cfg = self.store.get_config()
        base_url = validate_peer_endpoint(
            peer.get("endpoint_url", ""),
            allow_insecure_private=bool(cfg.get("allow_insecure_private_http")),
        )
        body_bytes = json.dumps(payload or {}, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
        # Sign against our peer-facing token_version (if peer tracks our rotation)
        tok_ver = int(peer.get("peer_token_version") or peer.get("token_version") or 1)
        headers = self.identity.sign_request_headers(
            method=method,
            path=path,
            body_bytes=body_bytes,
            token_version=tok_ver,
            correlation_id=correlation_id,
        )
        headers["Content-Type"] = "application/json"
        client = self._get_client()
        started = time.monotonic()
        resp = await client.request(method.upper(), base_url + path, content=body_bytes, headers=headers, timeout=timeout)
        latency_ms = round((time.monotonic() - started) * 1000.0, 2)
        try:
            data = resp.json()
        except ValueError:
            data = {"ok": False, "error": resp.text[:300]}
        return {"ok": resp.is_success and bool(data.get("ok", True)), "status_code": resp.status_code, "latency_ms": latency_ms, "data": data}

    async def probe(self, peer: Dict[str, Any], timeout: float = 5.0) -> Dict[str, Any]:
        res = await self.send_signed(peer, method="POST", path="/api/network/peer/ping", payload={"protocol_version": PROTOCOL_VERSION}, timeout=timeout)
        return res

    async def close(self) -> None:
        if self._client and not self._client.is_closed:
            await self._client.aclose()
            self._client = None


class LocalLoopbackTransport(HttpPrivateNetworkTransport):
    """Specialized loopback-only transport rejecting non-loopback targets."""

    kind = "local"

    async def send_signed(
        self,
        peer: Dict[str, Any],
        *,
        method: str,
        path: str,
        payload: Optional[Dict[str, Any]] = None,
        correlation_id: Optional[str] = None,
        timeout: float = 15.0,
    ) -> Dict[str, Any]:
        parsed = urlparse((peer.get("endpoint_url") or "").strip())
        if not _is_loopback_host(parsed.hostname):
            raise PermissionError("LocalLoopbackTransport solo permite destinos loopback (127.0.0.1 / ::1).")
        return await super().send_signed(peer, method=method, path=path, payload=payload, correlation_id=correlation_id, timeout=timeout)


class RelayTransportAdapter(TransportAdapter):
    """Interface placeholder for an external E2E-encrypted private relay (not bundled)."""

    kind = "relay"

    def __init__(self, store: NetworkStore):
        self.store = store

    @property
    def available(self) -> bool:
        cfg = self.store.get_config()
        return bool(cfg.get("relay_enabled") and cfg.get("relay_url"))

    async def send_signed(
        self,
        peer: Dict[str, Any],
        *,
        method: str,
        path: str,
        payload: Optional[Dict[str, Any]] = None,
        correlation_id: Optional[str] = None,
        timeout: float = 15.0,
    ) -> Dict[str, Any]:
        raise RelayNotConfiguredError("El transporte relay externo aún no está desplegado ni verificado en este nodo.")

    async def probe(self, peer: Dict[str, Any], timeout: float = 5.0) -> Dict[str, Any]:
        return {"ok": False, "status_code": 503, "latency_ms": None, "data": {"ok": False, "error": "Relay no configurado."}}


class TransportRegistry:
    """Selects transport adapter dynamically based on each node's configured transport_kind."""

    def __init__(self, identity: NodeIdentity, store: NetworkStore):
        self._adapters: Dict[str, TransportAdapter] = {
            "local": LocalLoopbackTransport(identity, store),
            "private_http": HttpPrivateNetworkTransport(identity, store),
            "relay": RelayTransportAdapter(store),
        }

    def get(self, kind: str) -> TransportAdapter:
        adapter = self._adapters.get(kind)
        if not adapter:
            raise ValueError(f"Transporte desconocido: {kind}")
        return adapter

    def catalog(self) -> Dict[str, Any]:
        relay = self._adapters["relay"]
        return {
            "local": {"available": True, "description": "Loopback 127.0.0.1 / ::1 con Ed25519 + X25519."},
            "private_http": {"available": True, "description": "LAN / Tailscale / WireGuard privado con TLS y firma mutua Ed25519."},
            "relay": {"available": isinstance(relay, RelayTransportAdapter) and relay.available, "description": "Relevo E2E opcional (requiere servidor relay externo)."},
        }

    async def close_all(self) -> None:
        for adapter in self._adapters.values():
            await adapter.close()
