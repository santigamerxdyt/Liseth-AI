"""
LISETH Intelligence Network — Central Hub & Node Orchestrator (Phases 2, 3, 15, 16).
Unifies Device Manager, Zero-Trust Security, Transport Adapters, Universal Sync,
Workspaces, Secure File Transfer, Resource Manager, Distributed Agents, and Network Monitor.
Integrates seamlessly with the existing `AutonomousCore` without duplicating the brain.
"""
from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

from app.network.distributed import DistributedAgentNetwork, ResourceManager
from app.network.security import (
    ALL_PERMISSIONS,
    NetworkSecurityManager,
    NodeIdentity,
    PROTOCOL_VERSION,
)
from app.network.store import NetworkStore, utc_now_iso
from app.network.sync import UniversalSyncEngine, WorkspaceManager
from app.network.transfer import SecureFileTransferManager
from app.network.transport import TransportRegistry


class IntelligenceNetwork:
    """Single cohesive multi-device coordinator bound to a node's SQLite store and identity."""

    def __init__(
        self,
        *,
        db_path: Optional[Path] = None,
        staging_dir: Optional[Path] = None,
        output_dir: Optional[Path] = None,
        encryption_secret: Optional[str] = None,
    ):
        self.store = NetworkStore(db_path=db_path)
        self.identity = NodeIdentity(self.store, encryption_secret=encryption_secret)
        self.security = NetworkSecurityManager(self.store, self.identity)
        self.transports = TransportRegistry(self.identity, self.store)
        self.sync = UniversalSyncEngine(self.store, self.identity, self.security)
        self.workspaces = WorkspaceManager(self.store, self.sync, self.identity)
        self.transfers = SecureFileTransferManager(self.store, staging_dir=staging_dir, output_dir=output_dir)
        self.resources = ResourceManager(self.store)
        self.distributed = DistributedAgentNetwork(
            self.store, self.identity, self.security, self.transports, self.sync, self.resources
        )
        # Propagate revocation to active tasks & log cleanup
        self.security.on_revoked(self._handle_node_revoked)

    def _handle_node_revoked(self, node_id: str, reason: str) -> None:
        with self.store._lock:
            with self.store.connect() as conn:
                conn.execute(
                    "UPDATE net_remote_tasks SET state='cancelled', error=?, updated_at=? "
                    "WHERE target_node_id=? AND state IN ('pending', 'running')",
                    (f"Nodo revocado: {reason[:120]}", utc_now_iso(), node_id),
                )
                conn.commit()

    # ------------------------------------------------------------------
    # Device Manager Operations (Phase 3)
    # ------------------------------------------------------------------
    def list_nodes(self) -> List[Dict[str, Any]]:
        stale_sec = float(self.store.get_config().get("heartbeat_stale_seconds", 180))
        now = time.time()
        with self.store._lock:
            with self.store.connect() as conn:
                rows = conn.execute("SELECT * FROM net_nodes ORDER BY created_at DESC").fetchall()
        nodes = [self.security._row_to_node(r) for r in rows]
        for n in nodes:
            if not n.get("revoked_at") and not n.get("paused"):
                last_ts = n.get("last_seen_ts")
                if not last_ts or (now - float(last_ts)) > stale_sec:
                    n["effective_status"] = "offline"
                else:
                    n["effective_status"] = "online"
            else:
                n["effective_status"] = "revoked" if n.get("revoked_at") else "paused"
        return nodes

    def update_node(self, node_id: str, updates: Dict[str, Any]) -> Dict[str, Any]:
        node = self.security.get_node(node_id)
        if not node:
            raise ValueError(f"Nodo no encontrado: {node_id}")
        allowed_fields = {}
        if "name" in updates and updates["name"]:
            allowed_fields["name"] = str(updates["name"]).strip()[:120]
        if "permissions" in updates and isinstance(updates["permissions"], list):
            clean = self.security._sanitize_permissions(updates["permissions"], node["node_type"])
            allowed_fields["permissions_json"] = json.dumps(clean)
        if "allowed_workspaces" in updates and isinstance(updates["allowed_workspaces"], list):
            allowed_fields["allowed_workspaces_json"] = json.dumps([str(w)[:80] for w in updates["allowed_workspaces"]])
        if "allowed_projects" in updates and isinstance(updates["allowed_projects"], list):
            allowed_fields["allowed_projects_json"] = json.dumps([str(p)[:80] for p in updates["allowed_projects"]])
        if "budget_tokens_daily" in updates and updates["budget_tokens_daily"] is not None:
            allowed_fields["budget_tokens_daily"] = max(0, int(updates["budget_tokens_daily"]))
        if "endpoint_url" in updates:
            allowed_fields["endpoint_url"] = str(updates["endpoint_url"]).strip()[:240]
        if "transport_kind" in updates and updates["transport_kind"] in ("local", "private_http", "relay"):
            allowed_fields["transport_kind"] = updates["transport_kind"]
        if "paused" in updates:
            allowed_fields["paused"] = 1 if updates["paused"] else 0
            allowed_fields["status"] = "paused" if updates["paused"] else "offline"
        if allowed_fields:
            allowed_fields["updated_at"] = utc_now_iso()
            sets = ", ".join(f"{k} = ?" for k in allowed_fields)
            vals = list(allowed_fields.values()) + [node_id]
            with self.store._lock:
                with self.store.connect() as conn:
                    conn.execute(f"UPDATE net_nodes SET {sets} WHERE node_id = ?", vals)
                    conn.commit()
            self.store.log_audit(actor="owner", node_id=node_id, event_type="node_updated", decision="ALLOW", detail=str(list(allowed_fields.keys())))
        return self.security.get_node(node_id) or {}

    def disconnect_node(self, node_id: str) -> Dict[str, Any]:
        now = utc_now_iso()
        with self.store._lock:
            with self.store.connect() as conn:
                cur = conn.execute(
                    "UPDATE net_nodes SET status='offline', last_seen_ts=NULL, updated_at=? WHERE node_id=? AND revoked_at IS NULL",
                    (now, node_id),
                )
                conn.execute("UPDATE net_sessions SET revoked_at=? WHERE node_id=? AND revoked_at IS NULL", (now, node_id))
                conn.commit()
                if not cur.rowcount:
                    raise ValueError("Nodo no encontrado o revocado.")
        self.store.log_audit(actor="owner", node_id=node_id, event_type="node_disconnected", decision="ALLOW")
        return self.security.get_node(node_id) or {}

    def delete_node(self, node_id: str) -> Dict[str, Any]:
        # Always revoke sessions first so cached keys stop working immediately
        try:
            self.security.revoke_node(node_id, reason="Eliminado del registro.")
        except ValueError:
            pass
        with self.store._lock:
            with self.store.connect() as conn:
                cur = conn.execute("DELETE FROM net_nodes WHERE node_id = ?", (node_id,))
                conn.execute("DELETE FROM net_sync_cursors WHERE peer_node_id = ?", (node_id,))
                conn.commit()
                if not cur.rowcount:
                    raise ValueError("Nodo no encontrado.")
        self.store.log_audit(actor="owner", node_id=node_id, event_type="node_deleted", decision="ALLOW")
        return {"ok": True, "node_id": node_id, "deleted": True}

    # ------------------------------------------------------------------
    # Live Peer Communication (Probe + Incremental Sync + Outbox Flush)
    # ------------------------------------------------------------------
    async def probe_node(self, node_id: str) -> Dict[str, Any]:
        peer = self.security.get_node(node_id)
        if not peer:
            raise ValueError("Nodo no encontrado.")
        if peer.get("revoked_at"):
            return {"ok": False, "error": "El nodo está revocado."}
        if not peer.get("endpoint_url"):
            return {"ok": False, "error": "El nodo no tiene endpoint configurado (solo entrante / móvil)."}
        adapter = self.transports.get(peer.get("transport_kind", "private_http"))
        try:
            res = await adapter.probe(peer, timeout=5.0)
            now_iso = utc_now_iso()
            with self.store._lock:
                with self.store.connect() as conn:
                    if res["ok"]:
                        remote_res = (res.get("data") or {}).get("resources") or {}
                        conn.execute(
                            "UPDATE net_nodes SET status='online', last_seen_at=?, last_seen_ts=?, latency_ms=?, resources_json=?, updated_at=? WHERE node_id=?",
                            (now_iso, time.time(), res.get("latency_ms"), json.dumps(remote_res), now_iso, node_id),
                        )
                    else:
                        conn.execute("UPDATE net_nodes SET status='offline', updated_at=? WHERE node_id=?", (now_iso, node_id))
                    conn.commit()
            return res
        except Exception as exc:
            return {"ok": False, "error": str(exc)}

    async def sync_with_peer(self, node_id: str, *, use_e2e: bool = True) -> Dict[str, Any]:
        """Performs full authenticated cycle: pull deltas -> apply conflicts -> flush outbox."""
        peer = self.security.get_node(node_id)
        if not peer or peer.get("revoked_at") or peer.get("paused"):
            return {"ok": False, "error": "Nodo no disponible o revocado."}
        if self.store.get_config().get("sync_paused"):
            return {"ok": False, "error": "Sincronización en pausa."}
        adapter = self.transports.get(peer.get("transport_kind", "private_http"))
        since_seq = self.sync.get_peer_cursor(node_id)
        pull_res = await adapter.send_signed(
            peer,
            method="POST",
            path="/api/network/peer/sync/pull",
            payload={"since_seq": since_seq, "limit": 200},
        )
        pulled_stats = {"applied": 0, "conflicts": 0, "deduplicated": 0, "denied": 0}
        if pull_res["ok"]:
            data = pull_res.get("data") or {}
            changes = data.get("changes") or []
            if data.get("e2e_envelope"):
                plain = self.identity.decrypt_from_peer(node_id, peer["x25519_public_b64"], data["e2e_envelope"])
                changes = json.loads(plain.decode("utf-8")).get("changes", [])
            is_hub = self.store.get_config().get("node_role") == "hub"
            for ch in changes:
                # Trust pull only if local sync accepts it (using peer's configured permissions)
                out = self.sync.apply_remote_change(ch, sender_node=peer, is_local_hub=is_hub)
                st = out.get("status", "")
                if st.startswith("applied") or st == "merged":
                    pulled_stats["applied"] += 1
                elif st == "conflict":
                    pulled_stats["conflicts"] += 1
                elif st in ("deduplicated", "preserved_completed"):
                    pulled_stats["deduplicated"] += 1
                else:
                    pulled_stats["denied"] += 1
            self.sync.update_peer_cursor(node_id, int(data.get("next_seq", since_seq)))
        else:
            return {"ok": False, "stage": "pull", "error": (pull_res.get("data") or {}).get("error", f"HTTP {pull_res.get('status_code')}")}

        # Flush durable offline outbox items toward this peer
        outbox = self.sync.list_outbox(status="pending")
        eligible = [o for o in outbox if not o["target_node_id"] or o["target_node_id"] == node_id]
        pushed_ok = 0
        pushed_conflicts = 0
        pushed_failed = 0
        if eligible:
            batch = [
                {
                    "outbox_id": o["outbox_id"],
                    "entity_type": o["entity_type"],
                    "entity_id": o["entity_id"],
                    "workspace_id": o["workspace_id"],
                    "project_id": o["project_id"],
                    "owner_id": o["owner_id"],
                    "scope": o["scope"],
                    "base_version": o["base_version"],
                    "payload": o["payload"],
                    "op": o["op"],
                    "origin_node_id": self.identity.node_id,
                }
                for o in eligible
            ]
            push_body: Dict[str, Any]
            if use_e2e and peer.get("x25519_public_b64"):
                env = self.identity.encrypt_for_peer(
                    peer["x25519_public_b64"],
                    json.dumps({"changes": batch}, ensure_ascii=False).encode("utf-8"),
                    context="sync_push",
                )
                push_body = {"e2e_envelope": env}
            else:
                push_body = {"changes": batch}

            push_res = await adapter.send_signed(peer, method="POST", path="/api/network/peer/sync/push", payload=push_body)
            if push_res["ok"]:
                results = (push_res.get("data") or {}).get("results") or []
                for o, r in zip(eligible, results):
                    st = r.get("status", "")
                    if st in ("applied", "merged", "deduplicated", "preserved_completed") or st.startswith("applied"):
                        self.sync.mark_outbox_sent(o["outbox_id"])
                        pushed_ok += 1
                    elif st == "conflict":
                        self.sync.mark_outbox_sent(o["outbox_id"])
                        pushed_conflicts += 1
                    else:
                        self.sync.mark_outbox_failed(o["outbox_id"], r.get("reason", st))
                        pushed_failed += 1
            else:
                for o in eligible:
                    self.sync.mark_outbox_failed(o["outbox_id"], f"HTTP {push_res.get('status_code')}")
                pushed_failed = len(eligible)

        return {
            "ok": True,
            "peer_node_id": node_id,
            "pulled": pulled_stats,
            "pushed": {"ok": pushed_ok, "conflicts": pushed_conflicts, "failed": pushed_failed},
            "latency_ms": pull_res.get("latency_ms"),
        }

    # ------------------------------------------------------------------
    # Unified Network Monitor & Status (Phase 13 & 16 — 100% Real Data)
    # ------------------------------------------------------------------
    def get_monitor(self) -> Dict[str, Any]:
        nodes = self.list_nodes()
        counts = {"online": 0, "offline": 0, "paused": 0, "revoked": 0}
        for n in nodes:
            counts[n["effective_status"]] = counts.get(n["effective_status"], 0) + 1
        tasks = self.distributed.list_tasks(limit=100)
        transfers = self.transfers.list_transfers(limit=50)
        return {
            "ok": True,
            "checked_at": utc_now_iso(),
            "protocol_version": PROTOCOL_VERSION,
            "local_node": {
                **self.identity.public_descriptor(),
                "role": self.store.get_config().get("node_role"),
                "mode": self.store.get_config().get("node_mode"),
                "display_name": self.store.get_config().get("display_name"),
                "resources": self.resources.collect_local_resources(),
            },
            "nodes_summary": {"total": len(nodes), **counts},
            "sync": self.sync.status_snapshot(),
            "tasks_summary": {
                "total": len(tasks),
                "running": sum(1 for t in tasks if t["state"] == "running"),
                "completed": sum(1 for t in tasks if t["state"] == "completed"),
                "failed": sum(1 for t in tasks if t["state"] == "failed"),
                "cancelled": sum(1 for t in tasks if t["state"] == "cancelled"),
            },
            "transfers_summary": {
                "total": len(transfers),
                "active": sum(1 for x in transfers if x["status"] in ("pending", "in_progress", "verifying")),
                "completed": sum(1 for x in transfers if x["status"] == "completed"),
                "interrupted": sum(1 for x in transfers if x["status"] == "interrupted"),
            },
            "transports": self.transports.catalog(),
            "available_permissions": sorted(ALL_PERMISSIONS),
            "recent_security_events": self.store.get_audit_events(limit=20),
        }

    def get_status(self) -> Dict[str, Any]:
        return {
            **self.get_monitor(),
            "config": self.store.get_config(),
            "nodes": self.list_nodes(),
            "pairing_requests": self.security.list_pairing_requests(),
            "workspaces": self.workspaces.list_workspaces(),
            "conflicts": self.sync.list_conflicts(status="open"),
            "tasks": self.distributed.list_tasks(limit=30),
            "transfers": self.transfers.list_transfers(limit=30),
        }

    async def shutdown(self) -> None:
        await self.transports.close_all()


# Default singleton bound to `data/network.sqlite3`
intelligence_network = IntelligenceNetwork()
