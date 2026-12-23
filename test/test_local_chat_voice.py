"""Exercise Qwen's real response validation without a model or network."""
import json

import httpx
import pytest

from app.services.local_chat import (IncompleteLocalResponse, LocalChat, _numeric_task, standalone_numeric_output,
                                     standalone_reschedule)


@pytest.mark.parametrize("expr,standalone", [
    ("sum([2, 6, -1])", True), ("max(3, 2 * 4)", True), ("len([7, 9])", True),
    ("sum(datos)", False), ("obj.valor", False), ("'consulta'", False), ("input()", False),
    ("1, 2", False), ("x + 1", False), ("op(3)", False), ("3 + ", False),
])
def test_qwen_classifies_closed_programs_without_execution(expr, standalone):
    question = f"Python. ¿Qué imprime print({expr})? Responde solo con el número."
    assert standalone_numeric_output(question) is standalone
    assert not standalone_numeric_output(question + " Usa mis notas.")
    assert not standalone_numeric_output("Explica " + question)


@pytest.fixture
def qwen(monkeypatch):
    model = LocalChat()
    requests = []
    replies = []

    async def serve(request):
        requests.append(json.loads(request.content))
        finish, text, tokens = replies.pop(0)
        return httpx.Response(200, json={
            "choices": [{"message": {"content": text}, "finish_reason": finish}],
            "usage": {"prompt_tokens": 11, "completion_tokens": tokens},
        })

    client = httpx.AsyncClient
    monkeypatch.setattr(model, "ensure_server", lambda: ("http://localhost", "qa"))
    monkeypatch.setattr(httpx, "AsyncClient", lambda **kw: client(transport=httpx.MockTransport(serve), **kw))
    return model, requests, replies


@pytest.mark.asyncio
@pytest.mark.parametrize("finish,first,reason", [
    ("length", "borrador descartado", "length"),
    ("max_tokens", "borrador descartado", "max_tokens"),
    ("stop", "   ", "empty"),
    ("stop", None, "empty"),
])
async def test_qwen_regenerates_only_unfinished_voice(qwen, caplog, finish, first, reason):
    model, requests, replies = qwen
    replies.extend([(finish, first, 240), ("stop", "  Una historia completa. ", 9)])
    result = await model.respond("Cuenta un cuento", system_prompt="Instrucción original", voice=True)
    assert result["text"] == "Una historia completa."
    assert result["usage"] == {"input": 22, "output": 249}
    assert [entry["finish"] for entry in result["voiceAttempts"]] == [reason, "stop"]
    original, retry = requests
    assert original["messages"][1:] == retry["messages"][1:]
    assert retry["messages"][0]["content"].startswith(original["messages"][0]["content"])
    assert retry["temperature"] < original["temperature"]
    assert "borrador descartado" not in str(retry) + str(result) + caplog.text
    assert f"fin={reason}" in caplog.text


@pytest.mark.asyncio
@pytest.mark.parametrize("voice,finish,tries", [
    (True, "length", 2), (True, "content_filter", 1), (True, "tool_calls", 1),
    (True, "unknown", 1), (False, "length", 1),
])
async def test_qwen_never_presents_an_incomplete_answer(qwen, voice, finish, tries):
    model, requests, replies = qwen
    replies.extend([(finish, "texto sin terminar", 30)] * tries)
    with pytest.raises(IncompleteLocalResponse) as error:
        await model.respond("Prueba", voice=voice)
    assert len(requests) == len(error.value.attempts) == tries
    assert "texto sin terminar" not in str(error.value)
    if not voice:
        assert "repeat_penalty" not in requests[0]


@pytest.mark.asyncio
async def test_qwen_voice_success_needs_only_one_request(qwen):
    model, requests, replies = qwen
    replies.append(("stop", "París", 2))
    result = await model.respond("Capital de Francia", voice=True)
    assert result["text"] == "París" and len(requests) == 1
    assert result["voiceAttempts"] == [{"finish": "stop", "tokens": 2, "limit": 240}]


@pytest.mark.asyncio
async def test_qwen_output_question_preserves_code_and_actual_model_answer(qwen):
    model, requests, replies = qwen
    replies.append(("stop", "999", 4))
    source = 'print(len(["a,b", "c"]))'
    history = [{"role":"model", "parts":[{"text":"Contexto anterior"}]},
               {"role":"user", "parts":[{"text":f"En Python, ¿qué muestra {source}? Solo cifras."}]}]
    answer = await model.respond(contents=history, system_prompt="Respeta la privacidad.")
    assert answer["text"] == "999" and len(requests) == 1
    request = requests[0]
    assert request["temperature"] == 0 and request["cache_prompt"] is False
    assert "Respeta la privacidad." in request["messages"][0]["content"]
    assert request["messages"][1]["content"] == "Contexto anterior"
    question = request["messages"][-1]["content"]
    assert question.splitlines()[1] == source and question.endswith("Solo cifras.")
    assert history[-1]["parts"][0]["text"].startswith("En Python,")


@pytest.mark.asyncio
async def test_qwen_exact_format_survives_voice_retry(qwen):
    model, requests, replies = qwen
    replies.extend([("length", "descartar", 240), ("stop", "17", 3)])
    answer = await model.respond("Calcula 10 + 7. Responde solo con el número.", voice=True)
    assert answer["text"] == "17"
    assert all(req["temperature"] == 0 and req["cache_prompt"] is False for req in requests)
    assert all("solo cifras" in req["messages"][0]["content"] for req in requests)


@pytest.mark.asyncio
async def test_qwen_open_requests_keep_sampling_and_original_source(qwen):
    model, requests, replies = qwen
    message = "Explica qué imprime print('prueba') y escribe una historia."
    replies.append(("stop", "Historia", 3))
    await model.respond(message)
    assert requests[0]["messages"][-1]["content"] == message
    assert requests[0]["temperature"] == .35 and "cache_prompt" not in requests[0]


@pytest.mark.parametrize("expr,terms", [
    ("len([7,7,9,0])", ["1","1","1","1"]),
    ("sum((20, 0, 9))", ["20","0","9"]),
    ("len([8, 9])", ["1","1"]),
    ("sum([5])", []), ("sum([])", []), ("sum([2,3], start=4)", []),
    ("sum([1,2,3,4,5,6,7])", []), ("sum([1, x])", []), ("sum([1, True])", []),
    ("sum([1, -4])", []), ("sum([1, 2.5])", []), ("max([2,5])", []),
    ("len([0, fn()])", []), ("len([1, *items])", []),
])
def test_qwen_reduction_only_for_bounded_literals(expr, terms):
    text = f"En Python, ¿qué imprime print({expr})? Responde solo con el número."
    task = _numeric_task(text)
    assert (task.terms if task else []) == terms
    assert not _numeric_task(text + " Detalla la solución.")


@pytest.mark.asyncio
async def test_qwen_reduction_uses_the_models_own_subtotals_and_answer(qwen):
    model, requests, replies = qwen
    # Deliberately wrong subtotals and answer. A local calculator would fail this test.
    replies.extend([("stop", "52", 3), ("stop", "19", 3), ("stop", "88", 3)])
    text = "Python. ¿Qué imprime print(sum([5, 6, 7, 8]))? Responde solo con el número."
    saved = [{"role":"user", "parts":[{"text":text}]}]
    result = await model.respond(contents=saved, system_prompt="Mi perfil de prueba")
    assert len(requests) == result["inferenceCalls"] == 3
    assert result["text"] == "88" and result["usage"] == {"input":33, "output":9}
    for req, expr in zip(requests, ["5 + 6", "7 + 8", "52 + 19"]):
        assert expr in req["messages"][-1]["content"]
    assert "Mi perfil de prueba" not in str(requests[:-1])
    assert "Mi perfil de prueba" in requests[-1]["messages"][0]["content"]
    assert saved[0]["parts"][0]["text"] == text


@pytest.mark.asyncio
@pytest.mark.parametrize("expr,request_text,good", [
    ("max((4,13,9))", "4,13,9", "13"),
    ("min([14,7,15])", "min(14,7,15)", "7"),
    ("len((6,2,2,4))", "1+1+1+1", "4"),
])
async def test_qwen_numeric_retry_verifies_model_and_preserves_original(qwen, expr, request_text, good):
    model, requests, replies = qwen
    replies.extend([("stop", "99", 3), ("stop", good, 2)])
    text = f"En Python, ¿qué imprime print({expr})? Devuelve solo el número."
    if expr.startswith("len"):
        replies[0] = ("stop", good, 2)
    answer = await model.respond(text)
    assert requests[0]["messages"][-1]["content"] == request_text
    assert answer["text"] == good and answer["inferenceCalls"] == len(requests)
    if expr.startswith("len"):
        assert len(requests) == 1
    else:
        assert len(requests) == 2 and expr in requests[-1]["messages"][-1]["content"]
        assert answer["usage"] == {"input": 22, "output": 5}


@pytest.mark.asyncio
async def test_qwen_distance_is_bounded_and_never_replaces_a_real_answer(qwen):
    model, requests, replies = qwen
    text = "Un autobús circula 4 horas a 37 km/h. Responde solo con el número de kilómetros."
    replies.extend([("stop", "150", 4), ("stop", "144", 4)])
    with pytest.raises(IncompleteLocalResponse, match="numeric_mismatch") as error:
        await model.respond(text)
    assert error.value.calls == 2 and error.value.usage == {"input":22, "output":8}
    assert requests[0]["messages"][-1]["content"] == "4*37"
    assert "148" not in str(requests) and requests[1]["messages"][-1]["content"] == text
    for original, replacement in [("4 horas", "4 minutos"), ("km/h", "m/s"), ("Un autobús", "Mi autobús"),
                                  ("4 horas", "4.5 horas"), ("37", "7 + 30"), ("kilómetros", "metros")]:
        assert _numeric_task(text.replace(original, replacement)) is None
    assert not _numeric_task(text + " Consulta mi perfil.")


@pytest.mark.asyncio
async def test_qwen_reschedule_keeps_both_days_and_respects_explicit_instructions(qwen):
    model, requests, replies = qwen
    text = "La entrega se traslada del viernes al martes. Responde solo con el nuevo día."
    assert standalone_reschedule(text)
    assert not standalone_reschedule(text + " Revisa el calendario.")
    assert not standalone_reschedule(text.replace("nuevo", "anterior"))
    replies.extend([("stop", "martes", 2), ("stop", "el martes", 3)])
    await model.respond(text)
    await model.respond(text, system_prompt="Incluye un artículo.")
    assert "Fecha anterior: viernes. Fecha nueva: martes." in requests[0]["messages"][-1]["content"]
    assert requests[1]["messages"][-1]["content"] == text
    assert "Incluye un artículo." in requests[1]["messages"][0]["content"]


@pytest.mark.asyncio
@pytest.mark.parametrize("stop,value,calls", [
    ("stop", "999", 2), ("stop", "9 y algo más", 2), ("length", "9", 1),
    ("content_filter", "9", 1), ("tool_calls", "9", 1),
])
async def test_qwen_rejects_invalid_steps_and_accounts_for_retries(qwen, stop, value, calls):
    model, requests, replies = qwen
    replies.extend([(stop, value, 3)] * calls)
    with pytest.raises(IncompleteLocalResponse) as err:
        await model.respond("Calcula (7 + 2) * 4. Responde solo con el número.")
    assert err.value.calls == len(requests) == calls
    assert err.value.usage == {"input": 11 * calls, "output": 3 * calls}
    assert "999" not in str(requests)
    assert all("*" not in req["messages"][-1]["content"] for req in requests)


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", ["system", "voice", "history", "tools"])
async def test_qwen_reasoning_keeps_custom_context(qwen, mode):
    model, requests, replies = qwen
    text = "Calcula 8 + 4 * 2. Responde solo con el número."
    replies.append(("stop", "16", 2))
    turns = [{"role": "user", "parts": [{"text": text}]}]
    if mode == "history":
        turns.insert(0, {"role": "model", "parts": [{"text": "Usa la convención anterior."}]})
    await model.respond(contents=turns, system_prompt="Convención propia." if mode == "system" else None,
                        voice=mode == "voice", tools=[{"name": "test"}] if mode == "tools" else None)
    assert len(requests) == 1 and requests[0]["messages"][-1]["content"] == text


@pytest.mark.asyncio
async def test_qwen_single_call_has_operands_only_and_no_supplied_answer(qwen):
    model, requests, replies = qwen
    replies.append(("stop", "  26 ", 3))
    text = "Python. ¿Qué imprime print(sum((5, 6, 7, 8)))? Responde solo con el número."
    saved = [{"role": "user", "parts": [{"text": text}]}]
    result = await model.respond(contents=saved)
    assert result["text"] == "26" and len(requests) == result["inferenceCalls"] == 1
    assert result["usage"] == {"input": 11, "output": 3}
    assert requests[0]["messages"][-1]["content"] == "5+6+7+8"
    assert "26" not in str(requests[0]) and saved[0]["parts"][0]["text"] == text
    assert requests[0]["max_tokens"] == 12 and requests[0]["temperature"] == 0
    assert requests[0]["cache_prompt"] is False


@pytest.mark.asyncio
@pytest.mark.parametrize("finish", ["content_filter", "tool_calls", "unknown"])
async def test_qwen_compact_respects_generation_stop(qwen, finish):
    model, requests, replies = qwen
    replies.append((finish, "16", 3))
    with pytest.raises(IncompleteLocalResponse):
        await model.respond("Python. ¿Qué imprime print(sum([2,8,6]))? Responde solo con el número.")
    assert len(requests) == 1


@pytest.mark.asyncio
@pytest.mark.parametrize("finish,value", [("stop", "15"), ("length", "16"), ("stop", ""), ("stop", "16 más")])
async def test_qwen_never_substitutes_verification_for_model_answer(qwen, finish, value):
    model, requests, replies = qwen
    replies.extend([(finish, value, 3), ("stop", "10", 3), ("stop", "18", 3)])
    with pytest.raises(IncompleteLocalResponse, match="numeric_mismatch"):
        await model.respond("Python. ¿Qué imprime print(sum([2,8,6]))? Responde solo con el número.")
    assert len(requests) == 3
    assert "10 + 6" in requests[-1]["messages"][-1]["content"]


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", ["voice", "history", "project", "custom", "tools"])
async def test_qwen_compact_preserves_context(qwen, mode):
    model, requests, replies = qwen
    text = "Python. ¿Qué imprime print(sum([2,8,6]))? Responde solo con el número."
    system = ("### IDENTIDAD Y REGLAS DE LISETH (SOUL):\nPerfil de prueba\n"
              "### CONTEXTO TEMPORAL Y NAVEGACIÓN EN TIEMPO REAL:\n")
    if mode == "project":
        system += "Contexto de proyecto activo: Ejemplo"
    if mode == "custom":
        system += "### INSTRUCCIONES ESPECÍFICAS DE LA CONSULTA:\nFormato personalizado"
    turns = [{"role": "user", "parts": [{"text": text}]}]
    if mode == "history":
        turns.insert(0, {"role": "model", "parts": [{"text": "Referencia anterior"}]})
    replies.extend([("stop", "10", 3), ("stop", "16", 3)])
    result = await model.respond(contents=turns, system_prompt=system, voice=mode == "voice",
                                 tools=[{"name":"test"}] if mode == "tools" else None)
    assert result["inferenceCalls"] == len(requests) == 2
    assert system in requests[-1]["messages"][0]["content"]
    if mode == "history":
        assert requests[-1]["messages"][1]["content"] == "Referencia anterior"


@pytest.mark.asyncio
async def test_qwen_length_keeps_odd_operand_and_limits_inferences(qwen):
    model, requests, replies = qwen
    replies.extend([("stop", "9", 2), ("stop", "2", 2), ("stop", "2", 2), ("stop", "4", 2), ("stop", "5", 2)])
    result = await model.respond("Python. ¿Qué imprime print(len([9,8,8,7,6]))? Responde solo con el número.")
    assert result["text"] == "5" and result["inferenceCalls"] == 5
    assert result["usage"] == {"input": 55, "output": 10}
    assert requests[0]["messages"][-1]["content"] == "1+1+1+1+1"
    assert all("1 + 1" in r["messages"][-1]["content"] for r in requests[1:3])
    assert "4 + 1" in requests[-1]["messages"][-1]["content"]


@pytest.mark.asyncio
@pytest.mark.parametrize("finish,value", [
    ("length","2"), ("stop","2 más instrucciones"), ("stop",""), ("stop","12345678"),
    ("tool_calls","3"), ("content_filter","2"),
])
async def test_qwen_rejects_bad_intermediate(qwen, finish, value):
    model, requests, replies = qwen
    replies.append((finish, value, 2))
    with pytest.raises(IncompleteLocalResponse):
        await model.respond("Python. ¿Qué imprime print(sum([2,8,6]))? Responde solo con el número.",
                            system_prompt="Perfil de prueba")
    assert len(requests) == 1
