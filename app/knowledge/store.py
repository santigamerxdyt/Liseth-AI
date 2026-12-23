"""
SQLite WAL + FTS5 storage layer for LISETH 7.0 Knowledge Intelligence Engine.
Isolated in `data/knowledge.sqlite3` so existing `jarvis.db`, `projects.sqlite3`,
and `network.sqlite3` stay untouched. Supports injectable `db_path` for tests.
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
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


class KnowledgeStore:
    """Thread-safe SQLite WAL repository with native FTS5 (BM25) and BLOB vectors."""

    def __init__(self, db_path: Optional[Path] = None):
        self._lock = threading.RLock()
        self.db_path = Path(db_path) if db_path else (settings.DATA_DIR / "knowledge.sqlite3")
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
            CREATE TABLE IF NOT EXISTS kb_bases (
                kb_id TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                description TEXT NOT NULL DEFAULT '',
                owner_id TEXT NOT NULL DEFAULT 'owner',
                workspace_id TEXT NOT NULL DEFAULT 'default',
                project_id TEXT NOT NULL DEFAULT '',
                is_shared INTEGER NOT NULL DEFAULT 0,
                allowed_users_json TEXT NOT NULL DEFAULT '[]',
                embedding_model TEXT NOT NULL DEFAULT 'local-hash-ngram-v2-1024',
                embedding_dim INTEGER NOT NULL DEFAULT 1024,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            )
            """,
            """
            CREATE TABLE IF NOT EXISTS kb_documents (
                doc_id TEXT PRIMARY KEY,
                kb_id TEXT NOT NULL,
                name TEXT NOT NULL,
                fmt TEXT NOT NULL DEFAULT 'txt',
                owner_id TEXT NOT NULL DEFAULT 'owner',
                workspace_id TEXT NOT NULL DEFAULT 'default',
                project_id TEXT NOT NULL DEFAULT '',
                source_type TEXT NOT NULL DEFAULT 'upload',
                source_uri TEXT NOT NULL DEFAULT 'unknown',
                allowed_users_json TEXT NOT NULL DEFAULT '[]',
                is_shared INTEGER NOT NULL DEFAULT 0,
                version INTEGER NOT NULL DEFAULT 1,
                content_hash TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'indexed',
                modified_at TEXT NOT NULL DEFAULT 'unknown',
                ingested_at TEXT NOT NULL,
                provenance_json TEXT NOT NULL DEFAULT '{}',
                superseded_by TEXT DEFAULT NULL,
                is_current INTEGER NOT NULL DEFAULT 1,
                deleted INTEGER NOT NULL DEFAULT 0,
                error TEXT NOT NULL DEFAULT '',
                size_bytes INTEGER NOT NULL DEFAULT 0,
                chunk_count INTEGER NOT NULL DEFAULT 0
            )
            """,
            "CREATE INDEX IF NOT EXISTS idx_kb_docs_kb_owner ON kb_documents(kb_id, owner_id, deleted)",
            "CREATE INDEX IF NOT EXISTS idx_kb_docs_hash ON kb_documents(kb_id, content_hash, deleted)",
            """
            CREATE TABLE IF NOT EXISTS kb_chunks (
                chunk_id TEXT PRIMARY KEY,
                doc_id TEXT NOT NULL,
                kb_id TEXT NOT NULL,
                owner_id TEXT NOT NULL,
                workspace_id TEXT NOT NULL DEFAULT 'default',
                project_id TEXT NOT NULL DEFAULT '',
                chunk_index INTEGER NOT NULL,
                section TEXT NOT NULL DEFAULT '',
                page INTEGER DEFAULT NULL,
                content TEXT NOT NULL,
                content_hash TEXT NOT NULL,
                token_estimate INTEGER NOT NULL DEFAULT 0,
                is_code INTEGER NOT NULL DEFAULT 0,
                symbol_name TEXT NOT NULL DEFAULT '',
                created_at TEXT NOT NULL
            )
            """,
            "CREATE INDEX IF NOT EXISTS idx_kb_chunks_doc ON kb_chunks(doc_id)",
            "CREATE INDEX IF NOT EXISTS idx_kb_chunks_acl ON kb_chunks(owner_id, workspace_id, project_id, kb_id)",
            """
            CREATE VIRTUAL TABLE IF NOT EXISTS kb_chunks_fts USING fts5(
                chunk_id UNINDEXED,
                doc_id UNINDEXED,
                kb_id UNINDEXED,
                owner_id UNINDEXED,
                project_id UNINDEXED,
                content,
                symbol_name,
                section,
                tokenize='unicode61 remove_diacritics 2'
            )
            """,
            """
            CREATE TABLE IF NOT EXISTS kb_embeddings (
                chunk_id TEXT PRIMARY KEY,
                model TEXT NOT NULL,
                dim INTEGER NOT NULL,
                vector_blob BLOB NOT NULL,
                updated_at TEXT NOT NULL
            )
            """,
            """
            CREATE TABLE IF NOT EXISTS kb_entities (
                entity_id TEXT PRIMARY KEY,
                kb_id TEXT NOT NULL,
                owner_id TEXT NOT NULL,
                workspace_id TEXT NOT NULL DEFAULT 'default',
                project_id TEXT NOT NULL DEFAULT '',
                name TEXT NOT NULL,
                norm_name TEXT NOT NULL,
                entity_type TEXT NOT NULL,
                description TEXT NOT NULL DEFAULT '',
                aliases_json TEXT NOT NULL DEFAULT '[]',
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                UNIQUE(kb_id, norm_name, entity_type)
            )
            """,
            """
            CREATE TABLE IF NOT EXISTS kb_relations (
                rel_id TEXT PRIMARY KEY,
                kb_id TEXT NOT NULL,
                owner_id TEXT NOT NULL,
                workspace_id TEXT NOT NULL DEFAULT 'default',
                project_id TEXT NOT NULL DEFAULT '',
                src_entity_id TEXT NOT NULL,
                rel_type TEXT NOT NULL,
                dst_entity_id TEXT NOT NULL,
                doc_id TEXT NOT NULL DEFAULT '',
                chunk_id TEXT NOT NULL DEFAULT '',
                evidence TEXT NOT NULL DEFAULT '',
                confidence REAL NOT NULL DEFAULT 0.5,
                verification_status TEXT NOT NULL DEFAULT 'pending_review',
                version INTEGER NOT NULL DEFAULT 1,
                observed_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            )
            """,
            "CREATE INDEX IF NOT EXISTS idx_kb_rel_src ON kb_relations(src_entity_id, kb_id)",
            "CREATE INDEX IF NOT EXISTS idx_kb_rel_dst ON kb_relations(dst_entity_id, kb_id)",
            "CREATE INDEX IF NOT EXISTS idx_kb_rel_doc ON kb_relations(doc_id)",
            """
            CREATE TABLE IF NOT EXISTS kb_memories (
                mem_id TEXT PRIMARY KEY,
                owner_id TEXT NOT NULL DEFAULT 'owner',
                workspace_id TEXT NOT NULL DEFAULT 'default',
                project_id TEXT NOT NULL DEFAULT '',
                tier TEXT NOT NULL DEFAULT 'semantic',
                subject_key TEXT NOT NULL DEFAULT '',
                content TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'active',
                supersedes_id TEXT DEFAULT NULL,
                confidence REAL NOT NULL DEFAULT 0.7,
                source_doc_id TEXT NOT NULL DEFAULT '',
                observed_at TEXT NOT NULL,
                expires_at REAL DEFAULT NULL,
                updated_at TEXT NOT NULL
            )
            """,
            "CREATE INDEX IF NOT EXISTS idx_kb_mem_acl ON kb_memories(owner_id, project_id, tier, status)",
            """
            CREATE TABLE IF NOT EXISTS kb_code_symbols (
                symbol_id TEXT PRIMARY KEY,
                doc_id TEXT NOT NULL,
                kb_id TEXT NOT NULL,
                project_id TEXT NOT NULL DEFAULT '',
                owner_id TEXT NOT NULL DEFAULT 'owner',
                file_rel TEXT NOT NULL,
                language TEXT NOT NULL,
                symbol_kind TEXT NOT NULL,
                name TEXT NOT NULL,
                line_start INTEGER NOT NULL DEFAULT 1,
                line_end INTEGER NOT NULL DEFAULT 1,
                signature TEXT NOT NULL DEFAULT '',
                updated_at TEXT NOT NULL
            )
            """,
            "CREATE INDEX IF NOT EXISTS idx_kb_sym_proj ON kb_code_symbols(project_id, name)",
            "CREATE INDEX IF NOT EXISTS idx_kb_sym_doc ON kb_code_symbols(doc_id)",
            """
            CREATE TABLE IF NOT EXISTS kb_contradictions (
                conflict_id TEXT PRIMARY KEY,
                kb_id TEXT NOT NULL,
                owner_id TEXT NOT NULL,
                project_id TEXT NOT NULL DEFAULT '',
                subject TEXT NOT NULL,
                doc_a_id TEXT NOT NULL DEFAULT '',
                doc_b_id TEXT NOT NULL DEFAULT '',
                snippet_a TEXT NOT NULL,
                snippet_b TEXT NOT NULL,
                kind TEXT NOT NULL DEFAULT 'assertion_mismatch',
                status TEXT NOT NULL DEFAULT 'open',
                detected_at TEXT NOT NULL
            )
            """,
            """
            CREATE TABLE IF NOT EXISTS kb_query_log (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                owner_id TEXT NOT NULL,
                kb_id TEXT NOT NULL DEFAULT '',
                mode TEXT NOT NULL,
                query_len INTEGER NOT NULL,
                hits INTEGER NOT NULL,
                latency_ms REAL NOT NULL,
                top_score REAL NOT NULL,
                graph_hops INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL
            )
            """,
            """
            CREATE TABLE IF NOT EXISTS kb_eval_runs (
                eval_id TEXT PRIMARY KEY,
                kb_id TEXT NOT NULL,
                metrics_json TEXT NOT NULL,
                created_at TEXT NOT NULL
            )
            """,
        ]
        with self._lock:
            with self.connect() as conn:
                for stmt in ddl:
                    conn.execute(stmt)
                now = utc_now_iso()
                conn.execute(
                    "INSERT OR IGNORE INTO kb_bases(kb_id, name, description, owner_id, workspace_id, project_id, is_shared, created_at, updated_at) "
                    "VALUES ('kb_default', 'Base Principal de LISETH', 'Base de conocimiento general del propietario.', 'owner', 'default', '', 0, ?, ?)",
                    (now, now),
                )
                conn.commit()

    def create_kb(
        self,
        *,
        kb_id: str,
        name: str,
        owner_id: str = "owner",
        description: str = "",
        workspace_id: str = "default",
        project_id: str = "",
        is_shared: bool = False,
        allowed_users: Optional[List[str]] = None,
    ) -> Dict[str, Any]:
        now = utc_now_iso()
        with self._lock:
            with self.connect() as conn:
                conn.execute(
                    "INSERT INTO kb_bases(kb_id, name, description, owner_id, workspace_id, project_id, is_shared, allowed_users_json, created_at, updated_at) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (
                        kb_id,
                        name.strip()[:120],
                        description[:400],
                        owner_id,
                        workspace_id,
                        project_id,
                        1 if is_shared else 0,
                        json.dumps(allowed_users or [], ensure_ascii=False),
                        now,
                        now,
                    ),
                )
                conn.commit()
        return self.get_kb(kb_id) or {}

    def get_kb(self, kb_id: str) -> Optional[Dict[str, Any]]:
        with self._lock:
            with self.connect() as conn:
                row = conn.execute("SELECT * FROM kb_bases WHERE kb_id = ?", (kb_id,)).fetchone()
        if not row:
            return None
        d = dict(row)
        d["is_shared"] = bool(d["is_shared"])
        d["allowed_users"] = json.loads(d.pop("allowed_users_json", "[]") or "[]")
        return d

    def list_kbs(self, owner_id: Optional[str] = None) -> List[Dict[str, Any]]:
        with self._lock:
            with self.connect() as conn:
                rows = conn.execute("SELECT * FROM kb_bases ORDER BY updated_at DESC").fetchall()
        out = []
        for r in rows:
            d = dict(r)
            d["is_shared"] = bool(d["is_shared"])
            d["allowed_users"] = json.loads(d.pop("allowed_users_json", "[]") or "[]")
            if owner_id is None or d["owner_id"] == owner_id or (d["is_shared"] and (not d["allowed_users"] or owner_id in d["allowed_users"])):
                out.append(d)
        return out

    def user_can_read_doc(self, doc_row: Any, user_id: str) -> bool:
        """Mandatory backend ACL gate evaluated before returning any chunk or graph edge."""
        if doc_row["deleted"]:
            return False
        if doc_row["owner_id"] == user_id or user_id == "owner":
            return True
        if doc_row["is_shared"]:
            allowed = json.loads(doc_row["allowed_users_json"] or "[]")
            return not allowed or user_id in allowed
        return False

    def log_query(
        self,
        *,
        owner_id: str,
        kb_id: str,
        mode: str,
        query_len: int,
        hits: int,
        latency_ms: float,
        top_score: float,
        graph_hops: int = 0,
    ) -> None:
        with self._lock:
            with self.connect() as conn:
                conn.execute(
                    "INSERT INTO kb_query_log(owner_id, kb_id, mode, query_len, hits, latency_ms, top_score, graph_hops, created_at) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (owner_id[:80], kb_id[:80], mode[:40], int(query_len), int(hits), round(latency_ms, 2), round(top_score, 4), int(graph_hops), utc_now_iso()),
                )
                conn.commit()
