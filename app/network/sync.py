"""
LISETH Universal Sync Engine, Shared Intelligence Memory & Collaborative Workspaces
(Phases 5, 6, 10, 12, 15).
Implements selective incremental delta sync with entity-specific conflict strategies,
offline durable outbox queuing, secret blocking, multi-device memory scoping,
and collaborative workspace RBAC with optimistic resource locks.
"""
from __future__ import annotations

import hashlib
import json
import time
import uuid
from typing import Any, Dict, List, Optional, Tuple

from app.network.security import NetworkSecurityManager, NodeIdentity
from app.network.store import NetworkStore, utc_now_iso
from app.services.memory_service import contains_sensitive_secret, redact_secrets

# Entity-specific conflict resolution strategies (never blind global LWW)
CONFLICT_POLICIES: Dict[str, str] = {
    "preference": "merge_dict",
    "memory": "keep_both_or_conflict",
    "conversation": "merge_by_id",
    "project": "manual_conflict",
    "task": "monotonic_state",
    "goal": "manual_conflict",
    "document_meta": "manual_conflict",
    "config": "hub_authoritative",
    "permission": "hub_authoritative",
    "skill_meta": "version_monotonic",
    "agent_meta": "manual_conflict",
}

MEMORY_SCOPES_ALLOWED_SYNC = {"owner_personal", "shared_workspace", "project", "agent", "experience"}
TASK_STATE_RANK = {
    "pending": 1,
    "ready": 2,
    "running": 3,
    "waiting_approval": 3,
    "paused": 3,
    "retrying": 3,
    "completed": 5,
    "failed": 4,
    "cancelled": 5,
}
WORKSPACE_ROLES = {"owner", "editor", "viewer", "device"}


def _canonical_hash(payload: Dict[str, Any]) -> str:
    raw = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


def _sanitize_payload(payload: Dict[str, Any]) -> Tuple[Dict[str, Any], bool]:
    """Blocks or redacts secret shapes before replication across devices."""
    raw = json.dumps(payload, ensure_ascii=False)
    if not contains_sensitive_secret(raw):
        return payload, False
    # Redact strings recursively instead of ever syncing credentials
    def _clean(val: Any) -> Any:
        if isinstance(val, str):
            return redact_secrets(val)
        if isinstance(val, list):
            return [_clean(x) for x in val]
        if isinstance(val, dict):
            return {k: _clean(v) for k, v in val.items()}
        return val

    return _clean(payload), True


class UniversalSyncEngine:
    """Selective, incremental, conflict-aware multi-device synchronization engine."""

    def __init__(self, store: NetworkStore, identity: NodeIdentity, security: NetworkSecurityManager):
        self.store = store
        self.identity = identity
        self.security = security

    def put_local_item(
        self,
        *,
        entity_type: str,
        entity_id: str,
        payload: Dict[str, Any],
        workspace_id: str = "default",
        project_id: str = "",
        owner_id: str = "owner",
        scope: str = "shared_workspace",
        deleted: bool = False,
        queue_outbox: bool = True,
        target_node_id: str = "",
    ) -> Dict[str, Any]:
        """Stores a local versioned mutation, logs incremental seq, and queues offline outbox."""
        if entity_type not in CONFLICT_POLICIES:
            raise ValueError(f"Tipo de entidad no sincronizable: {entity_type}")
        if scope == "device_local":
            queue_outbox = False
        safe_payload, redacted = _sanitize_payload(dict(payload or {}))
        content_hash = _canonical_hash(safe_payload)
        now = utc_now_iso()
        with self.store._lock:
            with self.store.connect() as conn:
                existing = conn.execute(
                    "SELECT * FROM net_sync_items WHERE entity_type=? AND entity_id=? AND workspace_id=?",
                    (entity_type, entity_id, workspace_id),
                ).fetchone()
                new_version = (int(existing["version"]) + 1) if existing else 1
                base_version = int(existing["version"]) if existing else 0
                item_id = existing["item_id"] if existing else f"sync_{uuid.uuid4().hex[:12]}"
                payload_json = json.dumps(safe_payload, ensure_ascii=False)
                conn.execute(
                    "INSERT INTO net_sync_items("
                    "item_id, entity_type, entity_id, workspace_id, project_id, owner_id, scope, "
                    "version, content_hash, payload_json, origin_node_id, deleted, updated_at"
                    ") VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?) "
                    "ON CONFLICT(entity_type, entity_id, workspace_id) DO UPDATE SET "
                    "project_id=excluded.project_id, scope=excluded.scope, version=excluded.version, "
                    "content_hash=excluded.content_hash, payload_json=excluded.payload_json, "
                    "origin_node_id=excluded.origin_node_id, deleted=excluded.deleted, updated_at=excluded.updated_at",
                    (
                        item_id,
                        entity_type,
                        entity_id,
                        workspace_id,
                        project_id,
                        owner_id,
                        scope,
                        new_version,
                        content_hash,
                        payload_json,
                        self.identity.node_id,
                        1 if deleted else 0,
                        now,
                    ),
                )
                op = "delete" if deleted else "upsert"
                conn.execute(
                    "INSERT INTO net_sync_changelog("
                    "entity_type, entity_id, workspace_id, project_id, owner_id, scope, version, "
                    "content_hash, payload_json, op, origin_node_id, created_at"
                    ") VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (
                        entity_type,
                        entity_id,
                        workspace_id,
                        project_id,
                        owner_id,
                        scope,
                        new_version,
                        content_hash,
                        payload_json,
                        op,
                        self.identity.node_id,
                        now,
                    ),
                )
                if queue_outbox:
                    idem = f"{self.identity.node_id}:{entity_type}:{entity_id}:{workspace_id}:v{new_version}:{content_hash[:12]}"
                    conn.execute(
                        "INSERT OR IGNORE INTO net_sync_outbox("
                        "outbox_id, idempotency_key, target_node_id, entity_type, entity_id, workspace_id, "
                        "project_id, owner_id, scope, base_version, payload_json, op, status, created_at, updated_at"
                        ") VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'pending', ?, ?)",
                        (
                            f"out_{uuid.uuid4().hex[:12]}",
                            idem,
                            target_node_id,
                            entity_type,
                            entity_id,
                            workspace_id,
                            project_id,
                            owner_id,
                            scope,
                            base_version,
                            payload_json,
                            op,
                            now,
                            now,
                        ),
                    )
                conn.commit()
        return {
            "item_id": item_id,
            "entity_type": entity_type,
            "entity_id": entity_id,
            "workspace_id": workspace_id,
            "scope": scope,
            "version": new_version,
            "content_hash": content_hash,
            "secrets_redacted": redacted,
            "queued_for_sync": queue_outbox,
        }

    def list_items(
        self,
        *,
        workspace_id: Optional[str] = None,
        entity_type: Optional[str] = None,
        scope: Optional[str] = None,
        project_id: Optional[str] = None,
        owner_id: Optional[str] = None,
        limit: int = 100,
    ) -> List[Dict[str, Any]]:
        clauses = ["deleted = 0"]
        params: List[Any] = []
        if workspace_id:
            clauses.append("workspace_id = ?")
            params.append(workspace_id)
        if entity_type:
            clauses.append("entity_type = ?")
            params.append(entity_type)
        if scope:
            clauses.append("scope = ?")
            params.append(scope)
        if project_id:
            clauses.append("project_id = ?")
            params.append(project_id)
        if owner_id:
            clauses.append("owner_id = ?")
            params.append(owner_id)
        params.append(max(1, min(int(limit), 500)))
        sql = f"SELECT * FROM net_sync_items WHERE {' AND '.join(clauses)} ORDER BY updated_at DESC LIMIT ?"
        with self.store._lock:
            with self.store.connect() as conn:
                rows = conn.execute(sql, params).fetchall()
        out = []
        for r in rows:
            d = dict(r)
            d["payload"] = json.loads(d.pop("payload_json", "{}") or "{}")
            d["deleted"] = bool(d["deleted"])
            out.append(d)
        return out

    def get_changes_since(
        self,
        since_seq: int,
        peer_node: Dict[str, Any],
        *,
        limit: int = 200,
    ) -> Dict[str, Any]:
        """Incremental delta feed strictly filtered by peer permissions, workspaces, projects & scopes."""
        cfg = self.store.get_config()
        if cfg.get("sync_paused"):
            return {"ok": True, "paused": True, "since_seq": since_seq, "next_seq": since_seq, "changes": []}
        allowed_perms = set(peer_node.get("permissions") or [])
        allowed_ws = set(peer_node.get("allowed_workspaces") or [])
        allowed_projs = set(peer_node.get("allowed_projects") or [])
        default_scopes = set(cfg.get("default_sync_scopes") or [])
        safe_limit = max(1, min(int(limit), 500))

        with self.store._lock:
            with self.store.connect() as conn:
                rows = conn.execute(
                    "SELECT * FROM net_sync_changelog WHERE seq > ? ORDER BY seq ASC LIMIT ?",
                    (max(0, int(since_seq)), safe_limit),
                ).fetchall()

        changes: List[Dict[str, Any]] = []
        next_seq = max(0, int(since_seq))
        for r in rows:
            seq = int(r["seq"])
            next_seq = max(next_seq, seq)
            if r["scope"] == "device_local":
                continue
            if r["entity_type"] not in default_scopes:
                continue
            if r["scope"] == "owner_personal" and "MEMORY_PERSONAL" not in allowed_perms:
                continue
            if r["scope"] == "shared_workspace" and r["entity_type"] == "memory" and "MEMORY_SHARED" not in allowed_perms:
                continue
            if allowed_ws and r["workspace_id"] not in allowed_ws:
                continue
            if r["project_id"] and allowed_projs and r["project_id"] not in allowed_projs:
                continue
            changes.append(
                {
                    "seq": seq,
                    "entity_type": r["entity_type"],
                    "entity_id": r["entity_id"],
                    "workspace_id": r["workspace_id"],
                    "project_id": r["project_id"],
                    "owner_id": r["owner_id"],
                    "scope": r["scope"],
                    "version": int(r["version"]),
                    "content_hash": r["content_hash"],
                    "payload": json.loads(r["payload_json"] or "{}"),
                    "op": r["op"],
                    "origin_node_id": r["origin_node_id"],
                    "created_at": r["created_at"],
                }
            )
        return {"ok": True, "paused": False, "since_seq": since_seq, "next_seq": next_seq, "changes": changes}

    def apply_remote_change(
        self,
        change: Dict[str, Any],
        *,
        sender_node: Dict[str, Any],
        is_local_hub: bool = True,
    ) -> Dict[str, Any]:
        """Applies an incoming mutation using the entity-specific conflict resolution policy."""
        etype = str(change.get("entity_type") or "")
        eid = str(change.get("entity_id") or "")
        ws_id = str(change.get("workspace_id") or "default")
        proj_id = str(change.get("project_id") or "")
        scope = str(change.get("scope") or "shared_workspace")
        owner_id = str(change.get("owner_id") or "owner")
        remote_ver = int(change.get("version") or 1)
        base_ver = int(change.get("base_version") if "base_version" in change else max(0, remote_ver - 1))
        op = str(change.get("op") or "upsert")
        origin = str(change.get("origin_node_id") or sender_node.get("node_id") or "")
        if etype not in CONFLICT_POLICIES:
            return {"status": "rejected", "reason": f"Entidad no permitida: {etype}"}
        if scope == "device_local":
            return {"status": "rejected", "reason": "Memoria device_local no se replica."}

        # Enforce zero-trust permission check on incoming write
        perm_needed = "MEMORY_PERSONAL" if scope == "owner_personal" else "SYNC_WRITE"
        authz = self.security.authorize_node_action(
            sender_node,
            perm_needed,
            workspace_id=ws_id,
            project_id=proj_id or None,
            action=f"sync_{op}_{etype}",
        )
        if not authz["allowed"]:
            return {"status": "denied", "reason": authz["reason"]}

        policy = CONFLICT_POLICIES[etype]
        # Never allow a non-hub device to overwrite permissions or hub config
        if policy == "hub_authoritative" and is_local_hub:
            self.store.log_audit(
                actor=sender_node.get("node_id", ""),
                node_id=sender_node.get("node_id", ""),
                event_type="sync_authority_block",
                decision="DENY",
                resource=f"{etype}:{eid}",
                detail="Un dispositivo no puede sobrescribir permisos o configuración autoritativa del hub.",
            )
            return {"status": "denied", "reason": "Solo el hub propietario puede modificar permisos o configuración global."}

        safe_payload, redacted = _sanitize_payload(dict(change.get("payload") or {}))
        remote_hash = _canonical_hash(safe_payload)
        now = utc_now_iso()

        with self.store._lock:
            with self.store.connect() as conn:
                existing = conn.execute(
                    "SELECT * FROM net_sync_items WHERE entity_type=? AND entity_id=? AND workspace_id=?",
                    (etype, eid, ws_id),
                ).fetchone()

                if not existing:
                    self._upsert_locked(conn, etype, eid, ws_id, proj_id, owner_id, scope, remote_ver, remote_hash, safe_payload, origin, op == "delete", now)
                    conn.commit()
                    return {"status": "applied", "version": remote_ver, "secrets_redacted": redacted}

                local_ver = int(existing["version"])
                local_hash = existing["content_hash"]
                local_payload = json.loads(existing["payload_json"] or "{}")

                if local_hash == remote_hash:
                    return {"status": "deduplicated", "version": local_ver}

                # Fast path: strictly sequential remote update with matching base
                if base_ver >= local_ver:
                    if policy == "monotonic_state":
                        local_rank = TASK_STATE_RANK.get(str(local_payload.get("state", "")).lower(), 0)
                        remote_rank = TASK_STATE_RANK.get(str(safe_payload.get("state", "")).lower(), 0)
                        if local_rank >= 5 and remote_rank < 5:
                            return {"status": "preserved_completed", "version": local_ver}
                    new_ver = max(local_ver + 1, remote_ver)
                    self._upsert_locked(conn, etype, eid, ws_id, proj_id, owner_id, scope, new_ver, remote_hash, safe_payload, origin, op == "delete", now)
                    conn.commit()
                    return {"status": "applied", "version": new_ver, "secrets_redacted": redacted}

                # Concurrent divergence — resolve strictly by entity policy!
                if policy == "merge_dict":
                    merged = dict(local_payload)
                    divergent_keys = [k for k, v in safe_payload.items() if k in local_payload and local_payload[k] != v]
                    if not divergent_keys:
                        merged.update(safe_payload)
                        new_ver = max(local_ver, remote_ver) + 1
                        self._upsert_locked(conn, etype, eid, ws_id, proj_id, owner_id, scope, new_ver, _canonical_hash(merged), merged, origin, False, now)
                        conn.commit()
                        return {"status": "merged", "version": new_ver}

                if policy == "merge_by_id" and isinstance(local_payload.get("messages"), list) and isinstance(safe_payload.get("messages"), list):
                    seen_ids = set()
                    combined = []
                    for msg in local_payload["messages"] + safe_payload["messages"]:
                        mid = msg.get("id") if isinstance(msg, dict) else None
                        key = mid or _canonical_hash({"m": msg})[:16]
                        if key not in seen_ids:
                            seen_ids.add(key)
                            combined.append(msg)
                    merged = {**local_payload, **safe_payload, "messages": combined}
                    new_ver = max(local_ver, remote_ver) + 1
                    self._upsert_locked(conn, etype, eid, ws_id, proj_id, owner_id, scope, new_ver, _canonical_hash(merged), merged, origin, False, now)
                    conn.commit()
                    return {"status": "merged", "version": new_ver}

                if policy == "monotonic_state":
                    local_rank = TASK_STATE_RANK.get(str(local_payload.get("state", "")).lower(), 0)
                    remote_rank = TASK_STATE_RANK.get(str(safe_payload.get("state", "")).lower(), 0)
                    if local_rank >= 5 and remote_rank < 5:
                        return {"status": "preserved_completed", "version": local_ver}
                    if remote_rank > local_rank:
                        new_ver = max(local_ver, remote_ver) + 1
                        self._upsert_locked(conn, etype, eid, ws_id, proj_id, owner_id, scope, new_ver, remote_hash, safe_payload, origin, op == "delete", now)
                        conn.commit()
                        return {"status": "applied_monotonic", "version": new_ver}

                if policy == "version_monotonic":
                    lv = int(local_payload.get("skill_version", local_ver))
                    rv = int(safe_payload.get("skill_version", remote_ver))
                    if rv > lv:
                        new_ver = max(local_ver, remote_ver) + 1
                        self._upsert_locked(conn, etype, eid, ws_id, proj_id, owner_id, scope, new_ver, remote_hash, safe_payload, origin, False, now)
                        conn.commit()
                        return {"status": "applied_newer_version", "version": new_ver}

                if policy == "hub_authoritative" and not is_local_hub:
                    new_ver = max(local_ver, remote_ver)
                    self._upsert_locked(conn, etype, eid, ws_id, proj_id, owner_id, scope, new_ver, remote_hash, safe_payload, origin, op == "delete", now)
                    conn.commit()
                    return {"status": "applied_hub_authority", "version": new_ver}

                # Safe default: preserve BOTH versions & record conflict for owner review
                conflict_id = f"conf_{uuid.uuid4().hex[:12]}"
                conn.execute(
                    "INSERT INTO net_sync_conflicts("
                    "conflict_id, entity_type, entity_id, workspace_id, local_version, remote_version, "
                    "local_payload_json, remote_payload_json, remote_origin_node_id, policy, status, created_at"
                    ") VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'open', ?)",
                    (
                        conflict_id,
                        etype,
                        eid,
                        ws_id,
                        local_ver,
                        remote_ver,
                        json.dumps(local_payload, ensure_ascii=False),
                        json.dumps(safe_payload, ensure_ascii=False),
                        origin,
                        policy,
                        now,
                    ),
                )
                conn.commit()
                return {"status": "conflict", "conflict_id": conflict_id, "policy": policy}

    def _upsert_locked(
        self,
        conn: Any,
        etype: str,
        eid: str,
        ws_id: str,
        proj_id: str,
        owner_id: str,
        scope: str,
        ver: int,
        content_hash: str,
        payload: Dict[str, Any],
        origin: str,
        deleted: bool,
        now: str,
    ) -> None:
        pj = json.dumps(payload, ensure_ascii=False)
        conn.execute(
            "INSERT INTO net_sync_items("
            "item_id, entity_type, entity_id, workspace_id, project_id, owner_id, scope, "
            "version, content_hash, payload_json, origin_node_id, deleted, updated_at"
            ") VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?) "
            "ON CONFLICT(entity_type, entity_id, workspace_id) DO UPDATE SET "
            "project_id=excluded.project_id, scope=excluded.scope, version=excluded.version, "
            "content_hash=excluded.content_hash, payload_json=excluded.payload_json, "
            "origin_node_id=excluded.origin_node_id, deleted=excluded.deleted, updated_at=excluded.updated_at",
            (f"sync_{uuid.uuid4().hex[:12]}", etype, eid, ws_id, proj_id, owner_id, scope, ver, content_hash, pj, origin, 1 if deleted else 0, now),
        )
        conn.execute(
            "INSERT INTO net_sync_changelog("
            "entity_type, entity_id, workspace_id, project_id, owner_id, scope, version, "
            "content_hash, payload_json, op, origin_node_id, created_at"
            ") VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (etype, eid, ws_id, proj_id, owner_id, scope, ver, content_hash, pj, "delete" if deleted else "upsert", origin, now),
        )

    def list_conflicts(self, status: Optional[str] = "open") -> List[Dict[str, Any]]:
        with self.store._lock:
            with self.store.connect() as conn:
                if status:
                    rows = conn.execute("SELECT * FROM net_sync_conflicts WHERE status = ? ORDER BY created_at DESC", (status,)).fetchall()
                else:
                    rows = conn.execute("SELECT * FROM net_sync_conflicts ORDER BY created_at DESC LIMIT 100").fetchall()
        out = []
        for r in rows:
            d = dict(r)
            d["local_payload"] = json.loads(d.pop("local_payload_json", "{}") or "{}")
            d["remote_payload"] = json.loads(d.pop("remote_payload_json", "{}") or "{}")
            out.append(d)
        return out

    def resolve_conflict(self, conflict_id: str, resolution: str, merged_payload: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        if resolution not in ("local", "remote", "merged"):
            raise ValueError("Resolución inválida. Usa 'local', 'remote' o 'merged'.")
        now = utc_now_iso()
        with self.store._lock:
            with self.store.connect() as conn:
                row = conn.execute("SELECT * FROM net_sync_conflicts WHERE conflict_id = ?", (conflict_id,)).fetchone()
                if not row:
                    raise ValueError("Conflicto no encontrado.")
                if row["status"] != "open":
                    raise ValueError("El conflicto ya fue resuelto.")
                if resolution == "local":
                    chosen = json.loads(row["local_payload_json"])
                    st = "resolved_local"
                elif resolution == "remote":
                    chosen = json.loads(row["remote_payload_json"])
                    st = "resolved_remote"
                else:
                    if merged_payload is None:
                        raise ValueError("Se requiere merged_payload para resolución 'merged'.")
                    chosen, _ = _sanitize_payload(merged_payload)
                    st = "resolved_merged"
                new_ver = max(int(row["local_version"]), int(row["remote_version"])) + 1
                self._upsert_locked(
                    conn,
                    row["entity_type"],
                    row["entity_id"],
                    row["workspace_id"],
                    "",
                    "owner",
                    "shared_workspace",
                    new_ver,
                    _canonical_hash(chosen),
                    chosen,
                    self.identity.node_id,
                    False,
                    now,
                )
                conn.execute(
                    "UPDATE net_sync_conflicts SET status = ?, resolved_at = ? WHERE conflict_id = ?",
                    (st, now, conflict_id),
                )
                conn.commit()
        return {"ok": True, "conflict_id": conflict_id, "status": st, "new_version": new_ver}

    def list_outbox(self, status: Optional[str] = "pending") -> List[Dict[str, Any]]:
        with self.store._lock:
            with self.store.connect() as conn:
                if status:
                    rows = conn.execute("SELECT * FROM net_sync_outbox WHERE status = ? ORDER BY created_at ASC LIMIT 200", (status,)).fetchall()
                else:
                    rows = conn.execute("SELECT * FROM net_sync_outbox ORDER BY created_at DESC LIMIT 200").fetchall()
        out = []
        for r in rows:
            d = dict(r)
            d["payload"] = json.loads(d.pop("payload_json", "{}") or "{}")
            out.append(d)
        return out

    def mark_outbox_sent(self, outbox_id: str) -> None:
        with self.store._lock:
            with self.store.connect() as conn:
                conn.execute(
                    "UPDATE net_sync_outbox SET status = 'sent', updated_at = ? WHERE outbox_id = ?",
                    (utc_now_iso(), outbox_id),
                )
                conn.commit()

    def mark_outbox_failed(self, outbox_id: str, error: str) -> None:
        with self.store._lock:
            with self.store.connect() as conn:
                conn.execute(
                    "UPDATE net_sync_outbox SET attempts = attempts + 1, last_error = ?, updated_at = ? WHERE outbox_id = ?",
                    (error[:300], utc_now_iso(), outbox_id),
                )
                conn.commit()

    def get_peer_cursor(self, peer_node_id: str) -> int:
        with self.store._lock:
            with self.store.connect() as conn:
                row = conn.execute("SELECT last_pulled_seq FROM net_sync_cursors WHERE peer_node_id = ?", (peer_node_id,)).fetchone()
        return int(row["last_pulled_seq"]) if row else 0

    def update_peer_cursor(self, peer_node_id: str, last_pulled_seq: int) -> None:
        now = utc_now_iso()
        with self.store._lock:
            with self.store.connect() as conn:
                conn.execute(
                    "INSERT INTO net_sync_cursors(peer_node_id, last_pulled_seq, last_pushed_seq, updated_at) VALUES (?, ?, 0, ?) "
                    "ON CONFLICT(peer_node_id) DO UPDATE SET last_pulled_seq = MAX(last_pulled_seq, excluded.last_pulled_seq), updated_at = excluded.updated_at",
                    (peer_node_id, int(last_pulled_seq), now),
                )
                conn.execute("UPDATE net_nodes SET last_sync_at = ?, updated_at = ? WHERE node_id = ?", (now, now, peer_node_id))
                conn.commit()

    def status_snapshot(self) -> Dict[str, Any]:
        with self.store._lock:
            with self.store.connect() as conn:
                items = conn.execute("SELECT COUNT(*) FROM net_sync_items WHERE deleted = 0").fetchone()[0]
                pending_out = conn.execute("SELECT COUNT(*) FROM net_sync_outbox WHERE status = 'pending'").fetchone()[0]
                conflicts = conn.execute("SELECT COUNT(*) FROM net_sync_conflicts WHERE status = 'open'").fetchone()[0]
        return {
            "paused": bool(self.store.get_config().get("sync_paused")),
            "items_total": int(items),
            "pending_outbox": int(pending_out),
            "open_conflicts": int(conflicts),
        }


class WorkspaceManager:
    """Collaborative workspace RBAC, strict member isolation, and optimistic resource locks (Phases 10 & 12)."""

    def __init__(self, store: NetworkStore, sync: UniversalSyncEngine, identity: NodeIdentity):
        self.store = store
        self.sync = sync
        self.identity = identity

    def create_workspace(self, name: str, owner_id: str = "owner", description: str = "", is_shared: bool = True) -> Dict[str, Any]:
        wid = f"ws_{uuid.uuid4().hex[:10]}"
        now = utc_now_iso()
        with self.store._lock:
            with self.store.connect() as conn:
                conn.execute(
                    "INSERT INTO net_workspaces(workspace_id, name, owner_id, description, is_shared, created_at, updated_at) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?)",
                    (wid, name.strip()[:120], owner_id, description[:400], 1 if is_shared else 0, now, now),
                )
                conn.execute(
                    "INSERT INTO net_workspace_members(workspace_id, user_id, role, added_by, added_at) VALUES (?, ?, 'owner', ?, ?)",
                    (wid, owner_id, owner_id, now),
                )
                conn.commit()
        return self.get_workspace(wid) or {}

    def get_workspace(self, workspace_id: str) -> Optional[Dict[str, Any]]:
        with self.store._lock:
            with self.store.connect() as conn:
                row = conn.execute("SELECT * FROM net_workspaces WHERE workspace_id = ?", (workspace_id,)).fetchone()
                if not row:
                    return None
                members = conn.execute(
                    "SELECT user_id, role, added_by, added_at FROM net_workspace_members WHERE workspace_id = ?",
                    (workspace_id,),
                ).fetchall()
                locks = conn.execute(
                    "SELECT lock_id, resource_key, holder_node_id, holder_user_id, version, expires_at FROM net_workspace_locks WHERE workspace_id = ? AND expires_at > ?",
                    (workspace_id, time.time()),
                ).fetchall()
        d = dict(row)
        d["is_shared"] = bool(d["is_shared"])
        d["members"] = [dict(m) for m in members]
        d["active_locks"] = [dict(lk) for lk in locks]
        return d

    def list_workspaces(self, user_id: Optional[str] = None) -> List[Dict[str, Any]]:
        with self.store._lock:
            with self.store.connect() as conn:
                if user_id:
                    rows = conn.execute(
                        "SELECT w.workspace_id FROM net_workspaces w "
                        "JOIN net_workspace_members m ON w.workspace_id = m.workspace_id "
                        "WHERE m.user_id = ? ORDER BY w.updated_at DESC",
                        (user_id,),
                    ).fetchall()
                else:
                    rows = conn.execute("SELECT workspace_id FROM net_workspaces ORDER BY updated_at DESC").fetchall()
        return [ws for r in rows if (ws := self.get_workspace(r["workspace_id"])) is not None]

    def add_member(self, workspace_id: str, user_id: str, role: str = "viewer", added_by: str = "owner") -> Dict[str, Any]:
        if role not in WORKSPACE_ROLES:
            raise ValueError(f"Rol inválido: {role}")
        ws = self.get_workspace(workspace_id)
        if not ws:
            raise ValueError("Espacio de trabajo no encontrado.")
        with self.store._lock:
            with self.store.connect() as conn:
                conn.execute(
                    "INSERT INTO net_workspace_members(workspace_id, user_id, role, added_by, added_at) VALUES (?, ?, ?, ?, ?) "
                    "ON CONFLICT(workspace_id, user_id) DO UPDATE SET role = excluded.role",
                    (workspace_id, user_id[:80], role, added_by[:80], utc_now_iso()),
                )
                conn.commit()
        return self.get_workspace(workspace_id) or {}

    def remove_member(self, workspace_id: str, user_id: str) -> Dict[str, Any]:
        with self.store._lock:
            with self.store.connect() as conn:
                conn.execute(
                    "DELETE FROM net_workspace_members WHERE workspace_id = ? AND user_id = ? AND role != 'owner'",
                    (workspace_id, user_id),
                )
                conn.commit()
        return self.get_workspace(workspace_id) or {}

    def check_access(self, workspace_id: str, user_id: str, write: bool = False) -> bool:
        with self.store._lock:
            with self.store.connect() as conn:
                row = conn.execute(
                    "SELECT role FROM net_workspace_members WHERE workspace_id = ? AND user_id = ?",
                    (workspace_id, user_id),
                ).fetchone()
        if not row:
            return False
        if write:
            return row["role"] in ("owner", "editor")
        return True

    def acquire_lock(self, workspace_id: str, resource_key: str, holder_user_id: str = "owner", holder_node_id: Optional[str] = None, ttl_seconds: int = 300) -> Dict[str, Any]:
        """Advisory optimistic lock preventing concurrent destructive edits across devices."""
        node = holder_node_id or self.identity.node_id
        now_ts = time.time()
        ttl = max(30, min(int(ttl_seconds), 3600))
        with self.store._lock:
            with self.store.connect() as conn:
                conn.execute("DELETE FROM net_workspace_locks WHERE expires_at < ?", (now_ts,))
                existing = conn.execute(
                    "SELECT * FROM net_workspace_locks WHERE workspace_id = ? AND resource_key = ?",
                    (workspace_id, resource_key),
                ).fetchone()
                if existing and existing["holder_node_id"] != node:
                    raise PermissionError(f"Recurso '{resource_key}' bloqueado por nodo '{existing['holder_node_id']}'.")
                if existing:
                    new_ver = int(existing["version"]) + 1
                    conn.execute(
                        "UPDATE net_workspace_locks SET version = ?, expires_at = ? WHERE lock_id = ?",
                        (new_ver, now_ts + ttl, existing["lock_id"]),
                    )
                    conn.commit()
                    return {"lock_id": existing["lock_id"], "resource_key": resource_key, "version": new_ver, "expires_at": now_ts + ttl, "holder_node_id": node}
                lid = f"lock_{uuid.uuid4().hex[:10]}"
                conn.execute(
                    "INSERT INTO net_workspace_locks(lock_id, workspace_id, resource_key, holder_node_id, holder_user_id, version, expires_at, created_at) "
                    "VALUES (?, ?, ?, ?, ?, 1, ?, ?)",
                    (lid, workspace_id, resource_key[:160], node, holder_user_id[:80], now_ts + ttl, utc_now_iso()),
                )
                conn.commit()
                return {"lock_id": lid, "resource_key": resource_key, "version": 1, "expires_at": now_ts + ttl, "holder_node_id": node}

    def release_lock(self, lock_id: str, requester_node_id: Optional[str] = None) -> bool:
        with self.store._lock:
            with self.store.connect() as conn:
                if requester_node_id:
                    cur = conn.execute("DELETE FROM net_workspace_locks WHERE lock_id = ? AND holder_node_id = ?", (lock_id, requester_node_id))
                else:
                    cur = conn.execute("DELETE FROM net_workspace_locks WHERE lock_id = ?", (lock_id,))
                conn.commit()
                return (cur.rowcount or 0) > 0

    def resume_context(self, workspace_id: str, user_id: str = "owner") -> Dict[str, Any]:
        """Returns cohesive cross-device continuity snapshot strictly enforcing member isolation."""
        if not self.check_access(workspace_id, user_id, write=False):
            raise PermissionError("El usuario no tiene acceso a este espacio de trabajo.")
        ws = self.get_workspace(workspace_id)
        if not ws:
            raise ValueError("Espacio de trabajo no encontrado.")
        items = self.sync.list_items(workspace_id=workspace_id, limit=200)
        # Hide other users' owner_personal items
        visible = [i for i in items if i["scope"] != "owner_personal" or i["owner_id"] == user_id]
        grouped: Dict[str, List[Dict[str, Any]]] = {}
        for item in visible:
            grouped.setdefault(item["entity_type"], []).append(item)
        return {
            "ok": True,
            "workspace": ws,
            "projects": grouped.get("project", []),
            "goals": grouped.get("goal", []),
            "tasks": grouped.get("task", []),
            "conversations": grouped.get("conversation", []),
            "memories": grouped.get("memory", []),
            "documents": grouped.get("document_meta", []),
            "active_locks": ws["active_locks"],
        }
