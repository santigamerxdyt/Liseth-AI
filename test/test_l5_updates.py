"""Publicaciones efímeras y recuperación local sin aplicaciones, modelos, red ni secretos reales."""
import base64
from io import BytesIO
import json
from pathlib import Path
from types import SimpleNamespace
from zipfile import ZIP_DEFLATED, ZipFile

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
import pytest

from app.ops import release, updates


def _files(folder, names):
    for name in names:
        path = folder / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("# sintético\n", encoding="utf-8")


def _evidence(info):
    return {**info, "checks": dict.fromkeys(release.CHECKS, True),
            "critical_issues": 0, "report": "informe efímero"}


def test_installer_inventory_integrity_and_privacy(tmp_path):
    root = tmp_path / "code"
    _files(root, release.FILES)
    sentinel = b"private-user-sentinel"
    for name in (".env", "data/state.db", ".git/config", "skills/custom/SKILL.md", "test/leak.py",
                 "app/secret.py", "app/services/private.py", "app/static/passwords.js", "SOUL.md",
                 "reports/log.json", ".liseth-updates/trust.json", "config/api_keys.json"):
        path = root / name
        path.parent.mkdir(exist_ok=True, parents=True)
        path.write_bytes(sentinel)
    package = tmp_path / "candidate.zip"
    result = release.build_installer(root, package)
    assert result == release.build_installer(root, tmp_path / "copy.zip")
    assert result["sha256"] == release.sha(package.read_bytes())
    index, files = release.inspect_archive(package.read_bytes())
    assert {"run.py", "tools/liseth_admin.py", "app/ops/updates.py", "LISETH.bat",
            "app/static/index.html", "requirements-windows.lock", "SOUL.md"} <= set(files)
    assert set(files) == release.FILES | {release.INDEX}
    assert sentinel not in b"".join(files.values())
    assert index["version"] == "5.0.0"
    with pytest.raises(FileExistsError):
        release.build_installer(root, package)
    (root / "run.py").write_bytes(b'api_key = "' + b"a" * 42 + b'"')
    with pytest.raises(ValueError, match="credencial"):
        release.build_installer(root, tmp_path / "unsafe.zip")


@pytest.fixture
def setup(tmp_path, monkeypatch):
    monkeypatch.setattr(release, "FILES", frozenset({
        "run.py", "app/core.py", "SOUL.md", "requirements.txt", release.LOCK,
    }))
    monkeypatch.setattr(updates, "_supported", lambda: True)
    src = tmp_path / "src"
    root = tmp_path / "installed"
    root.mkdir()
    _files(src, release.FILES)
    installed = tmp_path / "installed.zip"
    release.build_installer(src, installed)
    with ZipFile(installed) as archive:
        archive.extractall(root)
    release.verify_installation(root)
    personal = ("SOUL.md", ".env", "data/projects.sqlite3", "skills/user/SKILL.md", ".venv/config")
    for name in personal:
        path = root / name
        path.parent.mkdir(exist_ok=True, parents=True)
        path.write_bytes(b"private")
    source = tmp_path / "liseth-5.0.1-beta.zip"
    (src / "run.py").write_bytes(b"active")
    (src / "app/core.py").write_bytes(b"new core")
    built = release.build_installer(src, source, version="5.0.1")
    key = Ed25519PrivateKey.generate()
    envelope = release.sign_release(source, _evidence(built), key, critical=True)
    path = tmp_path / "beta.json"
    path.write_bytes(release.canonical(envelope))
    ops = root / ".liseth-updates"
    assert not updates.UpdateManager(root).status()["trusted"]
    assert not ops.exists()
    ops.mkdir()
    trust = {"public_key": base64.b64encode(key.public_key().public_bytes_raw()).decode(),
             "base_url": "https://example.invalid/release/"}
    (ops / "trust.json").write_bytes(release.canonical(trust))
    calls = []
    manager = updates.UpdateManager(root, healthcheck=lambda path: path == root)
    monkeypatch.setattr(updates.UpdateManager, "_backup", lambda self: calls.append("backup") or "id")
    return SimpleNamespace(root=root, ops=ops, src=src, package=source, manifest=path, info=built,
                           key=key, envelope=envelope, manager=manager, backups=calls, personal=personal)


def _unchanged(setup):
    assert setup.manager.status()["version"] == "5.0.0"
    assert (setup.root / "run.py").read_bytes() != b"active"
    assert all((setup.root / name).read_bytes() == b"private" for name in setup.personal)
    release.verify_installation(setup.root, allow_personalization=True)


def test_signed_update_and_explicit_rollback(setup):
    manager = setup.manager
    check = manager.check(setup.manifest)
    assert check["critical"] and check["available"] and check["sha256"] == setup.info["sha256"]
    with pytest.raises(ValueError, match="autorización"):
        manager.apply(setup.manifest)
    with pytest.raises(ValueError, match="cambió desde la consulta"):
        manager.apply(setup.manifest, approve=True, expected_sha256="0" * 64)
    assert manager.apply(setup.manifest, approve=True)["rollback"]
    assert (setup.root / "run.py").read_bytes() == b"active"
    assert not manager.check(setup.manifest)["available"]
    with pytest.raises(ValueError, match="reinstalar"):
        manager.apply(setup.manifest, approve=True)
    with pytest.raises(ValueError, match="autorización"):
        manager.rollback()
    assert not manager.rollback(approve=True)["rollback"]
    assert setup.backups == ["backup", "backup"]
    _unchanged(setup)
    assert not list(setup.ops.glob("*.zip"))


def test_healthcheck_failure_restores_code_and_records(setup):
    setup.manager.healthcheck = lambda path: (path / "run.py").read_bytes() != b"active"
    with pytest.raises(ValueError, match="aislada"):
        setup.manager.apply(setup.manifest, approve=True)
    _unchanged(setup)
    assert not setup.manager.status()["pending"]
    history = (setup.ops / "history.json").read_bytes()
    assert b"activation-failed" in history and b"recovered" in history and b"private" not in history


@pytest.mark.parametrize("interruption", ["app/core.py", "liseth-install.json"])
def test_interruption_and_restart(setup, monkeypatch, interruption):
    class PowerLoss(BaseException):
        pass

    original = setup.manager._atomic

    def interrupted(path, contents):
        original(path, contents)
        if path == setup.root / interruption:
            raise PowerLoss()

    monkeypatch.setattr(setup.manager, "_atomic", interrupted)
    with pytest.raises(PowerLoss):
        setup.manager.apply(setup.manifest, approve=True)
    restarted = updates.UpdateManager(setup.root)
    assert restarted.status()["pending"]
    with pytest.raises(ValueError, match="recuperar"):
        restarted.check(setup.manifest)
    assert not restarted.recover()["pending"]
    assert not restarted.recover()["pending"]
    _unchanged(setup)


def test_altered_snapshot_remains_blocked(setup, monkeypatch):
    calls = iter([True, False])
    setup.manager.healthcheck = lambda root: next(calls)
    monkeypatch.setattr(setup.manager, "recover", lambda: None)
    with pytest.raises(ValueError, match="aislada"):
        setup.manager.apply(setup.manifest, approve=True)
    next(setup.ops.glob("*.zip")).write_bytes(b"corrupt")
    manager = updates.UpdateManager(setup.root)
    with pytest.raises(ValueError, match="dañada"):
        manager.recover()
    assert manager.status()["pending"]


def test_untrusted_wrong_channel_expired_and_bad_package(setup, monkeypatch):
    manager = setup.manager
    manager.select_channel("stable")
    with pytest.raises(ValueError, match="canal"):
        manager.apply(setup.manifest, approve=True)
    assert updates.UpdateManager(setup.root).status()["channel"] == "stable"
    manager.select_channel("beta")
    with monkeypatch.context() as scope:
        scope.setattr(updates.time, "time", lambda: setup.envelope["manifest"]["expires"])
        with pytest.raises(ValueError, match="caducado"):
            manager.check(setup.manifest)
    original = setup.manifest.read_bytes()
    changed = json.loads(original)
    changed["manifest"]["critical"] = False
    setup.manifest.write_bytes(release.canonical(changed))
    with pytest.raises(ValueError, match="autenticar"):
        manager.apply(setup.manifest, approve=True)
    setup.manifest.write_bytes(original)
    setup.package.write_bytes(b"!" * setup.info["size"])
    with pytest.raises(ValueError, match="publicación firmada"):
        manager.apply(setup.manifest, approve=True)
    (setup.ops / "trust.json").unlink()
    with pytest.raises(ValueError, match="clave pública"):
        manager.check(setup.manifest)
    _unchanged(setup)
    assert not setup.backups


def test_only_pinned_https_and_no_redirects(setup, monkeypatch):
    fetched = []

    def offline(url, size):
        fetched.append(url)
        return (setup.manifest if url.endswith(".json") else setup.package).read_bytes()

    monkeypatch.setattr(updates, "_download", offline)
    for url in ("http://example.invalid/release/beta.json", "https://other.invalid/beta.json"):
        with pytest.raises(ValueError, match="Fuente"):
            setup.manager.check(url)
    with pytest.raises(ValueError, match="redirigir"):
        updates._NoRedirect().redirect_request()
    assert not fetched
    setup.manager.apply(approve=True)
    assert fetched == ["https://example.invalid/release/beta.json",
                       "https://example.invalid/release/liseth-5.0.1-beta.zip"]


@pytest.mark.parametrize("failure", ["space", "platform", "backup", "local", "dependencies"])
def test_preflight_stops_before_switch(setup, monkeypatch, failure):
    if failure == "space":
        monkeypatch.setattr(updates.shutil, "disk_usage", lambda _: SimpleNamespace(free=0))
    elif failure == "platform":
        monkeypatch.setattr(updates, "_supported", lambda: False)
    elif failure == "backup":
        def failed():
            raise ValueError("invalid backup")
        monkeypatch.setattr(setup.manager, "_backup", failed)
    elif failure == "local":
        (setup.root / "run.py").write_bytes(b"modified")
    else:
        (setup.src / release.LOCK).write_bytes(b"updated dependencies")
        setup.package.unlink()
        info = release.build_installer(setup.src, setup.package, version="5.0.1")
        envelope = release.sign_release(setup.package, _evidence(info), setup.key)
        setup.manifest.write_bytes(release.canonical(envelope))
    with pytest.raises(ValueError):
        setup.manager.apply(setup.manifest, approve=True)
    assert not setup.manager.status()["pending"]
    if failure == "local":
        assert (setup.root / "run.py").read_bytes() == b"modified"
    else:
        _unchanged(setup)


def test_inventory_rejects_unknown_or_unsafe_files(setup, monkeypatch):
    buf = BytesIO()
    with ZipFile(setup.package) as current, ZipFile(buf, "w", ZIP_DEFLATED) as bad:
        for name in current.namelist():
            bad.writestr("../run.py" if name == "run.py" else name, current.read(name))
    with pytest.raises(ValueError, match="Contenido"):
        release.inspect_archive(buf.getvalue())
    with pytest.raises(ValueError, match="JSON"):
        release.parse_json(b'{"channel":"stable","channel":"beta"}')
    # El sandbox de Windows impide crear enlaces. Inyectar el indicador que devuelve lstat.
    lstat = Path.lstat
    path = setup.root / "run.py"
    original = path.read_bytes()

    def two_links(self):
        result = lstat(self)
        if self == path:
            return SimpleNamespace(st_mode=result.st_mode, st_nlink=2)
        return result

    monkeypatch.setattr(Path, "lstat", two_links)
    with pytest.raises(ValueError, match="Tipo"):
        setup.manager.apply(setup.manifest, approve=True)
    assert path.read_bytes() == original


def test_signing_requires_all_checks_bound_to_digest(setup):
    evidence = _evidence(setup.info)
    for patch in ({"critical_issues": 1}, {"checks": {}}, {"report": ""}, {"sha256": "0" * 64}):
        with pytest.raises(ValueError):
            release.sign_release(setup.package, {**evidence, **patch}, setup.key)
    evidence["checks"]["privacy"] = False
    with pytest.raises(ValueError):
        release.sign_release(setup.package, evidence, setup.key)
