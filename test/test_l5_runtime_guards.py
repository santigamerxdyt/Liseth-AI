"""Exercise service lifecycle races without stopping a real process or launching a browser."""
import asyncio
from datetime import datetime, timezone
import json
import os
from types import SimpleNamespace
import webbrowser

import httpx
import pytest

from app.ops import lifecycle, profiles


@pytest.fixture
def service(tmp_path):
    record = {"pid": os.getpid(), "port": 50001, "started": datetime.now(timezone.utc).isoformat(),
              "instance": "a" * 32}
    marker = tmp_path / "data/ops/running.json"
    profiles.write_json(marker, record)
    return SimpleNamespace(root=tmp_path, record=record, marker=marker, req=marker.with_name("stop.request"))


def reply(record):
    return httpx.Response(200, json={"status": "online", "instance": record["instance"], "version": "5.0.0"})


def test_stop_cannot_switch_to_restarted_instance(service, monkeypatch):
    def restart(*args, **kwargs):
        profiles.write_json(service.marker, dict(service.record, instance="b" * 32))
        return reply(service.record)

    monkeypatch.setattr(httpx, "get", restart)
    with pytest.raises(ValueError, match="identidad"):
        lifecycle.stop_server(service.root)
    assert not service.req.exists()
    assert json.loads(service.marker.read_bytes())["instance"] == "b" * 32


def test_status_and_shutdown_only_use_confirmed_instance(service, monkeypatch):
    monkeypatch.setattr(httpx, "get", lambda *a, **kw: reply(service.record))
    result = lifecycle.status(service.root)
    assert result["running"] and "instance" not in result

    def after_probe(*args):
        assert service.req.read_bytes() == b"a" * 32
        profiles.write_json(service.marker, dict(service.record, instance="b" * 32))

    monkeypatch.setattr(lifecycle.time, "sleep", after_probe)
    with pytest.raises(RuntimeError, match="Cambió"):
        lifecycle.stop_server(service.root)
    assert service.req.read_bytes() == b"a" * 32


@pytest.mark.parametrize("raw", [b"[]", b"{}", b"corrupt", b"x" * 4097, b"null"])
def test_bad_marker_never_connects_or_stops(service, monkeypatch, raw):
    service.marker.write_bytes(raw)
    monkeypatch.setattr(httpx, "get", lambda *a, **kw: pytest.fail("unexpected connection"))
    assert lifecycle.status(service.root) == {"running": False, "stale": True}
    with pytest.raises(ValueError):
        lifecycle.stop_server(service.root)
    assert not service.req.exists()


@pytest.mark.parametrize("response", [httpx.Response(200, json=[]), httpx.Response(204),
                                       httpx.Response(503, json={"status": "online", "instance": "a" * 32,
                                                                 "version": "5.0.0"})])
def test_non_health_responses_are_not_accepted(service, monkeypatch, response):
    monkeypatch.setattr(httpx, "get", lambda *a, **kw: response)
    assert lifecycle.status(service.root) == {"running": False, "stale": True}


def test_browser_error_does_not_disable_requests(service, monkeypatch):
    server = SimpleNamespace(started=True, should_exit=False)
    calls = []

    def fail(*args):
        calls.append(True)
        raise OSError("synthetic failure")

    monkeypatch.setattr(webbrowser, "open", fail)
    service.req.write_bytes(b"a" * 32)
    asyncio.run(asyncio.wait_for(lifecycle._monitor_service(
        server, service.marker, service.req, service.record, "http://127.0.0.1", True), timeout=4))
    assert calls == [True] and server.should_exit


def test_marker_failure_does_not_leave_service_uncontrolled(service, monkeypatch):
    server = SimpleNamespace(started=True, should_exit=False)

    def fail(*args):
        raise OSError("simulated disk failure")

    monkeypatch.setattr(profiles, "write_json", fail)
    with pytest.raises(OSError):
        asyncio.run(lifecycle._monitor_service(server, service.marker, service.req, service.record, "", False))
    assert server.should_exit


@pytest.mark.parametrize("damage", ["missing", "truncated", "changed"])
def test_same_day_damaged_block_is_replaced_by_verified_full_copy(tmp_path, damage):
    from app.ops.backup import BackupManager
    profiles.save(tmp_path, profiles.defaults())
    manager = BackupManager(tmp_path)
    lifecycle.daily_backup(tmp_path)
    marker = tmp_path / "data/ops/last-backup.json"
    first = json.loads(marker.read_bytes())["id"]
    part = next((manager.directory / first).glob("*.0"))
    if damage == "missing":
        part.unlink()
    elif damage == "truncated":
        part.write_bytes(b"short")
    else:
        raw = part.read_bytes()
        part.write_bytes(raw[:-1] + bytes([raw[-1] ^ 1]))
        stamp = (part.parent / "manifest.dpapi").stat().st_mtime + 2
        os.utime(part, (stamp, stamp))
    lifecycle.daily_backup(tmp_path)
    second = json.loads(marker.read_bytes())["id"]
    assert first != second and (manager.directory / first).exists()
    assert manager.verify(second)["kind"] == "full"
    assert manager.verify(second)["depends_on"] == []


def test_daily_check_does_not_decrypt_unmodified_data_again(tmp_path, monkeypatch):
    from app.ops.backup import BackupManager
    profiles.save(tmp_path, profiles.defaults())
    lifecycle.daily_backup(tmp_path)
    monkeypatch.setattr(BackupManager, "_read", lambda *args: pytest.fail("duplicate data read"))
    lifecycle.daily_backup(tmp_path)
    assert len(BackupManager(tmp_path).list()) == 1
