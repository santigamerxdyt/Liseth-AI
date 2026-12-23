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


def observe_gap(data, gap, last_stamp, current_stamp):
    data["maxGapSeconds"] = max(data["maxGapSeconds"], round(gap, 2))
    if gap <= max(45, data["intervalSeconds"] * 2):
        return False
    data["blockers"] += 1
    data["gaps"] = (data["gaps"] + [{"fromUtc": last_stamp, "toUtc": current_stamp,
                                     "seconds": round(gap, 2)}])[-20:]
    return True


def main(duration, report):
    if not Path.cwd().name.startswith("liseth-verificacion-") or os.getenv("SDL_AUDIODRIVER") != "dummy":
        raise RuntimeError("Ejecutar desde tools/verify_local.py --soak-seconds")
    logging.disable(logging.INFO)
    from app.config import settings
    from app.main import app
    from app.services.background_worker_service import background_worker
    from app.services.local_chat import local_chat
    from app.autonomous.core import autonomous_core
    settings.BACKGROUND_ENABLED = False
    settings.FREE_ACCESS = True
    proc = psutil.Process()
    data = dict(started=stamp(), durationRequested=duration, status="running", pid=proc.pid,
                samples=0, requests=0, jobs=0, failedSamples=0, maxRssMiB=0, maxThreads=0,
                modelCycles=0, maxGapSeconds=0, errors=[], recoveries=0, blockers=0, gaps=[],
                autonomousJobs=0, integrityChecks=0, networkProviders=False, audio="dummy",
                snapshotSha256=os.environ["LISETH_SOAK_DIGEST"], maxRequestMs=0,
                maxSampleMs=0, maxCpuPct=0, expectedEndUtc=(
                    datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(seconds=duration)
                ).isoformat(timespec="seconds"))

    def publish():
        data.update(updated=stamp(), elapsedSeconds=round(time.monotonic() - start, 1))
        temp = report.with_suffix(".tmp")
        temp.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
        for attempt in range(5):
            try:
                temp.replace(report)
                break
            except PermissionError:
                if attempt == 4:
                    raise
                time.sleep(.1 * (attempt + 1))

    def check_autonomy():
        task = autonomous_core.scheduler.enqueue(title="QA local", action_type="analyze_resources",
                                                 assigned_agent="optimizer", max_attempts=1)
        result = autonomous_core.execute_next_task()
        if (not result or result["id"] != task["id"] or result["state"] != "COMPLETED"
                or not result["evidence"].get("rss_mib")):
            raise RuntimeError("Autonomía")
        data["autonomousJobs"] += 1
        with autonomous_core.store.connect() as db:
            if db.execute("PRAGMA quick_check").fetchone()[0] != "ok":
                raise RuntimeError("Integridad")
            data["integrityChecks"] += 1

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

    start = last = continuous_start = time.monotonic()
    last_stamp = stamp()
    proc.cpu_percent(None)
    previous_failed = False
    next_autonomy = 0
    interval = min(60, max(2, duration / 12))
    data["intervalSeconds"] = interval
    publish()
    with TestClient(app, base_url="http://localhost", client=("127.0.0.1", 5123)) as client:
        while True:
            now = time.monotonic()
            current_stamp = stamp()
            if observe_gap(data, now - last, last_stamp, current_stamp):
                continuous_start = now
            data["continuousSeconds"] = round(now - continuous_start, 1)
            last, last_stamp = now, current_stamp
            try:
                for path in ("/health", "/api/system/diagnostics", "/api/voice/state", "/api/autonomous/status"):
                    phase = path
                    request_start = time.monotonic()
                    response = client.get(path)
                    data["maxRequestMs"] = max(data["maxRequestMs"], round(1000*(time.monotonic()-request_start), 2))
                    response.raise_for_status()
                    payload = response.json()
                    if path.endswith("status") and (not payload["ok"] or payload["tasks"]["stuck"]):
                        raise RuntimeError("Supervisor")
                    if path.endswith("diagnostics") and payload["status"] != "ready":
                        raise RuntimeError("Diagnóstico")
                    if payload.get("isRunning") or payload.get("microphoneActive"):
                        raise RuntimeError("Micrófono")
                    data["requests"] += 1
                phase = "queue"
                task = background_worker.submit_task("QA", sum, [2, 3], notify_user=False)
                deadline = time.monotonic() + 5
                while task.status.value in ("queued", "running") and time.monotonic() < deadline:
                    time.sleep(.025)
                if task.result != 5 or task.status.value != "completed" or background_worker.persistence_error:
                    raise RuntimeError("Cola")
                data["jobs"] += 1
                if now - start >= next_autonomy or now - start >= duration:
                    phase = "autonomy"
                    next_autonomy = now - start + 900
                    check_autonomy()
                if not data["samples"] or (duration >= 3600 and now - start >= duration):
                    phase = "model"
                    check_model()
                if previous_failed:
                    data["recoveries"] += 1
                previous_failed = False
            except Exception as exc:
                previous_failed = True
                data["failedSamples"] += 1
                data["errors"] = (data["errors"] + [{"at": stamp(), "phase": phase, "type": type(exc).__name__}])[-20:]
            data["samples"] += 1
            rss = round(proc.memory_info().rss / 1048576, 2)
            data.setdefault("initialRssMiB", rss)
            data.update(rssMiB=rss, threads=proc.num_threads())
            data["maxSampleMs"] = max(data["maxSampleMs"], round(1000*(time.monotonic()-now), 2))
            cpu = proc.cpu_times()
            data.update(cpuSeconds=round(cpu.user + cpu.system, 3), cpuPct=proc.cpu_percent(None))
            data["maxCpuPct"] = max(data["maxCpuPct"], data["cpuPct"])
            data["maxRssMiB"] = max(data["maxRssMiB"], rss)
            data["maxThreads"] = max(data["maxThreads"], data["threads"])
            publish()
            if now - start >= duration:
                break
            time.sleep(max(0, min(now + interval, start + duration) - time.monotonic()))
    # Include a possible suspension during the last model call or shutdown.
    if observe_gap(data, time.monotonic() - last, last_stamp, stamp()):
        data["continuousSeconds"] = 0
    data["status"] = ("failed" if data["failedSamples"] else
                      "interrupted" if data["blockers"] else "passed")
    publish()
    print(json.dumps(data))
    return int(data["status"] != "passed")


if __name__ == "__main__":
    raise SystemExit(main(int(sys.argv[1]), Path(sys.argv[2])))
