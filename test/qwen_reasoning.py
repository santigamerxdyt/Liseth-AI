"""Isolated inference checks. Only the scorer sees the reference answers."""
import hashlib
import json
from pathlib import Path
import time
from unittest.mock import patch
from uuid import uuid4

import httpx

from app.services.evaluation import QWEN_CASES, TRANSFER_CASES, qwen_summary, qwen_usage
from app.services.intelligence import plain
from app.services.local_chat import IncompleteLocalResponse, local_chat


def fixtures(group="diagnostic"):
    data = Path(__file__).with_name("qwen_reasoning_cases.json").read_bytes().replace(b"\r\n", b"\n")
    groups = json.loads(data)
    for extra in ("unseen", "control"):
        raw = Path(__file__).with_name(f"qwen_reasoning_{extra}.json").read_bytes().replace(b"\r\n", b"\n")
        groups[extra] = json.loads(raw)
        if group == extra:
            data = raw
    rows = [case for cases in groups.values() for case in cases]
    known = {plain(row[1]) for row in QWEN_CASES + TRANSFER_CASES}
    if (any(len(cases) != 12 for cases in groups.values())
            or len({row[0] for row in rows}) != len(rows)
            or len({plain(row[1]) for row in rows} - known) != len(rows)):
        raise ValueError("La batería contiene repeticiones o está incompleta.")
    return groups, hashlib.sha256(data).hexdigest()


async def evaluate_reasoning(group):
    sets, digest = fixtures(group)
    cases = sets[group]
    rows = []
    post = httpx.AsyncClient.post
    calls = []

    async def measure(client, url, *args, **kwargs):
        response = await post(client, url, *args, **kwargs)
        if str(url) == local_chat.url + "/v1/chat/completions":
            body = response.json()
            choice = body["choices"][0]
            calls.append(dict(text=(choice["message"].get("content") or "").strip(),
                              finish=choice["finish_reason"], input=body["usage"]["prompt_tokens"],
                              output=body["usage"]["completion_tokens"]))
        return response

    with patch.object(httpx.AsyncClient, "post", measure):
        for task, prompt, expected in cases:
            calls.clear()
            start = time.perf_counter()
            row = dict(provider="qwen-local", task=task, inputMode="prompt", passed=False)
            answer = None
            try:
                answer = await local_chat.respond(prompt)
                row.update(brain=answer["brain"], model=answer["model"])
            except IncompleteLocalResponse as exc:
                row.update(error=type(exc).__name__, reason=exc.reason)
            except Exception as exc:
                row.update(error=type(exc).__name__)
            row.update(ms=round((time.perf_counter() - start) * 1000, 2),
                       inferenceCalls=len(calls), attempts=list(calls),
                       usage={key: sum(c[key] for c in calls) for key in ("input", "output")})
            if calls and answer:
                row["verified"] = (calls[-1]["finish"] == "stop" and calls[-1]["text"] == answer["text"]
                                   and row["usage"] == answer["usage"]
                                   and row["inferenceCalls"] == answer["inferenceCalls"])
                row["passed"] = row["verified"] and plain(calls[-1]["text"]).strip(" .\n") == expected
            rows.append(row)
    return dict(suite="reasoning-es-1/" + group, runId=uuid4().hex, casesSha256=digest, models=rows,
                qwen=qwen_summary(rows, cases), qwenUsage=qwen_usage(rows))
