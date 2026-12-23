"""
Verification suite for LISETH 8.0 Personal Intelligence & Decision Engine
and Firebase integration (Phase 16).
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.config import settings
from app.core.auth import sign_session_token
from app.integrations.firebase_bridge import (
    FirebaseTokenVerificationError,
    firebase_bridge,
    firestore_user_doc_path,
    storage_object_path,
)
from app.intelligence.engine import PersonalIntelligenceEngine
from app.main import app as main_app


@pytest.fixture
def intel(tmp_path: Path) -> PersonalIntelligenceEngine:
    return PersonalIntelligenceEngine(db_path=tmp_path / "intel_test.sqlite3")


def test_01_decision_10_steps_approval_isolation_and_outcome_learning(intel: PersonalIntelligenceEngine):
    # High-consequence financial decision MUST require human approval even with evidence
    dec = intel.decisions.create_decision(
        owner_id="alice",
        project_id="finanzas",
        title="Migrar a plan Blaze",
        situation="Evaluar habilitar Cloud Functions en Firebase.",
        decision_kind="financial",
        alternatives=[
            {"id": "spark", "title": "Mantener Spark local", "benefit": 0.7, "cost": 0.0, "risk": 0.1, "effort": 0.2},
            {"id": "blaze", "title": "Activar Blaze", "benefit": 0.85, "cost": 0.7, "risk": 0.8, "effort": 0.4},
        ],
        evidence=[{"doc": "firebase_costs.md", "quote": "Spark $0"}],
    )
    assert dec["status"] == "proposed"
    assert dec["authorization_status"] == "pending_approval"
    assert len(dec["steps_trace"]) == 10
    assert "no certeza matemática" in dec["alternatives"][0]["score_note"].lower()

    # Cross-user isolation: Bob CANNOT inspect Alice's decision
    with pytest.raises(PermissionError):
        intel.decisions.get_decision(dec["decision_id"], owner_id="bob")

    # Cannot link execution before approval
    with pytest.raises(PermissionError):
        intel.decisions.link_execution(dec["decision_id"], task_id="t1", owner_id="alice")

    # Approve -> link execution -> record observable outcome
    approved = intel.decisions.approve_or_reject(dec["decision_id"], "approve", owner_id="alice")
    assert approved["status"] == "approved"
    linked = intel.decisions.link_execution(dec["decision_id"], task_id="t1", owner_id="alice")
    assert linked["status"] == "in_progress"

    out = intel.outcomes.record_outcome(
        decision_id=dec["decision_id"],
        expected_summary="Mantener costes en $0",
        actual_summary="Costes en $0 y reglas listas",
        goal_met=True,
        fulfillment_score=0.95,
        owner_id="alice",
        time_estimated_min=20,
        time_actual_min=30,  # >25% deviation flagged honestly
        lesson_candidate="Priorizar Spark antes de activar Blaze.",
    )
    assert out["ok"] is True and out["goal_met"] is True
    assert any("tiempo" in dv.lower() for dv in out["deviations"])
    assert "experiencia aislada no altera" in out["policy_note"].lower()

    # Learning metrics admit insufficient data (<3 samples)
    metrics = intel.outcomes.metrics_summary(owner_id="alice")
    assert metrics["count"] == 1 and metrics["sufficient_data"] is False


def test_02_opportunities_strategic_plan_and_scenarios(intel: PersonalIntelligenceEngine):
    o1 = intel.opportunities.register(
        title="Optimizar consultas SQLite",
        description="Añadir índice.",
        evidence="latencia=45ms",
        potential_benefit="Menor latencia",
        recommended_action="Crear índice",
        risk_level="low",
    )
    o_dup = intel.opportunities.register(
        title="Optimizar consultas SQLite",
        description="Añadir índice.",
        evidence="latencia=45ms",
        potential_benefit="Menor latencia",
        recommended_action="Crear índice",
        risk_level="low",
    )
    assert o_dup["deduplicated"] is True and o_dup["opp_id"] == o1["opp_id"]
    assert intel.opportunities.transition(o1["opp_id"], "APPROVED")["status"] == "APPROVED"

    plan = intel.plans.create_plan(name="Plan Q1", objective="Mejorar estabilidad")
    p2 = intel.plans.update_phase(plan["plan_id"], 1, "completed")
    assert p2["progress"] == 25.0 and p2["version"] == 2
    assert p2["phases"][0]["status"] == "completed" and p2["phases"][1]["status"] == "pending"

    sc = intel.scenarios.analyze(
        title="Comparativa arquitectura",
        domain="financial",
        verified_facts=["SQLite FTS5 ya instalado"],
    )
    assert len(sc["scenarios"]) == 4
    assert all(s["is_estimate"] is True for s in sc["scenarios"])
    assert sc["requires_human_review"] is True


def test_03_firebase_bridge_paths_rules_token_rejection_and_honesty():
    assert firestore_user_doc_path("uid_123", "goals", "g1") == "users/uid_123/goals/g1"
    with pytest.raises(ValueError):
        firestore_user_doc_path("uid_123", "admin_secrets")
    assert storage_object_path("uid_1", "ws_a", "../../informe.pdf") == "users/uid_1/workspaces/ws_a/informe.pdf"
    with pytest.raises(PermissionError):
        storage_object_path("uid_1", "ws_a", ".env")

    # Forged / malformed JWT MUST fail cryptographic verification
    with pytest.raises(FirebaseTokenVerificationError):
        firebase_bridge.verify_id_token("not.a.valid.jwt")
    with pytest.raises(FirebaseTokenVerificationError):
        firebase_bridge.verify_id_token("eyJhbGciOiJSUzI1NiJ9.e30.sig")

    # Remote config defaults loaded with zero secrets
    rc = firebase_bridge.load_remote_config_defaults()
    assert rc.get("decision_engine_enabled") == "true"

    # Honest status snapshot
    st = firebase_bridge.get_status()
    assert st["project_id"] == "liseth-saas-ai"
    assert st["credentials"]["secrets_exposed"] is False
    assert st["files"]["storage_rules"] is True
    assert st["files"]["remote_config_template"] is True
    assert st["files"]["functions_codebase"] is True
    assert st["files"]["firestore_rules"] is True
    assert st["services"]["crashlytics"]["state"] == "unsupported_python_desktop"
    assert st["services"]["sql_connect"]["state"] == "not_adopted"

    # Verify firestore.rules contains strict default-deny and no mutable role escalation
    rules_txt = (Path(settings.BASE_DIR) / "firestore.rules").read_text(encoding="utf-8")
    assert "allow read, write: if false;" in rules_txt
    assert "request.auth.uid" in rules_txt

    fb_json = json.loads((Path(settings.BASE_DIR) / "firebase.json").read_text(encoding="utf-8"))
    assert "emulators" in fb_json and "firestore" in fb_json and "storage" in fb_json


def test_04_api_auth_guards_and_hud_parity(monkeypatch):
    monkeypatch.setattr(settings, "FREE_ACCESS", False)
    monkeypatch.setattr(settings, "LOCAL_ONLY", True)
    with TestClient(main_app, base_url="http://localhost") as client:
        assert client.get("/api/intelligence/dashboard").status_code == 401
        assert client.get("/api/firebase/status").status_code == 401
        tok = sign_session_token("sess_owner_intel", "127.0.0.1")
        hdr = {"Authorization": f"Bearer {tok}"}
        assert client.get("/api/intelligence/dashboard", headers=hdr).status_code == 200
        assert client.get("/api/firebase/status", headers=hdr).json()["ok"] is True
        assert client.post("/api/firebase/verify-token", json={"id_token": "eyJfake.eyJfake.sig"}, headers=hdr).status_code == 401

    root = Path(__file__).resolve().parents[1]
    idx = (root / "index.html").read_text("utf-8")
    assert 'id="liseth-pane-intelligence"' in idx
    assert 'data-tab="intelligence"' in idx
    assert (root / "jarvis.html").read_text("utf-8") == idx
    assert (root / "app/static/index.html").read_text("utf-8") == idx
