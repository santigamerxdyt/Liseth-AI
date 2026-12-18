"""
Automated Test Suite for Git Auto-Sync & GitHub Cloud Synchronization.
Verifies repository tracking, git status checks, action dispatcher routing,
and zero-latency intent detection for Señor Santiago.
"""

import pytest
from app.services.git_sync_service import GitSyncService, git_sync_service
from app.actions.git_sync_action import git_sync_action
from app.services.action_dispatcher import action_dispatcher
from app.services.brain_router import detect_direct_intent


@pytest.fixture(autouse=True)
def local_repository(tmp_path, monkeypatch):
    import subprocess
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(tmp_path / "gitconfig-qa"))
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    subprocess.run(["git", "init", "-b", "main", str(tmp_path)], check=True, capture_output=True)
    remote = str(tmp_path / "Liseth-AI.git")
    subprocess.run(["git", "remote", "add", "origin", remote], cwd=tmp_path, check=True)
    monkeypatch.setattr(git_sync_service, "repo_dir", tmp_path)
    monkeypatch.setattr(git_sync_service, "sync_to_github", lambda: pytest.fail("Publicación inesperada"))
    yield
    git_sync_service.stop_background_watcher()


class TestGitSyncService:
    """Primitives and telemetry tests for GitSyncService."""

    def test_status_structure(self):
        st = git_sync_service.get_status()
        assert isinstance(st, dict)
        assert "branch" in st
        assert st["branch"] in ["main", "master", "feature/python-migration"]
        assert "remote_url" in st
        assert "Liseth-AI" in st["remote_url"]
        assert "clean" in st
        assert isinstance(st["clean"], bool)

    def test_watcher_lifecycle(self):
        assert not git_sync_service.get_status()["auto_sync_active"]
        git_sync_service.start_background_watcher(interval_seconds=3600)
        st = git_sync_service.get_status()
        assert st["auto_sync_active"] is True

        git_sync_service.stop_background_watcher()
        st2 = git_sync_service.get_status()
        assert st2["auto_sync_active"] is False

    def test_sync_uses_configured_local_origin(self, tmp_path):
        import subprocess
        work = tmp_path / "work"
        remote = tmp_path / "remote.git"
        def git(*args):
            return subprocess.run(["git", *map(str, args)], check=True, capture_output=True, text=True).stdout.strip()
        git("init", "--bare", remote)
        git("init", "-b", "main", work)
        git("-C", work, "remote", "add", "origin", remote)
        git("-C", work, "config", "user.name", "QA")
        git("-C", work, "config", "user.email", "qa@example.invalid")
        (work / "fixture.txt").write_text("Prueba local", encoding="utf-8")
        service = GitSyncService(str(work))
        first = service.sync_to_github("Prueba local")
        assert first["success"] and first["action"] == "synced"
        assert git("-C", remote, "rev-parse", "main") == git("-C", work, "rev-parse", "HEAD")
        assert service.sync_to_github()["action"] == "none_needed"

    def test_missing_repository(self, tmp_path):
        service = GitSyncService(str(tmp_path / "ausente"))
        assert service.get_status()["error"]
        assert not service.sync_to_github()["success"]

    def test_format_report_clean(self):
        mock_res = {
            "success": True,
            "action": "none_needed",
            "branch": "main",
            "last_commit": "abc1234 - update"
        }
        report = git_sync_service.format_report(mock_res)
        assert "completamente actualizado" in report
        assert "Repositorio: origin" in report

    def test_format_report_synced(self):
        mock_res = {
            "success": True,
            "action": "synced",
            "files_changed": 3,
            "commit_hash": "a1b2c3d",
            "commit_message": "sync: test commit",
            "timestamp": "2026-10-18 17:50:00"
        }
        report = git_sync_service.format_report(mock_res)
        assert "Sincronización con GitHub completada" in report
        assert "a1b2c3d" in report
        assert "origin" in report


class TestGitSyncAction:
    """Action wrapper tests for git_sync_action."""

    def test_action_status(self):
        out = git_sync_action({"action": "status"})
        assert "Estado de Sincronización con GitHub" in out
        assert "Liseth-AI" in out
        assert str(git_sync_service.repo_dir) in out

    def test_action_watcher_toggle(self):
        out_start = git_sync_action({"action": "start_watcher"})
        assert "activado el centinela" in out_start
        out_stop = git_sync_action({"action": "stop_watcher"})
        assert "detenido el centinela" in out_stop


class TestBrainRouterGitSyncIntegration:
    """Tests zero-latency intent classification in brain_router."""

    def test_sync_intent(self):
        res = detect_direct_intent("Liseth sincroniza con github")
        assert res is not None
        tool, args, prompt = res
        assert tool == "git_sync"
        assert args.get("action") == "sync"

    def test_push_intent(self):
        res = detect_direct_intent("sube los cambios a github")
        assert res is not None
        tool, args, prompt = res
        assert tool == "git_sync"
        assert args.get("action") == "sync"

    def test_status_intent(self):
        res = detect_direct_intent("Liseth como esta el estado de git")
        assert res is not None
        tool, args, prompt = res
        assert tool == "git_sync"
        assert args.get("action") == "status"

    def test_start_watcher_intent(self):
        res = detect_direct_intent("activa el centinela de github")
        assert res is not None
        tool, args, prompt = res
        assert tool == "git_sync"
        assert args.get("action") == "start_watcher"

    def test_stop_watcher_intent(self):
        res = detect_direct_intent("deten el centinela de github")
        assert res is not None
        tool, args, prompt = res
        assert tool == "git_sync"
        assert args.get("action") == "stop_watcher"


def test_git_sync_action_status():
    """Verifies git_sync_action returns repository status."""
    res = git_sync_action({"action": "status"})
    assert "Estado de Sincronización con GitHub" in res

