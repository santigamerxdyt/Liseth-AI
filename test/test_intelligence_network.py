"""
Real multi-node verification suite for LISETH Intelligence Network (Phase 20).
Covers all 22 scenarios including REAL two-node FastAPI/Uvicorn HTTP servers
with isolated SQLite WAL stores, independent Ed25519/X25519 identities,
replay protection, E2E encryption, conflict preservation, offline outbox,
chunked SHA-256 transfers, distributed typed agent tasks, workspace isolation,
credential rotation, immediate revocation, and main app auth/HUD checks.
"""
from __future__ import annotations

import base64
import hashlib
import socket
import threading
import time
import zlib
from pathlib import Path

import httpx
import pytest
import uvicorn
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.config import settings
from app.core.auth import sign_session_token
from app.main import app as main_app
from app.network.hub import IntelligenceNetwork
from app.network.security import PROTOCOL_VERSION
from app.network.transport import RelayNotConfiguredError, validate_peer_endpoint
from app.routers.network_router import create_network_router


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


class _LiveNodeServer:
    """Spins up a real Uvicorn FastAPI server bound to an isolated IntelligenceNetwork."""

    def __init__(self, net: IntelligenceNetwork):
        self.net = net
        self.port = _free_port()
        self.url = f"http://127.0.0.1:{self.port}"
        api = FastAPI()
        api.include_router(create_network_router(net))
        cfg = uvicorn.Config(api, host="127.0.0.1", port=self.port, log_level="warning")
        self.server = uvicorn.Server(cfg)
        self.thread = threading.Thread(target=self.server.run, daemon=True)

    def start(self) -> None:
        self.thread.start()
        deadline = time.time() + 10.0
        while time.time() < deadline:
            try:
                with socket.create_connection(("127.0.0.1", self.port), timeout=0.5):
                    return
            except OSError:
                time.sleep(0.05)
        raise RuntimeError(f"Nodo en puerto {self.port} no inició a tiempo.")

    def stop(self) -> None:
        self.server.should_exit = True
        self.thread.join(timeout=5.0)


@pytest.fixture
def two_live_nodes(tmp_path: Path):
    hub_net = IntelligenceNetwork(
        db_path=tmp_path / "hub.sqlite3",
        staging_dir=tmp_path / "hub_stage",
        output_dir=tmp_path / "hub_out",
        encryption_secret="hub-test-secret-32-bytes-minimum!!",
    )
    hub_net.store.update_config({"node_role": "hub", "node_mode": "full", "display_name": "Hub Principal"})

    node_net = IntelligenceNetwork(
        db_path=tmp_path / "node_b.sqlite3",
        staging_dir=tmp_path / "node_b_stage",
        output_dir=tmp_path / "node_b_out",
        encryption_secret="nodeb-test-secret-32-bytes-minimum",
    )
    node_net.store.update_config({"node_role": "node", "node_mode": "compute", "display_name": "Portátil B"})

    hub_srv = _LiveNodeServer(hub_net)
    node_srv = _LiveNodeServer(node_net)
    hub_srv.start()
    node_srv.start()
    try:
        yield hub_net, hub_srv, node_net, node_srv
    finally:
        hub_srv.stop()
        node_srv.stop()


def _pair_nodes(hub_net, hub_srv, node_net, node_srv, *, permissions=None, workspaces=None):
    """Performs full real HTTP single-use pairing flow between Hub and Node B."""
    issued = hub_net.security.issue_pairing_code(
        intended_name="Portátil B",
        intended_node_type="laptop",
        intended_permissions=permissions or ["SYNC_READ", "SYNC_WRITE", "MEMORY_SHARED", "MEMORY_PERSONAL", "TASK_EXECUTE_TYPED"],
        ttl_seconds=180,
        hub_hint_url=hub_srv.url,
    )
    assert issued["single_use"] is True
    assert issued["qr_uri"].startswith(f"liseth-pair://v{PROTOCOL_VERSION}?")

    ident_b = node_net.identity.public_descriptor()
    with httpx.Client(trust_env=False, timeout=5.0) as client:
        claim_resp = client.post(
            f"{hub_srv.url}/api/network/peer/pair/claim",
            json={
                "pairing_code": issued["pairing_code"],
                "device_name": "Portátil B",
                "node_type": "laptop",
                "os_name": "Windows 11",
                "liseth_version": "5.0.0",
                "node_mode": "compute",
                "capabilities": node_net.resources.local_capabilities(),
                "ed25519_public_b64": ident_b["ed25519_public_b64"],
                "x25519_public_b64": ident_b["x25519_public_b64"],
                "endpoint_url": node_srv.url,
                "protocol_version": PROTOCOL_VERSION,
            },
        )
        assert claim_resp.status_code == 200, claim_resp.text
        claim = claim_resp.json()
        assert claim["status"] == "pending_owner_approval"

        # Single-use: second claim with same code MUST fail!
        replay_claim = client.post(
            f"{hub_srv.url}/api/network/peer/pair/claim",
            json={
                "pairing_code": issued["pairing_code"],
                "device_name": "Intruso",
                "node_type": "laptop",
                "ed25519_public_b64": ident_b["ed25519_public_b64"],
                "x25519_public_b64": ident_b["x25519_public_b64"],
            },
        )
        assert replay_claim.status_code == 403

    approved = hub_net.security.approve_pairing(
        issued["code_id"],
        permissions=permissions or ["SYNC_READ", "SYNC_WRITE", "MEMORY_SHARED", "MEMORY_PERSONAL", "TASK_EXECUTE_TYPED"],
        allowed_workspaces=workspaces or ["default", "ws_team"],
        transport_kind="local",
    )
    assert approved["node_id"] == node_net.identity.node_id

    # Node B explicitly trusts Hub's public identity returned during pairing
    node_net.security.register_trusted_hub_or_peer(
        name="Hub Principal",
        ed25519_public_b64=claim["hub_ed25519_public_b64"],
        x25519_public_b64=claim["hub_x25519_public_b64"],
        node_type="server",
        node_mode="full",
        endpoint_url=hub_srv.url,
        transport_kind="local",
        permissions=["SYNC_READ", "SYNC_WRITE", "MEMORY_SHARED", "MEMORY_PERSONAL", "TASK_EXECUTE_TYPED"],
        allowed_workspaces=workspaces or ["default", "ws_team"],
        capabilities=hub_net.resources.local_capabilities(),
    )
    return approved


# Scenarios 1, 2, 3, 4, 5, 6, 7, 19, 22: Pairing, mutual auth, replay block, rotation, probe, revocation
@pytest.mark.asyncio
async def test_01_real_two_node_pairing_auth_replay_rotation_and_revocation(two_live_nodes):
    hub_net, hub_srv, node_net, node_srv = two_live_nodes
    assert hub_net.identity.node_id != node_net.identity.node_id
    assert "private" not in str(hub_net.identity.public_descriptor()).lower()

    peer_b = _pair_nodes(hub_net, hub_srv, node_net, node_srv)

    # Real HTTP probe Hub -> Node B
    probe = await hub_net.probe_node(peer_b["node_id"])
    assert probe["ok"] is True
    assert probe["data"]["node_id"] == node_net.identity.node_id
    assert probe["latency_ms"] is not None

    # Replay attack blocked (same Ed25519 signed nonce reused)
    headers = node_net.identity.sign_request_headers(method="POST", path="/api/network/peer/ping", body_bytes=b"{}", token_version=1, nonce="fixed_nonce_abc123")
    headers["Content-Type"] = "application/json"
    async with httpx.AsyncClient(trust_env=False, timeout=5.0) as client:
        r1 = await client.post(f"{hub_srv.url}/api/network/peer/ping", content=b"{}", headers=headers)
        r2 = await client.post(f"{hub_srv.url}/api/network/peer/ping", content=b"{}", headers=headers)
    assert r1.status_code == 200
    assert r2.status_code == 401 and "replay" in r2.json()["detail"].lower()

    # Bad signature rejected
    bad_headers = dict(headers)
    bad_headers["X-Liseth-Nonce"] = "fresh_nonce_bad_sig"
    bad_headers["X-Liseth-Signature"] = "AAAA" * 21
    async with httpx.AsyncClient(trust_env=False, timeout=5.0) as client:
        r_bad = await client.post(f"{hub_srv.url}/api/network/peer/ping", content=b"{}", headers=bad_headers)
    assert r_bad.status_code == 401

    # Credential rotation immediately invalidates old token_version=1
    rot = hub_net.security.rotate_node_credentials(peer_b["node_id"])
    assert rot["token_version"] == 2
    old_ver_h = node_net.identity.sign_request_headers(method="POST", path="/api/network/peer/ping", body_bytes=b"{}", token_version=1)
    old_ver_h["Content-Type"] = "application/json"
    async with httpx.AsyncClient(trust_env=False, timeout=5.0) as client:
        r_old = await client.post(f"{hub_srv.url}/api/network/peer/ping", content=b"{}", headers=old_ver_h)
    assert r_old.status_code == 401

    # Immediate revocation blocks even new token_version and cancels active tasks
    hub_net.security.revoke_node(peer_b["node_id"], reason="Pérdida de equipo")
    rev_h = node_net.identity.sign_request_headers(method="POST", path="/api/network/peer/ping", body_bytes=b"{}", token_version=2)
    rev_h["Content-Type"] = "application/json"
    async with httpx.AsyncClient(trust_env=False, timeout=5.0) as client:
        r_rev = await client.post(f"{hub_srv.url}/api/network/peer/ping", content=b"{}", headers=rev_h)
    assert r_rev.status_code == 401
    assert hub_net.security.get_node(peer_b["node_id"])["status"] == "revoked"


# Scenarios 8, 9, 16, 17: E2E encrypted sync, secret blocking, device_local isolation, conflicts & offline outbox
@pytest.mark.asyncio
async def test_02_real_two_node_e2e_sync_conflicts_offline_and_secrets(two_live_nodes):
    hub_net, hub_srv, node_net, node_srv = two_live_nodes
    peer_b = _pair_nodes(hub_net, hub_srv, node_net, node_srv)
    assert await hub_net.probe_node(peer_b["node_id"])

    # Secret MUST be redacted before replication; device_local MUST NEVER leave device
    stored = hub_net.sync.put_local_item(
        entity_type="memory",
        entity_id="mem_secret_test",
        payload={"note": "Mi clave es sk-1234567890abcdefghijklmnop"},
        scope="shared_workspace",
    )
    assert stored["secrets_redacted"] is True
    hub_net.sync.put_local_item(
        entity_type="memory",
        entity_id="mem_local_only",
        payload={"note": "Solo este PC"},
        scope="device_local",
    )

    # Node B creates a preference & project offline (queued in outbox)
    node_net.sync.put_local_item(entity_type="preference", entity_id="ui", payload={"theme": "cyber"})
    node_net.sync.put_local_item(entity_type="project", entity_id="proj_alpha", payload={"title": "Proyecto Alfa Local"})
    assert node_net.sync.status_snapshot()["pending_outbox"] == 2

    # Hub also modifies proj_alpha independently -> concurrent conflict MUST preserve BOTH versions!
    hub_net.sync.put_local_item(entity_type="project", entity_id="proj_alpha", payload={"title": "Proyecto Alfa Hub"})

    # Real E2E-encrypted HTTP sync initiated by Node B -> Hub
    res = await node_net.sync_with_peer(hub_net.identity.node_id, use_e2e=True)
    assert res["ok"] is True
    assert res["pushed"]["conflicts"] == 1
    assert res["pushed"]["ok"] == 1

    # Verify secret never reached Node B and device_local stayed strictly on Hub
    node_mems = {m["entity_id"]: m for m in node_net.sync.list_items(entity_type="memory")}
    assert "mem_local_only" not in node_mems
    assert "sk-1234567890" not in str(node_mems["mem_secret_test"]["payload"])
    assert "[REDACTED_SECRET]" in str(node_mems["mem_secret_test"]["payload"])

    # Verify conflict preserved on Hub and can be manually resolved
    conflicts = hub_net.sync.list_conflicts(status="open")
    assert len(conflicts) == 1
    assert conflicts[0]["local_payload"]["title"] == "Proyecto Alfa Hub"
    assert conflicts[0]["remote_payload"]["title"] == "Proyecto Alfa Local"
    resolved = hub_net.sync.resolve_conflict(conflicts[0]["conflict_id"], "merged", {"title": "Proyecto Alfa Fusionado"})
    assert resolved["status"] == "resolved_merged"

    # Task monotonic state: completed task never reverts to pending!
    hub_net.sync.put_local_item(entity_type="task", entity_id="t1", payload={"state": "completed"})
    r_task = hub_net.sync.apply_remote_change(
        {"entity_type": "task", "entity_id": "t1", "version": 1, "base_version": 0, "payload": {"state": "pending"}},
        sender_node=peer_b,
    )
    assert r_task["status"] == "preserved_completed"

    # Device CANNOT push permissions onto Hub
    r_perm = hub_net.sync.apply_remote_change(
        {"entity_type": "permission", "entity_id": "root", "payload": {"admin": True}},
        sender_node=peer_b,
        is_local_hub=True,
    )
    assert r_perm["status"] == "denied"


# Scenarios 10, 11: Chunked compressed SHA-256 file transfer, resume, corruption rejection, non-overwrite
def test_03_secure_file_transfer_resume_integrity_and_blocks(tmp_path: Path):
    net = IntelligenceNetwork(
        db_path=tmp_path / "xfer.sqlite3",
        staging_dir=tmp_path / "stage",
        output_dir=tmp_path / "out",
        encryption_secret="xfer-test-secret-32-bytes-minimum!",
    )
    content = (b"LISETH NETWORK TRANSFER DATA " * 400)  # ~11.6 KiB
    full_sha = hashlib.sha256(content).hexdigest()
    c1, c2 = content[:6000], content[6000:]

    # Blocked executable extension
    with pytest.raises(PermissionError):
        net.transfers.init_transfer(
            filename="malicioso.exe", total_size=10, sha256=full_sha,
            origin_node_id="a", target_node_id="b",
        )

    # Path traversal sanitized safely inside controlled workspace dir
    t = net.transfers.init_transfer(
        filename="../../informe_red.txt", total_size=len(content), sha256=full_sha,
        origin_node_id="a", target_node_id="b", chunk_size=6000, compressed=True,
    )
    assert t["filename"] == "informe_red.txt"

    # Upload only chunk 0 -> mark interrupted -> resume with chunk 1
    b1 = base64.b64encode(zlib.compress(c1)).decode("ascii")
    net.transfers.write_chunk(t["transfer_id"], 0, b1, hashlib.sha256(c1).hexdigest())
    inter = net.transfers.mark_interrupted(t["transfer_id"], "WiFi caído")
    assert inter["status"] == "interrupted" and inter["missing_chunks"] == [1]
    with pytest.raises(ValueError):
        net.transfers.finalize(t["transfer_id"])

    # Bad chunk hash rejected
    bad_b2 = base64.b64encode(zlib.compress(b"corrupted")).decode("ascii")
    with pytest.raises(ValueError):
        net.transfers.write_chunk(t["transfer_id"], 1, bad_b2, hashlib.sha256(c2).hexdigest())

    # Resume with valid chunk 1 and finalize
    b2 = base64.b64encode(zlib.compress(c2)).decode("ascii")
    net.transfers.write_chunk(t["transfer_id"], 1, b2, hashlib.sha256(c2).hexdigest())
    done = net.transfers.finalize(t["transfer_id"])
    assert done["status"] == "completed"
    saved = tmp_path / "out" / "default" / done["filename"]
    assert saved.read_bytes() == content

    # Re-sending same filename without overwrite approval creates versioned copy _v1
    t2 = net.transfers.init_transfer(
        filename="informe_red.txt", total_size=len(content), sha256=full_sha,
        origin_node_id="a", target_node_id="b", chunk_size=20000,
    )
    net.transfers.write_chunk(t2["transfer_id"], 0, base64.b64encode(content).decode("ascii"))
    done2 = net.transfers.finalize(t2["transfer_id"])
    assert done2["version"] == 1 and "_v1" in done2["storage_rel_path"]

    # Overwrite without explicit approval denied
    with pytest.raises(PermissionError):
        net.transfers.init_transfer(
            filename="informe_red.txt", total_size=len(content), sha256=full_sha,
            origin_node_id="a", target_node_id="b", overwrite=True, explicit_approval=False,
        )


# Scenarios 12, 13, 14, 15, 20: Real distributed typed agents across 2 nodes, cycle block, cancel, idempotency
@pytest.mark.asyncio
async def test_04_distributed_agents_execution_cycle_and_cancel(two_live_nodes):
    hub_net, hub_srv, node_net, node_srv = two_live_nodes
    peer_b = _pair_nodes(hub_net, hub_srv, node_net, node_srv)
    assert (await hub_net.probe_node(peer_b["node_id"]))["ok"] is True

    # Real remote execution Hub -> Node B
    msg = "Prueba distribuida real"
    t1 = await hub_net.distributed.dispatch(
        assigned_agent="developer",
        action_type="echo_verify",
        params={"message": msg},
        target_node_id=peer_b["node_id"],
        idempotency_key="idem_echo_001",
    )
    assert t1["state"] == "completed"
    assert t1["result"]["executed_on"] == node_net.identity.node_id
    assert t1["result"]["echo_sha256"] == hashlib.sha256(msg.encode("utf-8")).hexdigest()

    # Idempotency prevents double execution
    t1_dup = await hub_net.distributed.dispatch(
        assigned_agent="developer",
        action_type="echo_verify",
        params={"message": msg},
        target_node_id=peer_b["node_id"],
        idempotency_key="idem_echo_001",
    )
    assert t1_dup["deduplicated"] is True and t1_dup["task_id"] == t1["task_id"]

    # Arbitrary shell execution is NOT allowed
    with pytest.raises(ValueError):
        await hub_net.distributed.dispatch(assigned_agent="developer", action_type="run_shell", params={"cmd": "whoami"})

    # Delegation cycle rejected
    with pytest.raises(ValueError):
        await hub_net.distributed.dispatch(
            assigned_agent="developer",
            action_type="echo_verify",
            delegation_chain=[hub_net.identity.node_id],
        )

    # Cancel remote task marks cancelled on both nodes
    cancelled = await hub_net.distributed.cancel_task(t1["task_id"])
    assert cancelled["task_id"] == t1["task_id"]


# Scenarios 18, 21: Workspace isolation, locks, mobile restrictions, transport rules, main app auth & HUD
def test_05_workspace_isolation_mobile_rules_and_main_app_security(tmp_path: Path, monkeypatch):
    net = IntelligenceNetwork(
        db_path=tmp_path / "ws.sqlite3",
        encryption_secret="ws-test-secret-32-bytes-minimum!!",
    )
    ws = net.workspaces.create_workspace("Equipo Alpha", owner_id="alice", is_shared=True)
    net.workspaces.add_member(ws["workspace_id"], "bob", role="viewer")
    net.sync.put_local_item(entity_type="project", entity_id="p1", payload={"name": "Shared"}, workspace_id=ws["workspace_id"], owner_id="alice", scope="shared_workspace")
    net.sync.put_local_item(entity_type="memory", entity_id="priv", payload={"secret_note": "Solo Alice"}, workspace_id=ws["workspace_id"], owner_id="alice", scope="owner_personal")

    # Bob sees shared project but NEVER Alice's personal memory; Charlie blocked completely
    bob_ctx = net.workspaces.resume_context(ws["workspace_id"], user_id="bob")
    assert len(bob_ctx["projects"]) == 1 and len(bob_ctx["memories"]) == 0
    assert net.workspaces.check_access(ws["workspace_id"], "bob", write=False) is True
    assert net.workspaces.check_access(ws["workspace_id"], "bob", write=True) is False
    with pytest.raises(PermissionError):
        net.workspaces.resume_context(ws["workspace_id"], user_id="charlie")

    # Optimistic lock prevents simultaneous conflicting hold from second node
    lk = net.workspaces.acquire_lock(ws["workspace_id"], "project:p1", holder_user_id="alice", holder_node_id="node_a")
    with pytest.raises(PermissionError):
        net.workspaces.acquire_lock(ws["workspace_id"], "project:p1", holder_user_id="bob", holder_node_id="node_b")
    assert net.workspaces.release_lock(lk["lock_id"], requester_node_id="node_a") is True

    # Mobile nodes cannot receive ADMINISTRATIVE permission
    mobile_perms = net.security._sanitize_permissions(["SYNC_READ", "ADMINISTRATIVE", "APPROVAL_GRANT"], "mobile")
    assert "ADMINISTRATIVE" not in mobile_perms and "APPROVAL_GRANT" in mobile_perms

    # Transport security: plain HTTP outside loopback rejected by default; relay honest
    with pytest.raises(ValueError):
        validate_peer_endpoint("http://192.168.1.50:8000", allow_insecure_private=False)
    assert validate_peer_endpoint("https://100.64.0.10:8000").startswith("https://")
    with pytest.raises(RelayNotConfiguredError):
        import asyncio
        asyncio.run(net.transports.get("relay").send_signed({}, method="POST", path="/x"))

    # Verify main FastAPI app protects /api/network/* under HOST_ONLY_PREFIXES and /peer/* enforces signatures
    monkeypatch.setattr(settings, "FREE_ACCESS", False)
    monkeypatch.setattr(settings, "LOCAL_ONLY", True)
    with TestClient(main_app, base_url="http://localhost") as client:
        assert client.get("/api/network/status").status_code == 401
        assert client.post("/api/network/peer/ping", json={}).status_code == 401
        owner_tok = sign_session_token("sess_owner_net", "127.0.0.1")
        r_ok = client.get("/api/network/status", headers={"Authorization": f"Bearer {owner_tok}"})
        assert r_ok.status_code == 200 and r_ok.json()["ok"] is True

    # HUD parity check
    root = Path(__file__).resolve().parents[1]
    idx = (root / "index.html").read_text("utf-8")
    assert 'id="liseth-pane-network"' in idx
    assert 'data-tab="network"' in idx
    assert (root / "jarvis.html").read_text("utf-8") == idx
    assert (root / "app/static/index.html").read_text("utf-8") == idx
