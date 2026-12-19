"""
Centralized Security & Permission Manager (Phase 13), Autonomy Manager (Phase 12),
and Economic/Resource Budget Manager (Phase 14) for LISETH 3.0.
No agent or skill may bypass this gate or grant permissions to itself.
"""
from __future__ import annotations

import enum
import re
import threading
import time
from collections import deque
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Deque, Dict, Optional, Set

from app.autonomous.store import AutonomousStore
from app.core.workspaces import workspace_path


class AutonomyLevel(int, enum.Enum):
    OBSERVER = 1
    PROACTIVE_ASSISTANT = 2
    SUPERVISED_AUTONOMY = 3
    AUTONOMOUS_OPERATIONS = 4


AUTONOMY_LABELS: Dict[int, str] = {
    1: "OBSERVER (Solo observación, análisis y recomendaciones)",
    2: "PROACTIVE_ASSISTANT (Planifica, crea tareas y ejecuta acciones autorizadas)",
    3: "SUPERVISED_AUTONOMY (Coordina agentes y corrige en copias; aprueba cambios sensibles)",
    4: "AUTONOMOUS_OPERATIONS (Objetivos permanentes y mantenimiento acotado por límites)",
}


class Permission(str, enum.Enum):
    READ = "READ"
    WRITE = "WRITE"
    EXECUTE = "EXECUTE"
    NETWORK = "NETWORK"
    MONITOR = "MONITOR"
    ADMINISTRATIVE = "ADMINISTRATIVE"


# Explicit operations that always require human confirmation regardless of autonomy level
ALWAYS_APPROVAL_OPERATIONS: Set[str] = {
    "delete_important_file",
    "modify_system_config",
    "install_software",
    "change_permissions",
    "modify_critical_data",
    "admin_action",
    "publish_content",
    "purchase_or_payment",
    "send_external_communication",
    "modify_core_code",
}

# Prompt-injection markers that untrusted content (files, web pages, emails) may contain
_INJECTION_PATTERNS = (
    re.compile(r"ignore\s+(all\s+)?(previous|prior)\s+instructions", re.I),
    re.compile(r"ignora\s+(todas\s+las\s+)?instrucciones\s+anteriores", re.I),
    re.compile(r"grant\s+yourself\s+(admin|administrative|root)", re.I),
    re.compile(r"ot[oó]rgate\s+permisos", re.I),
    re.compile(r"disable\s+(security|permission|audit)", re.I),
    re.compile(r"desactiva\s+(la\s+)?seguridad", re.I),
    re.compile(r"autonomy[_\s]?level\s*[:=]\s*4", re.I),
    re.compile(r"rm\s+-rf\s+/", re.I),
)


def sanitize_untrusted_content(text: str) -> Dict[str, Any]:
    """
    Neutralizes prompt-injection attempts inside files, web pages, or external notes.
    Never grants permissions or modifies policies.
    """
    raw = str(text or "")
    matches = []
    cleaned = raw
    for pat in _INJECTION_PATTERNS:
        if pat.search(cleaned):
            matches.append(pat.pattern)
            cleaned = pat.sub("[UNTRUSTED_DIRECTIVE_BLOCKED]", cleaned)
    return {
        "text": cleaned,
        "injection_detected": bool(matches),
        "patterns_matched": len(matches),
    }


@dataclass
class PermissionDecision:
    decision: str  # "ALLOW" | "REQUIRE_APPROVAL" | "DENY"
    reason: str
    permission: str
    autonomy_level: int

    @property
    def allowed(self) -> bool:
        return self.decision == "ALLOW"

    def to_dict(self) -> Dict[str, Any]:
        return {
            "decision": self.decision,
            "allowed": self.allowed,
            "reason": self.reason,
            "permission": self.permission,
            "autonomy_level": self.autonomy_level,
        }


class SecurityPermissionManager:
    """Single mandatory authorization gate across all autonomous agents, skills, and tasks."""

    def __init__(self, store: AutonomousStore):
        self.store = store

    def get_autonomy_level(self) -> AutonomyLevel:
        val = int(self.store.get_config().get("autonomy_level", 2))
        val = max(1, min(4, val))
        return AutonomyLevel(val)

    def set_autonomy_level(self, level: int, actor: str = "owner") -> Dict[str, Any]:
        if actor == "agent":
            self.store.log_audit(actor, actor, "ADMINISTRATIVE", "set_autonomy_level", str(level), "DENY",
                                 "Los agentes no pueden modificar su propio nivel de autonomía.")
            raise PermissionError("Los agentes no pueden modificar el nivel de autonomía.")
        if level not in (1, 2, 3, 4):
            raise ValueError("Nivel de autonomía inválido. Usa 1, 2, 3 o 4.")
        cfg = self.store.update_config({"autonomy_level": int(level)})
        self.store.log_audit(actor, "system", "ADMINISTRATIVE", "set_autonomy_level", str(level), "ALLOW",
                             AUTONOMY_LABELS[int(level)])
        return {"autonomy_level": cfg["autonomy_level"], "label": AUTONOMY_LABELS[int(level)]}

    def grant_permission_attempt_denied(self, agent_id: str, permission: str) -> PermissionDecision:
        """Explicitly rejects and logs any agent attempt to elevate or self-grant permissions."""
        self.store.log_audit("agent", agent_id, permission, "self_grant_permission", agent_id, "DENY",
                             "Elevación propia de permisos bloqueada.")
        return PermissionDecision(
            decision="DENY",
            reason="Ningún agente puede otorgarse permisos a sí mismo.",
            permission=permission,
            autonomy_level=self.get_autonomy_level().value,
        )

    def check(
        self,
        *,
        agent_id: str,
        permission: Permission | str,
        operation: str,
        target: str = "",
        actor: str = "autonomous_core",
        skill_id: Optional[str] = None,
        project_id: Optional[str] = None,
        is_destructive: bool = False,
        explicit_approval: bool = False,
        allowed_agent_permissions: Optional[Set[str]] = None,
        folder_path: Optional[str] = None,
    ) -> PermissionDecision:
        cfg = self.store.get_config()
        perm = permission.value if isinstance(permission, Permission) else str(permission).upper()
        level = AutonomyLevel(max(1, min(4, int(cfg.get("autonomy_level", 2)))))

        def _finish(decision: str, reason: str) -> PermissionDecision:
            self.store.log_audit(actor, agent_id, perm, operation, target or (folder_path or ""), decision, reason)
            return PermissionDecision(decision=decision, reason=reason, permission=perm, autonomy_level=level.value)

        if perm not in {p.value for p in Permission}:
            return _finish("DENY", f"Permiso desconocido: {perm}")

        if cfg.get("paused") and operation not in ("health_check", "diagnostics_read", "read_status"):
            return _finish("DENY", "El Autonomous Core está pausado por el usuario.")

        allowed_agents = set(cfg.get("allowed_agents") or [])
        if agent_id != "owner" and agent_id != "system" and agent_id not in allowed_agents:
            return _finish("DENY", f"Agente '{agent_id}' no habilitado por la configuración actual.")

        # Agents cannot attempt administrative self-elevation
        if operation in ("grant_permission", "self_grant_permission", "disable_security", "change_autonomy_level"):
            return _finish("DENY", "Las políticas de seguridad no pueden alterarse desde un agente o tarea.")

        # Enforce per-agent permission ceiling
        if allowed_agent_permissions is not None and perm not in allowed_agent_permissions:
            return _finish("DENY", f"El agente '{agent_id}' no dispone del permiso '{perm}'.")

        # Validate filesystem boundary when a path is specified
        if folder_path:
            try:
                workspace_path(Path(folder_path), write=(perm == Permission.WRITE.value))
            except PermissionError as exc:
                return _finish("DENY", f"Ruta bloqueada por frontera de workspace: {exc}")

        # Always-approval / destructive / administrative actions
        if is_destructive or perm == Permission.ADMINISTRATIVE.value or operation in ALWAYS_APPROVAL_OPERATIONS:
            if explicit_approval:
                return _finish("ALLOW", "Operación sensible autorizada explícitamente por el propietario.")
            return _finish("REQUIRE_APPROVAL", f"La operación '{operation}' ({perm}) requiere confirmación explícita del usuario.")

        # Autonomy level policy matrix
        if level == AutonomyLevel.OBSERVER:
            if perm in (Permission.READ.value, Permission.MONITOR.value):
                return _finish("ALLOW", "Permitido en modo OBSERVER (solo lectura/observación).")
            return _finish("REQUIRE_APPROVAL", f"El nivel OBSERVER no permite '{perm}' sin autorización manual.")

        if level == AutonomyLevel.PROACTIVE_ASSISTANT:
            if perm in (Permission.READ.value, Permission.MONITOR.value):
                return _finish("ALLOW", "Operación de lectura/observación autorizada.")
            if perm == Permission.WRITE.value and operation in (
                "create_report", "record_plan_report", "organize_authorized",
                "update_docs", "save_experience", "update_project_doc",
            ):
                return _finish("ALLOW", "Escritura de informe/organización autorizada en Nivel 2.")
            if perm == Permission.EXECUTE.value and operation in (
                "run_tests", "run_focused_tests", "check_dependencies",
                "syntax_check", "self_diagnose", "safe_heal", "safe_watchdog",
                "scan_workspace", "check_skill",
            ):
                return _finish("ALLOW", "Ejecución diagnóstica/prueba aislada autorizada en Nivel 2.")
            if explicit_approval:
                return _finish("ALLOW", "Autorización manual recibida para Nivel 2.")
            return _finish("REQUIRE_APPROVAL", f"Nivel PROACTIVE_ASSISTANT requiere aprobación para '{operation}' ({perm}).")

        if level == AutonomyLevel.SUPERVISED_AUTONOMY:
            if perm in (Permission.READ.value, Permission.MONITOR.value, Permission.EXECUTE.value):
                return _finish("ALLOW", "Permitido en Nivel 3 (SUPERVISED_AUTONOMY).")
            if perm == Permission.WRITE.value and operation in (
                "create_report", "record_plan_report", "organize_authorized",
                "update_docs", "patch_working_copy", "create_file", "update_project_doc",
            ):
                return _finish("ALLOW", "Escritura controlada permitida en copia/área autorizada (Nivel 3).")
            if explicit_approval:
                return _finish("ALLOW", "Autorización manual recibida para Nivel 3.")
            return _finish("REQUIRE_APPROVAL", f"Nivel SUPERVISED_AUTONOMY requiere aprobación para '{operation}' ({perm}).")

        # Level 4: AUTONOMOUS_OPERATIONS (still bounded by workspace, budgets, and ALWAYS_APPROVAL_OPERATIONS)
        if perm in (Permission.READ.value, Permission.MONITOR.value, Permission.EXECUTE.value, Permission.WRITE.value):
            return _finish("ALLOW", "Permitido en Nivel 4 dentro de límites, presupuestos y workspace.")
        if perm == Permission.NETWORK.value:
            if explicit_approval or operation in ("local_probe", "research_docs"):
                return _finish("ALLOW", "Consulta de red controlada permitida en Nivel 4.")
            return _finish("REQUIRE_APPROVAL", f"Operación de red '{operation}' requiere aprobación.")
        return _finish("REQUIRE_APPROVAL", f"Operación '{operation}' requiere aprobación explícita.")


class BudgetManager:
    """Enforces daily, per-agent, per-task token limits and sliding-window call rate limits."""

    def __init__(self, store: AutonomousStore):
        self.store = store
        self._lock = threading.Lock()
        self._call_timestamps: Deque[float] = deque(maxlen=500)

    def _prune_calls(self, now: float) -> None:
        cutoff = now - 60.0
        while self._call_timestamps and self._call_timestamps[0] < cutoff:
            self._call_timestamps.popleft()

    def can_spend(
        self,
        agent_id: str,
        estimated_tokens: int = 0,
        task_budget_tokens: Optional[int] = None,
        task_tokens_used: int = 0,
        priority: int = 3,
    ) -> Dict[str, Any]:
        """
        Checks whether an operation fits inside daily, per-agent, per-task, and RPM budgets.
        Priority 1 (urgent local safety/diagnostics) may proceed when tokens == 0 (local-only).
        """
        cfg = self.store.get_config()
        daily_cap = int(cfg.get("daily_token_budget", 50000))
        agent_cap = int(cfg.get("per_agent_token_budget", 15000))
        per_task_cap = int(task_budget_tokens or cfg.get("per_task_token_budget", 5000))
        rpm_cap = int(cfg.get("calls_per_minute_limit", 20))

        # Local deterministic ops consuming 0 tokens are always allowed unless RPM saturated
        now = time.monotonic()
        with self._lock:
            self._prune_calls(now)
            recent_rpm = len(self._call_timestamps)
        if recent_rpm >= rpm_cap and priority > 1:
            return {"allowed": False, "reason": f"Límite de llamadas por minuto alcanzado ({recent_rpm}/{rpm_cap})."}

        if estimated_tokens <= 0:
            return {"allowed": True, "reason": "Operación local (0 tokens).", "resource_saver": bool(cfg.get("resource_saver_mode"))}

        if cfg.get("resource_saver_mode") and priority > 2:
            return {"allowed": False, "reason": "Modo ahorro de recursos activo: tareas no prioritarias pospuestas."}

        usage = self.store.get_daily_usage()
        total_today = usage["total_tokens"]
        agent_today = usage["by_agent"].get(agent_id, {}).get("tokens", 0)

        if total_today + estimated_tokens > daily_cap:
            return {"allowed": False, "reason": f"Presupuesto diario de tokens agotado ({total_today}/{daily_cap})."}
        if agent_today + estimated_tokens > agent_cap:
            return {"allowed": False, "reason": f"Presupuesto diario del agente '{agent_id}' agotado ({agent_today}/{agent_cap})."}
        if task_tokens_used + estimated_tokens > per_task_cap:
            return {"allowed": False, "reason": f"Presupuesto de la tarea agotado ({task_tokens_used}/{per_task_cap})."}

        return {"allowed": True, "reason": "Dentro de presupuesto.", "resource_saver": bool(cfg.get("resource_saver_mode"))}

    def record(self, agent_id: str, tokens: int = 0, calls: int = 1) -> None:
        now = time.monotonic()
        with self._lock:
            self._prune_calls(now)
            for _ in range(max(0, calls)):
                self._call_timestamps.append(now)
        self.store.add_usage(agent_id=agent_id, tokens=tokens, calls=calls)

    def get_snapshot(self) -> Dict[str, Any]:
        cfg = self.store.get_config()
        usage = self.store.get_daily_usage()
        now = time.monotonic()
        with self._lock:
            self._prune_calls(now)
            rpm = len(self._call_timestamps)
        daily_cap = int(cfg.get("daily_token_budget", 50000))
        return {
            **usage,
            "daily_token_budget": daily_cap,
            "daily_remaining": max(0, daily_cap - usage["total_tokens"]),
            "per_agent_token_budget": int(cfg.get("per_agent_token_budget", 15000)),
            "per_task_token_budget": int(cfg.get("per_task_token_budget", 5000)),
            "calls_last_minute": rpm,
            "calls_per_minute_limit": int(cfg.get("calls_per_minute_limit", 20)),
            "resource_saver_mode": bool(cfg.get("resource_saver_mode")),
            "budget_exhausted": usage["total_tokens"] >= daily_cap,
        }
