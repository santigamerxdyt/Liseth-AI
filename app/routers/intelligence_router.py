"""
FastAPI Router for LISETH 8.0 Personal Intelligence Center & Firebase Control Center.
Prefixes: /api/intelligence/* and /api/firebase/* (both under HOST_ONLY_PREFIXES).
"""
from __future__ import annotations

import asyncio
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from app.integrations.firebase_bridge import FirebaseTokenVerificationError, firebase_bridge
from app.intelligence.engine import PersonalIntelligenceEngine, personal_intelligence


class DecisionCreateRequest(BaseModel):
    title: str = Field(..., min_length=1, max_length=180)
    situation: str = Field(..., min_length=1, max_length=1200)
    project_id: str = ""
    decision_kind: str = "operational"
    alternatives: List[Dict[str, Any]] = Field(..., min_length=1)
    criteria_weights: Optional[Dict[str, float]] = None
    risk_level: str = "medium"


class DecisionActionRequest(BaseModel):
    action: str  # approve | reject


class OpportunityStatusRequest(BaseModel):
    status: str


class PlanCreateRequest(BaseModel):
    name: str = Field(..., min_length=1, max_length=180)
    objective: str = Field(..., min_length=1, max_length=800)
    project_id: str = ""
    goal_id: Optional[str] = None
    decision_id: Optional[str] = None
    justification: str = ""
    priority: int = Field(default=3, ge=1, le=5)
    budget_tokens: int = Field(default=5000, ge=0)
    phases: Optional[List[Dict[str, Any]]] = None
    completion_criteria: str = "Todas las fases completadas y verificadas."


class PhaseUpdateRequest(BaseModel):
    status: str


class ScenarioRequest(BaseModel):
    title: str = Field(..., min_length=1, max_length=180)
    domain: str = "technical"
    project_id: str = ""
    verified_facts: List[str] = Field(default_factory=list)
    scenarios: Optional[List[Dict[str, Any]]] = None


class OutcomeRequest(BaseModel):
    expected_summary: str = Field(..., min_length=1, max_length=500)
    actual_summary: str = Field(..., min_length=1, max_length=500)
    goal_met: bool
    fulfillment_score: float = Field(..., ge=0.0, le=1.0)
    time_estimated_min: Optional[float] = None
    time_actual_min: Optional[float] = None
    cost_estimated: Optional[float] = None
    cost_actual: Optional[float] = None
    errors: List[str] = Field(default_factory=list)
    lesson_candidate: str = ""


class VerifyFirebaseTokenRequest(BaseModel):
    id_token: str = Field(..., min_length=10)


def create_intelligence_router(engine: PersonalIntelligenceEngine) -> APIRouter:
    r = APIRouter(prefix="/api/intelligence", tags=["intelligence"])

    @r.get("/dashboard")
    async def dashboard():
        return await asyncio.to_thread(engine.get_dashboard, "owner")

    @r.post("/opportunities/scan")
    async def scan_opportunities():
        return {"ok": True, "opportunities": await asyncio.to_thread(engine.scan_opportunities_from_system, "owner")}

    @r.patch("/opportunities/{opp_id}")
    async def update_opportunity(opp_id: str, req: OpportunityStatusRequest):
        try:
            return {"ok": True, "opportunity": engine.opportunities.transition(opp_id, req.status, owner_id="owner")}
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from None

    @r.post("/decisions")
    async def create_decision(req: DecisionCreateRequest):
        ctx = await asyncio.to_thread(engine.gather_context, f"{req.title} {req.situation}", owner_id="owner", project_id=req.project_id)
        try:
            dec = engine.decisions.create_decision(
                owner_id="owner",
                context_snapshot=ctx["confirmed_facts"],
                evidence=ctx["evidence"],
                **req.model_dump(),
            )
            return {"ok": True, "decision": dec}
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from None

    @r.get("/decisions/{decision_id}")
    async def get_decision(decision_id: str):
        dec = engine.decisions.get_decision(decision_id, owner_id="owner")
        if not dec:
            raise HTTPException(404, "Decisión no encontrada.")
        return {"ok": True, "decision": dec}

    @r.post("/decisions/{decision_id}/decide")
    async def decide(decision_id: str, req: DecisionActionRequest):
        try:
            return {"ok": True, "decision": engine.decisions.approve_or_reject(decision_id, req.action, owner_id="owner")}
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from None

    @r.post("/decisions/{decision_id}/outcome")
    async def record_outcome(decision_id: str, req: OutcomeRequest):
        try:
            return engine.outcomes.record_outcome(decision_id=decision_id, owner_id="owner", **req.model_dump())
        except ValueError as exc:
            raise HTTPException(404, str(exc)) from None

    @r.post("/plans")
    async def create_plan(req: PlanCreateRequest):
        return {"ok": True, "plan": engine.plans.create_plan(owner_id="owner", **req.model_dump())}

    @r.patch("/plans/{plan_id}/phases/{phase_num}")
    async def update_phase(plan_id: str, phase_num: int, req: PhaseUpdateRequest):
        try:
            return {"ok": True, "plan": engine.plans.update_phase(plan_id, phase_num, req.status, owner_id="owner")}
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from None

    @r.post("/plans/{plan_id}/enqueue")
    async def enqueue_plan(plan_id: str):
        try:
            return engine.plans.enqueue_in_scheduler(plan_id, owner_id="owner")
        except ValueError as exc:
            raise HTTPException(404, str(exc)) from None

    @r.post("/scenarios")
    async def analyze_scenarios(req: ScenarioRequest):
        return engine.scenarios.analyze(owner_id="owner", **req.model_dump())

    @r.get("/metrics")
    async def learning_metrics():
        return {"ok": True, "metrics": engine.outcomes.metrics_summary("owner")}

    return r


firebase_router = APIRouter(prefix="/api/firebase", tags=["firebase"])


@firebase_router.get("/status")
async def firebase_status():
    return firebase_bridge.get_status()


@firebase_router.get("/remote-config")
async def firebase_remote_config():
    return {"ok": True, "source": "local_defaults", "parameters": firebase_bridge.load_remote_config_defaults()}


@firebase_router.post("/verify-token")
async def verify_token(req: VerifyFirebaseTokenRequest):
    try:
        claims = await asyncio.to_thread(firebase_bridge.verify_id_token, req.id_token)
        return {"ok": True, "claims": claims}
    except FirebaseTokenVerificationError as exc:
        raise HTTPException(401, str(exc)) from None


router = create_intelligence_router(personal_intelligence)
