"""Worker copied into the disposable directory by verify_local.py."""
import asyncio
import datetime
import json
import logging
import os
from pathlib import Path
import sys
import time

import psutil
from fastapi.testclient import TestClient


def stamp():
    return datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds")


def main(duration, report):
    if not Path.cwd().name.startswith("liseth-verificacion-") or os.getenv("SDL_AUDIODRIVER") != "dummy":
        raise RuntimeError("Ejecutar desde tools/verify_local.py --soak-seconds")
    logging.disable(logging.INFO)
    from app.config import settings
    from app.main import app
    from app.services.background_worker_service import background_worker
    from app.services.local_chat import local_chat
    settings.BACKGROUND_ENABLED = False
    settings.FREE_ACCESS = True
    proc = psutil.Process()
    data = dict(started=stamp(), durationRequested=duration, status="running", pid=proc.pid,
                samples=0, requests=0, jobs=0, failedSamples=0, maxRssMiB=0, maxThreads=0,
                modelCycles=0, maxGapSeconds=0, errors=[])

    def publish():
        data.update(updated=stamp(), elapsedSeconds=round(time.monotonic() - start, 1))
        temp = report.with_suffix(".tmp")
        temp.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
        temp.replace(report)

    def check_model():
        if "LISETH_TEST_CHAT_DIR" not in os.environ:
            return
        os.environ["LISETH_LOCAL_CHAT_DIR"] = os.environ["LISETH_TEST_CHAT_DIR"]
        try:
            result = asyncio.run(local_chat.respond(prompt="Devuelve solo el número 7."))
            process = local_chat.process
            if not result["text"] or not process:
                raise RuntimeError("Sin inferencia")
        finally:
            local_chat.close()
        if process.poll() is None:
            raise RuntimeError("El proceso del modelo no terminó")
        data["modelCycles"] += 1

    start = last = time.monotonic()
    interval = min(60, max(2, duration / 12))
    with TestClient(app, base_url="http://localhost", client=("127.0.0.1", 5123)) as client:
        while True:
            now = time.monotonic()
            data["maxGapSeconds"] = max(data["maxGapSeconds"], round(now - last, 2))
            last = now
            try:
                for path in ("/health", "/api/system/diagnostics", "/api/voice/state"):
                    response = client.get(path)
                    response.raise_for_status()
                    payload = response.json()
                    if path.endswith("diagnostics") and payload["status"] != "ready":
                        raise RuntimeError("Diagnóstico")
                    if payload.get("isRunning") or payload.get("microphoneActive"):
                        raise RuntimeError("Micrófono")
                    data["requests"] += 1
                task = background_worker.submit_task("QA", sum, [2, 3], notify_user=False)
                deadline = time.monotonic() + 5
                while task.status.value in ("queued", "running") and time.monotonic() < deadline:
                    time.sleep(.025)
                if task.result != 5:
                    raise RuntimeError("Cola")
                data["jobs"] += 1
                if not data["samples"] or (duration >= 3600 and now - start >= duration):
                    check_model()
            except Exception as exc:
                data["failedSamples"] += 1
                data["errors"] = (data["errors"] + [{"at": stamp(), "type": type(exc).__name__}])[-20:]
            data["samples"] += 1
            rss = round(proc.memory_info().rss / 1048576, 2)
            data.setdefault("initialRssMiB", rss)
            data.update(rssMiB=rss, threads=proc.num_threads())
            data["maxRssMiB"] = max(data["maxRssMiB"], rss)
            data["maxThreads"] = max(data["maxThreads"], data["threads"])
            publish()
            if now - start >= duration:
                break
            time.sleep(max(0, min(now + interval, start + duration) - time.monotonic()))
    data["status"] = ("failed" if data["failedSamples"] else
                      "interrupted" if data["maxGapSeconds"] > max(45, interval * 2) else "passed")
    publish()
    print(json.dumps(data))
    return int(data["status"] != "passed")


if __name__ == "__main__":
    raise SystemExit(main(int(sys.argv[1]), Path(sys.argv[2])))
