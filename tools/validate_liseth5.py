"""Acceptance test for a trusted local Windows build. Never pass a downloaded, untrusted ZIP."""
import argparse
import base64
from contextlib import closing
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import re
import socket
import sqlite3
import subprocess
import sys
import tempfile
import time
from zipfile import ZipFile

import httpx
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from app.ops import lifecycle, release
from tools.liseth_setup import isolated_env, validate_wheels

SENTINEL = "QA-LISETH-PRIVATE-5230"
ENV = isolated_env()
ENV.update(OPENBLAS_NUM_THREADS="1", OMP_NUM_THREADS="1")
FLAGS = getattr(subprocess, "CREATE_NO_WINDOW", 0) | getattr(subprocess, "BELOW_NORMAL_PRIORITY_CLASS", 0)


def launch(args, cwd, *, failure=False, timeout=180):
    run = subprocess.run(args, cwd=cwd, env=ENV, capture_output=True, stdin=subprocess.DEVNULL,
                         creationflags=FLAGS, timeout=timeout)
    output = run.stdout.decode("utf-8", "replace").strip().splitlines()
    if bool(run.returncode) != failure:
        reason = output[-1][:260] if output else run.stderr.decode("utf-8", "replace")[-240:]
        raise RuntimeError(f"Unexpected return code {run.returncode} · {reason}")
    if not failure:
        return json.loads(output[-1])


def install(src, root, *extra):
    return launch([sys.executable, "-I", "-B", "-X", "utf8", "tools/liseth_setup.py", "--silent",
                   "--destination", root, *extra], src, timeout=600)


def cli(root, *args):
    return [root / ".venv/Scripts/python.exe", "-I", "-B", "-X", "utf8", "tools/liseth_admin.py", *args]


def admin(root, *args, **kwargs):
    return launch(cli(root, *args), root, **kwargs)


def server(root, *, restored=False):
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    child = subprocess.Popen(cli(root, "serve", "--port", str(port)), cwd=root, env=ENV,
                             stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                             stderr=subprocess.DEVNULL, creationflags=FLAGS)
    try:
        for _ in range(200):
            if child.poll() is not None:
                raise RuntimeError("The test server failed to start.")
            state = lifecycle.status(root)
            # Windows venv redirectors may spawn a separate interpreter process.
            if state["running"] and state["port"] == port:
                break
            time.sleep(.25)
        else:
            raise TimeoutError("The test server did not report readiness.")
        with httpx.Client(base_url=f"http://127.0.0.1:{state['port']}", timeout=12, trust_env=False) as api:
            home = api.get("/")
            assert home.status_code == 200 and "connect-src 'self'" in home.headers["Content-Security-Policy"]
            assert api.get("/api/system/installation").json()["profile"] == "offline"
            assert api.get("/api/system/diagnostics").json()["storage"]
            assert api.get("/api/credentials").status_code == 403
            assert api.get("/api/tts", params={"text": "qa"}).status_code == 403
            assert api.post("/api/saas/billing/quote").status_code == 403
            chat = api.post("/api/brain/chat", json={"prompt": "Hola"}).json()
            assert chat.get("text") and chat.get("ok", True), list(chat)
            if restored:
                assert SENTINEL in api.get("/api/history").text
            else:
                result = api.post("/api/history", json={"history": [
                    {"role": "user", "parts": [{"text": SENTINEL}]}]})
                assert result.json()["savedCount"] == 1
            assert SENTINEL in api.get("/api/history").text
            admin(root, "migrate", failure=True)
        assert admin(root, "stop")["stopped"]
        assert child.wait(timeout=15) == 0
    finally:
        if child.poll() is None and lifecycle.status(root).get("port") == port:
            lifecycle.stop_server(root)
        if child.poll() is None:
            try:
                child.wait(timeout=5)
            except subprocess.TimeoutExpired:
                child.terminate()
                child.wait(timeout=15)


def check_data(root, title):
    with closing(sqlite3.connect(root / "data/jarvis.db")) as db:
        assert db.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        assert db.execute("PRAGMA user_version").fetchone()[0] == 1
        assert db.execute("SELECT title FROM scheduled_tasks WHERE id='qa'").fetchone() == (title,)
        assert db.execute("SELECT content FROM smart_memories WHERE id='qa'").fetchone() == (SENTINEL,)
        assert SENTINEL in db.execute("SELECT parts FROM chat_messages WHERE session_id='default'").fetchone()[0]


def signed_fixture(src, root, folder):
    # Synthetic 5.0.1 fixture with a one-use trust anchor. No publication or production release evidence.
    init = src / "app/__init__.py"
    init.write_bytes(init.read_bytes().replace(b"5.0.0", b"5.0.1"))
    path = folder / "liseth-5.0.1-beta.zip"
    build = release.build_installer(src, path, version="5.0.1")
    key = Ed25519PrivateKey.generate()
    raw = path.read_bytes()
    index, content = release.inspect_archive(raw)
    now = int(time.time())
    data = dict(schema=1, product="liseth-windows-amd64-py314", channel="beta", version="5.0.1",
                critical=False, size=len(raw), sha256=build["sha256"], unpacked=sum(map(len, content.values())),
                lock_sha256=index["files"][release.LOCK], issued=now, expires=now + 3600,
                evidence_sha256=release.sha(b"synthetic acceptance fixture only"))
    signature = base64.b64encode(key.sign(release.canonical(data))).decode()
    manifest = folder / "beta.json"
    manifest.write_bytes(release.canonical({"manifest": data, "signature": signature}))
    admin(root, "check-update", manifest, failure=True)
    public = base64.b64encode(key.public_key().public_bytes_raw()).decode()
    (root / ".liseth-updates/trust.json").write_bytes(release.canonical({"public_key": public}))
    assert admin(root, "check-update", manifest)["available"]
    path.write_bytes(raw[:-1] + bytes([raw[-1] ^ 1]))
    admin(root, "update", manifest, "--approve", failure=True)
    assert admin(root, "update-status")["version"] == "5.0.0"
    path.write_bytes(raw)
    assert admin(root, "update", manifest, "--approve")["version"] == "5.0.1"
    assert admin(root, "probe")["application"]
    check_data(root, "pendiente")
    assert admin(root, "rollback", "--approve")["version"] == "5.0.0"
    check_data(root, "pendiente")


def exercise(src, root, folder):
    report = {}

    def passed(test, result=True):
        report[test] = result
        print(test, flush=True)

    assert not admin(root, "profile")["completed"]
    admin(root, "serve", failure=True, timeout=30)
    assert admin(root, "configure", "offline")["completed"]
    assert admin(root, "probe")["application"]
    passed("first_run")
    server(root)
    server(root, restored=True)
    passed("offline_chat_stop_restart_and_exclusive_lock")
    with closing(sqlite3.connect(root / "data/jarvis.db")) as db, db:
        db.execute("INSERT INTO scheduled_tasks(id,title,type,schedule) VALUES('qa','inicial','qa','22:00')")
        db.execute("INSERT INTO smart_memories(id,scope,content,content_hash,created_at,updated_at) "
                   "VALUES('qa','local',?,'qa',1,1)", (SENTINEL,))
    backup = admin(root, "backup")
    assert backup["status"] == "verified"
    with closing(sqlite3.connect(root / "data/jarvis.db")) as db, db:
        db.execute("UPDATE scheduled_tasks SET title='pendiente' WHERE id='qa'")
    delta = admin(root, "backup", "--incremental")
    assert delta["kind"] == "incremental" and backup["id"] in delta["depends_on"]
    assert admin(root, "verify", delta["id"])["status"] == "verified"
    assert all(SENTINEL.encode() not in f.read_bytes() for f in (root / "data/backups").rglob("*") if f.is_file())
    admin(root, "restore", backup["id"], folder / "extract", "--component", "database")
    check_data(folder / "extract", "inicial")
    passed("encrypted_full_incremental_selective_restore")
    support = folder / "support.zip"
    admin(root, "support", support)
    with ZipFile(support) as z:
        payload = z.read("diagnostic.json")
        assert SENTINEL.encode() not in payload and str(root).encode() not in payload
        diag = json.loads(payload)
        assert len(diag["checks"]) == 16
        assert diag["config"]["profile"] == "offline"
        passed("diagnostics", {x["component"]: x["status"] for x in diag["checks"]})
    maintenance = admin(root, "maintain")
    assert maintenance["installation"] == "ok" and "requirements" not in maintenance["issues"], maintenance["issues"]
    passed("maintenance", maintenance["requirements"])
    new = folder / "restored"
    assert install(src, new, "--from-installation", root, "--backup-id", delta["id"])["installed"]
    check_data(new, "pendiente")
    assert not admin(new, "profile")["completed"]
    admin(new, "configure", "offline")
    server(new, restored=True)
    check_data(new, "pendiente")
    passed("full_restore_new_installation_history_api_task_memory")
    signed_fixture(src, root, folder)
    passed("ephemeral_signature_tamper_rejection_update_rollback")
    assert admin(new, "retire", "--approve")["retired"]
    check_data(new, "pendiente")
    assert not (new / "LISETH.bat").exists()
    passed("retire_preserves_data")
    return report


def validate(package):
    if not __debug__:
        raise RuntimeError("This validation requires assertions.")
    with tempfile.TemporaryDirectory(prefix="liseth-qa-") as tmp:
        folder = Path(tmp)
        src, root = folder / "src", folder / "installation"
        with ZipFile(package) as z:
            entries = z.namelist()
            assert len(set(entries)) == len(entries)
            assert all(name in release.FILES or name == release.INDEX or
                       re.fullmatch(r"wheels/[\w.!+-]+\.whl", name) for name in entries)
            z.extractall(src)
        index = release.verify_installation(src)
        validate_wheels(src)
        setup = install(src, root)
        assert setup["installed"]
        print("clean_install", flush=True)
        results = exercise(src, root, folder)
        with package.open("rb") as f:
            return {"version": index["version"], "channel": index["channel"], "system": setup["system"],
                    "clean_install": True, "sha256": hashlib.file_digest(f, "sha256").hexdigest(),
                    "tested_at": datetime.now(timezone.utc).isoformat(), **results}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("package", type=Path)
    parser.add_argument("--report", type=Path)
    args = parser.parse_args()
    document = json.dumps(validate(args.package), indent=2, ensure_ascii=False)
    if args.report:
        with args.report.open("x", encoding="utf-8") as out:
            out.write(document + "\n")
    print(document)
