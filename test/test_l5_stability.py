"""Managed-install regressions. No browser, outgoing calls, audio devices, or user data."""
from datetime import datetime, timedelta, timezone
import hashlib
import json

import pytest

from app.ops import profiles
from app.ops.diagnostics import diagnose
from app.ops.updates import UpdateManager
from tools.soak_installed import new_window, sample_gap
from tools.soak_status import assess, describe, matches_artifact


def test_live_summary_avoids_guessing_a_result():
    now = datetime.now(timezone.utc)
    data = dict(kind="installed-http-v1", version="5.0.0", durationRequested=86400,
                updated=now.isoformat(), status="running", expectedEndUtc=now.isoformat(),
                elapsedSeconds=3660, requests=312, chatTurns=62, rssMiB=139.25)
    summary = describe(data, now)
    assert "EN CURSO" in summary and "01 h 01 min" in summary and "312 solicitudes" in summary
    assert "fin previsto" in summary and "139.25 MiB" in summary
    assert "APROBADA" not in summary


def test_installed_report_requires_observed_cycles_and_shutdown(tmp_path):
    now = datetime.now(timezone.utc)
    data = dict(kind="installed-http-v1", durationRequested=86400, intervalSeconds=60, samples=1441,
                started=(now - timedelta(days=1)).isoformat(), expectedEndUtc=now.isoformat(), updated=now.isoformat(),
                failedSamples=0, requests=7207, status="passed", maxGapSeconds=61, chatTurns=1441,
                integrityChecks=97, inventoryChecks=97, backupChecks=96, verifiedBackupDateUtc=now.date().isoformat(),
                elapsedSeconds=86400.1, continuousSeconds=86400.1, shutdownVerified=True, audio="dummy",
                networkProviders=False, snapshotSha256="a" * 64, monitorSha256="b" * 64)
    assert assess(data, now) == "APROBADA"
    for field in ("requests", "chatTurns", "continuousSeconds", "elapsedSeconds", "integrityChecks",
                  "inventoryChecks", "backupChecks", "shutdownVerified"):
        assert assess(dict(data, **{field: 0}), now) == "EVIDENCIA INCOMPLETA"
    assert assess(dict(data, failedSamples=1), now) == "FALLIDA"
    assert assess(dict(data, maxGapSeconds=125), now) == "INTERRUMPIDA"
    assert assess(dict(data, monitorSha256="invalid"), now) == "EVIDENCIA INCOMPLETA"
    for invalid in ({"expectedEndUtc": "bad"}, {"verifiedBackupDateUtc": "2001-01-01"},
                    {"updated": (now - timedelta(minutes=7)).isoformat()}, {"backupChecks": 1},
                    {"started": now.isoformat()}, {"continuousSeconds": float("inf")}):
        assert assess(dict(data, **invalid), now) == "EVIDENCIA INCOMPLETA"
    package = tmp_path / "qa.zip"
    package.write_bytes(b"synthetic fixture")
    data["snapshotSha256"] = hashlib.sha256(package.read_bytes()).hexdigest()
    assert matches_artifact(data, package, now)
    assert not matches_artifact(dict(data, status="running"), package, now)
    assert not matches_artifact(dict(data, durationRequested=12), package, now)
    package.write_bytes(b"another build")
    assert not matches_artifact(data, package, now)


def test_resume_summary_distinguishes_current_and_interrupted_windows():
    now = datetime.now(timezone.utc)
    data = dict(kind="installed-http-v1", version="5.0.0", durationRequested=86400,
                updated=now.isoformat(), status="interrupted", elapsedSeconds=182181,
                continuousSeconds=0, backupChecks=1, samples=1, chatTurns=1)
    summary = describe(data, now)
    assert "tramo continuo 00 h 00 min" in summary and "50 h" not in summary
    assert "1 turno | 1 control de copia" in summary and "1 muestra |" in summary


def test_observer_uses_both_clocks_and_records_discontinuities():
    now = datetime.now(timezone.utc)
    data = dict(intervalSeconds=60, gaps=[], blockers=0, maxGapSeconds=0)
    assert not sample_gap(data, 60.1, 60.2, now)
    assert sample_gap(data, 60.1, 7200, now)
    assert sample_gap(data, 60.1, -300, now)
    assert data["blockers"] == 2 and data["maxGapSeconds"] == 7200


def test_suspension_begins_a_separate_bounded_window_without_restarting():
    start = datetime.now(timezone.utc)
    state = dict(started=start.isoformat(), runStarted=start.isoformat(), durationRequested=86400,
                 failedSamples=0, samples=78, requests=392, maxGapSeconds=162236, blockers=1,
                 elapsedSeconds=182181, gaps=[{"seconds": 162236}], seeded=True)
    now = start + timedelta(seconds=182181)
    assert new_window(state, now)
    assert state["priorWindows"][0]["requests"] == 392
    assert state["priorWindows"][0]["gaps"] == [{"seconds": 162236}]
    assert state["requests"] == state["elapsedSeconds"] == state["samples"] == state["blockers"] == 0
    assert state["seeded"] and state["expectedEndUtc"] == (now + timedelta(days=1)).isoformat()
    assert not new_window(state, start + timedelta(days=7))
    assert not new_window(dict(state, failedSamples=1), now)
    for _ in range(5):
        assert new_window(state, now)
    assert not new_window(state, now)


def test_invalid_workspace_stops_before_remote_validation(tmp_path, monkeypatch):
    bad = dict(profiles.defaults("normal"), roots=[str(tmp_path)], model="openai", remoteBudget=500)
    monkeypatch.setattr(profiles, "check_provider", lambda *args: pytest.fail("network probe"))
    profiles.secrets_for(tmp_path, initialize=True)
    with pytest.raises(ValueError, match="Separa"):
        profiles.configure(tmp_path, bad, key="synthetic", online_check=True)
    assert "OPENAI_API_KEY" not in profiles.secrets_for(tmp_path)
    profiles.write_json(tmp_path / "data/ops/profile.json", bad)
    with pytest.raises(ValueError, match="Separa"):
        profiles.read(tmp_path)


def test_profile_channel_and_vault_rollback(tmp_path, monkeypatch):
    manager = UpdateManager(tmp_path)
    profiles.secrets_for(tmp_path, initialize=True)
    previous = profiles.configure(tmp_path, profiles.defaults(), manager=manager)
    assert manager.status()["channel"] == "beta"
    encrypted = (tmp_path / "data/ops/secrets.dpapi").read_bytes()
    select = manager.select_channel

    def fail_after_write(channel):
        select(channel)
        raise OSError("synthetic write failure")

    monkeypatch.setattr(manager, "select_channel", fail_after_write)
    monkeypatch.setattr(profiles, "check_provider", lambda *args: None)
    new = dict(profiles.defaults("normal"), model="openai", remoteBudget=1000, channel="stable")
    with pytest.raises(OSError):
        profiles.configure(tmp_path, new, key="synthetic", online_check=True, manager=manager)
    assert profiles.read(tmp_path) == previous
    assert manager.status()["channel"] == "beta"
    assert (tmp_path / "data/ops/secrets.dpapi").read_bytes() == encrypted
    assert "OPENAI_API_KEY" not in profiles.secrets_for(tmp_path)


def test_failed_atomic_write_preserves_original_and_removes_temp(tmp_path, monkeypatch):
    file = tmp_path / "profile.json"
    file.write_bytes(b"before")

    def failure(*args):
        raise PermissionError()

    monkeypatch.setattr(profiles.os, "replace", failure)
    with pytest.raises(PermissionError):
        profiles.atomic(file, b"after")
    assert list(tmp_path.iterdir()) == [file] and file.read_bytes() == b"before"


def test_profile_diagnostics_match_selected_model(tmp_path, monkeypatch):
    from app.services.embedded_brain import embedded_engine
    profiles.save(tmp_path, profiles.defaults())

    def models():
        checks = diagnose(tmp_path)["checks"]
        return next(r for r in checks if r["component"] == "models")

    assert models()["status"] == "ok"
    monkeypatch.setattr(embedded_engine, "process", lambda *a, **kw: {"text": ""})
    assert models()["status"] == "error"
    profiles.save(tmp_path, dict(profiles.defaults(), model="qwen-local"))
    result = models()
    assert result["status"] == "error" and str(tmp_path) not in json.dumps(result)


def test_daily_backup_recovers_lost_marker_without_duplicate(tmp_path):
    from app.ops.backup import BackupManager
    from app.ops.lifecycle import daily_backup

    profiles.save(tmp_path, profiles.defaults())
    marker = tmp_path / "data/ops/last-backup.json"
    daily_backup(tmp_path)
    first = json.loads(marker.read_bytes())
    marker.write_bytes(b"interrupted")
    daily_backup(tmp_path)
    assert json.loads(marker.read_bytes()) == first
    daily_backup(tmp_path)
    assert len(BackupManager(tmp_path).list()) == 1


@pytest.mark.parametrize("damage", ["manifest", "block"])
def test_daily_backup_starts_new_chain_after_damage(tmp_path, damage):
    from app.ops.backup import BackupManager
    from app.ops.incidents import IncidentLog
    from app.ops.lifecycle import daily_backup

    profiles.save(tmp_path, profiles.defaults())
    manager = BackupManager(tmp_path)
    previous = manager.create("full", "manual")
    folder = manager.directory / previous["id"]
    path = folder / "manifest.dpapi" if damage == "manifest" else next(folder.glob("*.0"))
    path.write_bytes(b"corrupt")
    daily_backup(tmp_path)
    current = json.loads((tmp_path / "data/ops/last-backup.json").read_bytes())
    verified = manager.verify(current["id"])
    assert current["id"] != previous["id"]
    assert verified["kind"] == "full" and verified["depends_on"] == []
    assert path.read_bytes() == b"corrupt"
    assert IncidentLog(tmp_path).list(component="backup")[0]["kind"] == "backup_chain_broken"
