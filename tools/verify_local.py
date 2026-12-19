"""Run the offline acceptance suite in a disposable copy without installation data."""
import argparse
import os
import secrets
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
SUITE = ("test_runtime_local", "test_brain_router", "test_database", "test_soul_service",
         "test_phase1_background_worker", "test_auth", "test_crypto", "test_admin_elevation",
         "test_free_access", "test_files_security", "test_api_integration", "test_rebuild_architecture",
         "test_autonomous_core")
REVIEWED = {
    "test_all_actions_and_intents", "test_system_connector", "test_system_router",
    "test_phase3_routine_engine", "test_single_voice_architecture", "test_voice_engine_overhaul",
    "test_security_audit", "test_reverse_engineering", "test_master_overhaul_security_and_bi",
    "test_git_sync", "test_independent_audit_auth_monetization",
    "test_security_and_efficiency_hardening", "test_voice_silence_and_interruption",
}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--extended", action="store_true", help="Añadir regresiones en la copia desechable.")
    parser.add_argument("--reviewed", action="store_true", help="Ejecutar los 13 módulos revisados.")
    parser.add_argument("-k", metavar="EXPRESIÓN", help="Seleccionar casos por nombre con la expresión de pytest.")
    parser.add_argument("--soak-seconds", type=int, help="Medir una instancia aislada durante 10 a 86400 segundos.")
    options = parser.parse_args()
    if options.soak_seconds is not None and not 10 <= options.soak_seconds <= 86400:
        parser.error("La duración debe estar entre 10 y 86400 segundos.")
    extended = options.extended or options.reviewed
    with tempfile.TemporaryDirectory(prefix="liseth-verificacion-") as temp:
        root = Path(temp)
        folders = ["app", "core", "skills", "test"]
        files = ["index.html", "jarvis.html", "manifest.json", "liseth.ico", "access-mode.js", "pytest.ini", "SOUL.md"]
        if extended:
            folders.extend(["lib", "tools", "scripts"])
            files.extend(["run.py", "desktop_app.py", "server.js", "package.json", "firebase.json",
                          "Manual_Liseth.pdf", "README.md", "LEGAL_TERMS_AND_COPYRIGHT.md",
                          "INICIAR_WEB.bat", "INICIAR_ESCRITORIO.bat", "iniciar_liseth.bat"])
            for source in (ROOT / ".agents/skills").glob("*/SKILL.md"):
                target = root / source.relative_to(ROOT)
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(source, target)
        for folder in folders:
            shutil.copytree(ROOT / folder, root / folder, ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
        for name in files:
            shutil.copyfile(ROOT / name, root / name)
        fixture = "JARVIS_ACCESS_PIN=qa-temporal\nMASTER_ENCRYPTION_KEY=" + secrets.token_hex(32)
        (root / ".env").write_text(fixture + "\nSESSION_SECRET=" + secrets.token_hex(32) + "\n", encoding="utf-8")
        # Only system and interpreter locations are inherited, never provider credentials.
        env = {k: v for k, v in os.environ.items() if k.upper() in {
            "SYSTEMROOT", "WINDIR", "PATH", "PATHEXT", "APPDATA", "LOCALAPPDATA", "USERPROFILE",
            "TEMP", "TMP", "COMSPEC", "PROGRAMFILES", "PROGRAMFILES(X86)", "PROGRAMW6432",
        }}
        env.update(SDL_AUDIODRIVER="dummy", PYTHONUTF8="1", LISETH_BACKGROUND_ENABLED="false", TELEGRAM_BOT_TOKEN="")
        model = Path(os.environ.get("LISETH_VOSK_MODEL") or ROOT / "data/models/vosk-model-small-es-0.42")
        if model.is_dir():
            env["LISETH_VOSK_MODEL"] = str(model.resolve())
        chat_dir = ROOT / "data/local-chat"
        if (chat_dir / "model.gguf").is_file():
            env["LISETH_TEST_CHAT_DIR"] = str(chat_dir)
        if options.soak_seconds:
            shutil.copyfile(ROOT / "tools/soak_runtime.py", root / "soak_runtime.py")
            report = ROOT / "reports" / f"estabilidad-{options.soak_seconds}s.json"
            report.parent.mkdir(exist_ok=True)
            args = [sys.executable, "soak_runtime.py", str(options.soak_seconds), str(report)]
            return subprocess.run(args, cwd=root, env=env, timeout=options.soak_seconds + 180).returncode
        # Existing auth tests exercise account mode; free-mode tests select their mode explicitly.
        code = ("import asyncio, pytest, sys; from app.config import settings; "
                "from app.core.database import init_db; settings.FREE_ACCESS=False; "
                "asyncio.run(init_db()); sys.exit(pytest.main(sys.argv[1:]))")
        selected = sorted(path.stem for path in (root / "test").glob("test_*.py")) if extended else SUITE
        if options.reviewed:
            selected = sorted(REVIEWED)
        args = [sys.executable, "-c", code, "-q", "--disable-warnings", "--tb=short",
                *("test/" + name + ".py" for name in selected)]
        if options.k:
            args.extend(["-k", options.k])
        return subprocess.run(args, env=env, cwd=root).returncode


if __name__ == "__main__":
    raise SystemExit(main())
