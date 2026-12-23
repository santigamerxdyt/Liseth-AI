"""
SQLite WAL storage layer for LISETH Intelligence Network.
Isolated in `data/network.sqlite3` so existing `jarvis.db` migrations and
`projects.sqlite3` remain completely untouched. Supports injectable `db_path`
for isolated multi-node tests.
"""
from __future__ import annotations

import json
import sqlite3
import threading
import time
from contextlib import closing, contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Iterator, List, Optional

from app.config import settings


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


DEFAULT_NETWORK_CONFIG: Dict[str, Any] = {
    "enabled": True,
    "node_role": "hub",  # hub | node
    "node_mode": "full",  # full | compute | sync | mobile_client | viewer
    "display_name": "Liseth Principal",
    "sync_paused": False,
    "accept_peers_non_loopback": False,
    "allow_insecure_private_http": False,
    "max_transfer_bytes": 25 * 1024 * 1024,
    "transfer_chunk_bytes": 256 * 1024,
    "node_rate_limit_rpm": 120,
    "pairing_ttl_seconds": 300,
    "heartbeat_stale_seconds": 180,
    "relay_url": "",
    "relay_enabled": False,
    "local_cost_preference": True,
    "default_sync_scopes": [
        "preference",
        "memory",
        "conversation",
        "project",
        "task",
        "goal",
        "document_meta",
        "skill_meta",
    ],
}


class NetworkStore:
    """Thread-safe SQLite WAL repository for distributed network state."""

    def __init__(self, db_path: Optional[Path] = None):
        self._lock = threading.RLock()
        self.db_path = Path(db_path) if db_path else (settings.DATA_DIR / "network.sqlite3")
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_schema()

    @contextmanager
    def connect(self) -> Iterator[sqlite3.Connection]:
        with closing(sqlite3.connect(str(self.db_path), timeout=15.0)) as conn, conn:
            conn.row_factory = sqlite3.Row
            conn.execute("PRAGMA journal_mode=WAL;")
            conn.execute("PRAGMA synchronous=NORMAL;")
            conn.execute("PRAGMA busy_timeout=5000;")
            conn.execute("PRAGMA foreign_keys=ON;")
            yield conn

    def _init_schema(self) -> None:
        ddl = [
            """
            CREATE TABLE IF NOT EXISTS net_config (
                key TEXT PRIMARY KEY,
                value_json TEXT NOT NULL,
                updated_at TEXT NOT NULL
            )
            """,
            """
            CREATE TABLE IF NOT EXISTS net_identity (
                id INTEGER PRIMARY KEY CHECK (id = 1),
                node_id TEXT NOT NULL UNIQUE,
                ed25519_private_enc TEXT NOT NULL,
                ed25519_public_b64 TEXT NOT NULL,
                x25519_private_enc TEXT NOT NULL,
                x25519_public_b64 TEXT NOT NULL,
                fingerprint TEXT NOT NULL,
                protocol_version INTEGER NOT NULL DEFAULT 1,
                created_at TEXT NOT NULL
            )
            """,
            """
            CREATE TABLE IF NOT EXISTS net_nodes (
                node_id TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                node_type TEXT NOT NULL DEFAULT 'desktop',
                node_mode TEXT NOT NULL DEFAULT 'full',
                os_name TEXT NOT NULL DEFAULT '',
                liseth_version TEXT NOT NULL DEFAULT '',
                protocol_version INTEGER NOT NULL DEFAULT 1,
                ed25519_public_b64 TEXT NOT NULL,
                x25519_public_b64 TEXT NOT NULL,
                fingerprint TEXT NOT NULL,
                capabilities_json TEXT NOT NULL DEFAULT '[]',
                permissions_json TEXT NOT NULL DEFAULT '["SYNC_READ"]',
                allowed_workspaces_json TEXT NOT NULL DEFAULT '[]',
                allowed_projects_json TEXT NOT NULL DEFAULT '[]',
                endpoint_url TEXT NOT NULL DEFAULT '',
                transport_kind TEXT NOT NULL DEFAULT 'local',
                resources_json TEXT NOT NULL DEFAULT '{}',
                status TEXT NOT NULL DEFAULT 'offline',
                token_version INTEGER NOT NULL DEFAULT 1,
                budget_tokens_daily INTEGER NOT NULL DEFAULT 25000,
                tokens_used_today INTEGER NOT NULL DEFAULT 0,
                budget_day TEXT NOT NULL DEFAULT '',
                last_seen_at TEXT DEFAULT NULL,
                last_seen_ts REAL DEFAULT NULL,
                last_sync_at TEXT DEFAULT NULL,
                latency_ms REAL DEFAULT NULL,
                paused INTEGER NOT NULL DEFAULT 0,
                revoked_at TEXT DEFAULT NULL,
                revoked_reason TEXT NOT NULL DEFAULT '',
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            )
            """,
            """
            CREATE TABLE IF NOT EXISTS net_pairing_codes (
                code_id TEXT PRIMARY KEY,
                code_hash TEXT UNIQUE NOT NULL,
                status TEXT NOT NULL DEFAULT 'issued',
                intended_name TEXT NOT NULL DEFAULT '',
                intended_node_type TEXT NOT NULL DEFAULT 'desktop',
                intended_permissions_json TEXT NOT NULL DEFAULT '["SYNC_READ"]',
                requested_by_name TEXT NOT NULL DEFAULT '',
                requested_node_type TEXT NOT NULL DEFAULT '',
                requested_os TEXT NOT NULL DEFAULT '',
                requested_version TEXT NOT NULL DEFAULT '',
                requested_mode TEXT NOT NULL DEFAULT 'full',
                requested_capabilities_json TEXT NOT NULL DEFAULT '[]',
                requested_ed25519_b64 TEXT NOT NULL DEFAULT '',
                requested_x25519_b64 TEXT NOT NULL DEFAULT '',
                requested_fingerprint TEXT NOT NULL DEFAULT '',
                requested_endpoint TEXT NOT NULL DEFAULT '',
                approved_node_id TEXT DEFAULT NULL,
                expires_at REAL NOT NULL,
                created_at TEXT NOT NULL,
                consumed_at TEXT DEFAULT NULL
            )
            """,
            """
            CREATE TABLE IF NOT EXISTS net_sessions (
                session_id TEXT PRIMARY KEY,
                node_id TEXT NOT NULL,
                token_version INTEGER NOT NULL,
                last_ip TEXT NOT NULL DEFAULT '',
                created_at TEXT NOT NULL,
                last_used_at TEXT NOT NULL,
                expires_at REAL NOT NULL,
                revoked_at TEXT DEFAULT NULL
            )
            """,
            """
            CREATE TABLE IF NOT EXISTS net_nonces (
                nonce_id TEXT NOT NULL,
                node_id TEXT NOT NULL,
                expires_at REAL NOT NULL,
                PRIMARY KEY (nonce_id, node_id)
            )
            """,
            "CREATE INDEX IF NOT EXISTS idx_net_nonces_exp ON net_nonces(expires_at)",
            """
            CREATE TABLE IF NOT EXISTS net_sync_items (
                item_id TEXT PRIMARY KEY,
                entity_type TEXT NOT NULL,
                entity_id TEXT NOT NULL,
                workspace_id TEXT NOT NULL DEFAULT 'default',
                project_id TEXT NOT NULL DEFAULT '',
                owner_id TEXT NOT NULL DEFAULT 'owner',
                scope TEXT NOT NULL DEFAULT 'shared_workspace',
                version INTEGER NOT NULL DEFAULT 1,
                content_hash TEXT NOT NULL,
                payload_json TEXT NOT NULL,
                origin_node_id TEXT NOT NULL,
                deleted INTEGER NOT NULL DEFAULT 0,
                updated_at TEXT NOT NULL,
                UNIQUE(entity_type, entity_id, workspace_id)
            )
            """,
            "CREATE INDEX IF NOT EXISTS idx_net_sync_ws ON net_sync_items(workspace_id, entity_type)",
            """
            CREATE TABLE IF NOT EXISTS net_sync_changelog (
                seq INTEGER PRIMARY KEY AUTOINCREMENT,
                entity_type TEXT NOT NULL,
                entity_id TEXT NOT NULL,
                workspace_id TEXT NOT NULL,
                project_id TEXT NOT NULL,
                owner_id TEXT NOT NULL,
                scope TEXT NOT NULL,
                version INTEGER NOT NULL,
                content_hash TEXT NOT NULL,
                payload_json TEXT NOT NULL,
                op TEXT NOT NULL,
                origin_node_id TEXT NOT NULL,
                created_at TEXT NOT NULL
            )
            """,
            """
            CREATE TABLE IF NOT EXISTS net_sync_conflicts (
                conflict_id TEXT PRIMARY KEY,
                entity_type TEXT NOT NULL,
                entity_id TEXT NOT NULL,
                workspace_id TEXT NOT NULL,
                local_version INTEGER NOT NULL,
                remote_version INTEGER NOT NULL,
                local_payload_json TEXT NOT NULL,
                remote_payload_json TEXT NOT NULL,
                remote_origin_node_id TEXT NOT NULL DEFAULT '',
                policy TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'open',
                created_at TEXT NOT NULL,
                resolved_at TEXT DEFAULT NULL
            )
            """,
            """
            CREATE TABLE IF NOT EXISTS net_sync_outbox (
                outbox_id TEXT PRIMARY KEY,
                idempotency_key TEXT UNIQUE NOT NULL,
                target_node_id TEXT NOT NULL DEFAULT '',
                entity_type TEXT NOT NULL,
                entity_id TEXT NOT NULL,
                workspace_id TEXT NOT NULL,
                project_id TEXT NOT NULL DEFAULT '',
                owner_id TEXT NOT NULL DEFAULT 'owner',
                scope TEXT NOT NULL DEFAULT 'shared_workspace',
                base_version INTEGER NOT NULL DEFAULT 0,
                payload_json TEXT NOT NULL,
                op TEXT NOT NULL DEFAULT 'upsert',
                attempts INTEGER NOT NULL DEFAULT 0,
                status TEXT NOT NULL DEFAULT 'pending',
                last_error TEXT NOT NULL DEFAULT '',
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            )
            """,
            """
            CREATE TABLE IF NOT EXISTS net_sync_cursors (
                peer_node_id TEXT PRIMARY KEY,
                last_pulled_seq INTEGER NOT NULL DEFAULT 0,
                last_pushed_seq INTEGER NOT NULL DEFAULT 0,
                updated_at TEXT NOT NULL
            )
            """,
            """
            CREATE TABLE IF NOT EXISTS net_remote_tasks (
                task_id TEXT PRIMARY KEY,
                idempotency_key TEXT UNIQUE,
                correlation_id TEXT NOT NULL,
                origin_node_id TEXT NOT NULL,
                target_node_id TEXT NOT NULL,
                assigned_agent TEXT NOT NULL,
                action_type TEXT NOT NULL,
                params_json TEXT NOT NULL DEFAULT '{}',
                required_permissions_json TEXT NOT NULL DEFAULT '[]',
                workspace_id TEXT NOT NULL DEFAULT 'default',
                project_id TEXT NOT NULL DEFAULT '',
                delegation_chain_json TEXT NOT NULL DEFAULT '[]',
                budget_tokens INTEGER NOT NULL DEFAULT 2000,
                tokens_used INTEGER NOT NULL DEFAULT 0,
                timeout_seconds INTEGER NOT NULL DEFAULT 30,
                attempts INTEGER NOT NULL DEFAULT 0,
                max_attempts INTEGER NOT NULL DEFAULT 2,
                state TEXT NOT NULL DEFAULT 'pending',
                result_json TEXT NOT NULL DEFAULT '{}',
                evidence_json TEXT NOT NULL DEFAULT '{}',
                error TEXT NOT NULL DEFAULT '',
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                completed_at TEXT DEFAULT NULL
            )
            """,
            "CREATE INDEX IF NOT EXISTS idx_net_tasks_state ON net_remote_tasks(state, target_node_id)",
            """
            CREATE TABLE IF NOT EXISTS net_transfers (
                transfer_id TEXT PRIMARY KEY,
                filename TEXT NOT NULL,
                sha256 TEXT NOT NULL,
                total_size INTEGER NOT NULL,
                chunk_size INTEGER NOT NULL,
                total_chunks INTEGER NOT NULL,
                compressed INTEGER NOT NULL DEFAULT 0,
                direction TEXT NOT NULL DEFAULT 'incoming',
                origin_node_id TEXT NOT NULL,
                target_node_id TEXT NOT NULL,
                workspace_id TEXT NOT NULL DEFAULT 'default',
                overwrite INTEGER NOT NULL DEFAULT 0,
                version INTEGER NOT NULL DEFAULT 1,
                status TEXT NOT NULL DEFAULT 'pending',
                storage_rel_path TEXT NOT NULL DEFAULT '',
                error TEXT NOT NULL DEFAULT '',
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            )
            """,
            """
            CREATE TABLE IF NOT EXISTS net_transfer_chunks (
                transfer_id TEXT NOT NULL,
                chunk_index INTEGER NOT NULL,
                chunk_sha256 TEXT NOT NULL,
                size_bytes INTEGER NOT NULL,
                received_at TEXT NOT NULL,
                PRIMARY KEY (transfer_id, chunk_index)
            )
            """,
            """
            CREATE TABLE IF NOT EXISTS net_workspaces (
                workspace_id TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                owner_id TEXT NOT NULL DEFAULT 'owner',
                description TEXT NOT NULL DEFAULT '',
                is_shared INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            )
            """,
            """
            CREATE TABLE IF NOT EXISTS net_workspace_members (
                workspace_id TEXT NOT NULL,
                user_id TEXT NOT NULL,
                role TEXT NOT NULL DEFAULT 'viewer',
                added_by TEXT NOT NULL DEFAULT 'owner',
                added_at TEXT NOT NULL,
                PRIMARY KEY (workspace_id, user_id)
            )
            """,
            """
            CREATE TABLE IF NOT EXISTS net_workspace_locks (
                lock_id TEXT PRIMARY KEY,
                workspace_id TEXT NOT NULL,
                resource_key TEXT NOT NULL,
                holder_node_id TEXT NOT NULL,
                holder_user_id TEXT NOT NULL DEFAULT 'owner',
                version INTEGER NOT NULL DEFAULT 1,
                expires_at REAL NOT NULL,
                created_at TEXT NOT NULL,
                UNIQUE(workspace_id, resource_key)
            )
            """,
            """
            CREATE TABLE IF NOT EXISTS net_audit_events (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                timestamp TEXT NOT NULL,
                correlation_id TEXT NOT NULL DEFAULT '',
                actor TEXT NOT NULL,
                node_id TEXT NOT NULL DEFAULT '',
                event_type TEXT NOT NULL,
                resource TEXT NOT NULL DEFAULT '',
                decision TEXT NOT NULL,
                detail TEXT NOT NULL DEFAULT ''
            )
            """,
            "CREATE INDEX IF NOT EXISTS idx_net_audit_ts ON net_audit_events(id DESC)",
        ]
        with self._lock:
            with self.connect() as conn:
                for stmt in ddl:
                    conn.execute(stmt)
                now = utc_now_iso()
                for key, val in DEFAULT_NETWORK_CONFIG.items():
                    conn.execute(
                        "INSERT OR IGNORE INTO net_config(key, value_json, updated_at) VALUES (?, ?, ?)",
                        (key, json.dumps(val, ensure_ascii=False), now),
                    )
                conn.execute(
                    "INSERT OR IGNORE INTO net_workspaces(workspace_id, name, owner_id, description, is_shared, created_at, updated_at) "
                    "VALUES ('default', 'Espacio Personal Principal', 'owner', 'Espacio privado del propietario', 0, ?, ?)",
                    (now, now),
                )
                conn.execute(
                    "INSERT OR IGNORE INTO net_workspace_members(workspace_id, user_id, role, added_by, added_at) "
                    "VALUES ('default', 'owner', 'owner', 'system', ?)",
                    (now,),
                )
                conn.commit()

    def get_config(self) -> Dict[str, Any]:
        cfg = dict(DEFAULT_NETWORK_CONFIG)
        with self._lock:
            with self.connect() as conn:
                for row in conn.execute("SELECT key, value_json FROM net_config").fetchall():
                    try:
                        cfg[row["key"]] = json.loads(row["value_json"])
                    except (ValueError, TypeError):
                        pass
        return cfg

    def update_config(self, updates: Dict[str, Any]) -> Dict[str, Any]:
        allowed = set(DEFAULT_NETWORK_CONFIG.keys())
        now = utc_now_iso()
        with self._lock:
            with self.connect() as conn:
                for key, val in updates.items():
                    if key not in allowed:
                        continue
                    conn.execute(
                        "INSERT INTO net_config(key, value_json, updated_at) VALUES (?, ?, ?) "
                        "ON CONFLICT(key) DO UPDATE SET value_json=excluded.value_json, updated_at=excluded.updated_at",
                        (key, json.dumps(val, ensure_ascii=False), now),
                    )
                conn.commit()
        return self.get_config()

    def log_audit(
        self,
        *,
        actor: str,
        event_type: str,
        decision: str,
        node_id: str = "",
        resource: str = "",
        detail: str = "",
        correlation_id: str = "",
    ) -> None:
        with self._lock:
            with self.connect() as conn:
                conn.execute(
                    "INSERT INTO net_audit_events(timestamp, correlation_id, actor, node_id, event_type, resource, decision, detail) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                    (
                        utc_now_iso(),
                        correlation_id[:80],
                        actor[:80],
                        node_id[:80],
                        event_type[:80],
                        resource[:240],
                        decision[:40],
                        detail[:500],
                    ),
                )
                conn.commit()

    def get_audit_events(self, limit: int = 100, correlation_id: Optional[str] = None) -> List[Dict[str, Any]]:
        safe_limit = max(1, min(int(limit), 500))
        with self._lock:
            with self.connect() as conn:
                if correlation_id:
                    rows = conn.execute(
                        "SELECT * FROM net_audit_events WHERE correlation_id = ? ORDER BY id DESC LIMIT ?",
                        (correlation_id, safe_limit),
                    ).fetchall()
                else:
                    rows = conn.execute(
                        "SELECT * FROM net_audit_events ORDER BY id DESC LIMIT ?",
                        (safe_limit,),
                    ).fetchall()
        return [dict(r) for r in rows]

    def prune_expired_security_state(self) -> int:
        now = time.time()
        with self._lock:
            with self.connect() as conn:
                cur1 = conn.execute("DELETE FROM net_nonces WHERE expires_at < ?", (now,))
                cur2 = conn.execute(
                    "UPDATE net_pairing_codes SET status = 'expired' WHERE status IN ('issued', 'pending') AND expires_at < ?",
                    (now,),
                )
                cur3 = conn.execute("DELETE FROM net_workspace_locks WHERE expires_at < ?", (now,))
                conn.commit()
                return (cur1.rowcount or 0) + (cur2.rowcount or 0) + (cur3.rowcount or 0)
