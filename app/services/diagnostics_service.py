"""
24/7 Diagnostics, Watchdog, Error Telemetry, and Self-Optimization Service for Liseth.
- Captures runtime errors in a bounded ring buffer with secret redaction
- Aggregates live health across models, voice, microphone, memory, tools, connections, and tasks
- Generates 8-field diagnostic reports and 6-field manual-approval optimization proposals
- Runs bounded recovery checks (no infinite retry loops)
"""
from __future__ import annotations

import logging
import os
import threading
import time
from collections import deque
from datetime import datetime, timezone
from typing import Any, Deque, Dict, List, Optional

import psutil

from app.config import settings
from app.services.memory_service import redact_secrets

logger = logging.getLogger("jarvis.diagnostics")


class DiagnosticsLoggingHandler(logging.Handler):
    """Forwards ERROR/CRITICAL logger records from jarvis.* into DiagnosticsService safely."""

    def __init__(self, target: "DiagnosticsService"):
        super().__init__(level=logging.ERROR)
        self._target = target

    def emit(self, record: logging.LogRecord) -> None:
        try:
            msg = record.getMessage()
            self._target.record_error(
                module=record.name,
                message=msg,
                severity="alta" if record.levelno >= logging.CRITICAL else "media",
                file_ref=f"{os.path.basename(record.pathname)}:{record.lineno}",
            )
        except Exception:
            pass


class DiagnosticsService:
    """Central runtime telemetry, error capture, watchdog recovery, and optimization advisor."""

    def __init__(self, max_errors: int = 200):
        self._lock = threading.RLock()
        self._errors: Deque[Dict[str, Any]] = deque(maxlen=max_errors)
        self._handler: Optional[DiagnosticsLoggingHandler] = None
        self._recovery_attempts: Dict[str, int] = {}
        self._recovery_next_at: Dict[str, float] = {}
        self._last_watchdog_run: float = 0.0

    def attach_logger(self, logger_name: str = "jarvis") -> None:
        with self._lock:
            target_logger = logging.getLogger(logger_name)
            if self._handler is None:
                self._handler = DiagnosticsLoggingHandler(self)
            if self._handler not in target_logger.handlers:
                target_logger.addHandler(self._handler)

    def detach_logger(self, logger_name: str = "jarvis") -> None:
        with self._lock:
            if self._handler is not None:
                logging.getLogger(logger_name).removeHandler(self._handler)

    def record_error(
        self,
        module: str,
        message: str,
        severity: str = "media",
        file_ref: Optional[str] = None,
    ) -> Dict[str, Any]:
        safe_msg = redact_secrets(str(message or "")[:1200])
        entry = {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "module": str(module or "system"),
            "severity": severity,
            "file": file_ref or module,
            "message": safe_msg,
        }
        with self._lock:
            self._errors.append(entry)
        return entry

    def get_recent_errors(self, limit: int = 50) -> List[Dict[str, Any]]:
        with self._lock:
            items = list(self._errors)
        items.reverse()
        return items[: max(1, min(limit, 200))]

    def clear_errors(self) -> int:
        with self._lock:
            cnt = len(self._errors)
            self._errors.clear()
            return cnt

    def collect_subsystem_health(self, storage_ready: bool) -> Dict[str, Any]:
        """Collects non-blocking health across all core subsystems."""
        import importlib.util
        from app.services.action_dispatcher import SYSTEM_TOOL_DECLARATIONS
        from app.services.audio_manager import audio_manager
        from app.services.background_worker_service import background_worker
        from app.services.brain_router import brain_router
        from app.services.heartbeat_service import heartbeat_service
        from app.services.local_chat import local_chat
        from app.services.memory_service import memory_service
        from app.services.microphone_manager import microphone_manager
        from app.services.telegram_service import telegram_service
        from app.services.voice_engine import voice_engine

        now = time.monotonic()
        proc = psutil.Process()
        rss_mib = round(proc.memory_info().rss / 1048576, 1)
        cpu_pct = round(psutil.cpu_percent(interval=None), 1)
        vm = psutil.virtual_memory()

        providers_cfg = {
            "gemini": bool(settings.GEMINI_API_KEY),
            "claude": bool(settings.ANTHROPIC_API_KEY),
            "groq": bool(settings.GROQ_API_KEY),
            "openai": bool(settings.OPENAI_API_KEY),
            "ollama": bool(settings.OLLAMA_ENABLED),
            "qwen-local": local_chat.installed(),
        }
        cooldowns = sorted(
            {key[0] for key, (_, retry_at) in list(brain_router._provider_failures.items()) if retry_at > now}
        )
        jobs = background_worker.list_tasks(limit=256)
        mem_stats = memory_service.get_stats()

        subsystems = {
            "general": {
                "status": "ready" if storage_ready else "degraded",
                "rss_mib": rss_mib,
                "system_ram_pct": vm.percent,
                "cpu_pct": cpu_pct,
            },
            "models": {
                "status": "degraded" if len(cooldowns) >= sum(1 for v in providers_cfg.values() if v) and any(providers_cfg.values()) else "ready",
                "active_brain": brain_router.active_brain,
                "active_model": brain_router.active_model,
                "configured": providers_cfg,
                "cooldowns": cooldowns,
            },
            "voice": {
                "status": "degraded" if (audio_manager.last_error or voice_engine.last_error) else "ready",
                "state": voice_engine.state,
                "active_voice": audio_manager.get_active_voice(),
                "is_speaking": voice_engine.is_speaking or audio_manager.is_playing(),
                "stt_installed": importlib.util.find_spec("vosk") is not None,
                "last_error": audio_manager.last_error or voice_engine.last_error,
            },
            "microphone": {
                "status": "active" if microphone_manager.is_capturing else "standby",
                "capturing": bool(microphone_manager.is_capturing),
            },
            "memory": {
                "status": "ready" if storage_ready else "degraded",
                "sqlite_ready": bool(storage_ready),
                "total_records": mem_stats.get("total", 0),
                "by_scope": mem_stats.get("by_scope", {}),
            },
            "tools": {
                "status": "ready",
                "declared": len(SYSTEM_TOOL_DECLARATIONS),
            },
            "connections": {
                "heartbeat_running": bool(heartbeat_service.is_running),
                "telegram_running": bool(telegram_service.is_running),
            },
            "pending_tasks": {
                "queued_or_running": sum(t.status.value in ("queued", "running") for t in jobs),
                "failed": sum(t.status.value == "failed" for t in jobs),
                "total_recent": len(jobs),
            },
        }
        return subsystems

    def build_structured_reports(self, subsystems: Dict[str, Any]) -> List[Dict[str, Any]]:
        """Generates detailed 8-field diagnostic reports for detected anomalies."""
        reports: List[Dict[str, Any]] = []
        if not subsystems["memory"]["sqlite_ready"]:
            reports.append({
                "problema": "Base de datos SQLite no disponible",
                "gravedad": "alta",
                "modulo_archivo": "app/core/database.py",
                "causa_probable": "Permisos de escritura insuficientes en data/ o archivo bloqueado.",
                "evidencia": "storage_ready=False",
                "consecuencia": "La memoria persistente y auditoría no guardan cambios entre reinicios.",
                "solucion_propuesta": "Verificar permisos en la carpeta data/ y espacio libre en disco.",
                "prioridad": "P1",
            })

        if subsystems["voice"]["last_error"]:
            reports.append({
                "problema": "Error reciente en pipeline de voz",
                "gravedad": "media",
                "modulo_archivo": "app/services/audio_manager.py / voice_engine.py",
                "causa_probable": str(subsystems["voice"]["last_error"]),
                "evidencia": f"state={subsystems['voice']['state']}",
                "consecuencia": "La respuesta hablada o captura puede requerir reintento o modo texto.",
                "solucion_propuesta": "Verificar dispositivos de audio en Windows o usar voz local Windows SAPI.",
                "prioridad": "P2",
            })

        models = subsystems["models"]
        if models["cooldowns"]:
            reports.append({
                "problema": "Proveedores IA en enfriamiento por fallos recientes",
                "gravedad": "media",
                "modulo_archivo": "app/services/brain_router.py",
                "causa_probable": "Límites de cuota, falta de conexión o clave expirada.",
                "evidencia": f"cooldowns={models['cooldowns']}",
                "consecuencia": "Las consultas conmutan a proveedores secundarios o motor local.",
                "solucion_propuesta": "Validar claves API en .env o conexión a Internet.",
                "prioridad": "P2",
            })

        if not any(models["configured"].values()):
            reports.append({
                "problema": "Sin proveedores de IA externos ni modelo local activos",
                "gravedad": "alta",
                "modulo_archivo": "app/config.py",
                "causa_probable": "No hay claves API configuradas ni modelo GGUF local instalado.",
                "evidencia": "all configured providers False",
                "consecuencia": "Solo responde la capa de automatización determinista y motor embebido por reglas.",
                "solucion_propuesta": "Configurar al menos GEMINI_API_KEY, GROQ_API_KEY o descargar modelo local GGUF.",
                "prioridad": "P1",
            })

        rss_mib = float(subsystems["general"]["rss_mib"])
        if rss_mib > 950.0:
            reports.append({
                "problema": "Consumo de memoria RAM del proceso elevado",
                "gravedad": "media",
                "modulo_archivo": "app/services/resource_optimizer_service.py",
                "causa_probable": "Modelo local cargado en memoria o cachés extensos.",
                "evidencia": f"processRssMiB={rss_mib}",
                "consecuencia": "Mayor presión sobre RAM en ejecución 24/7.",
                "solucion_propuesta": "Ejecutar limpieza de cachés / descarga bajo demanda cuando no haya uso activo.",
                "prioridad": "P3",
            })

        if subsystems["pending_tasks"]["failed"] > 0:
            reports.append({
                "problema": "Tareas en segundo plano finalizadas con error o interrumpidas",
                "gravedad": "baja",
                "modulo_archivo": "app/services/background_worker_service.py",
                "causa_probable": "Excepción de ejecución o cierre inesperado en sesión anterior.",
                "evidencia": f"failed_tasks={subsystems['pending_tasks']['failed']}",
                "consecuencia": "Alguna tarea diferida requiere revisión manual antes de reencolar.",
                "solucion_propuesta": "Consultar historial de tareas en /api/system/tasks y reintentar si aplica.",
                "prioridad": "P3",
            })

        return reports

    def generate_optimization_proposals(self, subsystems: Dict[str, Any]) -> List[Dict[str, Any]]:
        """
        Generates structured 6-field self-optimization proposals requiring explicit authorization.
        Never modifies source code or dependencies automatically.
        """
        proposals: List[Dict[str, Any]] = []
        recent_errors = self.get_recent_errors(limit=20)
        models = subsystems.get("models", {})
        rss_mib = float(subsystems.get("general", {}).get("rss_mib", 0))

        if rss_mib > 700.0:
            proposals.append({
                "id": "opt_memory_trim",
                "auto_apply": False,
                "requiere_autorizacion": True,
                "diagnostico": f"Uso de RAM del servidor en {rss_mib} MiB durante ejecución continua.",
                "evidencia": f"psutil RSS={rss_mib} MiB; qwen-local={models.get('configured', {}).get('qwen-local')}",
                "cambio_propuesto": "Liberar cachés en memoria y descargar llama-cpp tras inactividad prolongada.",
                "riesgos": "El siguiente turno puede necesitar recargar el modelo local.",
                "pruebas": "pytest test/test_runtime_local.py -q y verificación de /api/system/diagnostics",
                "mecanismo_reversion": "Deshabilitar liberación automática en app/services/local_chat.py o reiniciar el servicio.",
            })

        if models.get("cooldowns"):
            proposals.append({
                "id": "opt_provider_rotation",
                "auto_apply": False,
                "requiere_autorizacion": True,
                "diagnostico": "Uno o más proveedores LLM entraron en enfriamiento.",
                "evidencia": f"Proveedores afectados: {', '.join(models['cooldowns'])}",
                "cambio_propuesto": "Priorizar proveedor alternativo configurado o ajustar timeout por proveedor.",
                "riesgos": "Cambio leve en estilo o costo por token según proveedor alterno.",
                "pruebas": "pytest test/test_brain_router.py -q",
                "mecanismo_reversion": "Restaurar forced_brain=None o valores previos en .env.",
            })

        if recent_errors:
            top = recent_errors[0]
            proposals.append({
                "id": "opt_recent_error_review",
                "auto_apply": False,
                "requiere_autorizacion": True,
                "diagnostico": f"Error reciente registrado en {top['module']}.",
                "evidencia": f"{len(recent_errors)} incidencias en la muestra reciente. Revisar el módulo indicado.",
                "cambio_propuesto": "Inspeccionar traza con CodeAnalyzerService y aplicar parche controlado tras respaldo.",
                "riesgos": "Toda modificación de núcleo exige validación previa con pytest.",
                "pruebas": "pytest test/ -q",
                "mecanismo_reversion": "Copia automática en data/backups/code/*.bak antes de aplicar edición.",
            })

        guidance = {
            "opt_memory_trim": ("Reducir RAM en reposo", "Medir recarga y latencia en frío", "media"),
            "opt_provider_rotation": ("Reducir esperas fallidas", "Verificar precio y límite por consulta", "media"),
            "opt_recent_error_review": ("Evitar la repetición del error", "Reproducción y regresión aislada", "según traza"),
        }
        for proposal in proposals:
            benefit, effort, difficulty = guidance[proposal["id"]]
            proposal.update(beneficio=benefit, coste=effort, dificultad=difficulty,
                            plan=["Reproducir en una rama aislada", proposal["cambio_propuesto"],
                                  proposal["pruebas"], "Revisión antes de integrar"])
        return proposals

    def run_watchdog_check(self) -> Dict[str, Any]:
        """
        Bounded recovery supervisor:
        - Checks BackgroundWorker executor health and restarts once if dead (exponential backoff max 3 tries)
        - Purges expired short-term memories safely
        """
        from app.services.background_worker_service import background_worker
        from app.services.memory_service import memory_service

        now = time.monotonic()
        self._last_watchdog_run = now
        actions_taken: List[str] = []

        # Bounded worker recovery
        if getattr(background_worker, "_executor", None) is None:
            attempts = self._recovery_attempts.get("background_worker", 0)
            next_at = self._recovery_next_at.get("background_worker", 0.0)
            if attempts < 3 and now >= next_at:
                try:
                    background_worker.start()
                    actions_taken.append("background_worker_restarted")
                    self._recovery_attempts["background_worker"] = 0
                except Exception as exc:
                    self._recovery_attempts["background_worker"] = attempts + 1
                    self._recovery_next_at["background_worker"] = now + min(120.0, 5.0 * (2 ** attempts))
                    self.record_error("watchdog", f"Fallo reiniciando background_worker: {exc}", severity="alta")

        try:
            purged = memory_service.purge_expired()
            if purged > 0:
                actions_taken.append(f"purged_expired_memories:{purged}")
        except Exception as exc:
            self.record_error("watchdog", f"Error purgando memoria expirada: {exc}", severity="baja")

        return {
            "ok": True,
            "checked_at": datetime.now(timezone.utc).isoformat(),
            "actions_taken": actions_taken,
            "recovery_counters": dict(self._recovery_attempts),
        }


diagnostics_service = DiagnosticsService()
