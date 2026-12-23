"""Run from a dedicated scratch/l5-estabilidad-* folder, with its own installed interpreter."""
import asyncio
from contextlib import closing
from datetime import datetime, timedelta, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import socket
import sqlite3
import sys
import time
from zipfile import ZipFile


def utc():
    return datetime.now(timezone.utc)


def require(condition, phase):
    if not condition:
        raise RuntimeError(phase)


def write_status(report, data):
    data["updated"] = utc().isoformat()
    tmp = report.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    for attempt in range(6):
        try:
            tmp.replace(report)
            return
        except PermissionError:
            if attempt == 5:
                raise
            time.sleep(.1 * (attempt + 1))


def sample_gap(state, elapsed, wall, last):
    gap = max(elapsed, wall)
    state["maxGapSeconds"] = max(state["maxGapSeconds"], round(gap, 3))
    if gap > max(45, state["intervalSeconds"] * 2) or wall < -2:
        state["blockers"] += 1
        state["gaps"] = (state["gaps"] + [{"fromUtc": last.isoformat(), "toUtc": utc().isoformat(),
                                          "seconds": round(gap, 2)}])[-20:]
        return True
    return False


def new_window(state, current):
    """Keep the service alive. Only consecutive, observed time qualifies for acceptance."""
    prior = state.setdefault("priorWindows", [])
    duration = state["durationRequested"]
    if (len(prior) >= 6 or state["failedSamples"] or
            (current - datetime.fromisoformat(state["runStarted"])).total_seconds() + duration > 7 * 86400):
        return False
    prior.append({key: state.get(key) for key in (
        "started", "elapsedSeconds", "samples", "requests", "chatTurns", "integrityChecks",
        "inventoryChecks", "backupChecks", "failedSamples", "errors", "maxGapSeconds", "gaps",
        "maxSampleMs", "maxRequestMs", "maxRssMiB", "blockers")})
    state.update(started=current.isoformat(), expectedEndUtc=(current + timedelta(seconds=duration)).isoformat(),
                 samples=0, requests=0, chatTurns=0, integrityChecks=0, inventoryChecks=0, backupChecks=0,
                 continuousSeconds=0, elapsedSeconds=0, maxGapSeconds=0, gaps=[], blockers=0,
                 maxSampleMs=0, maxRequestMs=0)
    return True


def inspect_sqlite(root):
    url = (root / "data/jarvis.db").as_uri() + "?mode=ro"
    with closing(sqlite3.connect(url, uri=True, timeout=3)) as db:
        require(db.execute("PRAGMA quick_check").fetchone() == ("ok",), "sqlite")
        require(db.execute("PRAGMA user_version").fetchone() == (1,), "schema")
        require(not db.execute("PRAGMA foreign_key_check").fetchone(), "foreign_keys")
        db.execute("SELECT id FROM scheduled_tasks LIMIT 1").fetchone()


def observe(root, report, state, marker, proc):
    import httpx
    from app.ops.backup import BackupManager
    from app.ops.release import verify_installation

    start = last = continuous = time.monotonic()
    began = previous = utc()
    duration = state["durationRequested"]
    state.update(started=began.isoformat(), runStarted=began.isoformat(), priorWindows=[],
                 expectedEndUtc=(began + timedelta(seconds=duration)).isoformat(),
                 status="running", port=marker["port"])
    phase = "startup"
    last_failed = False
    next_integrity = 0
    proc.cpu_percent()
    history = [{"role": "user", "parts": [{"text": "Liseth QA / prueba local"}]}]
    with httpx.Client(base_url=f"http://127.0.0.1:{marker['port']}", timeout=8, trust_env=False) as api:
        def request(path, **kwargs):
            nonlocal phase
            phase = path
            sent = time.monotonic()
            response = api.post(path, **kwargs) if kwargs else api.get(path)
            state["maxRequestMs"] = max(state["maxRequestMs"], round(1000 * (time.monotonic() - sent), 2))
            response.raise_for_status()
            state["requests"] += 1
            return response.json()

        while True:
            require(not state.get("cancelled"), "early_exit")
            now, current = time.monotonic(), utc()
            if sample_gap(state, now - last, (current - previous).total_seconds(), previous):
                if not new_window(state, current):
                    state["continuousSeconds"] = 0
                    last, previous = now, current
                    break
                start = continuous = now
                next_integrity = 0
                write_status(report, state)
            previous, last = current, now
            elapsed = now - start
            state.update(elapsedSeconds=round(elapsed, 2), continuousSeconds=round(now - continuous, 2))
            try:
                health = request("/api/health")
                require(health.get("status") == "online" and health.get("version") == state["version"]
                        and health.get("instance") == marker["instance"], "health")
                profile = request("/api/system/installation")
                require(profile["managed"] and profile["profile"] == "offline" and profile["voice"] == "off"
                        and not profile["tools"] and profile["backups"], "policy")
                diag = request("/api/system/diagnostics")
                require(diag["status"] == "ready" and diag["storage"] and not diag["microphoneActive"]
                        and not diag["telegram"] and not diag["heartbeat"], "diagnostics")
                if not state["samples"]:
                    saved = request("/api/history")["history"]
                    require(saved == (history if state.get("seeded") else []), "unexpected-history")
                    require(request("/api/history", json={"history": history})["savedCount"] == 1, "seed")
                    state["seeded"] = True
                require(request("/api/history")["history"] == history, "history")
                response = request("/api/brain/chat", json={"prompt": "Hola"})
                require(response.get("ok") and response.get("text", "").strip()
                        and not response.get("executedTools"), "chat")
                state["chatTurns"] += 1
                state["lastEngine"] = response.get("brainUsed")
                state["pendingJobs"] = diag["jobsPending"]
                if elapsed >= next_integrity or elapsed >= duration:
                    phase = "sqlite"
                    inspect_sqlite(root)
                    state["integrityChecks"] += 1
                    phase = "backup"
                    daily = root / "data/ops/last-backup.json"
                    if daily.exists():
                        backup = json.loads(daily.read_bytes())
                        require(BackupManager(root).verify(backup["id"])["status"] == "verified", "backup")
                        state["verifiedBackupDateUtc"] = backup["date"]
                        state["backupChecks"] += 1
                    elif elapsed >= duration:
                        raise RuntimeError("backup_missing")
                    phase = "inventory"
                    verify_installation(root)
                    state["inventoryChecks"] += 1
                    next_integrity = elapsed + 900
                if last_failed:
                    state["recoveries"] += 1
                last_failed = False
            except Exception as exc:
                last_failed = True
                state["failedSamples"] += 1
                state["errors"] = (state["errors"] + [{"at": utc().isoformat(), "phase": phase,
                                                       "type": type(exc).__name__}])[-20:]
            state["samples"] += 1
            rss = round(proc.memory_info().rss / 1048576, 2)
            state.setdefault("initialRssMiB", rss)
            state.update(rssMiB=rss, threads=proc.num_threads(), handles=proc.num_handles(),
                         cpuPct=proc.cpu_percent(), cpuSeconds=round(sum(proc.cpu_times()[:2]), 2))
            for key in ("rssMiB", "threads", "handles", "cpuPct"):
                maximum = "max" + key[0].upper() + key[1:]
                state[maximum] = max(state.get(maximum, 0), state[key])
            state["maxSampleMs"] = max(state["maxSampleMs"], round(1000 * (time.monotonic() - now), 2))
            write_status(report, state)
            if (elapsed >= duration and time.monotonic() - now <= max(45, state["intervalSeconds"] * 2)
                    and (utc() - current).total_seconds() <= max(45, state["intervalSeconds"] * 2)):
                break
            time.sleep(max(0, min(now + state["intervalSeconds"], start + duration) - time.monotonic()))
    return last, previous


async def run_service(root, report, state, proc):
    from app.ops import lifecycle
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    service = asyncio.create_task(lifecycle.serve(root, port))
    marker = root / "data/ops/running.json"
    try:
        for _ in range(600):
            if service.done():
                await service
                raise RuntimeError("early_exit")
            if marker.is_file():
                identity = json.loads(marker.read_bytes())
                if identity["pid"] == proc.pid:
                    break
            await asyncio.sleep(.1)
        else:
            raise TimeoutError("startup")
        observed = asyncio.create_task(asyncio.to_thread(observe, root, report, state, identity, proc))
        await asyncio.wait([service, observed], return_when=asyncio.FIRST_COMPLETED)
        if service.done():
            state["cancelled"] = True
            await observed
            raise RuntimeError("early_exit")
        last, previous = observed.result()
        await asyncio.to_thread(lifecycle.stop_server, root)
        await asyncio.wait_for(service, 30)
        state["shutdownVerified"] = not marker.exists()
        sample_gap(state, time.monotonic() - last, (utc() - previous).total_seconds(), previous)
    finally:
        if not service.done():
            service.cancel()
            await asyncio.gather(service, return_exceptions=True)


def main(seconds):
    import psutil
    folder = Path(__file__).resolve().parent
    require(re.fullmatch(r"l5-estabilidad-[a-zA-Z0-9-]+", folder.name) and folder.parent.name == "scratch",
            "isolated_workspace")
    root = folder / "installed"
    base = folder.parents[1]
    require(Path(sys.prefix).resolve() == root / ".venv" and 10 <= seconds <= 86400, "dedicated_env")
    digest = (folder / "source.sha256").read_text("ascii")
    evidence = json.loads((base / "reports/liseth5-acceptance-20261220.json").read_bytes())
    require(digest == evidence["sha256"] and evidence["clean_install"], "source")
    with (base / "dist/Liseth-5.0.0-beta-Windows-x64.zip").open("rb") as stream:
        require(hashlib.file_digest(stream, "sha256").hexdigest() == digest, "zip")
        with ZipFile(stream) as package:
            require(package.read("liseth-install.json") == (root / "liseth-install.json").read_bytes(), "index")
    proc = psutil.Process()
    proc.nice(psutil.BELOW_NORMAL_PRIORITY_CLASS)
    label = folder.name.removeprefix("l5-estabilidad-")
    report = base / "reports" / f"estabilidad-{seconds}s-liseth5-{label}.json"
    state = dict(kind="installed-http-v1", version=evidence["version"], snapshotSha256=digest,
                 monitorSha256=hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
                 status="starting", updated=utc().isoformat(), pid=proc.pid, durationRequested=seconds,
                 priority="below-normal", intervalSeconds=min(60, max(2, seconds / 10)), samples=0,
                 requests=0, chatTurns=0, failedSamples=0, recoveries=0, integrityChecks=0, inventoryChecks=0,
                 backupChecks=0, errors=[], blockers=0, gaps=[], maxGapSeconds=0, maxSampleMs=0, maxRequestMs=0,
                 audio="dummy", networkProviders=False, shutdownVerified=False)
    with report.open("x", encoding="utf-8") as out:
        json.dump(state, out)
    try:
        os.chdir(root)
        sys.path.insert(0, str(root))
        from app.ops import lifecycle, profiles
        from app.ops.locks import instance_lock
        from app.ops.release import verify_installation
        with instance_lock(root):
            require(verify_installation(root)["version"] == state["version"], "version")
            profile = profiles.read(root)
            require(profile == dict(profiles.defaults(), completed=True), "fresh_offline_profile")
            with closing(sqlite3.connect((root / "data/jarvis.db").as_uri() + "?mode=ro", uri=True)) as db:
                require(not db.execute("SELECT 1 FROM chat_messages LIMIT 1").fetchone(), "fresh_history")
            profiles.save(root, dict(profile, threads=1, backups=True))
        os.environ.update(SDL_AUDIODRIVER="dummy", OPENBLAS_NUM_THREADS="1", OMP_NUM_THREADS="1")
        with lifecycle.managed(root):
            asyncio.run(run_service(root, report, state, proc))
        require(state["shutdownVerified"] and (state["blockers"] or state["elapsedSeconds"] >= seconds), "completion")
        state["status"] = "failed" if state["failedSamples"] else "interrupted" if state["blockers"] else "passed"
    except BaseException as exc:
        state.update(status="failed", fatal=type(exc).__name__)
        raise
    finally:
        write_status(report, state)
    return int(state["status"] != "passed")


if __name__ == "__main__":
    raise SystemExit(main(int(sys.argv[1])))
