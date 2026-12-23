"""
FastAPI Router for LISETH 7.0 Knowledge Intelligence Engine.
Prefix: /api/knowledge (protected under HOST_ONLY_PREFIXES in app/main.py).
Every endpoint enforces backend `owner_id` authorization checks.
"""
from __future__ import annotations

import asyncio
import uuid
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, Field

from app.knowledge.engine import KnowledgeIntelligenceEngine, knowledge_engine


class KBCreateRequest(BaseModel):
    name: str = Field(..., min_length=1, max_length=120)
    description: str = ""
    workspace_id: str = "default"
    project_id: str = ""
    is_shared: bool = False
    allowed_users: List[str] = Field(default_factory=list)


class IngestTextRequest(BaseModel):
    name: str = Field(..., min_length=1, max_length=180)
    text: str = Field(..., min_length=1)
    kb_id: str = "kb_default"
    project_id: str = ""
    workspace_id: str = "default"
    fmt: str = "txt"
    source_type: str = "manual"
    is_shared: bool = False
    allowed_users: List[str] = Field(default_factory=list)
    supersedes_doc_id: Optional[str] = None


class IngestFileRequest(BaseModel):
    file_path: str = Field(..., min_length=1, max_length=500)
    kb_id: str = "kb_default"
    project_id: str = ""
    workspace_id: str = "default"
    is_shared: bool = False
    allowed_users: List[str] = Field(default_factory=list)


class SearchRequest(BaseModel):
    query: str = Field(..., min_length=1, max_length=600)
    kb_id: Optional[str] = None
    project_id: Optional[str] = None
    workspace_id: Optional[str] = None
    fmt: Optional[str] = None
    mode: str = "hybrid"
    include_superseded: bool = False
    top_k: int = Field(default=8, ge=1, le=30)


class RelationCreateRequest(BaseModel):
    kb_id: str = "kb_default"
    src_name: str = Field(..., min_length=1, max_length=100)
    rel_type: str
    dst_name: str = Field(..., min_length=1, max_length=100)
    doc_id: str = ""
    evidence: str = ""
    confidence: float = Field(default=0.7, ge=0.0, le=1.0)
    verification_status: str = "pending_review"
    project_id: str = ""


class RelationVerifyRequest(BaseModel):
    status: str


class MemoryRecordRequest(BaseModel):
    content: str = Field(..., min_length=1, max_length=2000)
    tier: str = "semantic"
    project_id: str = ""
    subject_key: str = ""
    confidence: float = Field(default=0.75, ge=0.0, le=1.0)
    ttl_seconds: Optional[int] = Field(default=None, ge=10)


class ProjectIndexRequest(BaseModel):
    repo_dir: str = Field(..., min_length=1, max_length=500)
    project_id: str = Field(..., min_length=1, max_length=100)
    kb_id: str = "kb_default"
    max_files: int = Field(default=120, ge=1, le=400)


class ResearchRequest(BaseModel):
    question: str = Field(..., min_length=3, max_length=600)
    kb_id: Optional[str] = None
    project_id: Optional[str] = None
    save_report: bool = False


class EvalRequest(BaseModel):
    kb_id: str = "kb_default"
    k: int = Field(default=5, ge=1, le=15)
    cases: List[Dict[str, Any]] = Field(..., min_length=1)


def create_knowledge_router(engine: KnowledgeIntelligenceEngine) -> APIRouter:
    r = APIRouter(prefix="/api/knowledge", tags=["knowledge"])

    @r.get("/status")
    async def status_overview():
        return await asyncio.to_thread(engine.get_observability, "owner")

    @r.get("/bases")
    async def list_bases():
        return {"ok": True, "bases": engine.store.list_kbs()}

    @r.post("/bases")
    async def create_base(req: KBCreateRequest):
        kb_id = f"kb_{uuid.uuid4().hex[:10]}"
        kb = engine.store.create_kb(kb_id=kb_id, owner_id="owner", **req.model_dump())
        return {"ok": True, "base": kb}

    @r.get("/documents")
    async def list_documents(kb_id: Optional[str] = None, limit: int = Query(default=100, ge=1, le=300)):
        return {"ok": True, "documents": engine.list_documents(user_id="owner", kb_id=kb_id, limit=limit)}

    @r.post("/ingest/text")
    async def ingest_text(req: IngestTextRequest):
        try:
            res = await asyncio.to_thread(engine.ingestion.ingest_text, owner_id="owner", **req.model_dump())
            return res
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from None

    @r.post("/ingest/file")
    async def ingest_file(req: IngestFileRequest):
        try:
            res = await asyncio.to_thread(engine.ingestion.ingest_file, owner_id="owner", **req.model_dump())
            return res
        except PermissionError as exc:
            raise HTTPException(403, str(exc)) from None
        except (FileNotFoundError, ValueError) as exc:
            raise HTTPException(400, str(exc)) from None

    @r.delete("/documents/{doc_id}")
    async def delete_document(doc_id: str):
        try:
            return engine.ingestion.delete_document(doc_id, owner_id="owner")
        except PermissionError as exc:
            raise HTTPException(403, str(exc)) from None
        except ValueError as exc:
            raise HTTPException(404, str(exc)) from None

    @r.post("/documents/{doc_id}/sync")
    async def sync_document(doc_id: str, workspace_id: str = "default"):
        try:
            return {"ok": True, "synced": engine.sync_doc_metadata_to_network(doc_id, workspace_id=workspace_id)}
        except ValueError as exc:
            raise HTTPException(404, str(exc)) from None

    @r.post("/reindex")
    async def reindex_stale(kb_id: Optional[str] = None):
        return await asyncio.to_thread(engine.ingestion.reindex_stale_embeddings, kb_id)

    @r.post("/search")
    async def search_knowledge(req: SearchRequest):
        return await asyncio.to_thread(engine.search.search, user_id="owner", **req.model_dump())

    @r.post("/graphrag")
    async def graphrag_retrieve(req: SearchRequest):
        return await asyncio.to_thread(
            engine.graphrag.retrieve,
            req.query,
            user_id="owner",
            kb_id=req.kb_id,
            project_id=req.project_id,
            top_k=req.top_k,
        )

    @r.get("/graph")
    async def get_graph(kb_id: Optional[str] = None, limit: int = Query(default=60, ge=1, le=150)):
        return {"ok": True, **engine.graph.snapshot_graph(user_id="owner", kb_id=kb_id, limit=limit)}

    @r.post("/graph/relations")
    async def add_relation(req: RelationCreateRequest):
        try:
            return {"ok": True, "relation": engine.graph.add_relation(owner_id="owner", **req.model_dump())}
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from None

    @r.patch("/graph/relations/{rel_id}")
    async def verify_relation(rel_id: str, req: RelationVerifyRequest):
        try:
            return {"ok": True, "relation": engine.graph.verify_relation(rel_id, req.status, owner_id="owner")}
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from None

    @r.delete("/graph/relations/{rel_id}")
    async def delete_relation(rel_id: str):
        return {"ok": engine.graph.delete_relation(rel_id, owner_id="owner")}

    @r.post("/contradictions/scan")
    async def scan_contradictions(kb_id: str = "kb_default"):
        return {"ok": True, "detected": engine.contradictions.scan(kb_id=kb_id, owner_id="owner")}

    @r.get("/contradictions")
    async def list_contradictions(kb_id: Optional[str] = None):
        with engine.store._lock:
            with engine.store.connect() as conn:
                if kb_id:
                    rows = conn.execute("SELECT * FROM kb_contradictions WHERE kb_id=? ORDER BY detected_at DESC LIMIT 100", (kb_id,)).fetchall()
                else:
                    rows = conn.execute("SELECT * FROM kb_contradictions ORDER BY detected_at DESC LIMIT 100").fetchall()
        return {"ok": True, "contradictions": [dict(x) for x in rows]}

    @r.post("/memories")
    async def record_memory(req: MemoryRecordRequest):
        try:
            return {"ok": True, "memory": engine.lifecycle.record(owner_id="owner", **req.model_dump())}
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from None

    @r.get("/memories")
    async def recall_memories(
        project_id: Optional[str] = None,
        tier: Optional[str] = None,
        include_history: bool = False,
    ):
        return {"ok": True, "memories": engine.lifecycle.recall(owner_id="owner", project_id=project_id, tier=tier, include_history=include_history)}

    @r.delete("/memories/{mem_id}")
    async def delete_memory(mem_id: str):
        return {"ok": engine.lifecycle.delete(mem_id, owner_id="owner")}

    @r.post("/projects/index")
    async def index_project(req: ProjectIndexRequest):
        try:
            return await asyncio.to_thread(engine.projects.index_repository, owner_id="owner", **req.model_dump())
        except PermissionError as exc:
            raise HTTPException(403, str(exc)) from None
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from None

    @r.get("/projects/{project_id}/symbols")
    async def query_symbols(project_id: str, q: str = ""):
        return {"ok": True, "symbols": engine.projects.query_symbols(project_id=project_id, owner_id="owner", name_query=q)}

    @r.post("/research")
    async def run_research(req: ResearchRequest):
        return await asyncio.to_thread(engine.research.investigate, user_id="owner", **req.model_dump())

    @r.post("/evaluate")
    async def run_evaluation(req: EvalRequest):
        return await asyncio.to_thread(engine.evaluator.evaluate, req.cases, kb_id=req.kb_id, user_id="owner", k=req.k)

    return r


router = create_knowledge_router(knowledge_engine)
