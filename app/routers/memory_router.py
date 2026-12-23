"""
API Router for Liseth Smart Memory & Dynamic Personality Configuration.
Prefixes:
- /api/memory/*
- /api/personality/*
"""
from __future__ import annotations

from typing import List, Optional
from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, Field

from app.services.memory_service import MEMORY_SCOPES, memory_service
from app.services.personality import personality_manager

router = APIRouter(tags=["memory_and_personality"])


class MemoryCreateRequest(BaseModel):
    content: str = Field(..., min_length=1, max_length=4000)
    scope: str = Field(default="long_term")
    project_id: Optional[str] = None
    tags: Optional[List[str]] = None
    importance: float = Field(default=0.5, ge=0.0, le=1.0)
    ttl_seconds: Optional[int] = Field(default=None, ge=1)
    force: bool = True


class MemoryUpdateRequest(BaseModel):
    content: Optional[str] = Field(default=None, min_length=1, max_length=4000)
    importance: Optional[float] = Field(default=None, ge=0.0, le=1.0)
    tags: Optional[List[str]] = None


class PersonalityUpdateRequest(BaseModel):
    profile: Optional[str] = None
    tone: Optional[str] = None
    creativity: Optional[str] = None
    formality: Optional[str] = None
    detail: Optional[str] = None
    closeness: Optional[str] = None
    humor: Optional[str] = None
    technical: Optional[str] = None
    auto_adapt: Optional[bool] = None
    active_project: Optional[str] = None


@router.get("/api/memory")
async def list_memories(
    q: str = Query(default=""),
    scope: Optional[str] = Query(default=None),
    project_id: Optional[str] = Query(default=None),
    include_global: bool = Query(default=True),
    limit: int = Query(default=50, ge=1, le=200),
):
    try:
        items = memory_service.search(
            query=q,
            scope=scope,
            project_id=project_id,
            include_global=include_global,
            limit=limit,
        )
        return {
            "ok": True,
            "scopes": list(MEMORY_SCOPES),
            "stats": memory_service.get_stats(),
            "memories": items,
        }
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.post("/api/memory")
async def create_memory(req: MemoryCreateRequest):
    try:
        res = memory_service.remember(
            content=req.content,
            scope=req.scope,
            project_id=req.project_id,
            tags=req.tags,
            importance=req.importance,
            ttl_seconds=req.ttl_seconds,
            force=req.force,
        )
        return res
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.patch("/api/memory/{memory_id}")
async def patch_memory(memory_id: str, req: MemoryUpdateRequest):
    updated = memory_service.update_memory(
        memory_id=memory_id,
        content=req.content,
        importance=req.importance,
        tags=req.tags,
    )
    if not updated:
        raise HTTPException(status_code=404, detail="Recuerdo no encontrado.")
    return {"ok": True, "memory": updated}


@router.delete("/api/memory/{memory_id}")
async def remove_memory(memory_id: str):
    deleted = memory_service.delete_memory(memory_id)
    if not deleted:
        raise HTTPException(status_code=404, detail="Recuerdo no encontrado.")
    return {"ok": True, "deleted": True, "id": memory_id}


@router.post("/api/memory/purge")
async def purge_expired_memories():
    removed = memory_service.purge_expired()
    return {"ok": True, "purged": removed}


@router.get("/api/personality")
async def get_personality_config():
    return {"ok": True, "personality": personality_manager.get_config()}


@router.post("/api/personality")
async def update_personality_config(req: PersonalityUpdateRequest):
    try:
        cfg = personality_manager.update_config(req.model_dump(exclude_none=True))
        return {"ok": True, "personality": cfg}
    except OSError:
        raise HTTPException(status_code=503, detail="No se pudo guardar el perfil.") from None
    except ValueError:
        raise HTTPException(status_code=400, detail="Configuración de personalidad inválida.") from None
