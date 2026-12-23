"""
Smart Tiered Memory Service for Liseth.
Separates memory into explicit scopes with SQLite persistence, selective filtering,
secret redaction, project isolation, TTL expiration, search, update, and deletion:
- conversation: recent session exchange summaries
- short_term: temporary working context with TTL expiration
- long_term: durable decisions and curated knowledge
- preference: user preferences (style, tools, schedule, formatting)
- project: project-scoped memories strictly isolated by project_id
- technical: stack, architecture, bugs solved, verified commands
- pending_task: actionable pending follow-ups
- action_history: auditable record of real executed actions
"""
from __future__ import annotations

import hashlib
import json
import logging
import re
import sqlite3
import threading
import time
import uuid
from contextlib import closing, contextmanager
from pathlib import Path
from typing import Any, Dict, Iterator, List, Optional

from app.config import settings

logger = logging.getLogger("jarvis.memory_service")

MEMORY_SCOPES = (
    "conversation",
    "short_term",
    "long_term",
    "preference",
    "project",
    "technical",
    "pending_task",
    "action_history",
)

TRIVIAL_MESSAGES = {
    "hola", "buenos dias", "buenas tardes", "buenas noches", "gracias",
    "ok", "okay", "vale", "listo", "perfecto", "si", "no", "bien", "entendido",
    "chau", "adios", "jaja", "jeje", "hmm",
}

SECRET_PATTERNS = (
    re.compile(r"\bsk-[A-Za-z0-9_-]{16,}\b"),
    re.compile(r"\bAIza[0-9A-Za-z_-]{20,}\b"),
    re.compile(r"\bgh[pousr]_[A-Za-z0-9]{20,}\b"),
    re.compile(r"\bgsk_[A-Za-z0-9]{20,}\b"),
    re.compile(r"\beyJ[A-Za-z0-9_-]{15,}\.[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\b"),
    re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"),
)


def contains_sensitive_secret(text: str) -> bool:
    """Detects credential/token shapes that must never be stored in memory text."""
    return any(pat.search(text or "") for pat in SECRET_PATTERNS)


def redact_secrets(text: str) -> str:
    """Redacts known credential/token shapes before persistence."""
    cleaned = text or ""
    for pat in SECRET_PATTERNS:
        cleaned = pat.sub("[REDACTED_SECRET]", cleaned)
    return cleaned


class SmartMemoryService:
    """Thread-safe, SQLite-persisted tiered memory manager with project isolation."""

    def __init__(self, db_path: Optional[Path] = None):
        self._lock = threading.RLock()
        self._db_path = db_path or (settings.DATA_DIR / "jarvis.db")
        self._ensure_schema()

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        self._db_path.parent.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(str(self._db_path), timeout=15.0)) as conn, conn:
            conn.row_factory = sqlite3.Row
            yield conn

    def _ensure_schema(self) -> None:
        with self._lock:
            with self._connect() as conn:
                conn.execute(
                    """
                    CREATE TABLE IF NOT EXISTS smart_memories (
                        id TEXT PRIMARY KEY,
                        scope TEXT NOT NULL,
                        project_id TEXT DEFAULT '',
                        content TEXT NOT NULL,
                        content_hash TEXT NOT NULL,
                        tags_json TEXT DEFAULT '[]',
                        metadata_json TEXT DEFAULT '{}',
                        importance REAL DEFAULT 0.5,
                        created_at REAL NOT NULL,
                        updated_at REAL NOT NULL,
                        expires_at REAL DEFAULT NULL
                    )
                    """
                )
                conn.execute(
                    "CREATE INDEX IF NOT EXISTS idx_smart_memories_scope_proj ON smart_memories(scope, project_id)"
                )
                conn.execute(
                    "CREATE INDEX IF NOT EXISTS idx_smart_memories_hash ON smart_memories(content_hash)"
                )
                conn.commit()

    def should_remember(self, content: str, scope: str = "long_term", force: bool = False) -> bool:
        """Filters out trivial filler chatter unless force=True or explicit structured item."""
        text = (content or "").strip()
        if not text:
            return False
        if contains_sensitive_secret(text):
            logger.warning("[MEMORY] Intento de guardar posible secreto bloqueado/redactado.")
            if not force:
                return False
        if force or scope in ("preference", "project", "technical", "pending_task", "action_history"):
            return len(text) >= 3
        normalized = re.sub(r"[^\w\sáéíóúñ]", "", text.lower()).strip()
        if normalized in TRIVIAL_MESSAGES or len(normalized) < 8:
            return False
        return True

    def remember(
        self,
        content: str,
        scope: str = "long_term",
        project_id: Optional[str] = None,
        tags: Optional[List[str]] = None,
        importance: float = 0.5,
        ttl_seconds: Optional[int] = None,
        metadata: Optional[Dict[str, Any]] = None,
        force: bool = False,
    ) -> Dict[str, Any]:
        """Stores or refreshes a scoped memory record after validation and secret sanitization."""
        if scope not in MEMORY_SCOPES:
            raise ValueError(f"Scope inválido '{scope}'. Válidos: {', '.join(MEMORY_SCOPES)}")

        if not self.should_remember(content, scope=scope, force=force):
            return {"ok": False, "stored": False, "reason": "filtered_trivial_or_secret"}

        safe_content = redact_secrets(content.strip())
        proj = (project_id or "").strip()
        if scope == "project" and not proj:
            proj = "default"
        now = time.time()

        # Default 24h TTL for short_term if omitted
        if ttl_seconds is None and scope == "short_term":
            ttl_seconds = 86400
        expires_at = (now + int(ttl_seconds)) if ttl_seconds and ttl_seconds > 0 else None

        norm_key = f"{scope}::{proj}::{re.sub(r'\\s+', ' ', safe_content.lower())}"
        content_hash = hashlib.sha256(norm_key.encode("utf-8")).hexdigest()[:24]
        clamped_imp = max(0.0, min(1.0, float(importance)))

        with self._lock:
            with self._connect() as conn:
                self._purge_expired_locked(conn, now)
                existing = conn.execute(
                    "SELECT id, importance FROM smart_memories WHERE content_hash = ? LIMIT 1",
                    (content_hash,),
                ).fetchone()

                if existing:
                    new_imp = max(float(existing["importance"]), clamped_imp)
                    conn.execute(
                        """
                        UPDATE smart_memories
                        SET updated_at = ?, expires_at = ?, importance = ?, tags_json = ?, metadata_json = ?
                        WHERE id = ?
                        """,
                        (
                            now,
                            expires_at,
                            new_imp,
                            json.dumps(tags or [], ensure_ascii=False),
                            json.dumps(metadata or {}, ensure_ascii=False),
                            existing["id"],
                        ),
                    )
                    conn.commit()
                    row = conn.execute("SELECT * FROM smart_memories WHERE id = ?", (existing["id"],)).fetchone()
                    return {"ok": True, "stored": True, "deduplicated": True, "memory": self._row_to_dict(row)}

                mem_id = f"mem_{uuid.uuid4().hex[:12]}"
                conn.execute(
                    """
                    INSERT INTO smart_memories
                    (id, scope, project_id, content, content_hash, tags_json, metadata_json, importance, created_at, updated_at, expires_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        mem_id,
                        scope,
                        proj,
                        safe_content,
                        content_hash,
                        json.dumps(tags or [], ensure_ascii=False),
                        json.dumps(metadata or {}, ensure_ascii=False),
                        clamped_imp,
                        now,
                        now,
                        expires_at,
                    ),
                )
                conn.commit()
                row = conn.execute("SELECT * FROM smart_memories WHERE id = ?", (mem_id,)).fetchone()
                return {"ok": True, "stored": True, "deduplicated": False, "memory": self._row_to_dict(row)}

    def search(
        self,
        query: str = "",
        scope: Optional[str] = None,
        project_id: Optional[str] = None,
        include_global: bool = True,
        limit: int = 20,
    ) -> List[Dict[str, Any]]:
        """
        Searches memories while strictly isolating projects:
        - When project_id is provided, excludes rows belonging to any OTHER project_id.
        - When project_id is None, excludes rows tagged with a specific project_id unless scope=='project'.
        """
        if scope and scope not in MEMORY_SCOPES:
            raise ValueError(f"Scope inválido '{scope}'.")

        now = time.time()
        terms = [t.lower() for t in re.findall(r"[A-Za-zÁÉÍÓÚáéíóúñÑ0-9_]{2,}", query or "")]
        safe_limit = max(1, min(int(limit), 200))

        sql = "SELECT * FROM smart_memories WHERE (expires_at IS NULL OR expires_at > ?)"
        params: List[Any] = [now]

        if scope:
            sql += " AND scope = ?"
            params.append(scope)

        if project_id is not None:
            clean_proj = project_id.strip()
            if include_global:
                sql += " AND (project_id = ? OR project_id = '')"
                params.append(clean_proj)
            else:
                sql += " AND project_id = ?"
                params.append(clean_proj)
        elif scope != "project":
            sql += " AND project_id = ''"

        sql += " ORDER BY importance DESC, updated_at DESC LIMIT ?"
        params.append(250 if terms else safe_limit)

        with self._lock:
            with self._connect() as conn:
                self._purge_expired_locked(conn, now)
                rows = [self._row_to_dict(r) for r in conn.execute(sql, params).fetchall()]

        if not terms:
            return rows[:safe_limit]

        scored: List[tuple[float, Dict[str, Any]]] = []
        for item in rows:
            hay = (item["content"] + " " + " ".join(item.get("tags", []))).lower()
            hits = sum(1 for t in terms if t in hay)
            if hits > 0:
                score = hits + (item["importance"] * 0.5)
                scored.append((score, item))

        scored.sort(key=lambda pair: (pair[0], pair[1]["updated_at"]), reverse=True)
        return [item for _, item in scored[:safe_limit]]

    def build_prompt_context(
        self,
        query: str = "",
        project_id: Optional[str] = None,
        max_chars: int = 1200,
    ) -> str:
        """Builds a compact, token-efficient memory snippet strictly scoped to active context."""
        prefs = self.search(scope="preference", project_id=project_id, include_global=True, limit=5)
        relevant = self.search(query=query, project_id=project_id, include_global=True, limit=8)

        seen_ids = set()
        selected: List[Dict[str, Any]] = []
        for item in prefs + relevant:
            if item["id"] not in seen_ids:
                seen_ids.add(item["id"])
                selected.append(item)

        if not selected:
            return ""

        lines: List[str] = ["--- MEMORIA RELEVANTE ---"]
        total_len = len(lines[0]) + 1
        for item in selected:
            proj_tag = f" [proyecto:{item['project_id']}]" if item["project_id"] else ""
            entry = f"- ({item['scope']}{proj_tag}) {item['content']}"
            if total_len + len(entry) + 1 > max_chars:
                break
            lines.append(entry)
            total_len += len(entry) + 1
        return "\n".join(lines) if len(lines) > 1 else ""

    def update_memory(
        self,
        memory_id: str,
        content: Optional[str] = None,
        importance: Optional[float] = None,
        tags: Optional[List[str]] = None,
    ) -> Optional[Dict[str, Any]]:
        with self._lock:
            with self._connect() as conn:
                existing = conn.execute("SELECT * FROM smart_memories WHERE id = ?", (memory_id,)).fetchone()
                if not existing:
                    return None
                new_content = redact_secrets(content.strip()) if content is not None else existing["content"]
                new_imp = max(0.0, min(1.0, float(importance))) if importance is not None else existing["importance"]
                new_tags = json.dumps(tags, ensure_ascii=False) if tags is not None else existing["tags_json"]
                proj = existing["project_id"] or ""
                norm_key = f"{existing['scope']}::{proj}::{re.sub(r'\\s+', ' ', new_content.lower())}"
                new_hash = hashlib.sha256(norm_key.encode("utf-8")).hexdigest()[:24]
                now = time.time()
                conn.execute(
                    """
                    UPDATE smart_memories
                    SET content = ?, content_hash = ?, importance = ?, tags_json = ?, updated_at = ?
                    WHERE id = ?
                    """,
                    (new_content, new_hash, new_imp, new_tags, now, memory_id),
                )
                conn.commit()
                updated = conn.execute("SELECT * FROM smart_memories WHERE id = ?", (memory_id,)).fetchone()
                return self._row_to_dict(updated)

    def delete_memory(self, memory_id: str) -> bool:
        with self._lock:
            with self._connect() as conn:
                cur = conn.execute("DELETE FROM smart_memories WHERE id = ?", (memory_id,))
                conn.commit()
                return cur.rowcount > 0

    def purge_expired(self) -> int:
        with self._lock:
            with self._connect() as conn:
                deleted = self._purge_expired_locked(conn, time.time())
                conn.commit()
                return deleted

    def get_stats(self) -> Dict[str, Any]:
        now = time.time()
        with self._lock:
            with self._connect() as conn:
                self._purge_expired_locked(conn, now)
                rows = conn.execute(
                    "SELECT scope, COUNT(*) AS cnt FROM smart_memories GROUP BY scope"
                ).fetchall()
                by_scope = {r["scope"]: int(r["cnt"]) for r in rows}
                total = sum(by_scope.values())
                return {"total": total, "by_scope": by_scope}

    def _purge_expired_locked(self, conn: sqlite3.Connection, now: float) -> int:
        cur = conn.execute(
            "DELETE FROM smart_memories WHERE expires_at IS NOT NULL AND expires_at <= ?",
            (now,),
        )
        return int(cur.rowcount or 0)

    def _row_to_dict(self, row: sqlite3.Row) -> Dict[str, Any]:
        return {
            "id": row["id"],
            "scope": row["scope"],
            "project_id": row["project_id"],
            "content": row["content"],
            "tags": json.loads(row["tags_json"] or "[]"),
            "metadata": json.loads(row["metadata_json"] or "{}"),
            "importance": float(row["importance"]),
            "created_at": float(row["created_at"]),
            "updated_at": float(row["updated_at"]),
            "expires_at": float(row["expires_at"]) if row["expires_at"] is not None else None,
        }


memory_service = SmartMemoryService()
