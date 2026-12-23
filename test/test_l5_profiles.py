"""Isolated checks of onboarding, profile enforcement, provider failure and offline packaging."""
import hashlib
from types import SimpleNamespace

import httpx
import pytest

from app.ops import profiles, runtime


@pytest.mark.parametrize("mode", profiles.MODES)
def test_preset_is_consistent_and_has_no_paid_provider(mode):
    p = profiles.defaults(mode)
    assert profiles.validate(p) == p
    assert not p["remoteBudget"] and not p["tools"] and not p["completed"]
    assert p["model"] not in profiles.PROVIDERS


@pytest.mark.parametrize("change", [
    {"model": "openai"}, {"voice": "online"}, {"autonomy": 2}, {"threads": 0},
    {"memory": 1}, {"gpu": True}, {"remoteBudget": 1}, {"agents": ["remote"]},
    {"recovery": True}, {"language": "invalid"}, {"channel": "preview"},
])
def test_reject_configuration_without_partial_save(tmp_path, change):
    saved = profiles.defaults()
    profiles.save(tmp_path, saved)
    with pytest.raises(ValueError):
        profiles.save(tmp_path, {**saved, **change})
    assert profiles.read(tmp_path) == saved


def test_missing_model_and_provider_outage_keep_prior_profile(tmp_path, monkeypatch):
    root = tmp_path / "case"
    root.mkdir()
    profiles.secrets_for(root, initialize=True)
    saved = profiles.configure(root, profiles.defaults())
    p = dict(profiles.defaults("normal"), model="groq", remoteBudget=500)
    with pytest.raises(ValueError):
        profiles.configure(root, p, online_check=True)
    with pytest.raises(ValueError):
        profiles.configure(root, dict(saved, model="qwen-local"))
    calls = []

    def unavailable(url, **kwargs):
        calls.append(url)
        raise httpx.ConnectError("synthetic interruption")

    monkeypatch.setattr(httpx, "get", unavailable)
    with pytest.raises(ValueError):
        profiles.configure(root, p, key="synthetic")
    assert not calls
    with pytest.raises(ValueError):
        profiles.configure(root, p, key="synthetic", online_check=True)
    assert len(calls) == 1 and "GROQ_API_KEY" not in profiles.secrets_for(root)
    assert profiles.read(root) == saved


def test_managed_offline_ui_policy_and_dns(monkeypatch, tmp_path):
    p = dict(profiles.defaults(), memory=False, roots=[str(tmp_path)])
    monkeypatch.setattr(runtime, "ACTIVE", p)
    for path, method in (("/api/credentials", "GET"), ("/api/brain/soul", "GET"),
                         ("/api/tts", "GET"), ("/api/history", "GET"), ("/api/system/execute", "POST"),
                         ("/api/voice/execute", "POST"), ("/api/system/tasks/background", "POST"),
                         ("/api/saas/billing/quote", "POST"), ("/api/system/read", "GET")):
        assert runtime.restricted(path, method)
    assert runtime.restricted("/api/brain/chat", "POST") is None
    assert runtime.restricted("/api/health", "GET") is None
    for host in ("localhost", "::1", "127.0.0.1"):
        runtime.local_only("socket.connect", (None, (host, 80)))
    with pytest.raises(PermissionError):
        runtime.local_only("socket.getaddrinfo", ("example.invalid", 443))
    with pytest.raises(PermissionError):
        runtime.local_only("socket.connect", (None, ("192.0.2.1", 443)))
    html = runtime.managed_index("<body><script>let s='</body>'</script></body>")
    assert "Voz desactivada" in html and tmp_path.name not in html and html.count("const p = ") == 1


def test_wheelhouse_tampering_and_disk_preflight(tmp_path):
    from tools.liseth_setup import preflight, validate_wheels
    folder = tmp_path / "wheels"
    folder.mkdir()
    package = folder / "example.whl"
    package.write_bytes(b"test")
    digest = hashlib.sha256(package.read_bytes()).hexdigest()
    (tmp_path / "requirements-windows.lock").write_text("example==1 --hash=sha256:" + digest)
    assert validate_wheels(tmp_path) == folder
    package.write_bytes(b"changed")
    with pytest.raises(ValueError):
        validate_wheels(tmp_path)
    with pytest.raises(RuntimeError, match="GiB"):
        preflight(tmp_path / "fresh", space=lambda _: SimpleNamespace(free=1))
    assert not (tmp_path / "fresh").exists()


def test_private_template_does_not_leave_the_build(tmp_path):
    from tools.package_windows import neutral
    from app.ops.release import _PERSONAL
    original = b'email="demo@gmail.com"\nphone="+57 312 000 0000"\n'
    assert _PERSONAL.search(original)
    assert not _PERSONAL.search(neutral("example.py", original))
