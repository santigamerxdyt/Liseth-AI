"""
Brain Router API Endpoints for JARVIS / Liseth.
Routes chat requests to the dual AI brains (Gemini primary, Claude failover),
tracks token metrics, and reports brain status.
"""
import asyncio
import logging
import time
from typing import Any, Dict, List, Optional
from pydantic import BaseModel, Field
from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from app.core.models import ProjectMemory

from app.core.auth import is_owner_or_creator_authenticated
from app.core.database import get_db
from app.services.brain_router import brain_router
from app.services.personality import Personality
from app.services.intelligence import context_for, observations, response_checks, standalone_calculation
from app.services.local_chat import standalone_numeric_output, standalone_reschedule
from app.services.closed_reasoning import standalone_exercise
from app.services.projects import chat_state

logger = logging.getLogger("jarvis.brain_router")

router = APIRouter(prefix="/api/brain", tags=["brain"])


class ChatRequest(BaseModel):
    contents: Optional[List[Dict[str, Any]]] = None
    prompt: Optional[str] = None
    systemInstruction: Optional[str] = None
    apiKey: Optional[str] = None
    tools: Optional[List[Dict[str, Any]]] = None
    personality: Optional[Personality] = None
    project: Optional[str] = Field(default=None, min_length=1, max_length=80)
    conversationId: Optional[str] = Field(default=None, max_length=100)


class ForceBrainRequest(BaseModel):
    brain: Optional[str] = Field(None, description="'gemini', 'claude' o null")


@router.post("/chat")
async def chat_endpoint(
    req: ChatRequest,
    request: Request = None,
    db: AsyncSession = Depends(get_db),
):
    """
    Unified chat endpoint.
    Attempts primary brain (Gemini with automatic model fallback).
    If Gemini is unavailable, automatically fails over to Claude.
    """
    try:
        from app.services.soul_service import soul_service
        from app.services.personality import personality_manager
        started = time.perf_counter()
        from app.ops.runtime import ACTIVE
        allow_host_tools = bool(request and is_owner_or_creator_authenticated(request))
        message = req.prompt or ""
        if not message:
            for turn in reversed(req.contents or []):
                if turn.get("role") == "user":
                    message = " ".join(p["text"] for p in turn.get("parts", [])
                                       if isinstance(p, dict) and isinstance(p.get("text"), str))
                    break
        project, notes = None, []
        if allow_host_tools and (not ACTIVE or ACTIVE["memory"]):
            if "project" in req.model_fields_set:
                project = (req.project or "").strip() or None
            else:
                project = ((req.personality and req.personality.active_project)
                           or personality_manager.current.active_project or "").strip() or None
        if project:
            notes = list(await db.scalars(select(ProjectMemory.note).where(ProjectMemory.project == project)
                                          .order_by(ProjectMemory.id.desc()).limit(32)))
        state = await asyncio.to_thread(chat_state, project) if project else None
        context, hint = context_for(message, project, notes, req.contents, state)
        enriched_system_instruction = soul_service.build_system_instruction(
            req.systemInstruction, owner=allow_host_tools, message=message, personality=req.personality,
            project=project or "",
        )
        if hint:
            enriched_system_instruction += "\n" + hint

        user_gemini_key = None if ACTIVE else (req.apiKey or "").strip() or None
        user_claude_key = None
        user_groq_key = None
        user_openai_key = None

        if request and db and not ACTIVE:
            try:
                from app.services.saas_service import saas_service
                user = await saas_service.get_current_user_optional(request, db)
                if user:
                    u_keys = saas_service.get_user_decrypted_api_keys(user)
                    if not user_gemini_key and u_keys.get("gemini_api_key"):
                        user_gemini_key = u_keys.get("gemini_api_key")
                    user_claude_key = u_keys.get("anthropic_api_key")
                    user_groq_key = u_keys.get("groq_api_key")
                    user_openai_key = u_keys.get("openai_api_key")
            except Exception as e:
                logger.debug("Consulta de credenciales omitida (%s)", type(e).__name__)

        res = await brain_router.generate_response(
            prompt=req.prompt,
            contents=req.contents,
            system_prompt=enriched_system_instruction,
            tools=req.tools,
            api_key_gemini=user_gemini_key,
            api_key_claude=user_claude_key,
            api_key_groq=user_groq_key,
            api_key_openai=user_openai_key,
            allow_host_tools=allow_host_tools,
            use_host_providers=allow_host_tools,
            standalone_local=bool(not req.systemInstruction and not project and not req.tools
                                  and not (req.prompt and req.contents) and len(req.contents or []) <= 1
                                  and (standalone_numeric_output(message) or standalone_calculation(message)
                                       or standalone_reschedule(message) or standalone_exercise(message))),
            user_id="desktop-owner" if allow_host_tools and req.conversationId else None,
            project=project, conversation_id=req.conversationId, intent=context["intent"],
        )

        checks = response_checks(message, res, context)
        observation = observations.record(started, context, checks, res)
        return {
            "ok": True,
            "context": context, "qualityChecks": checks, "runId": observation["runId"],
            "text": res["text"],
            "brainUsed": res["brain"],
            "failoverNotice": res.get("failover", False),
            "usage": res.get("usage", {}),
            "model": res.get("model", ""),
            "executedTools": res.get("executedTools", []),
            "requiresConfirmation": bool(res.get("confirmations")),
            "confirmation": next(iter(res.get("confirmations", [])), None),
            "confirmations": res.get("confirmations", []),
        }
    except ValueError as ve:
        # Token limit exceeded or validation error
        logger.warning("Solicitud de chat no válida (%s)", type(ve).__name__)
        return {
            "ok": False,
            "error": "invalid_chat",
            "text": "Comprueba el formato y la longitud del mensaje.",
        }
    except Exception as e:
        logger.error("Error procesando chat (%s)", type(e).__name__)
        return {
            "ok": False,
            "error": "chat_failed",
            "text": "No se pudo obtener respuesta del modelo.",
        }


@router.get("/status")
@router.get("/stats")
async def get_brain_stats():
    """Returns token consumption, limits, and active brain stats."""
    return {
        "ok": True,
        "activeBrain": brain_router.active_brain,
        "activeModel": brain_router.active_model,
        "activeGeminiModel": brain_router.active_gemini_model,
        "forcedBrain": brain_router.forced_brain,
        "lastFailover": brain_router.last_failover,
        "stats": brain_router.stats,
    }


@router.get("/test-models")
async def test_models_endpoint(request: Request):
    """
    Checks candidate models one by one against the Google API,
    finds the first working model, and returns the verification report.
    """
    from app.config import settings
    if not is_owner_or_creator_authenticated(request):
        raise HTTPException(status_code=403, detail="Se requiere la sesión del propietario.")
    api_key = request.headers.get("x-goog-api-key") or settings.GEMINI_API_KEY
    if not api_key:
        raise HTTPException(status_code=400, detail="No hay API key de Gemini para comprobar.")

    results = await brain_router.probe_candidate_models(api_key)
    return {
        "ok": True,
        "activeModel": brain_router.active_gemini_model,
        "results": results,
    }


@router.post("/switch")
@router.post("/force")
async def force_brain(req: ForceBrainRequest, request: Request):
    """Forces the active brain to a specific provider or returns to auto (CREATOR / Owner only)."""
    if not is_owner_or_creator_authenticated(request):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Acceso denegado: Solo el propietario CREATOR puede forzar el cerebro global del servidor.",
        )
    if req.brain in ["gemini", "claude", "openai", "groq", "ollama", "qwen-local", None]:
        brain_router.forced_brain = req.brain
        return {
            "ok": True,
            "forcedBrain": brain_router.forced_brain,
            "message": f"Cerebro fijado a: {brain_router.forced_brain or 'Automático (Failover)'}",
        }
    raise HTTPException(status_code=400, detail="Proveedor no reconocido.")


class SoulUpdateRequest(BaseModel):
    content: str


class MemoryAddRequest(BaseModel):
    note: str
    target: str = "memory"


@router.get("/soul")
async def get_soul_endpoint(request: Request):
    """Returns the current SOUL identity and active memories."""
    from app.services.soul_service import soul_service
    if not is_owner_or_creator_authenticated(request):
        raise HTTPException(status_code=403, detail="Se requiere la sesión del propietario.")
    return {
        "ok": True,
        "soul": soul_service.get_soul(),
        "userMemory": soul_service.get_user_memory(),
        "systemMemory": soul_service.get_system_memory(),
    }


@router.post("/soul")
async def update_soul_endpoint(req: SoulUpdateRequest, request: Request):
    """Updates the contents of SOUL.md (CREATOR / Owner only)."""
    if not is_owner_or_creator_authenticated(request):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Acceso denegado: Solo el propietario CREATOR puede modificar SOUL.md.",
        )
    from app.services.soul_service import soul_service
    success = soul_service.save_soul(req.content)
    if not success:
        raise HTTPException(status_code=500, detail="No se pudo guardar el archivo SOUL.md")
    return {"ok": True, "message": "SOUL.md actualizado correctamente."}


@router.post("/memories/remember")
async def add_memory_endpoint(req: MemoryAddRequest, request: Request):
    """Appends a new memory note to USER.md or MEMORY.md (CREATOR / Owner only)."""
    if not is_owner_or_creator_authenticated(request):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Acceso denegado: Usa /api/saas/memories para tu cerebro de memoria personal.",
        )
    from app.services.soul_service import soul_service
    success = soul_service.append_memory(req.note, req.target)
    if not success:
        raise HTTPException(status_code=500, detail="No se pudo guardar la nota de memoria")
    return {"ok": True, "message": f"Nota guardada en memoria ({req.target})."}


@router.get("/skills")
async def get_skills_endpoint():
    """Lists all modular skills discovered in skills/*/SKILL.md."""
    from app.services.soul_service import soul_service
    return {
        "ok": True,
        "skills": soul_service.list_skills(),
    }


class ProjectNote(BaseModel):
    note: str = Field(min_length=1, max_length=512, pattern=r"\S")


@router.get("/memories/projects/{project}")
async def project_notes(project: str, q: str = "", db: AsyncSession = Depends(get_db)):
    statement = select(ProjectMemory).where(ProjectMemory.project == project)
    if q:
        statement = statement.where(ProjectMemory.note.contains(q, autoescape=True))
    rows = await db.scalars(statement.order_by(ProjectMemory.id.desc()).limit(100))
    return {"notes": [{"id": row.id, "note": row.note} for row in rows]}


@router.post("/memories/projects/{project}")
async def add_project_note(project: str, data: ProjectNote, db: AsyncSession = Depends(get_db)):
    if len(project) > 80:
        raise HTTPException(422, "El nombre del proyecto supera 80 caracteres.")
    row = ProjectMemory(project=project, note=data.note.strip())
    db.add(row)
    await db.commit()
    return {"id": row.id, "note": row.note}


@router.put("/memories/projects/{project}/{note_id}")
@router.delete("/memories/projects/{project}/{note_id}")
async def change_project_note(project: str, note_id: int, request: Request, data: Optional[ProjectNote] = None,
                              db: AsyncSession = Depends(get_db)):
    row = await db.get(ProjectMemory, note_id)
    if row is None or row.project != project:
        raise HTTPException(404, "Recuerdo no encontrado.")
    if request.method == "DELETE":
        await db.delete(row)
    elif data:
        row.note = data.note.strip()
    else:
        raise HTTPException(422, "Se necesita el texto actualizado.")
    await db.commit()
    return {"ok": True}
