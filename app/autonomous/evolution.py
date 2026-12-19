"""
LISETH 3.0 Evolutionary Subsystems:
- EvolutionaryMemory (Phase 7): Wraps SmartMemoryService + SQLite experiences (verified facts vs hypotheses)
- SelfDiagnostics (Phase 8): 5-severity incidents, safe remediation, gated self-modification workflow
- SkillsManager (Phase 9): Controlled discovery, static risk/license audit, registration & disabling
- WorkCompanion (Phase 10): Opt-in project tracking, structure docs, diffs & progress reports
- NotificationManager (Phase 11): Proactive alerts with categories, grouping, quiet hours & rate limits
"""
from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import shutil
import subprocess
import sys
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

import psutil

from app.autonomous.security import sanitize_untrusted_content
from app.autonomous.store import AutonomousStore, utc_now_iso
from app.config import BASE_DIR
from app.core.workspaces import workspace_path
from app.services.code_analyzer import code_analyzer
from app.services.diagnostics_service import diagnostics_service
from app.services.memory_service import SmartMemoryService, memory_service

logger = logging.getLogger("jarvis.autonomous.evolution")

# Map Phase 7 evolutionary memory types onto SmartMemoryService scopes
EVOLUTIONARY_MEMORY_MAP = {
    "conversacional": "conversation",
    "personal": "long_term",
    "proyectos": "project",
    "operativa": "pending_task",
    "preferencias": "preference",
    "tecnica": "technical",
    "técnica": "technical",
}

INCIDENT_SEVERITIES = ("CRITICAL", "HIGH", "MEDIUM", "LOW", "INFORMATIONAL")
NOTIFICATION_CATEGORIES = ("URGENT", "IMPORTANT", "NORMAL", "SUGGESTION")


class EvolutionaryMemory:
    """
    Organized persistent memory separating verified facts from unverified hypotheses.
    Unverified model output NEVER automatically becomes permanent knowledge.
    """

    def __init__(self, store: AutonomousStore, mem_svc: Optional[SmartMemoryService] = None):
        self.store = store
        self.mem = mem_svc or memory_service

    def record_knowledge(
        self,
        content: str,
        category: str = "tecnica",
        *,
        project_id: Optional[str] = None,
        verified: bool = True,
        importance: float = 0.6,
        tags: Optional[List[str]] = None,
    ) -> Dict[str, Any]:
        safe = sanitize_untrusted_content(content)
        if not verified:
            # Store unverified hypothesis only in short_term TTL buffer, never permanent memory
            return self.mem.remember(
                content=f"[HIPOTESIS_NO_VERIFICADA] {safe['text']}",
                scope="short_term",
                project_id=project_id,
                tags=(tags or []) + ["hypothesis"],
                importance=min(0.3, importance),
                ttl_seconds=86400,
                force=True,
            )
        scope = EVOLUTIONARY_MEMORY_MAP.get(category.lower(), "long_term")
        return self.mem.remember(
            content=safe["text"],
            scope=scope,
            project_id=project_id,
            tags=(tags or []) + [category.lower(), "verified"],
            importance=importance,
            force=True,
        )

    def retrieve_context(
        self,
        query: str,
        *,
        project_id: Optional[str] = None,
        limit: int = 8,
    ) -> Dict[str, Any]:
        memories = self.mem.search(query=query, project_id=project_id, include_global=True, limit=limit)
        experiences = self.list_experiences(query=query, project_id=project_id, verified_only=True, limit=5)
        return {
            "memories": memories,
            "experiences": experiences,
            "project_id": project_id or "",
        }

    def record_experience(
        self,
        *,
        objective: str,
        procedure: str,
        outcome: str,
        tools_used: Optional[List[str]] = None,
        errors: str = "",
        solution_applied: str = "",
        tests_result: str = "",
        recommendations: str = "",
        verified: bool = False,
        kind: str = "fact",
        task_id: str = "",
        goal_id: str = "",
        project_id: str = "",
    ) -> Dict[str, Any]:
        """Records structured task execution experience distinguishing facts from hypotheses."""
        if kind not in ("fact", "hypothesis"):
            kind = "fact" if verified else "hypothesis"
        if not verified and kind == "fact":
            kind = "hypothesis"

        exp_id = f"exp_{uuid.uuid4().hex[:10]}"
        now = utc_now_iso()
        with self.store._lock:
            with self.store.connect() as conn:
                conn.execute(
                    """
                    INSERT INTO auto_experiences(
                        id, task_id, goal_id, project_id, objective, procedure, tools_used_json,
                        outcome, errors, solution_applied, tests_result, recommendations,
                        verified, kind, created_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        exp_id,
                        task_id,
                        goal_id,
                        project_id,
                        objective[:500],
                        procedure[:2000],
                        json.dumps(tools_used or [], ensure_ascii=False),
                        outcome[:2000],
                        errors[:1000],
                        solution_applied[:1000],
                        tests_result[:1000],
                        recommendations[:1000],
                        1 if verified else 0,
                        kind,
                        now,
                    ),
                )
                conn.commit()
        return self.get_experience(exp_id)  # type: ignore[return-value]

    def get_experience(self, exp_id: str) -> Optional[Dict[str, Any]]:
        with self.store._lock:
            with self.store.connect() as conn:
                row = conn.execute("SELECT * FROM auto_experiences WHERE id = ?", (exp_id,)).fetchone()
        return self._exp_to_dict(row) if row else None

    def list_experiences(
        self,
        query: str = "",
        project_id: Optional[str] = None,
        verified_only: bool = False,
        limit: int = 30,
    ) -> List[Dict[str, Any]]:
        sql = "SELECT * FROM auto_experiences WHERE 1=1"
        params: List[Any] = []
        if project_id is not None:
            sql += " AND (project_id = ? OR project_id = '')"
            params.append(project_id)
        if verified_only:
            sql += " AND verified = 1 AND kind = 'fact'"
        sql += " ORDER BY created_at DESC LIMIT ?"
        params.append(max(1, min(int(limit), 200)))
        with self.store._lock:
            with self.store.connect() as conn:
                rows = conn.execute(sql, params).fetchall()
        items = [self._exp_to_dict(r) for r in rows]
        if query:
            terms = [t.lower() for t in re.findall(r"[A-Za-zÁÉÍÓÚáéíóúñÑ0-9_]{2,}", query)]
            if terms:
                items = [
                    it for it in items
                    if any(t in (it["objective"] + " " + it["outcome"] + " " + it["recommendations"]).lower() for t in terms)
                ]
        return items

    def delete_memory(self, memory_id: str) -> bool:
        return self.mem.delete_memory(memory_id)

    def _exp_to_dict(self, row: Any) -> Dict[str, Any]:
        return {
            "id": row["id"],
            "task_id": row["task_id"],
            "goal_id": row["goal_id"],
            "project_id": row["project_id"],
            "objective": row["objective"],
            "procedure": row["procedure"],
            "tools_used": json.loads(row["tools_used_json"] or "[]"),
            "outcome": row["outcome"],
            "errors": row["errors"],
            "solution_applied": row["solution_applied"],
            "tests_result": row["tests_result"],
            "recommendations": row["recommendations"],
            "verified": bool(row["verified"]),
            "kind": row["kind"],
            "created_at": row["created_at"],
        }


class SelfDiagnostics:
    """Monitors health across 5 severity levels and performs strictly safe self-healing."""

    def __init__(self, store: AutonomousStore):
        self.store = store

    def run_check(self, storage_ready: bool = True) -> Dict[str, Any]:
        subsystems = diagnostics_service.collect_subsystem_health(storage_ready=storage_ready)
        recent_errors = diagnostics_service.get_recent_errors(limit=20)
        incidents_created: List[Dict[str, Any]] = []

        if not subsystems["memory"]["sqlite_ready"]:
            incidents_created.append(
                self.record_incident(
                    severity="CRITICAL",
                    component="sqlite",
                    description="Almacenamiento SQLite no disponible.",
                    evidence="storage_ready=False",
                    probable_cause="Permisos insuficientes o disco lleno.",
                    consequence="Sin persistencia de memoria, tareas ni objetivos.",
                    suggested_fix="Comprobar permisos en data/ y espacio en disco.",
                )
            )

        ram_pct = float(subsystems["general"]["system_ram_pct"])
        if ram_pct >= 92.0:
            incidents_created.append(
                self.record_incident(
                    severity="HIGH",
                    component="system_ram",
                    description=f"Uso de memoria RAM del sistema elevado ({ram_pct}%).",
                    evidence=f"process_rss={subsystems['general']['rss_mib']} MiB",
                    probable_cause="Carga simultánea de modelos o aplicaciones externas.",
                    consequence="Riesgo de lentitud o fallos por presión de memoria.",
                    suggested_fix="Activar modo ahorro de recursos y purgar cachés.",
                )
            )

        if subsystems["voice"]["last_error"]:
            incidents_created.append(
                self.record_incident(
                    severity="MEDIUM",
                    component="voice_pipeline",
                    description="Error reciente en el subsistema de voz.",
                    evidence=str(subsystems["voice"]["last_error"]),
                    probable_cause="Fallo temporal de dispositivo o proveedor remoto.",
                    consequence="Audio degradado; chat en texto operativo.",
                    suggested_fix="Usar voz local Windows SAPI o revisar dispositivos.",
                )
            )

        if subsystems["models"]["cooldowns"]:
            incidents_created.append(
                self.record_incident(
                    severity="LOW",
                    component="llm_providers",
                    description=f"Proveedores en cooldown: {', '.join(subsystems['models']['cooldowns'])}",
                    evidence=str(subsystems["models"]["cooldowns"]),
                    probable_cause="Cuota, red o clave no válida.",
                    consequence="Conmutación automática a respaldo local/alterno.",
                    suggested_fix="Verificar claves y conectividad de los proveedores afectados.",
                )
            )

        if recent_errors:
            incidents_created.append(
                self.record_incident(
                    severity="INFORMATIONAL",
                    component="runtime_logs",
                    description=f"{len(recent_errors)} error(es) reciente(s) en el buffer redactado.",
                    evidence=recent_errors[0]["message"][:200],
                    probable_cause=recent_errors[0]["module"],
                    consequence="Impacto local dependiendo del módulo.",
                    suggested_fix="Revisar detalle en Monitor 24/7.",
                )
            )

        return {
            "ok": True,
            "checked_at": utc_now_iso(),
            "subsystems": subsystems,
            "incidents_recorded": len(incidents_created),
            "open_incidents": self.list_incidents(status="open", limit=30),
        }

    def record_incident(
        self,
        *,
        severity: str,
        component: str,
        description: str,
        evidence: str = "",
        probable_cause: str = "",
        consequence: str = "",
        suggested_fix: str = "",
        auto_healed: bool = False,
    ) -> Dict[str, Any]:
        sev = severity.upper() if severity.upper() in INCIDENT_SEVERITIES else "MEDIUM"
        inc_id = f"inc_{uuid.uuid4().hex[:10]}"
        now = utc_now_iso()
        with self.store._lock:
            with self.store.connect() as conn:
                existing = conn.execute(
                    "SELECT id FROM auto_incidents WHERE component = ? AND description = ? AND status = 'open' LIMIT 1",
                    (component, description[:300]),
                ).fetchone()
                if existing:
                    row = conn.execute("SELECT * FROM auto_incidents WHERE id = ?", (existing["id"],)).fetchone()
                    return self._row_to_dict(row)
                conn.execute(
                    """
                    INSERT INTO auto_incidents(
                        id, severity, component, description, evidence, probable_cause,
                        consequence, suggested_fix, status, auto_healed, created_at, resolved_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        inc_id,
                        sev,
                        component,
                        description[:300],
                        evidence[:500],
                        probable_cause[:300],
                        consequence[:300],
                        suggested_fix[:300],
                        "resolved" if auto_healed else "open",
                        1 if auto_healed else 0,
                        now,
                        now if auto_healed else None,
                    ),
                )
                conn.commit()
                row = conn.execute("SELECT * FROM auto_incidents WHERE id = ?", (inc_id,)).fetchone()
        return self._row_to_dict(row)

    def resolve_incident(self, incident_id: str, auto_healed: bool = False) -> Optional[Dict[str, Any]]:
        now = utc_now_iso()
        with self.store._lock:
            with self.store.connect() as conn:
                conn.execute(
                    "UPDATE auto_incidents SET status = 'resolved', auto_healed = ?, resolved_at = ? WHERE id = ?",
                    (1 if auto_healed else 0, now, incident_id),
                )
                conn.commit()
                row = conn.execute("SELECT * FROM auto_incidents WHERE id = ?", (incident_id,)).fetchone()
        return self._row_to_dict(row) if row else None

    def list_incidents(self, status: Optional[str] = None, limit: int = 50) -> List[Dict[str, Any]]:
        sql = "SELECT * FROM auto_incidents WHERE 1=1"
        params: List[Any] = []
        if status:
            sql += " AND status = ?"
            params.append(status)
        sql += " ORDER BY created_at DESC LIMIT ?"
        params.append(max(1, min(int(limit), 200)))
        with self.store._lock:
            with self.store.connect() as conn:
                rows = conn.execute(sql, params).fetchall()
        return [self._row_to_dict(r) for r in rows]

    def run_safe_self_heal(self) -> Dict[str, Any]:
        """Executes strictly non-destructive recovery actions (never modifies live source code)."""
        wd = diagnostics_service.run_watchdog_check()
        return {
            "ok": True,
            "actions_taken": wd.get("actions_taken", []),
            "checked_at": wd.get("checked_at"),
            "core_code_modified": False,
        }

    def prepare_isolated_change(
        self,
        source_file: str,
        target: str,
        replacement: str,
        sandbox_dir: Path,
    ) -> Dict[str, Any]:
        """
        Gated self-modification workflow: copies file into an isolated working directory,
        applies the surgical change, verifies syntax, produces a diff summary, and requires
        explicit user authorization before merging into production.
        """
        src = workspace_path(Path(source_file), write=False)
        if not src.exists() or not src.is_file():
            raise FileNotFoundError(f"Archivo fuente no encontrado: {source_file}")
        original = src.read_text(encoding="utf-8")
        if original.count(target) != 1:
            return {"ok": False, "error": "El bloque 'target' debe coincidir exactamente una vez."}

        sandbox_dir.mkdir(parents=True, exist_ok=True)
        copy_path = sandbox_dir / src.name
        updated = original.replace(target, replacement, 1)
        copy_path.write_text(updated, encoding="utf-8")

        import difflib
        diff_lines = list(
            difflib.unified_diff(
                original.splitlines(),
                updated.splitlines(),
                fromfile=f"a/{src.name}",
                tofile=f"b/{src.name}",
                lineterm="",
            )
        )
        syntax = code_analyzer.check_syntax(str(copy_path))
        return {
            "ok": syntax["ok"],
            "isolated_copy": str(copy_path),
            "syntax": syntax,
            "diff": "\n".join(diff_lines[:120]),
            "requires_owner_approval": True,
            "production_modified": False,
        }

    def _row_to_dict(self, row: Any) -> Dict[str, Any]:
        return {
            "id": row["id"],
            "severity": row["severity"],
            "component": row["component"],
            "description": row["description"],
            "evidence": row["evidence"],
            "probable_cause": row["probable_cause"],
            "consequence": row["consequence"],
            "suggested_fix": row["suggested_fix"],
            "status": row["status"],
            "auto_healed": bool(row["auto_healed"]),
            "created_at": row["created_at"],
            "resolved_at": row["resolved_at"],
        }


class SkillsManager:
    """Controlled dynamic skills registry: inspects, risk-scores, registers, and disables skills."""

    _RISKY_MARKERS = ("eval(", "exec(", "shell=True", "os.system(", "curl | sh", "Invoke-Expression")

    def __init__(self, store: AutonomousStore):
        self.store = store

    def discover_local_skills(self) -> List[Dict[str, Any]]:
        """Scans existing `skills/` and `.agents/skills/` directories without executing untrusted code."""
        discovered: List[Dict[str, Any]] = []
        roots = [BASE_DIR / "skills", BASE_DIR / ".agents" / "skills"]
        for root in roots:
            if not root.exists():
                continue
            for entry in sorted(root.iterdir()):
                if not entry.is_dir():
                    continue
                skill_md = entry / "SKILL.md"
                desc = f"Skill local detectada en {root.name}/{entry.name}"
                risk = "low"
                if skill_md.exists():
                    txt = skill_md.read_text(encoding="utf-8", errors="ignore")
                    san = sanitize_untrusted_content(txt)
                    lines = [ln.strip() for ln in san["text"].splitlines() if ln.strip() and not ln.startswith("---")]
                    if lines:
                        desc = lines[0][:240]
                    if san["injection_detected"] or any(m in txt for m in self._RISKY_MARKERS):
                        risk = "medium"
                sid = f"skill_{re.sub(r'[^a-z0-9_]', '_', entry.name.lower())}"
                rec = self.register_skill(
                    skill_id=sid,
                    name=entry.name,
                    description=desc,
                    origin=f"local:{root.name}",
                    license_name="local/verificar_ficha",
                    permissions=["READ"],
                    risk_level=risk,
                    tests_status="static_checked",
                    status="active" if risk == "low" else "review_required",
                )
                discovered.append(rec)
        return discovered

    def register_skill(
        self,
        *,
        skill_id: str,
        name: str,
        description: str,
        version: str = "1.0.0",
        origin: str = "local",
        license_name: str = "unknown",
        dependencies: Optional[List[str]] = None,
        permissions: Optional[List[str]] = None,
        tools: Optional[List[str]] = None,
        compatibility: str = "windows/python",
        tests_status: str = "untested",
        risk_level: str = "low",
        status: str = "proposed",
    ) -> Dict[str, Any]:
        # Never auto-activate unverified external/internet skills
        safe_status = status
        if origin.startswith("http") and tests_status != "passed":
            safe_status = "review_required"
        now = utc_now_iso()
        with self.store._lock:
            with self.store.connect() as conn:
                conn.execute(
                    """
                    INSERT INTO auto_skills(
                        id, name, description, version, origin, license, dependencies_json,
                        permissions_json, tools_json, compatibility, tests_status, risk_level,
                        status, activity_count, last_used_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0, NULL, ?)
                    ON CONFLICT(id) DO UPDATE SET
                        description=excluded.description,
                        version=excluded.version,
                        license=excluded.license,
                        risk_level=excluded.risk_level,
                        tests_status=excluded.tests_status,
                        updated_at=excluded.updated_at
                    """,
                    (
                        skill_id,
                        name,
                        description[:500],
                        version,
                        origin,
                        license_name,
                        json.dumps(dependencies or [], ensure_ascii=False),
                        json.dumps(permissions or ["READ"], ensure_ascii=False),
                        json.dumps(tools or [], ensure_ascii=False),
                        compatibility,
                        tests_status,
                        risk_level,
                        safe_status,
                        now,
                    ),
                )
                conn.commit()
                row = conn.execute("SELECT * FROM auto_skills WHERE id = ?", (skill_id,)).fetchone()
        return self._row_to_dict(row)

    def set_skill_status(self, skill_id: str, status: str) -> Optional[Dict[str, Any]]:
        if status not in ("active", "disabled", "proposed", "review_required"):
            raise ValueError("Estado de skill inválido.")
        with self.store._lock:
            with self.store.connect() as conn:
                conn.execute(
                    "UPDATE auto_skills SET status = ?, updated_at = ? WHERE id = ?",
                    (status, utc_now_iso(), skill_id),
                )
                conn.commit()
                row = conn.execute("SELECT * FROM auto_skills WHERE id = ?", (skill_id,)).fetchone()
        return self._row_to_dict(row) if row else None

    def list_skills(self, status: Optional[str] = None) -> List[Dict[str, Any]]:
        sql = "SELECT * FROM auto_skills WHERE 1=1"
        params: List[Any] = []
        if status:
            sql += " AND status = ?"
            params.append(status)
        sql += " ORDER BY name ASC"
        with self.store._lock:
            with self.store.connect() as conn:
                rows = conn.execute(sql, params).fetchall()
        return [self._row_to_dict(r) for r in rows]

    def _row_to_dict(self, row: Any) -> Dict[str, Any]:
        return {
            "id": row["id"],
            "name": row["name"],
            "description": row["description"],
            "version": row["version"],
            "origin": row["origin"],
            "license": row["license"],
            "dependencies": json.loads(row["dependencies_json"] or "[]"),
            "permissions": json.loads(row["permissions_json"] or "[]"),
            "tools": json.loads(row["tools_json"] or "[]"),
            "compatibility": row["compatibility"],
            "tests_status": row["tests_status"],
            "risk_level": row["risk_level"],
            "status": row["status"],
            "activity_count": int(row["activity_count"]),
            "last_used_at": row["last_used_at"],
            "updated_at": row["updated_at"],
        }


class WorkCompanion:
    """Opt-in project context supervisor (Phase 10)."""

    def __init__(self, store: AutonomousStore):
        self.store = store

    def register_project(self, name: str, path: str, enabled: bool = True, notes: str = "") -> Dict[str, Any]:
        resolved = workspace_path(Path(path), write=False)
        if not resolved.exists() or not resolved.is_dir():
            raise ValueError(f"Carpeta de proyecto inválida: {path}")
        pid = f"proj_{hashlib.sha256(str(resolved).lower().encode('utf-8')).hexdigest()[:10]}"
        now = utc_now_iso()
        with self.store._lock:
            with self.store.connect() as conn:
                conn.execute(
                    """
                    INSERT INTO auto_projects(
                        id, name, path, enabled, structure_summary_json, file_snapshot_json,
                        last_scan_at, notes, created_at, updated_at
                    ) VALUES (?, ?, ?, ?, '{}', '{}', NULL, ?, ?, ?)
                    ON CONFLICT(id) DO UPDATE SET name=excluded.name, enabled=excluded.enabled,
                        notes=excluded.notes, updated_at=excluded.updated_at
                    """,
                    (pid, name.strip()[:120], str(resolved), 1 if enabled else 0, notes[:1000], now, now),
                )
                conn.commit()
                row = conn.execute("SELECT * FROM auto_projects WHERE id = ?", (pid,)).fetchone()
        return self._row_to_dict(row)

    def set_enabled(self, project_id: str, enabled: bool) -> Optional[Dict[str, Any]]:
        with self.store._lock:
            with self.store.connect() as conn:
                conn.execute(
                    "UPDATE auto_projects SET enabled = ?, updated_at = ? WHERE id = ?",
                    (1 if enabled else 0, utc_now_iso(), project_id),
                )
                conn.commit()
                row = conn.execute("SELECT * FROM auto_projects WHERE id = ?", (project_id,)).fetchone()
        return self._row_to_dict(row) if row else None

    def scan_project(self, project_id: str) -> Dict[str, Any]:
        proj = self.get_project(project_id)
        if not proj:
            raise ValueError(f"Proyecto no encontrado: {project_id}")
        if not proj["enabled"]:
            return {"ok": True, "skipped": True, "reason": "Supervisión pausada para este proyecto."}

        arch = code_analyzer.inspect_architecture(proj["path"], max_files=300)
        root = Path(proj["path"])
        ignore = {".git", ".venv", "venv", "node_modules", "__pycache__", ".pytest_cache"}
        current_snap: Dict[str, float] = {}
        for dirpath, dirnames, filenames in os.walk(root):
            dirnames[:] = [d for d in dirnames if d not in ignore]
            for fn in filenames:
                fp = os.path.join(dirpath, fn)
                try:
                    current_snap[os.path.relpath(fp, root)] = os.path.getmtime(fp)
                except OSError:
                    continue
                if len(current_snap) >= 400:
                    break

        prev = proj["file_snapshot"]
        added = sorted(set(current_snap) - set(prev)) if prev else []
        modified = sorted(k for k in set(current_snap) & set(prev) if current_snap[k] > prev[k] + 0.01) if prev else []
        removed = sorted(set(prev) - set(current_snap)) if prev else []

        now = utc_now_iso()
        summary = {
            "total_source_files": arch["total_source_files"],
            "languages": arch["languages"],
            "syntax_errors": arch["syntax_errors"],
            "added_files": added[:25],
            "modified_files": modified[:25],
            "removed_files": removed[:25],
        }
        with self.store._lock:
            with self.store.connect() as conn:
                conn.execute(
                    """
                    UPDATE auto_projects
                    SET structure_summary_json = ?, file_snapshot_json = ?, last_scan_at = ?, updated_at = ?
                    WHERE id = ?
                    """,
                    (
                        json.dumps(summary, ensure_ascii=False),
                        json.dumps(current_snap, ensure_ascii=False),
                        now,
                        now,
                        project_id,
                    ),
                )
                conn.commit()
        return {"ok": True, "project_id": project_id, "summary": summary, "scanned_at": now}

    def get_project(self, project_id: str) -> Optional[Dict[str, Any]]:
        with self.store._lock:
            with self.store.connect() as conn:
                row = conn.execute("SELECT * FROM auto_projects WHERE id = ?", (project_id,)).fetchone()
        return self._row_to_dict(row) if row else None

    def list_projects(self) -> List[Dict[str, Any]]:
        with self.store._lock:
            with self.store.connect() as conn:
                rows = conn.execute("SELECT * FROM auto_projects ORDER BY name ASC").fetchall()
        return [self._row_to_dict(r) for r in rows]

    def _row_to_dict(self, row: Any) -> Dict[str, Any]:
        return {
            "id": row["id"],
            "name": row["name"],
            "path": row["path"],
            "enabled": bool(row["enabled"]),
            "structure_summary": json.loads(row["structure_summary_json"] or "{}"),
            "file_snapshot": json.loads(row["file_snapshot_json"] or "{}"),
            "last_scan_at": row["last_scan_at"],
            "notes": row["notes"],
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
        }


class NotificationManager:
    """Proactive notification hub with grouping, quiet hours, rate limits, and ack history (Phase 11)."""

    def __init__(self, store: AutonomousStore, group_window_seconds: float = 300.0):
        self.store = store
        self.group_window_seconds = group_window_seconds

    def _in_quiet_hours(self, cfg: Dict[str, Any]) -> bool:
        start = int(cfg.get("quiet_hours_start", 23))
        end = int(cfg.get("quiet_hours_end", 7))
        hour = datetime.now().hour
        if start > end:
            return hour >= start or hour < end
        return start <= hour < end

    def notify(
        self,
        category: str,
        title: str,
        message: str,
        *,
        source: str = "autonomous_core",
        group_key: Optional[str] = None,
    ) -> Dict[str, Any]:
        cat = category.upper() if category.upper() in NOTIFICATION_CATEGORIES else "NORMAL"
        cfg = self.store.get_config()
        muted = bool(cfg.get("notifications_muted", False))
        quiet = self._in_quiet_hours(cfg)
        if (muted or quiet) and cat != "URGENT":
            return {"ok": True, "suppressed": True, "reason": "muted_or_quiet_hours"}

        now_ts = time.time()
        now_iso = utc_now_iso()
        gkey = group_key or hashlib.sha256(f"{cat}::{source}::{title}".encode("utf-8")).hexdigest()[:20]
        hourly_limit = max(1, int(cfg.get("notification_rate_limit_per_hour", 12)))

        with self.store._lock:
            with self.store.connect() as conn:
                # Group duplicates within cooldown window
                existing = conn.execute(
                    """
                    SELECT * FROM auto_notifications
                    WHERE group_key = ? AND updated_ts >= ? AND acknowledged = 0
                    ORDER BY updated_ts DESC LIMIT 1
                    """,
                    (gkey, now_ts - self.group_window_seconds),
                ).fetchone()
                if existing:
                    new_count = int(existing["group_count"]) + 1
                    conn.execute(
                        """
                        UPDATE auto_notifications
                        SET group_count = ?, message = ?, updated_at = ?, updated_ts = ?
                        WHERE id = ?
                        """,
                        (new_count, message[:1000], now_iso, now_ts, existing["id"]),
                    )
                    conn.commit()
                    row = conn.execute("SELECT * FROM auto_notifications WHERE id = ?", (existing["id"],)).fetchone()
                    out = self._row_to_dict(row)
                    out["grouped"] = True
                    return {"ok": True, "notification": out, "grouped": True}

                recent_count = int(
                    conn.execute(
                        "SELECT COUNT(*) FROM auto_notifications WHERE updated_ts >= ?",
                        (now_ts - 3600.0,),
                    ).fetchone()[0]
                )
                if cat != "URGENT" and recent_count >= hourly_limit:
                    return {"ok": True, "suppressed": True, "reason": "hourly_rate_limit"}

                nid = f"notif_{uuid.uuid4().hex[:10]}"
                conn.execute(
                    """
                    INSERT INTO auto_notifications(
                        id, category, title, message, group_key, group_count, source,
                        acknowledged, delivered_desktop, created_at, updated_at, updated_ts
                    ) VALUES (?, ?, ?, ?, ?, 1, ?, 0, 0, ?, ?, ?)
                    """,
                    (nid, cat, title[:180], message[:1000], gkey, source, now_iso, now_iso, now_ts),
                )
                conn.commit()
                row = conn.execute("SELECT * FROM auto_notifications WHERE id = ?", (nid,)).fetchone()
                out = self._row_to_dict(row)
                out["grouped"] = False
                return {"ok": True, "notification": out, "grouped": False}

    def acknowledge(self, notification_id: str) -> Optional[Dict[str, Any]]:
        with self.store._lock:
            with self.store.connect() as conn:
                conn.execute("UPDATE auto_notifications SET acknowledged = 1 WHERE id = ?", (notification_id,))
                conn.commit()
                row = conn.execute("SELECT * FROM auto_notifications WHERE id = ?", (notification_id,)).fetchone()
        return self._row_to_dict(row) if row else None

    def list_notifications(self, unack_only: bool = False, limit: int = 50) -> List[Dict[str, Any]]:
        sql = "SELECT * FROM auto_notifications WHERE 1=1"
        if unack_only:
            sql += " AND acknowledged = 0"
        sql += " ORDER BY updated_ts DESC LIMIT ?"
        with self.store._lock:
            with self.store.connect() as conn:
                rows = conn.execute(sql, (max(1, min(int(limit), 200)),)).fetchall()
        return [self._row_to_dict(r) for r in rows]

    def _row_to_dict(self, row: Any) -> Dict[str, Any]:
        return {
            "id": row["id"],
            "category": row["category"],
            "title": row["title"],
            "message": row["message"],
            "group_key": row["group_key"],
            "group_count": int(row["group_count"]),
            "source": row["source"],
            "acknowledged": bool(row["acknowledged"]),
            "delivered_desktop": bool(row["delivered_desktop"]),
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
        }
