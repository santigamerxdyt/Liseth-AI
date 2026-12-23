"""
SQLite WAL storage for LISETH 8.0 Personal Intelligence & Decision Engine.
Isolated in `data/intelligence.sqlite3` so existing DBs remain untouched.
"""
from __future__ import annotations

import sqlite3
import threading
from contextlib import closing, contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Iterator, List, Optional

from app.config import settings


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


class IntelligenceStore:
    """Thread-safe SQLite WAL repository for decisions, opportunities, plans, scenarios, and outcomes."""

    def __init__(self, db_path: Optional[Path] = None):
        self._lock = threading.RLock()
        self.db_path = Path(db_path) if db_path else (settings.DATA_DIR / "intelligence.sqlite3")
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_schema()

    @contextmanager
    def connect(self) -> Iterator[sqlite3.Connection]:
        with closing(sqlite3.connect(str(self.db_path), timeout=15.0)) as conn, conn:
            conn.row_factory = sqlite3.Row
            conn.execute("PRAGMA journal_mode=WAL;")
            conn.execute("PRAGMA synchronous=NORMAL;")
            conn.execute("PRAGMA busy_timeout=5000;")
            yield conn

    def _init_schema(self) -> None:
        ddl = [
            """
            CREATE TABLE IF NOT EXISTS intel_decisions (
                decision_id TEXT PRIMARY KEY,
                owner_id TEXT NOT NULL DEFAULT 'owner',
                project_id TEXT NOT NULL DEFAULT '',
                title TEXT NOT NULL,
                situation TEXT NOT NULL,
                decision_kind TEXT NOT NULL DEFAULT 'operational',
                context_json TEXT NOT NULL DEFAULT '{}',
                evidence_json TEXT NOT NULL DEFAULT '[]',
                criteria_weights_json TEXT NOT NULL DEFAULT '{}',
                alternatives_json TEXT NOT NULL DEFAULT '[]',
                selected_option_id TEXT NOT NULL DEFAULT '',
                rationale TEXT NOT NULL DEFAULT '',
                authorization_status TEXT NOT NULL DEFAULT 'pending_approval',
                risk_level TEXT NOT NULL DEFAULT 'medium',
                linked_task_id TEXT DEFAULT NULL,
                linked_plan_id TEXT DEFAULT NULL,
                steps_trace_json TEXT NOT NULL DEFAULT '[]',
                status TEXT NOT NULL DEFAULT 'proposed',
                version INTEGER NOT NULL DEFAULT 1,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            )
            """,
            """
            CREATE TABLE IF NOT EXISTS intel_opportunities (
                opp_id TEXT PRIMARY KEY,
                fingerprint TEXT UNIQUE NOT NULL,
                owner_id TEXT NOT NULL DEFAULT 'owner',
                project_id TEXT NOT NULL DEFAULT '',
                title TEXT NOT NULL,
                description TEXT NOT NULL,
                evidence TEXT NOT NULL DEFAULT '',
                potential_benefit TEXT NOT NULL DEFAULT '',
                effort TEXT NOT NULL DEFAULT 'low',
                cost_estimate TEXT NOT NULL DEFAULT '$0',
                risk_level TEXT NOT NULL DEFAULT 'low',
                priority INTEGER NOT NULL DEFAULT 3,
                recommended_action TEXT NOT NULL DEFAULT '',
                status TEXT NOT NULL DEFAULT 'DETECTED',
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            )
            """,
            """
            CREATE TABLE IF NOT EXISTS intel_plans (
                plan_id TEXT PRIMARY KEY,
                owner_id TEXT NOT NULL DEFAULT 'owner',
                project_id TEXT NOT NULL DEFAULT '',
                goal_id TEXT DEFAULT NULL,
                decision_id TEXT DEFAULT NULL,
                name TEXT NOT NULL,
                objective TEXT NOT NULL,
                justification TEXT NOT NULL DEFAULT '',
                priority INTEGER NOT NULL DEFAULT 3,
                scope TEXT NOT NULL DEFAULT '',
                budget_tokens INTEGER NOT NULL DEFAULT 5000,
                risks_json TEXT NOT NULL DEFAULT '[]',
                phases_json TEXT NOT NULL DEFAULT '[]',
                indicators_json TEXT NOT NULL DEFAULT '[]',
                completion_criteria TEXT NOT NULL DEFAULT '',
                status TEXT NOT NULL DEFAULT 'draft',
                progress REAL NOT NULL DEFAULT 0.0,
                version INTEGER NOT NULL DEFAULT 1,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            )
            """,
            """
            CREATE TABLE IF NOT EXISTS intel_scenarios (
                analysis_id TEXT PRIMARY KEY,
                owner_id TEXT NOT NULL DEFAULT 'owner',
                project_id TEXT NOT NULL DEFAULT '',
                title TEXT NOT NULL,
                domain TEXT NOT NULL DEFAULT 'technical',
                verified_facts_json TEXT NOT NULL DEFAULT '[]',
                scenarios_json TEXT NOT NULL DEFAULT '[]',
                requires_human_review INTEGER NOT NULL DEFAULT 1,
                disclaimer TEXT NOT NULL,
                created_at TEXT NOT NULL
            )
            """,
            """
            CREATE TABLE IF NOT EXISTS intel_outcomes (
                outcome_id TEXT PRIMARY KEY,
                decision_id TEXT NOT NULL,
                owner_id TEXT NOT NULL DEFAULT 'owner',
                expected_summary TEXT NOT NULL,
                actual_summary TEXT NOT NULL,
                goal_met INTEGER NOT NULL DEFAULT 0,
                fulfillment_score REAL NOT NULL DEFAULT 0.0,
                time_estimated_min REAL DEFAULT NULL,
                time_actual_min REAL DEFAULT NULL,
                cost_estimated REAL DEFAULT NULL,
                cost_actual REAL DEFAULT NULL,
                deviations_json TEXT NOT NULL DEFAULT '[]',
                errors_json TEXT NOT NULL DEFAULT '[]',
                lesson_candidate TEXT NOT NULL DEFAULT '',
                status TEXT NOT NULL DEFAULT 'recorded',
                created_at TEXT NOT NULL
            )
            """,
            "CREATE INDEX IF NOT EXISTS idx_intel_dec_owner ON intel_decisions(owner_id, status)",
            "CREATE INDEX IF NOT EXISTS idx_intel_out_dec ON intel_outcomes(decision_id)",
        ]
        with self._lock:
            with self.connect() as conn:
                for stmt in ddl:
                    conn.execute(stmt)
                conn.commit()

    def count_summary(self, owner_id: str = "owner") -> Dict[str, int]:
        with self._lock:
            with self.connect() as conn:
                def _c(tbl: str) -> int:
                    return int(conn.execute(f"SELECT COUNT(*) FROM {tbl} WHERE (?='owner' OR owner_id=?)", (owner_id, owner_id)).fetchone()[0])

                return {
                    "decisions": _c("intel_decisions"),
                    "opportunities": _c("intel_opportunities"),
                    "plans": _c("intel_plans"),
                    "scenarios": _c("intel_scenarios"),
                    "outcomes": _c("intel_outcomes"),
                }

    def list_rows(self, table: str, owner_id: str = "owner", limit: int = 50) -> List[Dict[str, Any]]:
        if table not in {"intel_decisions", "intel_opportunities", "intel_plans", "intel_scenarios", "intel_outcomes"}:
            raise ValueError("Tabla inválida.")
        with self._lock:
            with self.connect() as conn:
                rows = conn.execute(
                    f"SELECT * FROM {table} WHERE (?='owner' OR owner_id=?) ORDER BY rowid DESC LIMIT ?",
                    (owner_id, owner_id, max(1, min(int(limit), 200))),
                ).fetchall()
        return [dict(r) for r in rows]
