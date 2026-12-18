"""Run the installed Qwen model on loopback, under the current Windows user."""
import asyncio
import atexit
import os
import secrets
import socket
import subprocess
import threading
import time
from pathlib import Path

import httpx

from app.config import settings


class LocalChat:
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
            self.process = subprocess.Popen([
                str(root / "llama-server.exe"), "-m", str(root / "model.gguf"),
                "--alias", "qwen-local", "--host", "127.0.0.1", "--port", str(port),
                "-c", "4096", "-t", "4", "-np", "1", "--no-webui", "--api-key", self.token,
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

    async def respond(self, prompt=None, contents=None, system_prompt=None, tools=None, **kwargs):
        url, token = await asyncio.to_thread(self.ensure_server)
        instruction = "Eres Liseth. Responde en español, de forma breve y concreta."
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
        async with httpx.AsyncClient(trust_env=False, timeout=22) as client:
            response = await client.post(url + "/v1/chat/completions", headers={"Authorization": "Bearer " + token},
                json={"model": "qwen-local", "messages": messages, "temperature": .35, "max_tokens": 240})
            response.raise_for_status()
            data = response.json()
        choice = data["choices"][0]
        answer = choice["message"]["content"].strip()
        if not answer or choice.get("finish_reason") != "stop":
            raise ValueError("El modelo local no terminó su respuesta.")
        usage = data.get("usage", {})
        return {"text": answer, "model": "Qwen2.5-0.5B-Instruct Q4_K_M", "brain": "qwen-local",
                "usage": {"input": usage.get("prompt_tokens", 0), "output": usage.get("completion_tokens", 0)}}


local_chat = LocalChat()
atexit.register(local_chat.close)
