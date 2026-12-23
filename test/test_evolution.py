"""Regression checks for project context and independent users. No network."""
import asyncio

import pytest

from app.services.brain_router import BrainRouter
from app.services.personality import personality_manager
from app.services.soul_service import soul_service


def test_qwen_numeric_context_does_not_compute_or_swallow_personal_requests():
    from app.services.intelligence import standalone_calculation
    assert standalone_calculation("Calcula 31 + 17. Responde solo con el número.")
    assert standalone_calculation("Una bici va 20 minutos a 14 km/h. Responde solo con el número de km.")
    assert not standalone_calculation("Compara con mi ruta de 2 horas a 40 km/h. Responde solo con el número.")
    assert not standalone_calculation("El coche va a 32 km/h. Responde solo con el número.")
    assert not standalone_calculation("Explícame 31 + 17 paso a paso.")


def test_qwen_acceptance_requires_every_measured_case():
    from app.services.evaluation import CONTEXT_CASES, MODEL_CASES, QWEN_CASES, qwen_summary
    rows = [dict(provider="qwen-local", brain="qwen-local", task=task, passed=True, usage={"output":1},
                 inferenceCalls=1, inputMode="chat" if task.startswith("context_") else "prompt")
            for task, _, _ in QWEN_CASES]
    assert len(MODEL_CASES) == 4 and len(CONTEXT_CASES) == 6
    assert len({task for task, _, _ in QWEN_CASES}) == 10
    assert qwen_summary(rows[:4])["missingOrFailed"] == [task for task, _, _ in CONTEXT_CASES]
    previous = [dict(row, passed=row["task"] not in ("context_length", "context_four_sum")) for row in rows]
    assert qwen_summary(previous) == {"passed":8, "required":10, "complete":False,
                                      "missingOrFailed":["context_length","context_four_sum"]}
    assert qwen_summary(rows)["complete"]
    assert not qwen_summary([])["complete"]
    assert not qwen_summary(rows[:-1])["complete"]
    assert not qwen_summary([*rows, rows[0]])["complete"]
    for change in ({"passed":False}, {"brain":"embedded-cognitive"}, {"usage":{"output":0}},
                   {"inferenceCalls":0}, {"inputMode":"chat"},
                   {"error":"IncompleteLocalResponse"}, {"provider":"embedded-cognitive"}):
        summary = qwen_summary([rows[0], {**rows[1], **change}, *rows[2:]])
        assert not summary["complete"] and summary["missingOrFailed"] == ["code"]


def test_qwen_transfer_scores_separately_with_unseen_inputs():
    from app.services.evaluation import MODEL_SUITE, QWEN_CASES, TRANSFER_CASES, TRANSFER_SUITE, qwen_summary
    names = {task for task, _, _ in TRANSFER_CASES}
    prompts = {text for _, text, _ in TRANSFER_CASES}
    assert len(names) == len(prompts) == len(TRANSFER_CASES) == 12
    assert len([key for key in names if key.startswith("context_")]) == 6
    assert MODEL_SUITE != TRANSFER_SUITE
    assert not names.intersection(task for task, _, _ in QWEN_CASES)
    assert not prompts.intersection(text for _, text, _ in QWEN_CASES)
    rows = [dict(provider="qwen-local", brain="qwen-local", task=key, passed=True, usage={"output":1},
                 inferenceCalls=1, inputMode="chat" if key.startswith("context_") else "prompt")
            for key in names]
    assert qwen_summary(rows, TRANSFER_CASES)["complete"]
    assert qwen_summary(rows)["passed"] == 0
    assert not qwen_summary(rows[:-1], TRANSFER_CASES)["complete"]
    assert not qwen_summary([*rows, rows[0]], TRANSFER_CASES)["complete"]


def test_qwen_usage_includes_fallback_and_incorrect_answers():
    from app.services.evaluation import qwen_usage
    rows = [
        dict(provider="qwen-local", passed=True, inferenceCalls=1, usage={"input":21, "output":2}, ms=33.6),
        dict(provider="qwen-local", passed=False, inferenceCalls=4, usage={"input":90, "output":8}, ms=86.2),
        dict(provider="embedded-cognitive", passed=True, inferenceCalls=1, usage={"input":9, "output":4}, ms=2),
    ]
    assert qwen_usage(rows) == {"calls":5, "input":111, "output":10, "tokens":121, "ms":119.8}
    assert qwen_usage([])["calls"] == 0


def test_style_persists_and_partial_request_keeps_preferences(tmp_path, monkeypatch):
    from app.services.personality import Personality, PersonalityManager
    path = tmp_path / "style.json"
    prefs = {"closeness":"reservada", "humor":"ninguno", "technical":"inicial"}
    PersonalityManager(path).update_config(prefs)
    restored = PersonalityManager(path).current
    assert all(getattr(restored, k) == v for k, v in prefs.items())
    monkeypatch.setattr(personality_manager, "current", restored)
    style = Personality(detail="breve")
    owner = soul_service.build_system_instruction(owner=True, personality=style)
    assert "Evita bromas" in owner and "ejemplo sencillo" in owner and "distancia profesional" in owner
    assert "Evita bromas" not in soul_service.build_system_instruction(owner=False, personality=style)


def test_independent_agent_probes():
    from app.services.evaluation import evaluate_agents
    rows = evaluate_agents()["agents"]
    assert len(rows) == 18
    assert not [r for r in rows if r["failed"] or r["attempted"] < 2]


def test_scope_and_observed_routing():
    from app.services.intelligence import Observations, exact_number
    assert exact_number("¿Cuánto es 17 + 8? Responde solo con el número.") == "25"
    assert exact_number("Responde solo con el número que resulta de 24 - 8.") == "16"
    assert exact_number("Solo el número. 9*5; X") is None
    assert exact_number("No calcules 2+2. Solo el número") is None
    stats = Observations()
    providers = (("qwen-local", None, True), ("gemini", None, True), ("ollama", None, True))
    assert stats.rank_local(providers, "orden") == providers
    for _ in range(3):
        for name in ("qwen-local", "ollama"):
            stats.record(0, {"intent": "orden"}, {"brief": name == "ollama"}, {"brain": name})
    assert stats.rank_local(providers, "orden")[0][0] == "ollama"
    assert stats.rank_local(providers, "creación") == providers


@pytest.mark.asyncio
async def test_concurrent_questions_keep_context(monkeypatch):
    router = BrainRouter()
    router.forced_brain = "gemini"
    calls = []

    async def complete(prompt, contents, instruction, tools, **kw):
        calls.append(instruction)
        await asyncio.sleep(.03)
        return {"text": instruction, "brain": "gemini", "model": "fixture"}

    monkeypatch.setattr(router, "call_gemini", complete)

    async def ask(who, note):
        return await router.generate_response("continúa", system_prompt=note, user_id=who, api_key_gemini="qa")

    results = await asyncio.gather(ask("a", "rojo"), ask("b", "azul"), ask("a", "verde"), ask("a", "rojo"))
    assert [r["text"] for r in results] == ["rojo", "azul", "verde", "rojo"]
    assert len(calls) == 3


def test_nonowner_does_not_inherit_owner_project(monkeypatch):
    monkeypatch.setattr(personality_manager.current, "active_project", "ensayo-privado")
    assert "ensayo-privado" not in soul_service.build_system_instruction(owner=False, message="continúa")


def test_project_choice_precedes_memory_and_detects_conflicts(monkeypatch):
    from app.services.memory_service import memory_service
    from app.services.intelligence import context_for, response_checks
    monkeypatch.setattr(personality_manager.current, "active_project", "proyecto-ajeno-qa")
    monkeypatch.setattr(memory_service, "build_prompt_context", lambda **k: "atención " + k["project_id"])
    prompt = soul_service.build_system_instruction(owner=True, message="continúa", project="Nuevo")
    assert "atención Nuevo" in prompt and "proyecto-ajeno-qa" not in prompt
    ctx, hint = context_for("continúa la investigación de la tesis", "Nuevo", ["Color=azul", "Color=rojo"])
    assert ctx["needsResearch"] and "académico" in ctx["domains"]
    assert ctx["conflicts"] == ["color"] and "azul" in hint
    assert context_for("continúa")[0]["needsClarification"]
    assert not context_for("continúa", history=[{"role": "model"}])[0]["needsClarification"]
    assert not response_checks("", {"text": "sin fuente"}, ctx)["hasReference"]
