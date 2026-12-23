"""
FastAPI Router for LISETH Intelligence Network.
Splits strictly into:
1. Owner-only control routes under `/api/network/*` (guarded by `HOST_ONLY_PREFIXES` in `app/main.py`).
2. Zero-trust mutual-signed peer protocol routes under `/api/network/peer/*`
   (guarded by Ed25519 signature, timestamp skew, single-use nonce replay check,
    revocation status, token_version, and per-node rate limiting).
"""
from __future__ import annotations

import asyncio
import json
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, HTTPException, Query, Request, status
from pydantic import BaseModel, Field

from app.network.hub import IntelligenceNetwork, intelligence_network
from app.network.security import PROTOCOL_VERSION


class NetworkConfigUpdate(BaseModel):
    enabled: Optional[bool] = None
    node_role: Optional[str] = None
    node_mode: Optional[str] = None
    display_name: Optional[str] = Field(default=None, max_length=120)
    sync_paused: Optional[bool] = None
    allow_insecure_private_http: Optional[bool] = None
    node_rate_limit_rpm: Optional[int] = Field(default=None, ge=10, le=2000)
    pairing_ttl_seconds: Optional[int] = Field(default=None, ge=60, le=900)
    heartbeat_stale_seconds: Optional[int] = Field(default=None, ge=15, le=3600)
    local_cost_preference: Optional[bool] = None
    relay_url: Optional[str] = Field(default=None, max_length=240)
    relay_enabled: Optional[bool] = None
    default_sync_scopes: Optional[List[str]] = None


class PairingIssueRequest(BaseModel):
    intended_name: str = Field(default="Nuevo Dispositivo", max_length=120)
    intended_node_type: str = "desktop"
    intended_permissions: Optional[List[str]] = None
    ttl_seconds: Optional[int] = Field(default=None, ge=60, le=900)
    hub_hint_url: str = Field(default="", max_length=240)


class PairingClaimRequest(BaseModel):
    pairing_code: str = Field(..., min_length=12, max_length=20)
    device_name: str = Field(..., min_length=1, max_length=120)
    node_type: str = "desktop"
    os_name: str = ""
    liseth_version: str = "5.0.0"
    node_mode: str = "full"
    capabilities: List[str] = Field(default_factory=list)
    ed25519_public_b64: str
    x25519_public_b64: str
    endpoint_url: str = ""
    protocol_version: int = PROTOCOL_VERSION


class PairingApproveRequest(BaseModel):
    name: Optional[str] = Field(default=None, max_length=120)
    permissions: Optional[List[str]] = None
    allowed_workspaces: Optional[List[str]] = None
    allowed_projects: Optional[List[str]] = None
    transport_kind: str = "private_http"
    budget_tokens_daily: int = Field(default=25000, ge=0)


class NodeUpdateRequest(BaseModel):
    name: Optional[str] = Field(default=None, max_length=120)
    permissions: Optional[List[str]] = None
    allowed_workspaces: Optional[List[str]] = None
    allowed_projects: Optional[List[str]] = None
    budget_tokens_daily: Optional[int] = Field(default=None, ge=0)
    endpoint_url: Optional[str] = Field(default=None, max_length=240)
    transport_kind: Optional[str] = None
    paused: Optional[bool] = None


class SyncItemRequest(BaseModel):
    entity_type: str
    entity_id: str = Field(..., min_length=1, max_length=120)
    payload: Dict[str, Any] = Field(default_factory=dict)
    workspace_id: str = "default"
    project_id: str = ""
    scope: str = "shared_workspace"
    deleted: bool = False
    queue_outbox: bool = True


class ConflictResolveRequest(BaseModel):
    resolution: str  # local | remote | merged
    merged_payload: Optional[Dict[str, Any]] = None


class WorkspaceCreateRequest(BaseModel):
    name: str = Field(..., min_length=1, max_length=120)
    description: str = ""
    is_shared: bool = True


class WorkspaceMemberRequest(BaseModel):
    user_id: str = Field(..., min_length=1, max_length=80)
    role: str = "viewer"


class WorkspaceLockRequest(BaseModel):
    resource_key: str = Field(..., min_length=1, max_length=160)
    ttl_seconds: int = Field(default=300, ge=30, le=3600)


class TransferInitRequest(BaseModel):
    filename: str = Field(..., min_length=1, max_length=180)
    total_size: int = Field(..., ge=0)
    sha256: str = Field(..., min_length=64, max_length=64)
    target_node_id: str = ""
    workspace_id: str = "default"
    chunk_size: Optional[int] = None
    compressed: bool = False
    overwrite: bool = False
    explicit_approval: bool = False


class TransferChunkRequest(BaseModel):
    chunk_index: int = Field(..., ge=0)
    data_b64: str
    expected_chunk_sha256: Optional[str] = None


class TaskDispatchRequest(BaseModel):
    assigned_agent: str = "developer"
    action_type: str = "echo_verify"
    params: Dict[str, Any] = Field(default_factory=dict)
    workspace_id: str = "default"
    project_id: str = ""
    target_node_id: Optional[str] = None
    idempotency_key: Optional[str] = None
    delegation_chain: List[str] = Field(default_factory=list)
    budget_tokens: int = Field(default=2000, ge=0)
    timeout_seconds: int = Field(default=30, ge=5, le=120)


class RevokeRequest(BaseModel):
    reason: str = "Revocado por el propietario."


def create_network_router(net: IntelligenceNetwork) -> APIRouter:
    """Factory binding routes to a specific `IntelligenceNetwork` (enables isolated multi-node tests)."""
    r = APIRouter(prefix="/api/network", tags=["network"])

    async def _auth_peer(request: Request) -> tuple[Dict[str, Any], bytes]:
        body = await request.body()
        res = net.security.verify_signed_request(
            method=request.method,
            path=request.url.path,
            headers=dict(request.headers),
            body_bytes=body,
            client_ip=request.client.host if request.client else "",
        )
        if not res.ok or not res.node:
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail=res.reason)
        return {"node": res.node, "correlation_id": res.correlation_id, "session_id": res.session_id}, body

    # ------------------------------------------------------------------
    # Owner Control Center Endpoints
    # ------------------------------------------------------------------
    @r.get("/status")
    async def network_status():
        return await asyncio.to_thread(net.get_status)

    @r.get("/monitor")
    async def network_monitor():
        return await asyncio.to_thread(net.get_monitor)

    @r.get("/identity")
    async def network_identity():
        return {"ok": True, "identity": net.identity.public_descriptor()}

    @r.get("/config")
    async def get_config():
        return {"ok": True, "config": net.store.get_config()}

    @r.post("/config")
    async def update_config(req: NetworkConfigUpdate):
        updates = req.model_dump(exclude_none=True)
        cfg = net.store.update_config(updates) if updates else net.store.get_config()
        return {"ok": True, "config": cfg}

    @r.get("/resources")
    async def get_resources():
        return {"ok": True, "resources": net.resources.collect_local_resources()}

    @r.get("/audit")
    async def get_audit(limit: int = Query(default=100, ge=1, le=500), correlation_id: Optional[str] = None):
        return {"ok": True, "events": net.store.get_audit_events(limit=limit, correlation_id=correlation_id)}

    # Devices & Pairing
    @r.get("/nodes")
    async def list_nodes():
        return {"ok": True, "nodes": net.list_nodes()}

    @r.patch("/nodes/{node_id}")
    async def update_node(node_id: str, req: NodeUpdateRequest):
        try:
            return {"ok": True, "node": net.update_node(node_id, req.model_dump(exclude_none=True))}
        except ValueError as exc:
            raise HTTPException(404, str(exc)) from None

    @r.post("/nodes/{node_id}/pause")
    async def pause_node(node_id: str):
        try:
            return {"ok": True, "node": net.update_node(node_id, {"paused": True})}
        except ValueError as exc:
            raise HTTPException(404, str(exc)) from None

    @r.post("/nodes/{node_id}/resume")
    async def resume_node(node_id: str):
        try:
            return {"ok": True, "node": net.update_node(node_id, {"paused": False})}
        except ValueError as exc:
            raise HTTPException(404, str(exc)) from None

    @r.post("/nodes/{node_id}/disconnect")
    async def disconnect_node(node_id: str):
        try:
            return {"ok": True, "node": net.disconnect_node(node_id)}
        except ValueError as exc:
            raise HTTPException(404, str(exc)) from None

    @r.post("/nodes/{node_id}/revoke")
    async def revoke_node(node_id: str, req: RevokeRequest):
        try:
            return net.security.revoke_node(node_id, reason=req.reason)
        except ValueError as exc:
            raise HTTPException(404, str(exc)) from None

    @r.post("/nodes/{node_id}/rotate")
    async def rotate_node(node_id: str):
        try:
            return net.security.rotate_node_credentials(node_id)
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from None

    @r.delete("/nodes/{node_id}")
    async def delete_node(node_id: str):
        try:
            return net.delete_node(node_id)
        except ValueError as exc:
            raise HTTPException(404, str(exc)) from None

    @r.post("/nodes/{node_id}/probe")
    async def probe_node(node_id: str):
        try:
            return await net.probe_node(node_id)
        except ValueError as exc:
            raise HTTPException(404, str(exc)) from None

    @r.post("/pairing/request")
    async def issue_pairing(req: PairingIssueRequest):
        try:
            return {"ok": True, **net.security.issue_pairing_code(**req.model_dump())}
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from None

    @r.get("/pairing/requests")
    async def list_pairings():
        return {"ok": True, "requests": net.security.list_pairing_requests()}

    @r.post("/pairing/{code_id}/approve")
    async def approve_pairing(code_id: str, req: PairingApproveRequest):
        try:
            return {"ok": True, "node": net.security.approve_pairing(code_id, **req.model_dump())}
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from None

    @r.post("/pairing/{code_id}/reject")
    async def reject_pairing(code_id: str):
        try:
            return net.security.reject_pairing(code_id)
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from None

    # Sync Engine
    @r.get("/sync/status")
    async def sync_status():
        return {"ok": True, **net.sync.status_snapshot()}

    @r.get("/sync/items")
    async def sync_list_items(
        workspace_id: Optional[str] = None,
        entity_type: Optional[str] = None,
        scope: Optional[str] = None,
        project_id: Optional[str] = None,
        limit: int = Query(default=100, ge=1, le=500),
    ):
        return {
            "ok": True,
            "items": net.sync.list_items(
                workspace_id=workspace_id,
                entity_type=entity_type,
                scope=scope,
                project_id=project_id,
                limit=limit,
            ),
        }

    @r.post("/sync/items")
    async def sync_put_item(req: SyncItemRequest):
        try:
            item = net.sync.put_local_item(**req.model_dump())
            return {"ok": True, "item": item}
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from None

    @r.post("/sync/run/{node_id}")
    async def sync_run_peer(node_id: str):
        return await net.sync_with_peer(node_id, use_e2e=True)

    @r.get("/sync/conflicts")
    async def sync_conflicts(status_filter: Optional[str] = Query(default="open", alias="status")):
        return {"ok": True, "conflicts": net.sync.list_conflicts(status=status_filter)}

    @r.post("/sync/conflicts/{conflict_id}/resolve")
    async def sync_resolve_conflict(conflict_id: str, req: ConflictResolveRequest):
        try:
            return net.sync.resolve_conflict(conflict_id, req.resolution, req.merged_payload)
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from None

    @r.get("/sync/outbox")
    async def sync_outbox():
        return {"ok": True, "outbox": net.sync.list_outbox(status="pending")}

    # Collaborative Workspaces & Continuity
    @r.get("/workspaces")
    async def list_workspaces(user_id: Optional[str] = None):
        return {"ok": True, "workspaces": net.workspaces.list_workspaces(user_id=user_id)}

    @r.post("/workspaces")
    async def create_workspace(req: WorkspaceCreateRequest):
        return {"ok": True, "workspace": net.workspaces.create_workspace(req.name, description=req.description, is_shared=req.is_shared)}

    @r.post("/workspaces/{workspace_id}/members")
    async def add_workspace_member(workspace_id: str, req: WorkspaceMemberRequest):
        try:
            return {"ok": True, "workspace": net.workspaces.add_member(workspace_id, req.user_id, role=req.role)}
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from None

    @r.delete("/workspaces/{workspace_id}/members/{user_id}")
    async def remove_workspace_member(workspace_id: str, user_id: str):
        return {"ok": True, "workspace": net.workspaces.remove_member(workspace_id, user_id)}

    @r.post("/workspaces/{workspace_id}/locks")
    async def acquire_workspace_lock(workspace_id: str, req: WorkspaceLockRequest):
        try:
            return {"ok": True, "lock": net.workspaces.acquire_lock(workspace_id, req.resource_key, ttl_seconds=req.ttl_seconds)}
        except PermissionError as exc:
            raise HTTPException(409, str(exc)) from None

    @r.delete("/workspaces/{workspace_id}/locks/{lock_id}")
    async def release_workspace_lock(workspace_id: str, lock_id: str):
        return {"ok": net.workspaces.release_lock(lock_id)}

    @r.get("/workspaces/{workspace_id}/resume")
    async def resume_workspace(workspace_id: str, user_id: str = "owner"):
        try:
            return net.workspaces.resume_context(workspace_id, user_id=user_id)
        except PermissionError as exc:
            raise HTTPException(403, str(exc)) from None
        except ValueError as exc:
            raise HTTPException(404, str(exc)) from None

    # Secure File Transfers
    @r.get("/transfers")
    async def list_transfers():
        return {"ok": True, "transfers": net.transfers.list_transfers()}

    @r.post("/transfers/init")
    async def init_transfer(req: TransferInitRequest):
        try:
            t = net.transfers.init_transfer(
                filename=req.filename,
                total_size=req.total_size,
                sha256=req.sha256,
                origin_node_id=net.identity.node_id,
                target_node_id=req.target_node_id or net.identity.node_id,
                workspace_id=req.workspace_id,
                chunk_size=req.chunk_size,
                compressed=req.compressed,
                overwrite=req.overwrite,
                explicit_approval=req.explicit_approval,
            )
            return {"ok": True, "transfer": t}
        except PermissionError as exc:
            raise HTTPException(403, str(exc)) from None
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from None

    @r.post("/transfers/{transfer_id}/chunk")
    async def transfer_chunk(transfer_id: str, req: TransferChunkRequest):
        try:
            t = net.transfers.write_chunk(transfer_id, req.chunk_index, req.data_b64, req.expected_chunk_sha256)
            return {"ok": True, "transfer": t}
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from None

    @r.post("/transfers/{transfer_id}/finalize")
    async def finalize_transfer(transfer_id: str):
        try:
            return {"ok": True, "transfer": net.transfers.finalize(transfer_id)}
        except PermissionError as exc:
            raise HTTPException(403, str(exc)) from None
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from None

    @r.post("/transfers/{transfer_id}/cancel")
    async def cancel_transfer(transfer_id: str):
        return {"ok": True, "transfer": net.transfers.cancel(transfer_id)}

    @r.get("/transfers/{transfer_id}/status")
    async def transfer_status(transfer_id: str):
        try:
            return {"ok": True, "transfer": net.transfers.get_status(transfer_id)}
        except ValueError as exc:
            raise HTTPException(404, str(exc)) from None

    # Distributed Agent Tasks
    @r.get("/tasks")
    async def list_remote_tasks():
        return {"ok": True, "tasks": net.distributed.list_tasks()}

    @r.post("/tasks/dispatch")
    async def dispatch_remote_task(req: TaskDispatchRequest):
        try:
            t = await net.distributed.dispatch(**req.model_dump())
            return {"ok": True, "task": t}
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from None

    @r.post("/tasks/{task_id}/cancel")
    async def cancel_remote_task(task_id: str):
        try:
            return {"ok": True, "task": await net.distributed.cancel_task(task_id)}
        except ValueError as exc:
            raise HTTPException(404, str(exc)) from None

    # ------------------------------------------------------------------
    # Zero-Trust Mutual-Signed Peer Protocol Endpoints (/api/network/peer/*)
    # ------------------------------------------------------------------
    @r.post("/peer/pair/claim")
    async def peer_pair_claim(req: PairingClaimRequest):
        try:
            return net.security.claim_pairing_code(**req.model_dump())
        except PermissionError as exc:
            raise HTTPException(403, str(exc)) from None
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from None

    @r.post("/peer/ping")
    async def peer_ping(request: Request):
        auth, _body = await _auth_peer(request)
        return {
            "ok": True,
            "node_id": net.identity.node_id,
            "protocol_version": PROTOCOL_VERSION,
            "correlation_id": auth["correlation_id"],
            "resources": net.resources.collect_local_resources(),
        }

    @r.post("/peer/sync/pull")
    async def peer_sync_pull(request: Request):
        auth, body = await _auth_peer(request)
        peer = auth["node"]
        authz = net.security.authorize_node_action(peer, "SYNC_READ", action="sync_pull", correlation_id=auth["correlation_id"])
        if not authz["allowed"]:
            raise HTTPException(403, authz["reason"])
        payload = json.loads(body.decode("utf-8") or "{}")
        delta = net.sync.get_changes_since(int(payload.get("since_seq", 0)), peer, limit=int(payload.get("limit", 200)))
        if peer.get("x25519_public_b64"):
            env = net.identity.encrypt_for_peer(
                peer["x25519_public_b64"],
                json.dumps({"changes": delta["changes"]}, ensure_ascii=False).encode("utf-8"),
                context="sync_pull",
            )
            return {"ok": True, "paused": delta["paused"], "since_seq": delta["since_seq"], "next_seq": delta["next_seq"], "e2e_envelope": env}
        return delta

    @r.post("/peer/sync/push")
    async def peer_sync_push(request: Request):
        auth, body = await _auth_peer(request)
        peer = auth["node"]
        authz = net.security.authorize_node_action(peer, "SYNC_WRITE", action="sync_push", correlation_id=auth["correlation_id"])
        if not authz["allowed"]:
            raise HTTPException(403, authz["reason"])
        payload = json.loads(body.decode("utf-8") or "{}")
        if payload.get("e2e_envelope"):
            plain = net.identity.decrypt_from_peer(peer["node_id"], peer["x25519_public_b64"], payload["e2e_envelope"])
            changes = json.loads(plain.decode("utf-8")).get("changes", [])
        else:
            changes = payload.get("changes", [])
        is_hub = net.store.get_config().get("node_role") == "hub"
        results = [net.sync.apply_remote_change(ch, sender_node=peer, is_local_hub=is_hub) for ch in changes]
        return {"ok": True, "results": results, "correlation_id": auth["correlation_id"]}

    @r.post("/peer/tasks/execute")
    async def peer_execute_task(request: Request):
        auth, body = await _auth_peer(request)
        peer = auth["node"]
        payload = json.loads(body.decode("utf-8") or "{}")
        res = await asyncio.to_thread(
            net.distributed.execute_typed_local,
            task_id=str(payload.get("task_id", "")),
            action_type=str(payload.get("action_type", "")),
            params=dict(payload.get("params") or {}),
            sender_node=peer,
            workspace_id=str(payload.get("workspace_id") or "default"),
            project_id=str(payload.get("project_id") or ""),
            delegation_chain=list(payload.get("delegation_chain") or []),
            correlation_id=auth["correlation_id"],
        )
        return res

    @r.post("/peer/tasks/cancel")
    async def peer_cancel_task(request: Request):
        auth, body = await _auth_peer(request)
        payload = json.loads(body.decode("utf-8") or "{}")
        return net.distributed.record_remote_cancel(str(payload.get("task_id", "")))

    return r


router = create_network_router(intelligence_network)
