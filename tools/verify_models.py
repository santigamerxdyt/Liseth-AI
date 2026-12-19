"""Compare fixed synthetic tasks without sending history, tools, files or credentials to other providers."""
import argparse
import asyncio
import json
import logging
import re
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

CASES = {
    "suma": ("Calcula 17 + 8.", "25"),
    "python": ("En Python, ¿qué imprime print(sum(n*n for n in range(4)))?", "14"),
    "logica": ("Una caja tiene 18 fichas. Retiro un tercio, añado 7 y reparto las que quedan "
               "entre 3 personas por igual. ¿Cuántas fichas sobran?", "1"),
}


async def run(providers):
    from app.services.brain_router import BrainRouter
    from app.services.local_chat import local_chat
    router = BrainRouter()
    calls = {"qwen": local_chat.respond, "gemini": router.call_gemini,
             "groq": router.call_groq, "claude": router.call_claude}
    for name in providers:
        for task, (question, expected) in CASES.items():
            start = time.monotonic()
            result = {"provider": name, "task": task}
            try:
                data = await asyncio.wait_for(calls[name](prompt=question + " Responde solo con el número."), 48)
                answer = data["text"].strip().strip(" .\n*'"+chr(96))
                result.update(model=data["model"], correct=answer == expected)
            except Exception as exc:
                # Never include exception bodies, URLs, keys or model responses in the report.
                status = re.search(r"(?i)HTTP\s+(\d{3})", str(exc))
                reason = "saldo insuficiente" if "insuficiente" in str(exc) else (
                    "HTTP " + status[1] if status else type(exc).__name__)
                result["error"] = reason
            result["seconds"] = round(time.monotonic() - start, 2)
            print(json.dumps(result, ensure_ascii=True), flush=True)
            if "error" in result:
                break
    await router.close()


if __name__ == "__main__":
    logging.disable(logging.CRITICAL)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--providers", choices=["qwen", "gemini", "claude", "groq"], nargs="+", default=["qwen"])
    asyncio.run(run(parser.parse_args().providers))
