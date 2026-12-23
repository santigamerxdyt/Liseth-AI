"""Run the installed Qwen model on loopback, under the current Windows user."""
import ast
import asyncio
import atexit
import logging
import os
import re
import secrets
import socket
import subprocess
import threading
import time
from pathlib import Path
from typing import NamedTuple

import httpx

from app.config import settings
from app.services.closed_reasoning import UnverifiedStep, compound_arithmetic, problem

logger = logging.getLogger(__name__)


_PYTHON_OUTPUT = re.compile(
    r"(?:en\s+)?python\s*[.,:]?\s*¿?qu[ée]\s+(?:imprime|muestra)\s+"
    r"(?P<source>print\s*\([^\r\n]*\))\s*\?\s*(?P<suffix>[^\r\n]*)",
    re.IGNORECASE,
)
_EXACT_FORMAT = re.compile(r"\b(?:responde|contesta|devuelve)\s+solo\s+(?:con|el número)\b", re.IGNORECASE)
_DISTANCE = re.compile(
    r"(?:un|una|el|la)\s+[a-záéíóúñ]+\s+(?:viaja|va|circula|avanza|se desplaza)\s+"
    r"([1-9][0-9]{0,2})\s+horas?\s+a\s+([1-9][0-9]{0,3})\s*km/h\.\s+"
    r"(?:responde|contesta|devuelve)\s+solo\s+con\s+el\s+n[úu]mero\s+de\s+kil[óo]metros\.?", re.IGNORECASE,
)
_DAY = r"(?:lunes|martes|mi[ée]rcoles|jueves|viernes|s[áa]bado|domingo)"
_RESCHEDULE = re.compile(
    r"((?:la|el|un|una)\s+[a-záéíóúñ]+)\s+se\s+(?:mueve|cambia|traslada|aplaza|adelanta|pasa)"
    rf"\s+del\s+({_DAY})\s+al\s+({_DAY})\.\s+"
    r"((?:responde|contesta|devuelve)\s+solo\s+(?:con\s+)?el\s+nuevo\s+d[íi]a\.?)", re.IGNORECASE,
)
_BASE = "Eres Liseth. Responde en español, de forma breve y concreta."
_DIGITS = ("\nSigue estrictamente el formato pedido. Si solicitan un número, devuelve solo cifras, "
           "sin palabras, etiquetas ni operaciones.")


def _numeric_print_arg(text: str) -> ast.expr | None:
    """Parse one print argument for an exact numeric request. Never execute user code."""
    if len(text) > 800:
        return None
    match = _PYTHON_OUTPUT.fullmatch(text.strip())
    if not match or not re.fullmatch(
        r"(?:responde|contesta|devuelve)\s+solo\s+(?:con\s+)?(?:el|un)\s+n[úu]mero\.?",
        match["suffix"], re.IGNORECASE,
    ):
        return None
    try:
        expr = ast.parse(match["source"], mode="eval").body
    except (SyntaxError, ValueError, RecursionError):
        return None
    if not (isinstance(expr, ast.Call) and isinstance(expr.func, ast.Name)
            and expr.func.id == "print" and len(expr.args) == 1 and not expr.keywords):
        return None
    return expr.args[0]


def standalone_numeric_output(text: str) -> bool:
    """Classify closed numeric examples. Never run the supplied code or compute its answer."""
    arg = _numeric_print_arg(text)

    def numeric(node):
        if isinstance(node, ast.Constant):
            return type(node.value) in (int, float)
        if isinstance(node, (ast.List, ast.Tuple)):
            return all(map(numeric, node.elts))
        if isinstance(node, ast.UnaryOp):
            return isinstance(node.op, (ast.USub, ast.UAdd)) and numeric(node.operand)
        if isinstance(node, ast.BinOp):
            return numeric(node.left) and numeric(node.right)
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
            return (node.func.id in {"abs", "sum", "len", "min", "max", "round", "pow", "range"}
                    and not node.keywords and bool(node.args) and all(map(numeric, node.args)))
        return False

    return numeric(arg)


def standalone_reschedule(text: str) -> bool:
    return len(text) <= 280 and bool(_RESCHEDULE.fullmatch(text.strip()))


class _NumericTask(NamedTuple):
    operation: str
    operands: list[str]

    @property
    def terms(self):
        return self.operands if self.operation == "sum" else []

    def prompt(self):
        if self.operation == "max":
            return "Devuelve solo el número más grande de la lista.", ",".join(self.operands)
        if self.operation == "min":
            expression = "min(" + ",".join(self.operands) + ")"
        else:
            operator = "*" if self.operation == "product" else "+"
            expression = operator.join(self.operands)
        return "You are a calculator. Output the number only.", expression

    def accepts(self, answer: str) -> bool:
        """Check a generated integer only after inference. Never supply the result to the model or user."""
        if not re.fullmatch(r"0|[1-9][0-9]{0,6}", answer):
            return False
        values = list(map(int, self.operands))
        if self.operation == "product":
            return int(answer) == values[0] * values[1]
        return int(answer) == {"sum": sum, "min": min, "max": max}[self.operation](values)


def _numeric_task(text: str) -> _NumericTask | None:
    """Recognize closed operations without running code or solving the task."""
    distance = _DISTANCE.fullmatch(text.strip()) if len(text) <= 280 else None
    if distance:
        return _NumericTask("product", list(distance.groups()))
    call = _numeric_print_arg(text)
    if not (isinstance(call, ast.Call) and isinstance(call.func, ast.Name)
            and call.func.id in {"sum", "len", "min", "max"} and len(call.args) == 1 and not call.keywords
            and isinstance(call.args[0], (ast.List, ast.Tuple))):
        return None
    items = call.args[0].elts
    if not 2 <= len(items) <= 6:
        return None
    if not all(isinstance(item, ast.Constant) and type(item.value) is int and 0 <= item.value < 1_000_000
               for item in items):
        return None
    if call.func.id == "len":
        return _NumericTask("sum", ["1"] * len(items))
    return _NumericTask(call.func.id, [str(item.value) for item in items])


def _addition(left: str, right: str) -> str:
    return f"Calcula {left} + {right}. Responde solo con el número."


def _plain_context(system_prompt: str | None) -> bool:
    """Keep arbitrary caller instructions, project prompts and custom profiles intact."""
    return not system_prompt or (
        system_prompt.startswith("### IDENTIDAD Y REGLAS DE LISETH (SOUL):\n")
        and "### CONTEXTO TEMPORAL Y NAVEGACIÓN EN TIEMPO REAL:" in system_prompt
        and "### INSTRUCCIONES ESPECÍFICAS DE LA CONSULTA:" not in system_prompt
        and "Contexto de proyecto activo:" not in system_prompt
    )


def _frame_question(text: str) -> tuple[str, bool]:
    """Separate standalone Python output questions from code without evaluating it."""
    match = _PYTHON_OUTPUT.fullmatch(text.strip())
    if match:
        text = f"Python:\n{match['source']}\n¿Cuál es la salida exacta? {match['suffix']}".rstrip()
    return text, bool(match or _EXACT_FORMAT.search(text))


class IncompleteLocalResponse(ValueError):
    """Safe diagnostics for the router. Never include the unspoken output."""

    def __init__(self, reason, attempts, *, calls=0, usage=None):
        self.reason = reason
        self.attempts = attempts
        self.calls = calls
        self.usage = dict(usage or {})
        super().__init__(f"El modelo local no terminó su respuesta ({reason}).")


class LocalChat:
    MAX_TOKENS = 240

    def __init__(self):
        self.lock = threading.RLock()
        self.process = None
        self.url = ""
        self.token = ""

    @property
    def directory(self):
        return Path(os.environ.get("LISETH_LOCAL_CHAT_DIR") or settings.DATA_DIR / "local-chat").resolve()

    def installed(self):
        return (os.getenv("LISETH_LOCAL_CHAT", "true").lower() not in {"false", "0"} and
                all((self.directory / name).is_file() for name in ("llama-server.exe", "model.gguf")))

    def close(self):
        with self.lock:
            if self.process and self.process.poll() is None:
                self.process.terminate()
                try:
                    self.process.wait(timeout=3)
                except subprocess.TimeoutExpired:
                    self.process.kill()
                    self.process.wait(timeout=3)
            self.process = None
            self.token = ""

    def ensure_server(self):
        with self.lock:
            if self.process and self.process.poll() is None:
                return self.url, self.token
            if not self.installed():
                raise RuntimeError("El modelo local no está instalado.")
            with socket.socket() as sock:
                sock.bind(("127.0.0.1", 0))
                port = sock.getsockname()[1]
            self.url = f"http://127.0.0.1:{port}"
            self.token = secrets.token_urlsafe(32)
            root = self.directory
            from app.ops.runtime import ACTIVE
            options = ["-ngl", "0"] if ACTIVE else []
            self.process = subprocess.Popen([
                str(root / "llama-server.exe"), "-m", str(root / "model.gguf"),
                "--alias", "qwen-local", "--host", "127.0.0.1", "--port", str(port),
                "-c", "4096", "-t", str(ACTIVE["threads"] if ACTIVE else 4), "-np", "1", "--no-webui", *options, "--api-key", self.token,
            ], cwd=root, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            try:
                until = time.monotonic() + 14
                with httpx.Client(trust_env=False, timeout=1.0) as client:
                    while self.process.poll() is None and time.monotonic() < until:
                        try:
                            resp = client.get(self.url + "/v1/models", headers={"Authorization": "Bearer " + self.token})
                            if resp.is_success and any(m.get("id") == "qwen-local" for m in resp.json().get("data", [])):
                                return self.url, self.token
                        except httpx.TransportError:
                            pass
                        time.sleep(.15)
                raise RuntimeError("El modelo local no está listo.")
            except BaseException:
                self.close()
                raise

    async def respond(self, prompt=None, contents=None, system_prompt=None, tools=None, *, voice=False, **kwargs):
        instruction = _BASE
        if system_prompt:
            instruction += "\n" + system_prompt[-1800:]
        messages = [{"role": "system", "content": instruction}]
        for turn in (contents or [])[-4:]:
            body = "".join(p.get("text", "") for p in turn.get("parts", []) if isinstance(p, dict))
            if body:
                messages.append({"role": "user" if turn.get("role") == "user" else "assistant", "content": body[-900:]})
        if not contents and prompt:
            messages.append({"role": "user", "content": prompt[-1800:]})
        if len(messages) == 1:
            raise ValueError("Este modelo local admite texto.")
        exact = False
        terms = []
        task = None
        plan = None
        if messages[-1]["role"] == "user":
            question = messages[-1]["content"]
            task = _numeric_task(question)
            terms = task.terms if task else []
            standalone = (not voice and len(messages) == 2 and len(contents or []) <= 1
                          and not (prompt and contents) and not tools
                          and _plain_context(system_prompt))
            if standalone and not system_prompt and not task:
                plan = problem(question) or compound_arithmetic(_numeric_print_arg(question))
            if standalone and (task or standalone_numeric_output(question)):
                messages[0]["content"] = _BASE
            if not standalone or len(terms) == 2:
                task = None
            schedule = _RESCHEDULE.fullmatch(question.strip()) if standalone and len(question) <= 280 else None
            if schedule:
                subject, previous, updated, instruction = schedule.groups()
                question = f"{subject}. Fecha anterior: {previous}. Fecha nueva: {updated}. {instruction}"
                messages[0]["content"] = _BASE
            messages[-1]["content"], exact = _frame_question(question)
            if terms or "solo con el número" in messages[-1]["content"].casefold():
                messages[0]["content"] += _DIGITS
        url, token = await asyncio.to_thread(self.ensure_server)
        request = {"model": "qwen-local", "messages": messages, "temperature": 0.0 if exact else .35,
                   "max_tokens": self.MAX_TOKENS}
        if exact or plan:
            # Evaluate the complete prompt consistently, regardless of the preceding request.
            request["cache_prompt"] = False
            request["temperature"] = 0.0
        if voice:
            request["repeat_penalty"] = 1.1
        usage = {"input": 0, "output": 0}
        attempts = []
        calls = 0

        def incomplete(reason, details):
            return IncompleteLocalResponse(reason, details, calls=calls, usage=usage)

        def result(text):
            data = {"text": text, "model": "Qwen2.5-0.5B-Instruct Q4_K_M", "brain": "qwen-local",
                    "usage": usage, "inferenceCalls": calls}
            if voice:
                data["voiceAttempts"] = attempts
            return data

        async with httpx.AsyncClient(trust_env=False, timeout=22) as client:
            async def infer(payload):
                nonlocal calls
                response = await client.post(url + "/v1/chat/completions",
                                             headers={"Authorization": "Bearer " + token}, json=payload)
                response.raise_for_status()
                calls += 1
                data = response.json()
                choice = data["choices"][0]
                answer = (choice["message"].get("content") or "").strip()
                finish = choice.get("finish_reason")
                counts = data.get("usage", {})
                output = counts.get("completion_tokens", 0)
                usage["input"] += counts.get("prompt_tokens", 0)
                usage["output"] += output
                reason = finish if finish in ("stop", "length", "max_tokens", "content_filter", "tool_calls") else "other"
                if finish == "stop" and not answer:
                    reason = "empty"
                return answer, reason, output

            if plan:
                async def ask(instruction, question):
                    value, reason, output = await infer({**request, "max_tokens": 16, "messages": [
                        {"role": "system", "content": instruction or _BASE},
                        {"role": "user", "content": question},
                    ]})
                    attempts.append({"finish": reason, "tokens": output, "limit": 16})
                    if reason != "stop":
                        raise incomplete(reason, attempts)
                    return value

                try:
                    return result(await plan.solve(ask))
                except UnverifiedStep:
                    raise incomplete("unverified_step", attempts) from None

            # Only operands go into the short request. Keep the original question for fallback.
            if task:
                instruction, expression = task.prompt()
                probe = {**request, "max_tokens": 12, "messages": [
                    {"role": "system", "content": instruction},
                    {"role": "user", "content": expression},
                ]}
                value, reason, output = await infer(probe)
                if reason == "stop" and task.accepts(value):
                    return result(value)
                if reason not in {"stop", "empty", "length", "max_tokens"}:
                    raise incomplete(reason, [{"finish": reason, "tokens": output, "limit": 12}])

            # Bounded pairwise reduction. Only validated integer text reaches another prompt.
            # The last call retains the chat context and is the sole source of the reply.
            while len(terms) > 2:
                partials = []
                for idx in range(0, len(terms) - 1, 2):
                    pair = _addition(terms[idx], terms[idx + 1])
                    step = {**request, "max_tokens": 16, "messages": [
                        {"role": "system", "content": _BASE + _DIGITS},
                        {"role": "user", "content": pair},
                    ]}
                    value, reason, output = await infer(step)
                    if reason != "stop" or not re.fullmatch(r"[0-9]{1,7}", value):
                        failure = reason if reason != "stop" else "non_numeric"
                        raise incomplete(failure, [{"finish": failure, "tokens": output, "limit": 16}])
                    partials.append(value)
                if len(terms) % 2:
                    partials.append(terms[-1])
                terms = partials
            if terms:
                messages[-1]["content"] = _addition(*terms)

            for attempt in range(2):
                answer, reason, output = await infer(request)
                attempts.append({"finish": reason, "tokens": output, "limit": request["max_tokens"]})
                if reason == "stop":
                    break
                logger.warning("Qwen local: fin=%s, tokens=%s/%s, intento=%d",
                               reason, output, request["max_tokens"], attempt + 1)
                if not voice or attempt or reason not in ("length", "max_tokens", "empty"):
                    raise incomplete(reason, attempts)
                # Retry only local generation, under the router's original deadline.
                # Keep the unfinished text out of the prompt, history and speaker.
                concise = messages[0]["content"] + "\nResponde en pocas palabras, con frases completas y sin repetir ideas."
                request = {**request, "messages": [{"role": "system", "content": concise}, *messages[1:]],
                           "temperature": 0.0 if exact else .15, "repeat_penalty": 1.15, "max_tokens": 160}
        if task and not task.accepts(answer):
            raise incomplete("numeric_mismatch", attempts)
        return result(answer)


local_chat = LocalChat()
atexit.register(local_chat.close)
