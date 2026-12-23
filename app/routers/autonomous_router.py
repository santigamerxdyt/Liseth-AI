"""
FastAPI Router for LISETH 3.0 Autonomous Control Center.
Prefix: /api/autonomous (protected under HOST_ONLY_PREFIXES in app/main.py).
"""
from __future__ import annotations

import asyncio
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, Field

from app.autonomous.core import autonomous_core

router = APIRouter(prefix="/api/autonomous", tags=["autonomous"])


class AutonomyConfigRequest(BaseModel):
    autonomy_level: Optional[int] = Field(default=None, ge=1, le=4)
    paused: Optional[bool] = None
    keep_running_on_ui_close: Optional[bool] = None
    resource_saver_mode: Optional[bool] = None
    daily_token_budget: Optional[int] = Field(default=None, ge=0)
    per_agent_token_budget: Optional[int] = Field(default=None, ge=0)
    per_task_token_budget: Optional[int] = Field(default=None, ge=0)
    calls_per_minute_limit: Optional[int] = Field(default=None, ge=1, le=500)
    max_concurrent_tasks: Optional[int] = Field(default=None, ge=1, le=10)
    review_interval_seconds: Optional[int] = Field(default=None, ge=5, le=3600)
    allowed_agents: Optional[List[str]] = None
    notifications_muted: Optional[bool] = None
    quiet_hours_start: Optional[int] = Field(default=None, ge=0, le=23)
    quiet_hours_end: Optional[int] = Field(default=None, ge=0, le=23)
    notification_rate_limit_per_hour: Optional[int] = Field(default=None, ge=1, le=200)
    announce_urgent_by_voice: Optional[bool] = None


class FoldersRequest(BaseModel):
    folders: List[str] = Field(default_factory=list)


class GoalCreateRequest(BaseModel):
    title: str = Field(..., min_length=1, max_length=200)
    description: str = ""
    priority: int = Field(default=3, ge=1, le=5)
    project_id: str = ""
    due_date: Optional[str] = None
    completion_condition: str = "Criterio definido por el usuario."
    budget_tokens: int = Field(default=5000, ge=0)
    permissions: Optional[List[str]] = None
    review_interval_seconds: int = Field(default=3600, ge=60)
    metadata: Optional[Dict[str, Any]] = None


class GoalUpdateRequest(BaseModel):
    title: Optional[str] = None
    description: Optional[str] = None
    priority: Optional[int] = Field(default=None, ge=1, le=5)
    status: Optional[str] = None
    project_id: Optional[str] = None
    due_date: Optional[str] = None
    completion_condition: Optional[str] = None
    budget_tokens: Optional[int] = Field(default=None, ge=0)
    progress: Optional[float] = Field(default=None, ge=0.0, le=100.0)


class EventEmitRequest(BaseModel):
    event_type: str = Field(..., min_length=1, max_length=100)
    source: str = Field(default="manual", max_length=100)
    payload: Dict[str, Any] = Field(default_factory=dict)
    severity: str = "NORMAL"


class TaskEnqueueRequest(BaseModel):
    title: str = Field(..., min_length=1, max_length=200)
    description: str = ""
    goal_id: str = ""
    priority: int = Field(default=3, ge=1, le=5)
    assigned_agent: str = "supervisor"
    action_type: str = "diagnostics_check"
    params: Dict[str, Any] = Field(default_factory=dict)
    requires_approval: bool = False
    idempotency_key: Optional[str] = None


class ProjectRegisterRequest(BaseModel):
    name: str = Field(..., min_length=1, max_length=120)
    path: str = Field(..., min_length=1, max_length=500)
    enabled: bool = True
    notes: str = ""


class SkillStatusRequest(BaseModel):
    status: str


# ------------------------------------------------------------------
# Overview & Lifecycle Control
# ------------------------------------------------------------------
@router.get("/status")
async def get_autonomous_status():
    return await asyncio.to_thread(autonomous_core.get_status)


@router.get("/config")
async def get_autonomous_config():
    return {"ok": True, "config": autonomous_core.store.get_config()}


@router.post("/config")
async def update_autonomous_config(req: AutonomyConfigRequest):
    updates = req.model_dump(exclude_none=True)
    if "autonomy_level" in updates:
        autonomous_core.security.set_autonomy_level(updates.pop("autonomy_level"), actor="owner")
    cfg = autonomous_core.store.update_config(updates) if updates else autonomous_core.store.get_config()
    return {"ok": True, "config": cfg}


@router.post("/folders")
async def set_supervised_folders(req: FoldersRequest):
    try:
        validated = autonomous_core.events.set_supervised_folders(req.folders)
        return {"ok": True, "supervised_folders": validated}
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.post("/start")
async def start_autonomous_core():
    return await asyncio.to_thread(autonomous_core.start)


@router.post("/stop")
async def stop_autonomous_core():
    return await asyncio.to_thread(autonomous_core.stop)


@router.post("/pause")
async def pause_autonomous_core():
    return autonomous_core.pause()


@router.post("/resume")
async def resume_autonomous_core():
    return autonomous_core.resume()


@router.post("/emergency-stop")
async def emergency_stop_autonomous():
    return await asyncio.to_thread(autonomous_core.emergency_stop_all)


@router.post("/cycle")
async def trigger_single_cycle(max_tasks: int = Query(default=3, ge=1, le=10)):
    return await asyncio.to_thread(autonomous_core.run_cycle, max_tasks)


# ------------------------------------------------------------------
# Goals
# ------------------------------------------------------------------
@router.get("/goals")
async def list_goals(status: Optional[str] = None, project_id: Optional[str] = None):
    return {"ok": True, "goals": autonomous_core.goals.list_goals(status=status, project_id=project_id)}


@router.post("/goals")
async def create_goal(req: GoalCreateRequest):
    try:
        goal = autonomous_core.goals.create_goal(**req.model_dump())
        return {"ok": True, "goal": goal}
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.patch("/goals/{goal_id}")
async def update_goal(goal_id: str, req: GoalUpdateRequest):
    updated = autonomous_core.goals.update_goal(goal_id, req.model_dump(exclude_none=True))
    if not updated:
        raise HTTPException(status_code=404, detail="Objetivo no encontrado.")
    return {"ok": True, "goal": updated}


@router.delete("/goals/{goal_id}")
async def delete_goal(goal_id: str):
    if not autonomous_core.goals.delete_goal(goal_id):
        raise HTTPException(status_code=404, detail="Objetivo no encontrado.")
    return {"ok": True, "deleted": True, "id": goal_id}


@router.post("/goals/{goal_id}/plan")
async def plan_goal(goal_id: str):
    try:
        return await asyncio.to_thread(autonomous_core.plan_and_enqueue_goal, goal_id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


@router.post("/goals/{goal_id}/review")
async def review_goal(goal_id: str):
    try:
        return autonomous_core.goals.review_goal(goal_id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


# ------------------------------------------------------------------
# Tasks & Scheduler
# ------------------------------------------------------------------
@router.get("/tasks")
async def list_tasks(state: Optional[str] = None, goal_id: Optional[str] = None, limit: int = Query(default=100, ge=1, le=500)):
    return {"ok": True, "tasks": autonomous_core.scheduler.list_tasks(state=state, goal_id=goal_id, limit=limit)}


@router.post("/tasks")
async def enqueue_task(req: TaskEnqueueRequest):
    task = autonomous_core.scheduler.enqueue(**req.model_dump())
    return {"ok": True, "task": task}


@router.get("/tasks/{task_id}/history")
async def get_task_history(task_id: str):
    return {"ok": True, "history": autonomous_core.scheduler.get_history(task_id)}


@router.post("/tasks/{task_id}/{action}")
async def control_task(task_id: str, action: str):
    try:
        if action == "approve":
            task = autonomous_core.scheduler.approve(task_id)
        elif action == "pause":
            task = autonomous_core.scheduler.pause(task_id)
        elif action == "resume":
            task = autonomous_core.scheduler.resume(task_id)
        elif action == "cancel":
            task = autonomous_core.scheduler.cancel(task_id)
        else:
            raise HTTPException(status_code=400, detail=f"Acción de tarea inválida: {action}")
        return {"ok": True, "task": task}
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


# ------------------------------------------------------------------
# Events, Experiences, Diagnostics, Skills, Projects, Notifications, Audit
# ------------------------------------------------------------------
@router.get("/events")
async def list_events(event_type: Optional[str] = None, severity: Optional[str] = None, limit: int = 50):
    return {"ok": True, "events": autonomous_core.events.list_events(event_type=event_type, severity=severity, limit=limit)}


@router.post("/events")
async def emit_event(req: EventEmitRequest):
    return await asyncio.to_thread(
        autonomous_core.events.emit,
        req.event_type,
        req.source,
        req.payload,
        req.severity,
    )


@router.get("/experiences")
async def list_experiences(q: str = "", project_id: Optional[str] = None, verified_only: bool = False, limit: int = 30):
    return {
        "ok": True,
        "experiences": autonomous_core.memory.list_experiences(
            query=q, project_id=project_id, verified_only=verified_only, limit=limit
        ),
    }


@router.get("/agents")
async def list_autonomous_agents():
    return {"ok": True, "agents": autonomous_core.agents.list_agents()}


@router.get("/diagnostics")
async def run_autonomous_diagnostics():
    return await asyncio.to_thread(autonomous_core.diagnostics.run_check, True)


@router.get("/incidents")
async def list_incidents(status: Optional[str] = None, limit: int = 50):
    return {"ok": True, "incidents": autonomous_core.diagnostics.list_incidents(status=status, limit=limit)}


@router.post("/incidents/{incident_id}/resolve")
async def resolve_incident(incident_id: str):
    inc = autonomous_core.diagnostics.resolve_incident(incident_id)
    if not inc:
        raise HTTPException(status_code=404, detail="Incidente no encontrado.")
    return {"ok": True, "incident": inc}


@router.post("/self-heal")
async def run_safe_self_heal():
    return await asyncio.to_thread(autonomous_core.diagnostics.run_safe_self_heal)


@router.get("/skills")
async def list_autonomous_skills(status: Optional[str] = None):
    return {"ok": True, "skills": autonomous_core.skills.list_skills(status=status)}


@router.post("/skills/discover")
async def discover_skills():
    found = await asyncio.to_thread(autonomous_core.skills.discover_local_skills)
    return {"ok": True, "count": len(found), "skills": found}


@router.patch("/skills/{skill_id}")
async def update_skill_status(skill_id: str, req: SkillStatusRequest):
    try:
        updated = autonomous_core.skills.set_skill_status(skill_id, req.status)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    if not updated:
        raise HTTPException(status_code=404, detail="Skill no encontrada.")
    return {"ok": True, "skill": updated}


@router.get("/projects")
async def list_companion_projects():
    return {"ok": True, "projects": autonomous_core.companion.list_projects()}


@router.post("/projects")
async def register_companion_project(req: ProjectRegisterRequest):
    try:
        proj = autonomous_core.companion.register_project(**req.model_dump())
        return {"ok": True, "project": proj}
    except (PermissionError, ValueError) as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.post("/projects/{project_id}/scan")
async def scan_companion_project(project_id: str):
    try:
        return await asyncio.to_thread(autonomous_core.companion.scan_project, project_id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


@router.get("/notifications")
async def list_autonomous_notifications(unack_only: bool = False, limit: int = 50):
    return {"ok": True, "notifications": autonomous_core.notifications.list_notifications(unack_only=unack_only, limit=limit)}


@router.post("/notifications/{notif_id}/ack")
async def acknowledge_notification(notif_id: str):
    item = autonomous_core.notifications.acknowledge(notif_id)
    if not item:
        raise HTTPException(status_code=404, detail="Notificación no encontrada.")
    return {"ok": True, "notification": item}


@router.get("/audit")
async def get_autonomous_audit(limit: int = Query(default=100, ge=1, le=500)):
    return {"ok": True, "audit": autonomous_core.store.get_audit_log(limit=limit)}
