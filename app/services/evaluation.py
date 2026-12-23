"""Versioned acceptance probes. No client-supplied scores, costs, code or URLs."""
from pathlib import Path
import time
from uuid import uuid4

from app.services.intelligence import context_for, plain

SUITE = "2026.12.19-1"


def evaluate_agents():
    from app.autonomous.agents import AgentRegistry
    from app.services.hermes_adapter import hermes_adapter
    from app.services.voice_engine import is_stop_command
    from app.services.code_analyzer import code_analyzer
    from app.services.academic_research_service import academic_research_service
    from app.services.business_strategy_service import business_strategy_service
    from app.services.data_ml_service import data_ml_service
    from app.services.speech_input import playback_pcm16
    import io
    import wave

    def pcm():
        stream = io.BytesIO()
        with wave.open(stream, "wb") as w:
            w.setparams((1, 2, 16000, 0, "NONE", ""))
            w.writeframes(b"\x04\x00" * 320)
        return playback_pcm16(stream.getvalue(), 16000) == b"\x04\x00" * 320

    def citation():
        data = {"title": "Ejemplo QA", "year": "2021", "authors": ["Rivera, Ana"]}
        reference = academic_research_service.format_apa_citation(data)
        return "Ejemplo QA" in reference["bibliography"] and "2021" in reference["parenthetical"]

    def syntax():
        inspect = code_analyzer._analyze
        return not inspect(Path("qa.py"), "def f(:")["ok"] and inspect(Path("qa.py"), "x = 1")["ok"]

    cases = {
        "Main Assistant": ("Organiza mi día", "context_for", lambda: context_for("continúa")[0]["needsClarification"]),
        "Coding Agent": ("Revisa mi código", "code_analyzer", syntax),
        "Research Agent": ("Prepara citas en APA", "format_apa_citation", citation),
        "Voice Agent": ("Ajusta la voz", "is_stop_command",
                        lambda: is_stop_command("Liseth, silencio") and not is_stop_command("necesito silencio para leer")),
        "Business Agent": ("Prepara una matriz FODA", "generate_foda",
                           lambda: "Taller QA" in business_strategy_service.generate_foda("Taller QA")),
        "Data Agent": ("Estudia este dataset", "linear_regression",
                       lambda: "8.0" in data_ml_service.linear_regression([1, 2, 3], [2, 4, 6], 4)),
        "Media Agent": ("Analiza audio WAV", "playback_pcm16", pcm),
        "Documentation Agent": ("Revisa la documentación", "context_for",
                                lambda: context_for("continúa", "Prueba", ["tipo=A", "tipo=B"])[0]["conflicts"] == ["tipo"]),
    }
    rows = []

    def run(agent, probes):
        start = time.perf_counter()
        errors = []
        for name, fn in probes:
            try:
                if fn() is not True:
                    errors.append({"case": name, "reason": "mismatch"})
            except Exception as exc:
                errors.append({"case": name, "reason": type(exc).__name__})
        rows.append({"agent": agent, "attempted": len(probes), "completed": len(probes)-len(errors),
                     "failed": len(errors), "errors": errors, "checks": [p[0] for p in probes],
                     "score": round(100*(len(probes)-len(errors))/len(probes)),
                     "ms": round((time.perf_counter()-start)*1000, 3), "providerCostUsd": 0})

    for agent, (prompt, tool, check) in cases.items():
        run(agent, [("route", lambda: hermes_adapter.select_agent_for_prompt(prompt).name == agent), (tool, check)])
    # No runtime services injected. All negative controls must stop before dispatch.
    registry = AgentRegistry(None, None, None, None, None, None, None)
    for spec in registry.list_agents():
        agent_id = spec["agent_id"]
        run("autonomous/" + agent_id, [
            ("delegation", lambda: registry.check_delegation_allowed(agent_id, [])["allowed"]),
            ("cycle", lambda: not registry.check_delegation_allowed(agent_id, [agent_id])["allowed"]),
            ("scope", lambda: registry.execute_task({"assigned_agent": agent_id,
                "action_type": "qa_out_of_scope"}).get("denied") is True),
        ])
    return {"suite": SUITE, "runId": uuid4().hex, "agents": rows, "failed": sum(r["failed"] for r in rows)}


MODEL_CASES = (
    ("instructions", "Responde solo con el número que resulta de 17 + 8.", "25"),
    ("code", "Python. ¿Qué imprime print(sum([3,4,5]))? Responde solo con el número.", "12"),
    ("document", "Acta: el lote Z se entrega en Lima. Responde solo con la ciudad de entrega.", "lima"),
    ("reasoning", "Un tren viaja 2 horas a 40 km/h. Responde solo con el número de kilómetros.", "80"),
)

# Repeat the original Python question with a chat envelope as a context control.
MODEL_SUITE = "2026.12.19-2"
CONTEXT_CASES = (
    ("context_sum", MODEL_CASES[1][1], "12"),
    ("context_other_sum", "En Python, ¿qué imprime print(sum([2,6,7]))? Responde solo con el número.", "15"),
    ("context_length", "Python: ¿Qué muestra print(len([4,5,6]))? Responde solo con el número.", "3"),
    ("context_four_sum", "Python. ¿Qué imprime print(sum([1, 2, 3, 4]))? Responde solo con el número.", "10"),
    ("context_max", "Python. ¿Qué imprime print(max([2, 6, 7]))? Responde solo con el número.", "7"),
    ("context_spaces", "Python. ¿Qué imprime print(sum([3, 4, 5]))? Responde solo con el número.", "12"),
)
QWEN_CASES = MODEL_CASES + CONTEXT_CASES

# A separate set, fixed before the first run. Never include these cases in the original score.
TRANSFER_SUITE = "es-2026.12.20-1"
TRANSFER_CASES = (
    ("subtraction", "Calcula 38 - 14. Responde solo con el número.", "24"),
    ("product", "Responde solo con el número que resulta de 7 × 6.", "42"),
    ("distance", "Una ciclista viaja 3 horas a 12 km/h. Responde solo con el número de kilómetros.", "36"),
    ("rows", "Hay 4 filas de 5 fichas cada una. ¿Cuántas fichas hay en total? Responde solo con el número.", "20"),
    ("destination", "El envío A llega a Cali y el envío B llega a Quito. Responde solo con la ciudad del envío B.", "quito"),
    ("rescheduled", "La reunión se mueve del lunes al jueves. Responde solo con el nuevo día.", "jueves"),
    ("context_zero", "Python. ¿Qué imprime print(sum([0, 6, 2]))? Responde solo con el número.", "8"),
    ("context_tuple", "En Python, ¿qué muestra print(sum((8,1,3,2,4)))? Contesta solo con el número.", "18"),
    ("context_repeated", "Python. ¿Qué imprime print(len((9,9,1,6,9)))? Devuelve solo el número.", "5"),
    ("context_largest", "Python. ¿Qué imprime print(max([11,2,7]))? Responde solo con el número.", "11"),
    ("context_smallest", "Python. ¿Qué imprime print(min([8,3,5,7]))? Responde solo con el número.", "3"),
    ("context_absolute", "Python. ¿Qué muestra print(abs(-14))? Responde solo con el número.", "14"),
)


def qwen_summary(rows, cases=QWEN_CASES):
    """Require one measured Qwen response per case in the selected suite."""
    required = [task for task, _, _ in cases]
    local = [r for r in rows if r["provider"] == "qwen-local"]
    passed = []
    for task in required:
        matches = [r for r in local if r["task"] == task]
        if len(matches) == 1:
            row = matches[0]
            mode = "chat" if task.startswith("context_") else "prompt"
            if (row.get("passed") is True and not row.get("error") and row.get("brain") == "qwen-local"
                    and row.get("inputMode") == mode and row.get("inferenceCalls", 0) > 0
                    and row.get("usage", {}).get("output", 0) > 0):
                passed.append(task)
    return {"passed": len(passed), "required": len(required), "complete": passed == required,
            "missingOrFailed": [task for task in required if task not in passed]}


def qwen_usage(rows):
    """Sum reported work, including retries and incorrect answers, excluding other providers."""
    local = [r for r in rows if r["provider"] == "qwen-local"]
    tokens_in = sum(r.get("usage", {}).get("input", 0) for r in local)
    tokens_out = sum(r.get("usage", {}).get("output", 0) for r in local)
    return {"calls": sum(r.get("inferenceCalls", 0) for r in local),
            "input": tokens_in, "output": tokens_out, "tokens": tokens_in + tokens_out,
            "ms": round(sum(r["ms"] for r in local), 2)}


async def evaluate_local_models(*, transfer=False):
    import psutil
    from app.services.local_chat import IncompleteLocalResponse, local_chat
    from app.services.embedded_brain import embedded_engine
    from app.services.soul_service import soul_service

    rows = []
    qwen_cases = TRANSFER_CASES if transfer else QWEN_CASES
    direct = tuple(case for case in qwen_cases if not case[0].startswith("context_"))
    for provider in ("embedded-cognitive", "qwen-local"):
        if provider == "qwen-local" and not local_chat.installed():
            continue
        contextual_system = None
        cases = qwen_cases if provider == "qwen-local" else direct
        for task, prompt, expected in cases:
            started = time.perf_counter()
            row = dict(provider=provider, task=task, providerCostUsd=0, passed=False)
            try:
                if provider == "qwen-local":
                    if task.startswith("context_"):
                        if transfer or contextual_system is None:
                            contextual_system = (soul_service.build_system_instruction(owner=True, message=prompt, project="")
                                                 + "\n" + context_for(prompt)[1])
                        row["inputMode"] = "chat"
                        answer = await local_chat.respond(
                            contents=[{"role":"user", "parts":[{"text":prompt}]}], system_prompt=contextual_system)
                    else:
                        row["inputMode"] = "prompt"
                        answer = await local_chat.respond(prompt)
                    row["brain"] = answer["brain"]
                    row["inferenceCalls"] = answer["inferenceCalls"]
                    row["usage"] = answer["usage"]
                    row["serverRssMiB"] = round(psutil.Process(local_chat.process.pid).memory_info().rss / 2**20, 1)
                else:
                    answer = embedded_engine.process(prompt=prompt)
                row["model"] = answer["model"]
                row["passed"] = plain(answer["text"]).strip(" .\n") == expected
            except IncompleteLocalResponse as exc:
                row.update(error=type(exc).__name__, reason=exc.reason, inferenceCalls=exc.calls, usage=exc.usage)
            except Exception as exc:
                row["error"] = type(exc).__name__
            row["ms"] = round((time.perf_counter()-started)*1000, 2)
            rows.append(row)
    from app.services.intelligence import exact_number
    checks = []
    for task, prompt, expected in direct:
        start = time.perf_counter()
        number = exact_number(prompt)
        if number is not None:
            checks.append(dict(task=task, passed=number == expected, ms=round((time.perf_counter()-start)*1000, 3),
                               providerCalls=0))
    return {"suite": TRANSFER_SUITE if transfer else MODEL_SUITE, "runId": uuid4().hex,
            "models": rows, "qwen": qwen_summary(rows, qwen_cases),
            "qwenUsage": qwen_usage(rows), "localCalculations": checks}
