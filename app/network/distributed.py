"""
LISETH Resource Manager & Distributed Agent Network (Phases 7, 11, 16).
Allows authorized typed agent tasks to run on suitable peer nodes without granting
unrestricted remote shell access, blocking delegation cycles, and preferring local
execution when remote overhead outweighs benefit.
"""
from __future__ import annotations

import hashlib
import json
import os
import platform
import time
import uuid
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Set

import psutil

from app.config import settings
from app.network.security import NetworkSecurityManager, NodeIdentity
from app.network.store import NetworkStore, utc_now_iso
from app.network.sync import UniversalSyncEngine
from app.network.transport import TransportRegistry

MAX_DELEGATION_DEPTH = 3

# Strictly typed allowlisted remote operations — NO arbitrary shell or destructive ops
TYPED_REMOTE_ACTIONS: Dict[str, Dict[str, Any]] = {
    "echo_verify": {"permission": "TASK_EXECUTE_TYPED", "capability": "compute", "local_cost_ms": 5},
    "ping_capabilities": {"permission": "SYNC_READ", "capability": "core", "local_cost_ms": 5},
    "diagnostics_snapshot": {"permission": "TASK_EXECUTE_TYPED", "capability": "diagnostics", "local_cost_ms": 40},
    "analyze_code_stats": {"permission": "TASK_EXECUTE_TYPED", "capability": "code_analysis", "local_cost_ms": 150},
    "memory_search_shared": {"permission": "MEMORY_SHARED", "capability": "memory", "local_cost_ms": 20},
    "project_summary": {"permission": "SYNC_READ", "capability": "projects", "local_cost_ms": 20},
}


class ResourceManager:
    """Collects bounded, privacy-safe local telemetry for intelligent node scheduling."""

    def __init__(self, store: NetworkStore):
        self.store = store

    def local_capabilities(self) -> List[str]:
        mode = str(self.store.get_config().get("node_mode", "full"))
        caps = ["core", "memory", "projects"]
        if mode in ("full", "compute"):
            caps.extend(["compute", "diagnostics", "code_analysis", "file_processing"])
        elif mode == "sync":
            caps.extend(["sync", "file_transfer"])
        elif mode == "mobile_client":
            caps.extend(["notifications", "approvals"])
        return sorted(set(caps))

    def collect_local_resources(self) -> Dict[str, Any]:
        vm = psutil.virtual_memory()
        disk = psutil.disk_usage(str(settings.DATA_DIR))
        cpu_used = psutil.cpu_percent(interval=None)
        return {
            "os": f"{platform.system()} {platform.release()}",
            "cpu_available_pct": round(max(0.0, 100.0 - cpu_used), 1),
            "ram_available_mib": round(vm.available / 1048576, 1),
            "ram_total_mib": round(vm.total / 1048576, 1),
            "disk_free_gib": round(disk.free / 1073741824, 1),
            "gpu_available": os.path.exists("/dev/nvidia0") or bool(os.getenv("CUDA_VISIBLE_DEVICES")),
            "node_mode": str(self.store.get_config().get("node_mode", "full")),
            "capabilities": self.local_capabilities(),
            "measured_at": utc_now_iso(),
        }

    def select_best_node(
        self,
        *,
        action_type: str,
        required_capability: str,
        workspace_id: str,
        project_id: str = "",
        preferred_node_id: Optional[str] = None,
        delegation_chain: Optional[List[str]] = None,
        local_node_id: str = "",
    ) -> Dict[str, Any]:
        """Selects eligible node considering real freshness, permissions, resources, budget, and cost."""
        cfg = self.store.get_config()
        stale_sec = float(cfg.get("heartbeat_stale_seconds", 180))
        now_ts = time.time()
        chain = set(delegation_chain or [])
        today = datetime.now(timezone.utc).strftime("%Y-%m-%d")

        if preferred_node_id == local_node_id:
            return {"node_id": local_node_id, "local": True, "reason": "Ejecución local explícita."}

        meta = TYPED_REMOTE_ACTIONS.get(action_type, {})
        if not preferred_node_id and cfg.get("local_cost_preference", True) and int(meta.get("local_cost_ms", 0)) <= 20:
            return {"node_id": local_node_id, "local": True, "reason": "Operación ligera: coste de red supera el beneficio."}

        with self.store._lock:
            with self.store.connect() as conn:
                rows = conn.execute("SELECT * FROM net_nodes WHERE revoked_at IS NULL AND paused = 0").fetchall()

        candidates: List[Dict[str, Any]] = []
        for r in rows:
            nid = r["node_id"]
            if preferred_node_id and nid != preferred_node_id:
                continue
            if nid in chain:
                continue
            caps = set(json.loads(r["capabilities_json"] or "[]"))
            if required_capability and required_capability not in caps:
                continue
            ws_allowed = set(json.loads(r["allowed_workspaces_json"] or "[]"))
            if ws_allowed and workspace_id not in ws_allowed:
                continue
            proj_allowed = set(json.loads(r["allowed_projects_json"] or "[]"))
            if project_id and proj_allowed and project_id not in proj_allowed:
                continue
            if not preferred_node_id:
                last_ts = r["last_seen_ts"]
                if not last_ts or (now_ts - float(last_ts)) > stale_sec:
                    continue
            used = int(r["tokens_used_today"]) if r["budget_day"] == today else 0
            if int(r["budget_tokens_daily"]) > 0 and used >= int(r["budget_tokens_daily"]):
                continue
            res = json.loads(r["resources_json"] or "{}")
            cpu_avail = float(res.get("cpu_available_pct", 50.0))
            ram_avail = float(res.get("ram_available_mib", 512.0))
            lat = float(r["latency_ms"] if r["latency_ms"] is not None else 50.0)
            score = cpu_avail * 0.5 + min(ram_avail / 100.0, 50.0) - (lat * 0.2)
            candidates.append({"node_id": nid, "score": score, "name": r["name"], "latency_ms": lat})

        if not candidates:
            if preferred_node_id:
                raise ValueError(f"El nodo solicitado '{preferred_node_id}' no está disponible, autorizado o capacitado.")
            return {"node_id": local_node_id, "local": True, "reason": "Sin nodos remotos elegibles; ejecución local segura."}

        best = max(candidates, key=lambda c: c["score"])
        return {"node_id": best["node_id"], "local": False, "reason": f"Nodo óptimo '{best['name']}' (score={best['score']:.1f})."}


class DistributedAgentNetwork:
    """Executes and tracks typed remote agent tasks with cycle defense, cancellation, and correlation IDs."""

    def __init__(
        self,
        store: NetworkStore,
        identity: NodeIdentity,
        security: NetworkSecurityManager,
        transports: TransportRegistry,
        sync: UniversalSyncEngine,
        resources: ResourceManager,
    ):
        self.store = store
        self.identity = identity
        self.security = security
        self.transports = transports
        self.sync = sync
        self.resources = resources
        self._cancelled_ids: Set[str] = set()

    def execute_typed_local(
        self,
        *,
        task_id: str,
        action_type: str,
        params: Dict[str, Any],
        sender_node: Dict[str, Any],
        workspace_id: str,
        project_id: str,
        delegation_chain: List[str],
        correlation_id: str,
    ) -> Dict[str, Any]:
        """Local execution gate on the target node — re-validates EVERYTHING locally."""
        if action_type not in TYPED_REMOTE_ACTIONS:
            return {"ok": False, "error": f"Operación remota '{action_type}' no permitida (solo herramientas tipadas)."}
        if self.identity.node_id in delegation_chain or len(delegation_chain) >= MAX_DELEGATION_DEPTH:
            return {"ok": False, "error": "Delegación circular o profundidad máxima excedida."}
        if task_id in self._cancelled_ids:
            return {"ok": False, "cancelled": True, "error": "Tarea cancelada antes de ejecutarse."}

        spec = TYPED_REMOTE_ACTIONS[action_type]
        authz = self.security.authorize_node_action(
            sender_node,
            spec["permission"],
            workspace_id=workspace_id,
            project_id=project_id or None,
            action=action_type,
            correlation_id=correlation_id,
        )
        if not authz["allowed"]:
            return {"ok": False, "denied": True, "error": authz["reason"]}

        if action_type == "echo_verify":
            text = str(params.get("message", ""))[:500]
            return {
                "ok": True,
                "result": {
                    "executed_on": self.identity.node_id,
                    "echo_sha256": hashlib.sha256(text.encode("utf-8")).hexdigest(),
                    "length": len(text),
                },
                "evidence": {"verified_local": True, "correlation_id": correlation_id},
            }

        if action_type == "ping_capabilities":
            return {
                "ok": True,
                "result": self.resources.collect_local_resources(),
                "evidence": {"executed_on": self.identity.node_id},
            }

        if action_type == "diagnostics_snapshot":
            from app.services.diagnostics_service import diagnostics_service
            health = diagnostics_service.collect_subsystem_health(storage_ready=True)
            return {
                "ok": True,
                "result": {"executed_on": self.identity.node_id, "subsystems": health},
                "evidence": {"source": "diagnostics_service"},
            }

        if action_type == "analyze_code_stats":
            from app.services.code_analyzer import code_analyzer
            target_dir = str(params.get("target_dir") or settings.ARCHIVOS_CREADOS_DIR)
            try:
                stats = code_analyzer.inspect_architecture(target_dir, max_files=120)
                return {
                    "ok": True,
                    "result": {
                        "executed_on": self.identity.node_id,
                        "total_source_files": stats["total_source_files"],
                        "languages": stats["languages"],
                        "syntax_errors_count": len(stats["syntax_errors"]),
                    },
                    "evidence": {"source": "code_analyzer.inspect_architecture"},
                }
            except PermissionError as exc:
                return {"ok": False, "denied": True, "error": str(exc)}

        if action_type == "memory_search_shared":
            q = str(params.get("query", "")).lower().strip()
            items = self.sync.list_items(
                workspace_id=workspace_id,
                entity_type="memory",
                scope="shared_workspace",
                project_id=project_id or None,
                limit=50,
            )
            hits = [i for i in items if not q or q in json.dumps(i["payload"], ensure_ascii=False).lower()]
            return {
                "ok": True,
                "result": {"executed_on": self.identity.node_id, "matches": hits[:10]},
                "evidence": {"total_scanned": len(items)},
            }

        if action_type == "project_summary":
            items = self.sync.list_items(workspace_id=workspace_id, entity_type="project", project_id=project_id or None, limit=50)
            return {
                "ok": True,
                "result": {"executed_on": self.identity.node_id, "projects": items},
                "evidence": {"count": len(items)},
            }

        return {"ok": False, "error": f"Acción '{action_type}' sin implementador."}

    async def dispatch(
        self,
        *,
        assigned_agent: str,
        action_type: str,
        params: Optional[Dict[str, Any]] = None,
        workspace_id: str = "default",
        project_id: str = "",
        target_node_id: Optional[str] = None,
        idempotency_key: Optional[str] = None,
        delegation_chain: Optional[List[str]] = None,
        budget_tokens: int = 2000,
        timeout_seconds: int = 30,
    ) -> Dict[str, Any]:
        if action_type not in TYPED_REMOTE_ACTIONS:
            raise ValueError(f"Acción no permitida en ejecución distribuida: {action_type}")
        chain = list(delegation_chain or [])
        if len(chain) >= MAX_DELEGATION_DEPTH or self.identity.node_id in chain:
            raise ValueError("Delegación circular o profundidad máxima alcanzada.")

        # Idempotency check (never re-runs completed remote tasks!)
        if idempotency_key:
            with self.store._lock:
                with self.store.connect() as conn:
                    existing = conn.execute("SELECT * FROM net_remote_tasks WHERE idempotency_key = ?", (idempotency_key,)).fetchone()
                    if existing:
                        d = self._row_to_task(existing)
                        d["deduplicated"] = True
                        return d

        spec = TYPED_REMOTE_ACTIONS[action_type]
        choice = self.resources.select_best_node(
            action_type=action_type,
            required_capability=spec["capability"],
            workspace_id=workspace_id,
            project_id=project_id,
            preferred_node_id=target_node_id,
            delegation_chain=chain,
            local_node_id=self.identity.node_id,
        )
        task_id = f"rtask_{uuid.uuid4().hex[:12]}"
        corr_id = f"corr_{uuid.uuid4().hex[:12]}"
        now = utc_now_iso()
        new_chain = chain + [self.identity.node_id]

        with self.store._lock:
            with self.store.connect() as conn:
                conn.execute(
                    "INSERT INTO net_remote_tasks("
                    "task_id, idempotency_key, correlation_id, origin_node_id, target_node_id, "
                    "assigned_agent, action_type, params_json, required_permissions_json, "
                    "workspace_id, project_id, delegation_chain_json, budget_tokens, timeout_seconds, "
                    "attempts, state, created_at, updated_at"
                    ") VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1, 'running', ?, ?)",
                    (
                        task_id, idempotency_key, corr_id, self.identity.node_id, choice["node_id"],
                        assigned_agent, action_type, json.dumps(params or {}, ensure_ascii=False),
                        json.dumps([spec["permission"]]), workspace_id, project_id,
                        json.dumps(new_chain), max(0, int(budget_tokens)),
                        max(5, min(int(timeout_seconds), 120)), now, now,
                    ),
                )
                conn.commit()

        if choice["local"]:
            fake_self = {
                "node_id": self.identity.node_id,
                "permissions": [spec["permission"]],
                "allowed_workspaces": [],
                "allowed_projects": [],
                "node_type": "desktop",
            }
            outcome = self.execute_typed_local(
                task_id=task_id,
                action_type=action_type,
                params=params or {},
                sender_node=fake_self,
                workspace_id=workspace_id,
                project_id=project_id,
                delegation_chain=chain,
                correlation_id=corr_id,
            )
            return self._finish_task(task_id, outcome, corr_id)

        peer = self.security.get_node(choice["node_id"])
        if not peer:
            return self._finish_task(task_id, {"ok": False, "error": "Nodo destino no encontrado."}, corr_id)

        try:
            adapter = self.transports.get(peer.get("transport_kind", "private_http"))
            resp = await adapter.send_signed(
                peer,
                method="POST",
                path="/api/network/peer/tasks/execute",
                payload={
                    "task_id": task_id,
                    "assigned_agent": assigned_agent,
                    "action_type": action_type,
                    "params": params or {},
                    "workspace_id": workspace_id,
                    "project_id": project_id,
                    "delegation_chain": new_chain,
                },
                correlation_id=corr_id,
                timeout=float(timeout_seconds),
            )
            data = resp.get("data") or {}
            outcome = {
                "ok": bool(resp.get("ok")) and bool(data.get("ok")),
                "result": data.get("result") or {},
                "evidence": {**(data.get("evidence") or {}), "latency_ms": resp.get("latency_ms"), "http_status": resp.get("status_code")},
                "error": data.get("error") or ("" if resp.get("ok") else f"HTTP {resp.get('status_code')}"),
            }
        except Exception as exc:
            outcome = {"ok": False, "error": f"Fallo de transporte remoto: {exc}"}

        return self._finish_task(task_id, outcome, corr_id)

    def _finish_task(self, task_id: str, outcome: Dict[str, Any], corr_id: str) -> Dict[str, Any]:
        now = utc_now_iso()
        state = "cancelled" if outcome.get("cancelled") else ("completed" if outcome.get("ok") else "failed")
        with self.store._lock:
            with self.store.connect() as conn:
                conn.execute(
                    "UPDATE net_remote_tasks SET state = ?, result_json = ?, evidence_json = ?, error = ?, updated_at = ?, completed_at = ? WHERE task_id = ?",
                    (
                        state,
                        json.dumps(outcome.get("result") or {}, ensure_ascii=False),
                        json.dumps(outcome.get("evidence") or {}, ensure_ascii=False),
                        str(outcome.get("error") or "")[:400],
                        now, now, task_id,
                    ),
                )
                conn.commit()
        self.store.log_audit(
            actor=self.identity.node_id,
            event_type="remote_task_finished",
            decision="ALLOW" if state == "completed" else state.upper(),
            resource=task_id,
            detail=f"state={state}",
            correlation_id=corr_id,
        )
        return self.get_task(task_id) or {}

    async def cancel_task(self, task_id: str) -> Dict[str, Any]:
        self._cancelled_ids.add(task_id)
        task = self.get_task(task_id)
        if not task:
            raise ValueError("Tarea remota no encontrada.")
        with self.store._lock:
            with self.store.connect() as conn:
                conn.execute(
                    "UPDATE net_remote_tasks SET state = 'cancelled', error = 'Cancelada por el usuario.', updated_at = ?, completed_at = ? "
                    "WHERE task_id = ? AND state IN ('pending', 'running')",
                    (utc_now_iso(), utc_now_iso(), task_id),
                )
                conn.commit()
        target = task["target_node_id"]
        if target and target != self.identity.node_id:
            peer = self.security.get_node(target)
            if peer and not peer.get("revoked_at") and peer.get("endpoint_url"):
                try:
                    adapter = self.transports.get(peer.get("transport_kind", "private_http"))
                    await adapter.send_signed(
                        peer,
                        method="POST",
                        path="/api/network/peer/tasks/cancel",
                        payload={"task_id": task_id},
                        correlation_id=task["correlation_id"],
                        timeout=5.0,
                    )
                except Exception:
                    pass
        return self.get_task(task_id) or {}

    def record_remote_cancel(self, task_id: str) -> Dict[str, Any]:
        self._cancelled_ids.add(task_id)
        with self.store._lock:
            with self.store.connect() as conn:
                conn.execute(
                    "UPDATE net_remote_tasks SET state = 'cancelled', updated_at = ? WHERE task_id = ? AND state IN ('pending', 'running')",
                    (utc_now_iso(), task_id),
                )
                conn.commit()
        return {"ok": True, "task_id": task_id, "cancelled": True}

    def _row_to_task(self, row: Any) -> Dict[str, Any]:
        d = dict(row)
        d["params"] = json.loads(d.pop("params_json", "{}") or "{}")
        d["required_permissions"] = json.loads(d.pop("required_permissions_json", "[]") or "[]")
        d["delegation_chain"] = json.loads(d.pop("delegation_chain_json", "[]") or "[]")
        d["result"] = json.loads(d.pop("result_json", "{}") or "{}")
        d["evidence"] = json.loads(d.pop("evidence_json", "{}") or "{}")
        return d

    def get_task(self, task_id: str) -> Optional[Dict[str, Any]]:
        with self.store._lock:
            with self.store.connect() as conn:
                row = conn.execute("SELECT * FROM net_remote_tasks WHERE task_id = ?", (task_id,)).fetchone()
        return self._row_to_task(row) if row else None

    def list_tasks(self, limit: int = 100) -> List[Dict[str, Any]]:
        with self.store._lock:
            with self.store.connect() as conn:
                rows = conn.execute("SELECT * FROM net_remote_tasks ORDER BY created_at DESC LIMIT ?", (max(1, min(int(limit), 200)),)).fetchall()
        return [self._row_to_task(r) for r in rows]
