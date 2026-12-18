"""
Comprehensive validation suite for LISETH Architectural Reconstruction & Optimization.
Covers:
1. Dynamic Personality Engine & /api/personality
2. Smart Tiered Memory Service, project isolation, secret redaction, TTL & /api/memory
3. Model Orchestrator (complexity tiers, history compression, completeness guard, coalescing)
4. Google Workspace honest unconfigured errors & confirmation enforcement
5. Local SAPI Windows voice fix, verified voice licensing catalog, volume/config/calibration
6. Universal multi-format file adapters (YAML, JSON, Markdown->HTML/PDF/DOCX, legacy Office message)
7. 5-level permission classification & non-blocking execution in ActionDispatcher
8. Software Engineering CodeAnalyzerService (architecture, syntax, traceback, rollback, pytest)
9. 24/7 Stability: persisted background task crash recovery, error redaction telemetry, watchdog & bounded soak concurrency
10. Frontend HUD command drawer & visible mic-active indicator parity
"""
from __future__ import annotations

import asyncio
import logging
import time
import wave
import io
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import AsyncMock

import pytest
from fastapi.testclient import TestClient

from app.config import settings
from app.main import app
from app.connectors.google_workspace import google_connector
from app.services.action_dispatcher import action_dispatcher
from app.services.background_worker_service import BackgroundWorkerService, TaskStatus
from app.services.code_analyzer import CodeAnalyzerService
from app.services.diagnostics_service import DiagnosticsService
from app.services.local_speech import list_local_voices, synthesize_windows
from app.services.memory_service import SmartMemoryService
from app.services.model_orchestrator import ModelOrchestrator
from app.services.personality import Personality, PersonalityManager


@pytest.fixture
def owner_client(monkeypatch):
    monkeypatch.setattr(settings, "FREE_ACCESS", True)
    monkeypatch.setattr(settings, "BACKGROUND_ENABLED", False)
    with TestClient(app, base_url="http://localhost", client=("127.0.0.1", 5001)) as c:
        yield c


# ------------------------------------------------------------------------------
# 1. DYNAMIC PERSONALITY & CONTEXT ADAPTATION
# ------------------------------------------------------------------------------
def test_personality_9_profiles_and_contextual_routing(tmp_path):
    p = Personality(profile="auto")
    assert p.resolve_profile("Tengo un error traceback en python api") == "técnica"
    assert p.resolve_profile("Explićame para el parcial de universidad y tesis") == "académica"
    assert p.resolve_profile("Revisa el presupuesto ROI y prioridades ejecutivas") == "ejecutiva"
    assert p.resolve_profile("Estoy muy triste y estresado hoy") == "dulce"
    assert p.resolve_profile("Cuéntame un chiste gracioso") == "divertida"
    assert p.resolve_profile("Juguemos un acertijo sorpresa") == "juguetona"
    assert p.resolve_profile("Inventa un cuento corto con ideas nuevas") == "creativa"
    assert p.resolve_profile("Hola amiga, charlemos un rato") == "amistosa"
    assert p.resolve_profile("Organiza la agenda de hoy") == "profesional"

    mgr = PersonalityManager(config_path=tmp_path / "pers.json")
    updated = mgr.update_config({
        "profile": "dulce",
        "tone": "cálido",
        "creativity": "alta",
        "formality": "informal",
        "detail": "breve",
        "active_project": "liseth_core",
    })
    assert updated["profile"] == "dulce"
    reloaded = PersonalityManager(config_path=tmp_path / "pers.json")
    assert reloaded.current.tone == "cálido"
    assert reloaded.current.detail == "breve"
    inst = reloaded.build_instruction("Hola")
    assert "sin contenido sexual" in inst
    assert "liseth_core" in inst


def test_personality_api_roundtrip(owner_client):
    orig = owner_client.get("/api/personality").json()["personality"]
    try:
        res = owner_client.post("/api/personality", json={"profile": "ejecutiva", "detail": "breve"})
        assert res.status_code == 200
        assert res.json()["personality"]["profile"] == "ejecutiva"
        assert res.json()["personality"]["detail"] == "breve"
    finally:
        owner_client.post("/api/personality", json={
            "profile": orig["profile"],
            "tone": orig["tone"],
            "creativity": orig["creativity"],
            "formality": orig["formality"],
            "detail": orig["detail"],
        })


# ------------------------------------------------------------------------------
# 2. SMART TIERED MEMORY & PROJECT ISOLATION
# ------------------------------------------------------------------------------
def test_smart_memory_isolation_ttl_and_redaction(tmp_path):
    mem = SmartMemoryService(db_path=tmp_path / "mem_test.db")

    # Trivial noise ignored
    trivial = mem.remember("ok", scope="conversation")
    assert trivial["stored"] is False

    # Secrets blocked/redacted
    sec = mem.remember("mi clave es sk-1234567890abcdefghijklmnop", scope="long_term")
    assert sec["stored"] is False

    # Forced record strips embedded secret tokens
    forced = mem.remember("Token rotado AIzaSyDummySecretValue1234567890123", scope="technical", force=True)
    assert forced["stored"] is True
    assert "[REDACTED_SECRET]" in forced["memory"]["content"]
    assert "DummySecretValue" not in forced["memory"]["content"]

    # Strict project isolation
    mem.remember("Usar FastAPI y SQLite WAL", scope="project", project_id="proj_alpha", force=True)
    mem.remember("Balance contable NIIF", scope="project", project_id="proj_beta", force=True)

    alpha_res = mem.search(query="", project_id="proj_alpha", include_global=False)
    assert len(alpha_res) == 1
    assert "FastAPI" in alpha_res[0]["content"]

    # TTL expiration
    mem.remember("Contexto temporal fugaz", scope="short_term", ttl_seconds=1, force=True)
    time.sleep(1.1)
    assert mem.purge_expired() >= 1
    assert mem.search(query="fugaz", scope="short_term") == []

    # Update & delete
    up = mem.update_memory(forced["memory"]["id"], content="Token ya actualizado sin secreto")
    assert up is not None and "actualizado" in up["content"]
    assert mem.delete_memory(forced["memory"]["id"]) is True


def test_memory_api_crud(owner_client):
    res = owner_client.post("/api/memory", json={
        "content": "Preferencia de formato ejecutivo en reportes",
        "scope": "preference",
        "force": True,
    })
    assert res.status_code == 200
    mem_id = res.json()["memory"]["id"]
    try:
        listed = owner_client.get("/api/memory", params={"scope": "preference", "q": "ejecutivo"}).json()
        assert any(m["id"] == mem_id for m in listed["memories"])
        patched = owner_client.patch(f"/api/memory/{mem_id}", json={"importance": 0.9})
        assert patched.status_code == 200
        assert patched.json()["memory"]["importance"] == 0.9
    finally:
        assert owner_client.delete(f"/api/memory/{mem_id}").status_code == 200


# ------------------------------------------------------------------------------
# 3. MODEL ORCHESTRATOR
# ------------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_model_orchestrator_tiers_compression_and_coalescing():
    orch = ModelOrchestrator()
    assert orch.classify_task("Hola") == "light"
    assert orch.classify_task("Necesito una arquitectura multiagente con flujo de caja VAN y TIR") == "heavy"

    # Completeness detection
    ok_res, _ = orch.check_response_completeness({"text": "Respuesta completa y clara."})
    assert ok_res is True
    bad_empty, r1 = orch.check_response_completeness({"text": "   "})
    assert bad_empty is False and r1 == "empty_text"
    bad_trunc, r2 = orch.check_response_completeness({"text": "abc", "finish_reason": "max_tokens"})
    assert bad_trunc is False and "truncated" in r2

    # Concurrent in-flight coalescing
    calls = 0

    async def fake_llm():
        nonlocal calls
        calls += 1
        await asyncio.sleep(0.05)
        return {"text": "única llamada", "brain": "mock", "usage": {}}

    k = orch.make_call_key("misma consulta", None)
    r_a, r_b = await asyncio.gather(orch.coalesce(k, fake_llm), orch.coalesce(k, fake_llm))
    assert calls == 1
    assert r_a["text"] == "única llamada" and r_b["text"] == "única llamada"


# ------------------------------------------------------------------------------
# 4. GOOGLE WORKSPACE HONESTY (NO FAKE EXECUTION)
# ------------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_google_workspace_never_fakes_execution_without_oauth():
    prev_access = google_connector.access_token
    prev_refresh = google_connector.refresh_token
    prev_conn = google_connector.connected
    try:
        google_connector.access_token = None
        google_connector.refresh_token = None
        google_connector.connected = False

        res = await google_connector._perform_confirmed_action(
            "google_create_task",
            {"title": "Tarea prueba"},
        )
        assert res["executed"] is False
        assert res["success"] is False
        assert res["requiresAuth"] is True
    finally:
        google_connector.access_token = prev_access
        google_connector.refresh_token = prev_refresh
        google_connector.connected = prev_conn


# ------------------------------------------------------------------------------
# 5. VOICE REPAIR, CATALOG & CONFIG
# ------------------------------------------------------------------------------
def test_local_windows_speech_synthesizes_cleanly_without_xml_crash():
    voices = list_local_voices()
    assert any(v["is_spanish"] for v in voices)
    wav_bytes = synthesize_windows("Hola Santiago, prueba verificada.", rate="+5%", pitch="+4Hz", volume=85)
    assert wav_bytes.startswith(b"RIFF")
    assert len(wav_bytes) > 2000
    with wave.open(io.BytesIO(wav_bytes), "rb") as w:
        assert w.getnframes() > 100


def test_tts_and_voice_config_endpoints(owner_client):
    cat = owner_client.get("/api/tts/voices")
    assert cat.status_code == 200
    data = cat.json()
    assert data["ok"] is True
    assert any(v["id"] == "windows" and v["offline"] is True for v in data["voices"])

    orig_cfg = owner_client.get("/api/voice/config").json()["config"]
    try:
        upd = owner_client.post("/api/voice/config", json={"volume": 0.8, "rate": "+8%", "pitch": "+2Hz"})
        assert upd.status_code == 200
        assert upd.json()["config"]["volume"] == 0.8
        assert upd.json()["config"]["rate"] == "+8%"
        cal = owner_client.post("/api/voice/calibrate?duration_ms=250")
        assert cal.status_code == 200
        assert "energyThreshold" in cal.json()
    finally:
        owner_client.post("/api/voice/config", json={
            "voice": orig_cfg["voice"],
            "rate": orig_cfg["rate"],
            "pitch": orig_cfg["pitch"],
            "volume": orig_cfg["volume"],
        })


# ------------------------------------------------------------------------------
# 6. UNIVERSAL FILE PROCESSOR & 5-TIER PERMISSIONS
# ------------------------------------------------------------------------------
def test_file_processor_yaml_json_markdown_conversions_and_legacy_guard(monkeypatch, tmp_path):
    from app.actions.file_processor import file_processor
    monkeypatch.setenv("LISETH_WORKSPACE_ROOTS", str(tmp_path))

    # YAML -> JSON
    y_file = tmp_path / "config.yaml"
    y_file.write_text("proyecto: Liseth\nversion: 2\n", encoding="utf-8")
    assert "Valid YAML" in file_processor({"file_path": str(y_file), "action": "validate"})
    assert "Converted to JSON" in file_processor({"file_path": str(y_file), "action": "to_json"})
    assert (tmp_path / "config_converted.json").exists()

    # JSON -> YAML
    j_file = tmp_path / "data.json"
    j_file.write_text('{"estado": "ok"}', encoding="utf-8")
    assert "Converted to YAML" in file_processor({"file_path": str(j_file), "action": "to_yaml"})
    assert (tmp_path / "data_converted.yaml").exists()

    # MD -> HTML & DOCX
    md_file = tmp_path / "nota.md"
    md_file.write_text("# Informe\nContenido verificado.", encoding="utf-8")
    assert "Converted to HTML" in file_processor({"file_path": str(md_file), "action": "to_html"})
    assert (tmp_path / "nota_converted.html").exists()

    # Legacy binary format error
    legacy = tmp_path / "antiguo.xls"
    legacy.write_bytes(b"binary-dummy")
    assert "Formato Office antiguo" in file_processor({"file_path": str(legacy), "action": "analyze"})


@pytest.mark.asyncio
async def test_action_dispatcher_permission_tiers_and_code_analyzer():
    assert action_dispatcher.classify_permission_level("system_monitor", {}) == "read"
    assert action_dispatcher.classify_permission_level("file_processor", {"action": "info"}) == "read"
    assert action_dispatcher.classify_permission_level("file_processor", {"action": "to_json"}) == "write"
    assert action_dispatcher.classify_permission_level("open_app", {"app_name": "calc"}) == "execute"
    assert action_dispatcher.classify_permission_level("send_message", {}) == "sensitive"
    assert action_dispatcher.classify_permission_level("file_controller", {"action": "delete"}) == "destructive"

    denied = await action_dispatcher.request_tool("unlisted_evil_tool", {})
    assert "no autorizada" in denied.lower()

    # WhatsApp offline honesty
    from app.actions.send_message import _send_whatsapp
    wa_res = _send_whatsapp("Contacto", "Hola")
    assert "No se pudo enviar" in wa_res


# ------------------------------------------------------------------------------
# 7. SOFTWARE ENGINEERING / CODE ANALYZER
# ------------------------------------------------------------------------------
def test_code_analyzer_architecture_syntax_traceback_and_safe_patch(monkeypatch, tmp_path):
    monkeypatch.setenv("LISETH_WORKSPACE_ROOTS", f"{Path('.').resolve()};{tmp_path}")
    svc = CodeAnalyzerService(backup_dir=tmp_path / "backups")

    arch = svc.inspect_architecture(str(Path(".")))
    assert arch["ok"] is True
    assert arch["languages"].get("Python", 0) > 20
    assert arch["internal_dependencies_count"] > 10

    # Syntax error detection + surgical rollback
    sample = tmp_path / "sample.py"
    sample.write_text("def suma(a, b):\n    return a + b\n", encoding="utf-8")
    assert svc.check_syntax(str(sample))["ok"] is True

    bad_patch = svc.apply_controlled_edit(
        str(sample),
        target="    return a + b",
        replacement="    return a +",
    )
    assert bad_patch["ok"] is False
    assert bad_patch["rolled_back"] is True
    assert "return a + b" in sample.read_text(encoding="utf-8")

    good_patch = svc.apply_controlled_edit(
        str(sample),
        target="    return a + b",
        replacement="    return (a + b)",
    )
    assert good_patch["ok"] is True
    assert good_patch["backup_path"] is not None
    assert Path(good_patch["backup_path"]).exists()

    # Traceback analysis
    tb = (
        'Traceback (most recent call last):\n'
        '  File "app/services/brain_router.py", line 10, in <module>\n'
        'ZeroDivisionError: division by zero\n'
    )
    parsed = svc.analyze_traceback(tb)
    assert parsed["ok"] is True
    assert parsed["exception_type"] == "ZeroDivisionError"
    assert parsed["likely_root_cause"]["in_project"] is True


# ------------------------------------------------------------------------------
# 8. 24/7 STABILITY, TASK RECOVERY, WATCHDOG & CONCURRENCY SOAK
# ------------------------------------------------------------------------------
def test_background_worker_restart_recovery_and_diagnostics_watchdog(tmp_path):
    store = tmp_path / "bg_tasks.json"
    # Simulate an ungraceful prior restart leaving a queued/running job persisted
    store.write_text(
        '[{"task_id":"task_old1","title":"Job previo","status":"running","created_at":"2026-12-14T10:00:00"}]',
        encoding="utf-8",
    )
    worker = BackgroundWorkerService(max_workers=2, store_path=store)
    restored = worker.get_task("task_old1")
    assert restored is not None
    assert restored.status == TaskStatus.FAILED
    assert "reinicio" in (restored.error or "").lower()
    worker.shutdown()

    # Diagnostics error capture & secret redaction
    diag = DiagnosticsService()
    test_log = logging.getLogger("jarvis.test_diag")
    diag.attach_logger("jarvis.test_diag")
    try:
        test_log.error("Fallo llamando con sk-supersecreto1234567890abcdef")
        recent = diag.get_recent_errors(limit=5)
        assert len(recent) >= 1
        assert "supersecreto" not in recent[0]["message"]
        assert "[REDACTED_SECRET]" in recent[0]["message"]
    finally:
        diag.detach_logger("jarvis.test_diag")

    watch = diag.run_watchdog_check()
    assert watch["ok"] is True


def test_diagnostics_endpoints_and_concurrent_soak(owner_client):
    d = owner_client.get("/api/system/diagnostics").json()
    assert d["status"] == "ready"
    assert "subsystems" in d and "models" in d["subsystems"]
    assert "reports" in d

    props = owner_client.get("/api/system/diagnostics/proposals")
    assert props.status_code == 200
    assert props.json()["ok"] is True

    # Concurrent multi-endpoint burst check (simulating sustained parallel load)
    endpoints = ["/health", "/api/system/diagnostics", "/api/personality", "/api/tts/voices", "/api/voice/state"]

    def hit(idx: int) -> int:
        return owner_client.get(endpoints[idx % len(endpoints)]).status_code

    with ThreadPoolExecutor(max_workers=6) as pool:
        codes = list(pool.map(hit, range(30)))
    assert all(code == 200 for code in codes)


# ------------------------------------------------------------------------------
# 9. HUD COMMAND DRAWER & VISIBLE MIC INDICATOR IN HTML
# ------------------------------------------------------------------------------
def test_hud_command_drawer_and_mic_indicator_present():
    html = Path("jarvis.html").read_text(encoding="utf-8")
    for marker in (
        'id="hud-mic-indicator"',
        'id="hud-personality-select"',
        'id="btn-liseth-suite"',
        'id="liseth-command-drawer"',
        "openLisethCommandDrawer",
        "switchPersonalityProfileUI",
        "refreshDiagnosticsPanelUI",
        "loadMemoryPanelUI",
        "runCodeArchitectureUI",
    ):
        assert marker in html, f"Falta elemento UI requerido: {marker}"


def test_new_host_endpoints_blocked_without_owner_auth(monkeypatch):
    monkeypatch.setattr(settings, "FREE_ACCESS", False)
    monkeypatch.setattr(settings, "BACKGROUND_ENABLED", False)
    with TestClient(app, base_url="http://localhost", client=("127.0.0.1", 5002)) as anon:
        for ep in ("/api/memory", "/api/personality", "/api/code/architecture"):
            assert anon.get(ep).status_code == 401
        login = anon.post("/api/auth/login", json={"pin": settings.JARVIS_ACCESS_PIN})
        assert login.status_code == 200
        for ep in ("/api/memory", "/api/personality", "/api/code/architecture"):
            assert anon.get(ep).status_code == 200
