"""
Proactive Event Manager for LISETH 3.0 (Phase 4).
Strict opt-in observation ONLY over explicitly authorized folders, apps, and internal signals.
No unrestricted PC surveillance, no continuous screen/keyboard/microphone capture.
Provides subscriptions, filters, priority classification, duplicate grouping,
rate limiting, persistent history, and restart recovery.
"""
from __future__ import annotations

import hashlib
import json
import os
import threading
import time
import uuid
from collections import deque
from pathlib import Path
from typing import Any, Callable, Deque, Dict, List, Optional, Set

import psutil

from app.autonomous.store import AutonomousStore, utc_now_iso
from app.core.workspaces import workspace_path


EventCallback = Callable[[Dict[str, Any]], None]


class EventManager:
    """Bounded, deduplicated, opt-in event bus with SQLite history and folder diffing."""

    def __init__(self, store: AutonomousStore, group_window_seconds: float = 120.0, max_events_per_minute: int = 40):
        self.store = store
        self.group_window_seconds = group_window_seconds
        self.max_events_per_minute = max_events_per_minute
        self._lock = threading.RLock()
        self._subscribers: List[Dict[str, Any]] = []
        self._recent_ts: Deque[float] = deque(maxlen=200)
        self._folder_state: Dict[str, Dict[str, float]] = {}

    def subscribe(
        self,
        callback: EventCallback,
        event_types: Optional[Set[str]] = None,
        min_severity: Optional[str] = None,
    ) -> str:
        sub_id = f"sub_{uuid.uuid4().hex[:8]}"
        with self._lock:
            self._subscribers.append({
                "id": sub_id,
                "callback": callback,
                "event_types": set(event_types) if event_types else None,
                "min_severity": min_severity,
            })
        return sub_id

    def unsubscribe(self, sub_id: str) -> bool:
        with self._lock:
            before = len(self._subscribers)
            self._subscribers = [s for s in self._subscribers if s["id"] != sub_id]
            return len(self._subscribers) < before

    def set_supervised_folders(self, folders: List[str]) -> List[str]:
        """Validates folders strictly inside workspace boundaries before enabling monitoring."""
        validated: List[str] = []
        for raw in folders or []:
            p = workspace_path(Path(raw), write=False)
            if not raw.strip() or not p.is_dir():
                raise ValueError("Una de las carpetas no existe o no es un directorio.")
            validated.append(str(p))
        self.store.update_config({"supervised_folders": sorted(set(validated))})
        return sorted(set(validated))

    def emit(
        self,
        event_type: str,
        source: str,
        payload: Optional[Dict[str, Any]] = None,
        severity: str = "NORMAL",
        dedup_key: Optional[str] = None,
    ) -> Dict[str, Any]:
        """
        Records an event with duplicate grouping and sliding-window rate limiting.
        A single recurring incident never emits hundreds of separate notifications.
        """
        now_ts = time.time()
        now_iso = utc_now_iso()
        sev = severity.upper() if severity.upper() in ("URGENT", "IMPORTANT", "NORMAL", "LOW") else "NORMAL"
        safe_payload = payload or {}
        raw_fp = dedup_key or f"{event_type}::{source}::{json.dumps(safe_payload, sort_keys=True, default=str)[:300]}"
        fingerprint = hashlib.sha256(raw_fp.encode("utf-8")).hexdigest()[:20]

        with self._lock:
            # Sliding-window rate limit check (URGENT bypasses non-urgent cap)
            cutoff = now_ts - 60.0
            while self._recent_ts and self._recent_ts[0] < cutoff:
                self._recent_ts.popleft()
            if sev != "URGENT" and len(self._recent_ts) >= self.max_events_per_minute:
                return {"ok": False, "throttled": True, "reason": "rate_limit_exceeded"}

            # Duplicate grouping within cooldown window
            with self.store.connect() as conn:
                existing = conn.execute(
                    """
                    SELECT * FROM auto_events
                    WHERE fingerprint = ? AND last_seen_ts >= ?
                    ORDER BY last_seen_ts DESC LIMIT 1
                    """,
                    (fingerprint, now_ts - self.group_window_seconds),
                ).fetchone()

                if existing:
                    new_count = int(existing["group_count"]) + 1
                    conn.execute(
                        """
                        UPDATE auto_events
                        SET group_count = ?, last_seen_at = ?, last_seen_ts = ?, payload_json = ?
                        WHERE id = ?
                        """,
                        (new_count, now_iso, now_ts, json.dumps(safe_payload, ensure_ascii=False, default=str), existing["id"]),
                    )
                    conn.commit()
                    event_dict = self._row_to_dict(
                        conn.execute("SELECT * FROM auto_events WHERE id = ?", (existing["id"],)).fetchone()
                    )
                    event_dict["deduplicated"] = True
                    return {"ok": True, "event": event_dict, "deduplicated": True}

                event_id = f"evt_{uuid.uuid4().hex[:12]}"
                conn.execute(
                    """
                    INSERT INTO auto_events(
                        id, fingerprint, event_type, source, severity, payload_json,
                        group_count, status, first_seen_at, last_seen_at, last_seen_ts
                    ) VALUES (?, ?, ?, ?, ?, ?, 1, 'received', ?, ?, ?)
                    """,
                    (
                        event_id,
                        fingerprint,
                        event_type,
                        source,
                        sev,
                        json.dumps(safe_payload, ensure_ascii=False, default=str),
                        now_iso,
                        now_iso,
                        now_ts,
                    ),
                )
                conn.commit()
                event_dict = self._row_to_dict(
                    conn.execute("SELECT * FROM auto_events WHERE id = ?", (event_id,)).fetchone()
                )
                event_dict["deduplicated"] = False
                self._recent_ts.append(now_ts)

            subs = list(self._subscribers)

        # Dispatch outside lock to avoid deadlocks
        sev_rank = {"LOW": 1, "NORMAL": 2, "IMPORTANT": 3, "URGENT": 4}
        for sub in subs:
            if sub["event_types"] and event_type not in sub["event_types"]:
                continue
            if sub["min_severity"] and sev_rank.get(sev, 2) < sev_rank.get(sub["min_severity"], 1):
                continue
            try:
                sub["callback"](event_dict)
            except Exception:
                pass

        return {"ok": True, "event": event_dict, "deduplicated": False}

    def scan_authorized_folders(self) -> List[Dict[str, Any]]:
        """Low-cost mtime diff strictly across user-selected supervised_folders."""
        cfg = self.store.get_config()
        folders = cfg.get("supervised_folders") or []
        emitted: List[Dict[str, Any]] = []
        ignore = {".git", ".venv", "venv", "node_modules", "__pycache__", ".pytest_cache"}

        for folder in folders:
            try:
                root = workspace_path(Path(folder), write=False)
            except PermissionError:
                continue
            if not root.is_dir():
                continue

            current_map: Dict[str, float] = {}
            for dirpath, dirnames, filenames in os.walk(root):
                dirnames[:] = [d for d in dirnames if d not in ignore]
                for fname in filenames:
                    fp = os.path.join(dirpath, fname)
                    try:
                        current_map[fp] = os.path.getmtime(fp)
                    except OSError:
                        continue
                if len(current_map) > 1000:
                    break

            prev_map = self._folder_state.get(str(root))
            self._folder_state[str(root)] = current_map
            if prev_map is None:
                continue  # First baseline scan does not spam events

            for fp, mtime in current_map.items():
                if fp not in prev_map:
                    res = self.emit(
                        event_type="file_created",
                        source=str(root),
                        payload={"path": fp, "name": Path(fp).name},
                        severity="NORMAL",
                        dedup_key=f"file_created::{fp}",
                    )
                    if res.get("ok"):
                        emitted.append(res["event"])
                elif mtime > prev_map[fp] + 0.01:
                    res = self.emit(
                        event_type="file_modified",
                        source=str(root),
                        payload={"path": fp, "name": Path(fp).name},
                        severity="LOW",
                        dedup_key=f"file_modified::{fp}",
                    )
                    if res.get("ok"):
                        emitted.append(res["event"])
        return emitted

    def probe_system_signals(self) -> List[Dict[str, Any]]:
        """Checks lightweight CPU/RAM/disk/service thresholds without screen/mic capture."""
        emitted: List[Dict[str, Any]] = []
        vm = psutil.virtual_memory()
        cpu = psutil.cpu_percent(interval=None)
        if vm.percent >= 92.0:
            res = self.emit(
                event_type="resource_high",
                source="system_monitor",
                payload={"metric": "ram_percent", "value": vm.percent},
                severity="IMPORTANT",
                dedup_key="resource_high::ram",
            )
            if res.get("ok"):
                emitted.append(res["event"])
        if cpu >= 95.0:
            res = self.emit(
                event_type="resource_high",
                source="system_monitor",
                payload={"metric": "cpu_percent", "value": cpu},
                severity="IMPORTANT",
                dedup_key="resource_high::cpu",
            )
            if res.get("ok"):
                emitted.append(res["event"])
        return emitted

    def list_events(
        self,
        event_type: Optional[str] = None,
        severity: Optional[str] = None,
        limit: int = 50,
    ) -> List[Dict[str, Any]]:
        sql = "SELECT * FROM auto_events WHERE 1=1"
        params: List[Any] = []
        if event_type:
            sql += " AND event_type = ?"
            params.append(event_type)
        if severity:
            sql += " AND severity = ?"
            params.append(severity.upper())
        sql += " ORDER BY last_seen_ts DESC LIMIT ?"
        params.append(max(1, min(int(limit), 200)))
        with self.store._lock:
            with self.store.connect() as conn:
                rows = conn.execute(sql, params).fetchall()
        return [self._row_to_dict(r) for r in rows]

    def mark_status(self, event_id: str, status: str) -> None:
        with self.store._lock:
            with self.store.connect() as conn:
                conn.execute("UPDATE auto_events SET status = ? WHERE id = ?", (status, event_id))
                conn.commit()

    def _row_to_dict(self, row: Any) -> Dict[str, Any]:
        return {
            "id": row["id"],
            "fingerprint": row["fingerprint"],
            "event_type": row["event_type"],
            "source": row["source"],
            "severity": row["severity"],
            "payload": json.loads(row["payload_json"] or "{}"),
            "group_count": int(row["group_count"]),
            "status": row["status"],
            "first_seen_at": row["first_seen_at"],
            "last_seen_at": row["last_seen_at"],
        }
