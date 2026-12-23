"""
Persistent SQLite WAL storage layer for LISETH 3.0 Autonomous Core.
Reuses `data/jarvis.db` by default (zero extra infrastructure) and supports an
injectable `db_path` so automated tests stay completely isolated.
"""
from __future__ import annotations

import json
import sqlite3
import threading
from contextlib import closing, contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Iterator, List, Optional

from app.config import settings


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


DEFAULT_CONFIG: Dict[str, Any] = {
    "autonomy_level": 2,  # PROACTIVE_ASSISTANT by default (safe & useful)
    "paused": False,
    "keep_running_on_ui_close": True,
    "resource_saver_mode": False,
    "daily_token_budget": 50000,
    "per_agent_token_budget": 15000,
    "per_task_token_budget": 5000,
    "calls_per_minute_limit": 20,
    "max_concurrent_tasks": 3,
    "review_interval_seconds": 60,
    "supervised_folders": [],
    "supervised_apps": [],
    "allowed_agents": [
        "supervisor",
        "developer",
        "research",
        "file",
        "auditor",
        "optimizer",
        "memory",
        "system_monitor",
        "task_manager",
        "skills_manager",
    ],
    "notifications_muted": False,
    "quiet_hours_start": 23,
    "quiet_hours_end": 7,
    "notification_rate_limit_per_hour": 12,
    "announce_urgent_by_voice": False,
}


class AutonomousStore:
    """Thread-safe SQLite WAL repository for all Autonomous Core tables."""

    def __init__(self, db_path: Optional[Path] = None):
        self._lock = threading.RLock()
        self.db_path = Path(db_path) if db_path else (settings.DATA_DIR / "jarvis.db")
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_schema()

    @contextmanager
    def connect(self) -> Iterator[sqlite3.Connection]:
        """Commit or roll back before closing, even if connection setup fails."""
        with closing(sqlite3.connect(str(self.db_path), timeout=15.0)) as conn, conn:
            conn.row_factory = sqlite3.Row
            conn.execute("PRAGMA journal_mode=WAL;")
            conn.execute("PRAGMA synchronous=NORMAL;")
            conn.execute("PRAGMA busy_timeout=5000;")
            yield conn

    def _init_schema(self) -> None:
        ddl = [
            """
            CREATE TABLE IF NOT EXISTS auto_config (
                key TEXT PRIMARY KEY,
                value_json TEXT NOT NULL,
                updated_at TEXT NOT NULL
            )
            """,
            """
            CREATE TABLE IF NOT EXISTS auto_goals (
                id TEXT PRIMARY KEY,
                title TEXT NOT NULL,
                description TEXT NOT NULL DEFAULT '',
                priority INTEGER NOT NULL DEFAULT 3,
                status TEXT NOT NULL DEFAULT 'active',
                project_id TEXT DEFAULT '',
                due_date TEXT DEFAULT NULL,
                completion_condition TEXT NOT NULL DEFAULT '',
                budget_tokens INTEGER NOT NULL DEFAULT 5000,
                tokens_used INTEGER NOT NULL DEFAULT 0,
                permissions_json TEXT NOT NULL DEFAULT '["READ","MONITOR"]',
                review_interval_seconds INTEGER NOT NULL DEFAULT 3600,
                last_reviewed_at TEXT DEFAULT NULL,
                progress REAL NOT NULL DEFAULT 0.0,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                metadata_json TEXT NOT NULL DEFAULT '{}'
            )
            """,
            """
            CREATE TABLE IF NOT EXISTS auto_tasks (
                id TEXT PRIMARY KEY,
                idempotency_key TEXT UNIQUE,
                goal_id TEXT DEFAULT '',
                title TEXT NOT NULL,
                description TEXT NOT NULL DEFAULT '',
                priority INTEGER NOT NULL DEFAULT 3,
                state TEXT NOT NULL DEFAULT 'PENDING',
                dependencies_json TEXT NOT NULL DEFAULT '[]',
                assigned_agent TEXT NOT NULL DEFAULT 'supervisor',
                action_type TEXT NOT NULL DEFAULT 'diagnostic',
                params_json TEXT NOT NULL DEFAULT '{}',
                expected_outcome TEXT NOT NULL DEFAULT '',
                evidence_json TEXT NOT NULL DEFAULT '{}',
                result_summary TEXT NOT NULL DEFAULT '',
                error TEXT DEFAULT NULL,
                attempts INTEGER NOT NULL DEFAULT 0,
                max_attempts INTEGER NOT NULL DEFAULT 3,
                next_retry_at REAL DEFAULT NULL,
                timeout_seconds INTEGER NOT NULL DEFAULT 60,
                budget_tokens INTEGER NOT NULL DEFAULT 2000,
                tokens_used INTEGER NOT NULL DEFAULT 0,
                requires_approval INTEGER NOT NULL DEFAULT 0,
                approval_granted INTEGER NOT NULL DEFAULT 0,
                delegation_chain_json TEXT NOT NULL DEFAULT '[]',
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                started_at TEXT DEFAULT NULL,
                completed_at TEXT DEFAULT NULL
            )
            """,
            "CREATE INDEX IF NOT EXISTS idx_auto_tasks_state_prio ON auto_tasks(state, priority, created_at)",
            "CREATE INDEX IF NOT EXISTS idx_auto_tasks_goal ON auto_tasks(goal_id)",
            """
            CREATE TABLE IF NOT EXISTS auto_task_history (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                task_id TEXT NOT NULL,
                from_state TEXT,
                to_state TEXT NOT NULL,
                reason TEXT NOT NULL DEFAULT '',
                timestamp TEXT NOT NULL
            )
            """,
            """
            CREATE TABLE IF NOT EXISTS auto_events (
                id TEXT PRIMARY KEY,
                fingerprint TEXT NOT NULL,
                event_type TEXT NOT NULL,
                source TEXT NOT NULL,
                severity TEXT NOT NULL DEFAULT 'NORMAL',
                payload_json TEXT NOT NULL DEFAULT '{}',
                group_count INTEGER NOT NULL DEFAULT 1,
                status TEXT NOT NULL DEFAULT 'received',
                first_seen_at TEXT NOT NULL,
                last_seen_at TEXT NOT NULL,
                last_seen_ts REAL NOT NULL
            )
            """,
            "CREATE INDEX IF NOT EXISTS idx_auto_events_fp ON auto_events(fingerprint, last_seen_ts)",
            """
            CREATE TABLE IF NOT EXISTS auto_experiences (
                id TEXT PRIMARY KEY,
                task_id TEXT DEFAULT '',
                goal_id TEXT DEFAULT '',
                project_id TEXT DEFAULT '',
                objective TEXT NOT NULL,
                procedure TEXT NOT NULL,
                tools_used_json TEXT NOT NULL DEFAULT '[]',
                outcome TEXT NOT NULL,
                errors TEXT NOT NULL DEFAULT '',
                solution_applied TEXT NOT NULL DEFAULT '',
                tests_result TEXT NOT NULL DEFAULT '',
                recommendations TEXT NOT NULL DEFAULT '',
                verified INTEGER NOT NULL DEFAULT 0,
                kind TEXT NOT NULL DEFAULT 'fact',
                created_at TEXT NOT NULL
            )
            """,
            """
            CREATE TABLE IF NOT EXISTS auto_notifications (
                id TEXT PRIMARY KEY,
                category TEXT NOT NULL,
                title TEXT NOT NULL,
                message TEXT NOT NULL,
                group_key TEXT NOT NULL,
                group_count INTEGER NOT NULL DEFAULT 1,
                source TEXT NOT NULL DEFAULT 'autonomous_core',
                acknowledged INTEGER NOT NULL DEFAULT 0,
                delivered_desktop INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                updated_ts REAL NOT NULL
            )
            """,
            "CREATE INDEX IF NOT EXISTS idx_auto_notif_ack ON auto_notifications(acknowledged, updated_ts)",
            """
            CREATE TABLE IF NOT EXISTS auto_incidents (
                id TEXT PRIMARY KEY,
                severity TEXT NOT NULL,
                component TEXT NOT NULL,
                description TEXT NOT NULL,
                evidence TEXT NOT NULL DEFAULT '',
                probable_cause TEXT NOT NULL DEFAULT '',
                consequence TEXT NOT NULL DEFAULT '',
                suggested_fix TEXT NOT NULL DEFAULT '',
                status TEXT NOT NULL DEFAULT 'open',
                auto_healed INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL,
                resolved_at TEXT DEFAULT NULL
            )
            """,
            """
            CREATE TABLE IF NOT EXISTS auto_skills (
                id TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                description TEXT NOT NULL,
                version TEXT NOT NULL DEFAULT '1.0.0',
                origin TEXT NOT NULL DEFAULT 'local',
                license TEXT NOT NULL DEFAULT 'unknown',
                dependencies_json TEXT NOT NULL DEFAULT '[]',
                permissions_json TEXT NOT NULL DEFAULT '["READ"]',
                tools_json TEXT NOT NULL DEFAULT '[]',
                compatibility TEXT NOT NULL DEFAULT 'windows/python',
                tests_status TEXT NOT NULL DEFAULT 'untested',
                risk_level TEXT NOT NULL DEFAULT 'low',
                status TEXT NOT NULL DEFAULT 'active',
                activity_count INTEGER NOT NULL DEFAULT 0,
                last_used_at TEXT DEFAULT NULL,
                updated_at TEXT NOT NULL
            )
            """,
            """
            CREATE TABLE IF NOT EXISTS auto_projects (
                id TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                path TEXT NOT NULL,
                enabled INTEGER NOT NULL DEFAULT 1,
                structure_summary_json TEXT NOT NULL DEFAULT '{}',
                file_snapshot_json TEXT NOT NULL DEFAULT '{}',
                last_scan_at TEXT DEFAULT NULL,
                notes TEXT NOT NULL DEFAULT '',
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            )
            """,
            """
            CREATE TABLE IF NOT EXISTS auto_budgets (
                day TEXT NOT NULL,
                agent_id TEXT NOT NULL,
                tokens_used INTEGER NOT NULL DEFAULT 0,
                calls_count INTEGER NOT NULL DEFAULT 0,
                PRIMARY KEY (day, agent_id)
            )
            """,
            """
            CREATE TABLE IF NOT EXISTS auto_audit (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                timestamp TEXT NOT NULL,
                actor TEXT NOT NULL,
                agent_id TEXT NOT NULL,
                permission TEXT NOT NULL,
                operation TEXT NOT NULL,
                target TEXT NOT NULL DEFAULT '',
                decision TEXT NOT NULL,
                reason TEXT NOT NULL DEFAULT ''
            )
            """,
        ]
        with self._lock:
            with self.connect() as conn:
                for stmt in ddl:
                    conn.execute(stmt)
                conn.commit()
                now = utc_now_iso()
                for key, val in DEFAULT_CONFIG.items():
                    conn.execute(
                        "INSERT OR IGNORE INTO auto_config(key, value_json, updated_at) VALUES (?, ?, ?)",
                        (key, json.dumps(val, ensure_ascii=False), now),
                    )
                conn.commit()

    def get_config(self) -> Dict[str, Any]:
        cfg = dict(DEFAULT_CONFIG)
        with self._lock:
            with self.connect() as conn:
                rows = conn.execute("SELECT key, value_json FROM auto_config").fetchall()
                for row in rows:
                    try:
                        cfg[row["key"]] = json.loads(row["value_json"])
                    except (ValueError, TypeError):
                        pass
        return cfg

    def update_config(self, updates: Dict[str, Any]) -> Dict[str, Any]:
        allowed = set(DEFAULT_CONFIG.keys())
        now = utc_now_iso()
        with self._lock:
            with self.connect() as conn:
                for key, val in updates.items():
                    if key not in allowed:
                        continue
                    conn.execute(
                        """
                        INSERT INTO auto_config(key, value_json, updated_at)
                        VALUES (?, ?, ?)
                        ON CONFLICT(key) DO UPDATE SET value_json=excluded.value_json, updated_at=excluded.updated_at
                        """,
                        (key, json.dumps(val, ensure_ascii=False), now),
                    )
                conn.commit()
        return self.get_config()

    def log_audit(
        self,
        actor: str,
        agent_id: str,
        permission: str,
        operation: str,
        target: str,
        decision: str,
        reason: str = "",
    ) -> None:
        with self._lock:
            with self.connect() as conn:
                conn.execute(
                    """
                    INSERT INTO auto_audit(timestamp, actor, agent_id, permission, operation, target, decision, reason)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (utc_now_iso(), actor, agent_id, permission, operation, target[:400], decision, reason[:500]),
                )
                conn.commit()

    def get_audit_log(self, limit: int = 100) -> List[Dict[str, Any]]:
        safe_limit = max(1, min(int(limit), 500))
        with self._lock:
            with self.connect() as conn:
                rows = conn.execute(
                    "SELECT * FROM auto_audit ORDER BY id DESC LIMIT ?",
                    (safe_limit,),
                ).fetchall()
        return [dict(r) for r in rows]

    def get_daily_usage(self, day: Optional[str] = None) -> Dict[str, Any]:
        target_day = day or datetime.now(timezone.utc).strftime("%Y-%m-%d")
        with self._lock:
            with self.connect() as conn:
                rows = conn.execute(
                    "SELECT agent_id, tokens_used, calls_count FROM auto_budgets WHERE day = ?",
                    (target_day,),
                ).fetchall()
        by_agent = {r["agent_id"]: {"tokens": int(r["tokens_used"]), "calls": int(r["calls_count"])} for r in rows}
        return {
            "day": target_day,
            "total_tokens": sum(v["tokens"] for v in by_agent.values()),
            "total_calls": sum(v["calls"] for v in by_agent.values()),
            "by_agent": by_agent,
        }

    def add_usage(self, agent_id: str, tokens: int, calls: int = 1, day: Optional[str] = None) -> None:
        target_day = day or datetime.now(timezone.utc).strftime("%Y-%m-%d")
        with self._lock:
            with self.connect() as conn:
                conn.execute(
                    """
                    INSERT INTO auto_budgets(day, agent_id, tokens_used, calls_count)
                    VALUES (?, ?, ?, ?)
                    ON CONFLICT(day, agent_id) DO UPDATE SET
                        tokens_used = tokens_used + excluded.tokens_used,
                        calls_count = calls_count + excluded.calls_count
                    """,
                    (target_day, agent_id, max(0, int(tokens)), max(0, int(calls))),
                )
                conn.commit()
