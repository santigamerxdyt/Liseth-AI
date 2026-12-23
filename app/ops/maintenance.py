"""Bounded local maintenance. No installer, subprocess or network functions."""
from __future__ import annotations

from contextlib import closing
from datetime import datetime, timezone
import json
from pathlib import Path
import sys
import time

from .diagnostics import PACKAGES, _database, _read, _services, local_db, metrics, task_counts
from .incidents import IncidentLog, safe_path


def requirements(root):
    """Compare with locally declared constraints only, never with an online index."""
    from importlib.metadata import PackageNotFoundError, version
    from packaging.requirements import Requirement

    path = safe_path(root, "requirements-windows.lock" if (root / "liseth-install.json").exists() else "requirements.txt")
    if not path.is_file():
        raise FileNotFoundError
    result = {"checked": 0, "missing": 0, "incompatible": 0, "unverified": 0, "affected": []}
    known = {k.lower(): k for k in PACKAGES}
    for line in _read(path, 256 * 1024).splitlines():
        line = line.partition("#")[0].partition("--hash=")[0].strip()
        if not line:
            continue
        try:
            req = Requirement(line)
            if req.marker and not req.marker.evaluate():
                continue
            if req.url:
                result["unverified"] += 1
                continue
            result["checked"] += 1
            if req.specifier.contains(version(req.name)):
                continue
            result["incompatible"] += 1
        except PackageNotFoundError:
            result["missing"] += 1
        except (ValueError, TypeError):
            result["unverified"] += 1
            continue
        if req.name.lower() in known:
            result["affected"].append(known[req.name.lower()])
    return result


def jobs(root):
    path = safe_path(root, "data/background_tasks.json")
    pending = stale = interrupted = 0
    if path.exists():
        rows = json.loads(_read(path, 8 * 1024 * 1024))
        if not isinstance(rows, list):
            raise ValueError("Cola inválida.")
        for row in rows:
            if row["status"] in ("queued", "running"):
                pending += 1
                when = datetime.fromisoformat(row["created_at"].replace("Z", "+00:00"))
                stale += time.time() - when.timestamp() >= 24 * 3600
            elif row["status"] == "failed" and str(row.get("error")).startswith("Interrumpida por cierre"):
                interrupted += 1
    return {"pending": pending, "old": stale, "interrupted": interrupted}


def _storage(root):
    totals = metrics(root)
    for label, name in (("database", "jarvis.db"), ("projects", "projects.sqlite3"),
                        ("history", "ops/incidents.sqlite3"), ("queue", "background_tasks.json")):
        size = 0
        for suffix in ("", "-shm", "-wal") if label != "queue" else ("",):
            path = safe_path(root, "data/" + name + suffix)
            if path.is_file():
                size += path.stat().st_size
        totals[label + "_bytes"] = size
    return totals


def _projects(root):
    if not safe_path(root, "data/projects.sqlite3").exists():
        return "absent"
    with closing(local_db(root, "data/projects.sqlite3")) as db:
        ok = db.execute("PRAGMA quick_check(1)").fetchone() == ("ok",)
        db.execute("SELECT 1 FROM projects LIMIT 1").fetchone()
    return "ok" if ok else "error"


def _installation(root):
    if not safe_path(root, "liseth-install.json").is_file():
        return "unverified"
    from .release import verify_installation
    verify_installation(root, allow_personalization=True)
    return "ok"


def _prune_cache(root):
    # Only the current installation's in-process, expiring response cache.
    if getattr(sys.modules.get("app.config"), "BASE_DIR", None) != root:
        return 0
    module = sys.modules.get("app.services.token_optimizer_service")
    service = getattr(module, "token_optimizer_service", None)
    cache = getattr(service, "_cache", {})
    now, removed = time.time(), 0
    for key, entry in list(cache.items())[:500]:
        if entry["expires_at"] <= now and cache.get(key) is entry:
            cache.pop(key, None)
            removed += 1
    return removed


def maintain(root: Path) -> dict:
    root = Path(root).absolute()
    log = IncidentLog(root)
    report = {"checked_at": datetime.now(timezone.utc).isoformat(), "issues": [],
              "approval_required": ["install_dependencies", "repair_storage", "resume_tasks", "restart_services"]}

    def issue(name, kind):
        report["issues"].append(name)
        try:
            log.record("maintenance", kind, "HIGH", action="review", result="failed")
        except Exception:
            report["log_unavailable"] = True

    for name, operation in (
        ("requirements", lambda: requirements(root)), ("installation", lambda: _installation(root)),
        ("storage", lambda: _storage(root)), ("database", lambda: _database(root)[0]),
        ("projects", lambda: _projects(root)), ("agents", lambda: task_counts(root)),
        ("jobs", lambda: jobs(root)), ("services", lambda: _services(root)[0]),
        ("cache_expired", lambda: _prune_cache(root)), ("rotated", log.rotate),
    ):
        try:
            value = report[name] = operation()
            if name == "requirements" and (not value["checked"] or value["incompatible"]
                                            or value["missing"] or value["unverified"]):
                issue(name, "dependency_failed")
            elif name == "storage" and (value["free_mib"] < 512 or value.get("host_ram_used_percent", 0) >= 92):
                issue(name, "resources_low")
            elif name in ("agents", "jobs") and (value["old"] or value.get("interrupted") or value.get("stalled")):
                issue(name, "tasks_interrupted")
            elif name == "services" and value in ("warning", "error"):
                issue(name, "service_stopped")
            elif value == "error":
                issue(name, "integrity_failed")
        except Exception:
            report[name] = "error"
            issue(name, "integrity_failed" if name in ("installation", "projects", "database") else "maintenance_failed")
    report["ok"] = not report["issues"]
    return report
