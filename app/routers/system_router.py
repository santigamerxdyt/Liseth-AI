"""
System API Router for JARVIS / Liseth.
Provides status, hardware telemetry, process management, audited Windows execution,
personalization configuration synchronization, network interfaces, and persistent chat history.
"""
import logging
import socket
from typing import Any, Dict, List, Optional
from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy import select, delete

from app.config import settings
from app.connectors.system_connector import system_connector
from app.core.database import AsyncSessionLocal
from app.core.models import ChatMessage, UserProfile
from app.services.brain_router import brain_router
from app.services.soul_service import soul_service

logger = logging.getLogger("jarvis.system_router")

router = APIRouter(prefix="/api", tags=["system"])


def get_local_interfaces() -> List[Dict[str, str]]:
    """Discovers LAN IP addresses for network and mobile PWA access."""
    ips = []
    try:
        hostname = socket.gethostname()
        for ip in socket.gethostbyname_ex(hostname)[2]:
            if not ip.startswith("127."):
                ips.append({"address": ip, "interface": "LAN / Wi-Fi"})
    except Exception:
        pass
    return ips


class HistorySaveRequest(BaseModel):
    history: List[Dict[str, Any]] = Field(max_length=256)


class ConfigSaveRequest(BaseModel):
    apiKey: Optional[str] = None
    elevenLabsKey: Optional[str] = None
    openAiKey: Optional[str] = None
    voiceSettings: Optional[Dict[str, Any]] = None
    # User personalization
    userName: Optional[str] = None
    userTitle: Optional[str] = None
    userTone: Optional[str] = None
    customGreeting: Optional[str] = None
    theme: Optional[str] = None
    sphereStyle: Optional[str] = None


class SystemExecuteRequest(BaseModel):
    action: str
    params: Dict[str, Any] = {}


@router.get("/status")
async def system_status():
    """
    Returns server status, port, active model, and network IPs.
    Allows frontend to recognize server connectivity.
    """
    return {
        "ok": True,
        "status": "online",
        "system": "JARVIS / Liseth",
        "version": "2.0.0",
        "port": settings.PORT,
        "activeBrain": brain_router.active_brain,
        "activeModel": brain_router.active_model,
        "hasApiKey": bool(settings.GEMINI_API_KEY),
        "localIPs": get_local_interfaces(),
    }


@router.get("/config")
async def get_config():
    """Returns general configuration, personalization settings, and active brain metadata."""
    from app.ops.runtime import ACTIVE
    personalization = {
        "userTitle": "Señor Santiago",
        "userName": "Santiago",
        "userTone": "formal",
        "customGreeting": "A sus órdenes, Señor Santiago. Todos los sistemas en línea.",
        "theme": "arc_cyan",
        "sphereStyle": "arc_reactor",
    }

    # Fetch persisted preferences from SQLite
    async with AsyncSessionLocal() as session:
        try:
            res = await session.execute(select(UserProfile).where(UserProfile.id == 1))
            profile = res.scalar_one_or_none()
            if profile:
                prefs = profile.preferences or {}
                personalization["userTitle"] = prefs.get("userTitle", profile.nickname or "Señor Santiago")
                personalization["userName"] = profile.name or "Santiago"
                personalization["userTone"] = prefs.get("userTone", "formal")
                personalization["customGreeting"] = prefs.get("customGreeting", personalization["customGreeting"])
                personalization["theme"] = prefs.get("theme", "arc_cyan")
                personalization["sphereStyle"] = prefs.get("sphereStyle", "arc_reactor")
        except Exception as e:
            logger.warning(f"Error cargando personalización de BD: {e}")

    return {
        "ok": True,
        "apiKeyConfigured": bool(settings.GEMINI_API_KEY),
        "activeBrain": brain_router.active_brain,
        "activeModel": brain_router.active_model,
        "personalization": personalization,
        "voiceSettings": {
            "enabled": not ACTIVE or ACTIVE["voice"] != "off",
            "provider": "edge" if not ACTIVE or ACTIVE["voice"] == "online" else ACTIVE["voice"],
            "voiceId": "es-CO-SalomeNeural",
            "pitch": "+20Hz",
            "rate": "+10%",
        },
    }


@router.post("/config")
async def save_config(req: ConfigSaveRequest):
    """Saves user voice settings, API keys, and personalization preferences."""
    async with AsyncSessionLocal() as session:
        try:
            res = await session.execute(select(UserProfile).where(UserProfile.id == 1))
            profile = res.scalar_one_or_none()
            if not profile:
                profile = UserProfile(id=1, name="Santiago", nickname="Señor Santiago", preferences={})
                session.add(profile)

            prefs = dict(profile.preferences or {})
            if req.userTitle is not None:
                prefs["userTitle"] = req.userTitle.strip()
                profile.nickname = req.userTitle.strip()
            if req.userName is not None:
                prefs["userName"] = req.userName.strip()
                profile.name = req.userName.strip()
            if req.userTone is not None:
                prefs["userTone"] = req.userTone
            if req.customGreeting is not None:
                prefs["customGreeting"] = req.customGreeting
            if req.theme is not None:
                prefs["theme"] = req.theme
            if req.sphereStyle is not None:
                prefs["sphereStyle"] = req.sphereStyle

            profile.preferences = prefs
            await session.commit()

            # If userTitle changed, reflect in USER.md memory
            if req.userTitle:
                soul_service.append_memory(f"Trato preferido actualizado a: {req.userTitle.strip()}", target="user")

            return {
                "ok": True,
                "message": "Configuración y personalización actualizadas correctamente.",
                "preferences": prefs,
            }
        except Exception as e:
            await session.rollback()
            logger.error(f"Error guardando configuración: {e}")
            raise HTTPException(status_code=500, detail="Error guardando configuración en base de datos.")


@router.get("/system/info")
async def get_system_telemetry():
    """Returns hardware telemetry and OS status from the user's PC."""
    try:
        info = await system_connector.get_system_info()
        return {"ok": True, "data": info}
    except Exception as e:
        logger.error(f"Error obteniendo información de sistema: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/system/processes")
async def get_system_processes(limit: int = Query(50, ge=1, le=200), filter: Optional[str] = None):
    """Lists running processes with CPU/memory consumption."""
    try:
        processes = await system_connector.list_processes(limit=limit, filter_name=filter)
        return {"ok": True, "count": len(processes), "processes": processes}
    except Exception as e:
        logger.error(f"Error listando procesos: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/system/search")
async def search_system_files(
    q: str = Query(..., min_length=1),
    path: str = Query(".", description="Ruta base para buscar"),
    limit: int = Query(50, ge=1, le=200)
):
    """Searches files by name or extension on Santiago's PC for the Dynamic Viewer."""
    try:
        results = await system_connector.search_files(query=q, root_path=path, max_results=limit)
        return {"ok": True, "data": results}
    except Exception as e:
        logger.error(f"Error buscando archivos: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/system/read")
async def read_system_file(
    path: str = Query(..., description="Ruta del archivo a leer"),
    max_bytes: int = Query(250000, ge=100, le=1000000)
):
    """Reads file content safely from the local system for the Dynamic Viewer."""
    try:
        file_data = await system_connector.read_file(path=path, max_bytes=max_bytes)
        return {"ok": True, "data": file_data}
    except Exception as e:
        logger.error(f"Error leyendo archivo de sistema: {e}")
        raise HTTPException(status_code=400, detail=str(e))



@router.post("/system/execute")
async def execute_system_action(req: SystemExecuteRequest):
    """
    Executes or requests confirmation for Windows PC actions:
    - Commands (system_run_command)
    - Applications (system_open_app)
    - Files (system_write_file, system_delete_file, system_read_file)
    - Processes (system_kill_process)
    - Telemetry (system_get_info)

    Modifying/executing actions require explicit user confirmation.
    """
    try:
        result = await system_connector.execute_action(req.action, req.params)
        return result
    except Exception as e:
        logger.error(f"Error en ejecución de acción de sistema '{req.action}': {e}")
        raise HTTPException(status_code=400, detail=str(e))


@router.get("/history")
async def get_chat_history():
    """Retrieves full conversation history from SQLite WAL database."""
    async with AsyncSessionLocal() as session:
        result = await session.execute(
            select(ChatMessage).where(ChatMessage.session_id == "default").order_by(ChatMessage.id.asc())
        )
        messages = result.scalars().all()
        history = [{"role": msg.role, "parts": msg.parts} for msg in messages]
        return {
            "ok": True,
            "history": history,
        }


@router.post("/history")
async def save_chat_history(req: HistorySaveRequest):
    """Saves conversation history to SQLite WAL database."""
    async with AsyncSessionLocal() as session:
        try:
            # Clear default session messages and save latest conversation
            await session.execute(
                delete(ChatMessage).where(ChatMessage.session_id == "default")
            )
            for item in req.history:
                msg = ChatMessage(
                    session_id="default",
                    role=item.get("role", "user"),
                    parts=item.get("parts", [{"text": ""}]),
                )
                session.add(msg)
            await session.commit()
            return {"ok": True, "savedCount": len(req.history)}
        except Exception as e:
            await session.rollback()
            logger.error(f"Error guardando historial: {e}")
            raise HTTPException(status_code=500, detail="Error guardando historial en la base de datos.")


class DndToggleRequest(BaseModel):
    enabled: Optional[bool] = None


@router.get("/system/dnd")
async def get_dnd_status():
    """Returns the current state of Do Not Disturb (DND) / Modo No Molestar."""
    from app.services.heartbeat_service import heartbeat_service
    return {"ok": True, "dnd": heartbeat_service.gatekeeper.dnd_mode}


@router.post("/system/dnd")
async def set_dnd_status(req: DndToggleRequest):
    """Enables, disables, or toggles Do Not Disturb."""
    from app.services.heartbeat_service import heartbeat_service
    if req.enabled is None:
        new_state = heartbeat_service.gatekeeper.toggle_dnd()
    else:
        if req.enabled:
            heartbeat_service.gatekeeper.enable_dnd()
        else:
            heartbeat_service.gatekeeper.disable_dnd()
        new_state = heartbeat_service.gatekeeper.dnd_mode
    return {"ok": True, "dnd": new_state}


class OptimizeRamRequest(BaseModel):
    targetProcess: Optional[str] = None


@router.post("/system/optimize-ram")
async def optimize_ram_endpoint(req: OptimizeRamRequest = OptimizeRamRequest()):
    """Triggers system RAM optimization and working set flushing."""
    from app.actions.system_monitor import optimize_memory
    msg = optimize_memory(req.targetProcess)
    return {"ok": True, "message": msg}


class CalendarAddRequest(BaseModel):
    summary: str
    startTime: str
    endTime: Optional[str] = None
    meetingLink: Optional[str] = None
    description: Optional[str] = None


@router.get("/system/calendar")
async def get_calendar_events(date: Optional[str] = None):
    """Returns agenda and calendar meetings."""
    from app.services.calendar_service import calendar_service
    events = calendar_service.list_events(date)
    return {"ok": True, "events": events, "count": len(events)}


@router.post("/system/calendar")
async def add_calendar_event(req: CalendarAddRequest):
    """Schedules a new meeting or event."""
    from app.services.calendar_service import calendar_service
    event = calendar_service.add_event(
        summary=req.summary,
        start_time=req.startTime,
        end_time=req.endTime,
        meeting_link=req.meetingLink,
        description=req.description,
    )
    return {"ok": True, "event": event}


class DeepWorkRequest(BaseModel):
    action: str = "start"
    duration: Optional[int] = 50
    task: Optional[str] = ""


@router.get("/system/deep-work")
async def get_deep_work_status():
    """Returns the current state of deep work / pomodoro session."""
    from app.actions.deep_work import deep_work_manager
    return {"ok": True, "data": deep_work_manager.get_status()}


@router.post("/system/deep-work")
async def manage_deep_work(req: DeepWorkRequest):
    """Starts, stops, or checks deep work focus session."""
    from app.actions.deep_work import deep_work_manager
    act = req.action.lower()
    if act in ["start", "iniciar", "activar"]:
        res = deep_work_manager.start_session(duration_minutes=req.duration or 50, task=req.task or "")
    elif act in ["stop", "cancel", "terminar", "detener"]:
        res = deep_work_manager.stop_session()
    else:
        res = deep_work_manager.get_status()
    return {"ok": True, "data": res}


class SystemShutdownRequest(BaseModel):
    delaySeconds: Optional[float] = 1.5


@router.post("/system/shutdown")
async def shutdown_system_endpoint(req: SystemShutdownRequest = SystemShutdownRequest()):
    """Triggers graceful closure of the Liseth application and background services."""
    from app.actions.system_shutdown import shutdown_liseth
    msg = shutdown_liseth(delay_seconds=req.delaySeconds or 1.5)
    return {"ok": True, "message": msg}


class BackgroundTaskCreateRequest(BaseModel):
    title: str = Field(min_length=1, max_length=240)
    description: Optional[str] = ""
    notifyUser: Optional[bool] = True


@router.get("/system/tasks/background")
async def list_background_tasks(status: Optional[str] = None):
    """Lists all active and completed background autonomous tasks."""
    from app.services.background_worker_service import background_worker
    tasks = background_worker.list_tasks(status=status)
    return {"ok": True, "data": [t.to_dict() for t in tasks], "summary": background_worker.get_summary()}


@router.post("/system/tasks/background")
async def create_background_task(req: BackgroundTaskCreateRequest):
    """Enqueues an autonomous background task."""
    from app.services.background_worker_service import background_worker

    def _background_job():
        from app.services.commitment_service import commitment_service
        record = commitment_service.add_commitment(text=req.title + (" — " + req.description if req.description else ""))
        return f"Pendiente registrado: {record['id']}"

    task = background_worker.submit_task(
        title=req.title,
        func=_background_job,
        description=req.description or "",
        notify_user=bool(req.notifyUser)
    )
    return {"ok": True, "task": task.to_dict()}


@router.delete("/system/tasks/background/{task_id}")
async def cancel_background_task(task_id: str):
    """Cancels a background task by ID."""
    from app.services.background_worker_service import background_worker
    ok = background_worker.cancel_task(task_id)
    if not ok:
        raise HTTPException(status_code=404, detail="Tarea no encontrada o ya finalizada.")
    return {"ok": True, "message": f"Tarea {task_id} cancelada exitosamente."}


class RoutineExecuteRequest(BaseModel):
    routine: str = "morning"


@router.get("/system/routines")
async def get_routines_endpoint():
    """Returns available automated routines and recent execution history."""
    from app.services.routine_engine import routine_engine
    return {
        "ok": True,
        "routines": routine_engine.list_available_routines(),
        "history": [
            {
                "routine": h.routine_name,
                "started_at": h.started_at,
                "completed_at": h.completed_at,
                "success": h.success,
                "summary": h.summary,
            }
            for h in routine_engine.get_history()
        ]
    }


@router.post("/system/routines/execute")
async def execute_routine_endpoint(req: RoutineExecuteRequest):
    """Executes a routine on demand."""
    from app.services.routine_engine import routine_engine
    result = routine_engine.execute_routine(req.routine)
    return {
        "ok": True,
        "success": result.success,
        "summary": result.summary,
        "step_results": [
            {
                "step_name": s.step_name,
                "success": s.success,
                "output": s.output,
                "duration_seconds": round(s.duration_seconds, 2)
            }
            for s in result.step_results
        ]
    }


@router.get("/system/debrief")
async def get_daily_debrief_endpoint():
    """Returns today's executive debrief and activity log."""
    from app.services.daily_debrief_service import daily_debrief_service
    entries = daily_debrief_service.get_entries(limit=50)
    summary = daily_debrief_service.generate_debrief()
    return {
        "ok": True,
        "summary": summary,
        "entries": [e.to_dict() for e in entries],
    }


@router.get("/system/diagnostics/errors")
async def get_diagnostics_errors(limit: int = Query(50, ge=1, le=200)):
    """Returns recent runtime errors captured by centralized telemetry."""
    from app.services.diagnostics_service import diagnostics_service
    return {"ok": True, "errors": diagnostics_service.get_recent_errors(limit=limit)}


@router.delete("/system/diagnostics/errors")
async def clear_diagnostics_errors():
    """Clears buffered runtime error entries."""
    from app.services.diagnostics_service import diagnostics_service
    cleared = diagnostics_service.clear_errors()
    return {"ok": True, "cleared": cleared}


@router.get("/system/diagnostics/proposals")
async def get_optimization_proposals():
    """Returns structured 6-field manual-approval optimization proposals."""
    from app.services.diagnostics_service import diagnostics_service
    subsystems = diagnostics_service.collect_subsystem_health(storage_ready=True)
    return {
        "ok": True,
        "reports": diagnostics_service.build_structured_reports(subsystems),
        "proposals": diagnostics_service.generate_optimization_proposals(subsystems),
    }


@router.post("/system/diagnostics/watchdog")
async def trigger_watchdog_recovery():
    """Runs a bounded watchdog verification and recovery pass."""
    from app.services.diagnostics_service import diagnostics_service
    return diagnostics_service.run_watchdog_check()





