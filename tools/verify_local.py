"""Run isolated acceptance checks. Only --google-conversation enables Google STT."""
import argparse
import datetime
import hashlib
import importlib.util
import json
import os
import re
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
         "test_autonomous_core", "test_intelligence_network", "test_knowledge_engine",
         "test_intelligence_engine")
REVIEWED = {
    "test_all_actions_and_intents", "test_system_connector", "test_system_router",
    "test_phase3_routine_engine", "test_single_voice_architecture", "test_voice_engine_overhaul",
    "test_security_audit", "test_reverse_engineering", "test_master_overhaul_security_and_bi",
    "test_git_sync", "test_independent_audit_auth_monetization",
    "test_security_and_efficiency_hardening", "test_voice_silence_and_interruption",
}


def reserve_report(folder, seconds, label=None):
    """A previous run may still be publishing. Never truncate its report."""
    if label and not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", label):
        raise ValueError("Etiqueta de prueba inválida.")
    folder.mkdir(parents=True, exist_ok=True)
    stem = f"estabilidad-{seconds}s" + (f"-{label}" if label else "")
    path = folder / (stem + ".json")
    while True:
        try:
            with path.open("x", encoding="utf-8") as f:
                json.dump({"status": "starting", "durationRequested": seconds,
                           "updated": datetime.datetime.now(datetime.timezone.utc).isoformat()}, f)
            return path
        except FileExistsError:
            if label:
                raise
            tag = datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
            path = folder / f"{stem}-{tag}-{secrets.token_hex(3)}.json"


def snapshot_digest(root):
    digest = hashlib.sha256()
    for path in sorted(root.rglob("*")):
        if not path.is_file() or path.name == ".env" or "__pycache__" in path.parts:
            continue
        digest.update(path.relative_to(root).as_posix().encode() + b"\0")
        digest.update(hashlib.sha256(path.read_bytes()).digest())
    return digest.hexdigest()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--evaluate", action="store_true",
                        help="Evaluar agentes y motores locales en una copia sin credenciales.")
    parser.add_argument("--require-qwen", action="store_true",
                        help="Con --evaluate exige que Qwen resuelva todos los casos en el modelo instalado.")
    parser.add_argument("--max-qwen-calls", type=int,
                        help="Con --require-qwen falla si se supera el total de llamadas indicado.")
    parser.add_argument("--qwen-transfer", action="store_true",
                        help="Con --require-qwen usa doce ejercicios independientes en español.")
    parser.add_argument("--qwen-reasoning", choices=("diagnostic", "reserve", "unseen", "control"),
                        help="Comprueba las respuestas originales del servidor local con ejercicios de razonamiento.")
    parser.add_argument("--extended", action="store_true", help="Añadir regresiones en la copia desechable.")
    parser.add_argument("--reviewed", action="store_true", help="Ejecutar los 13 módulos revisados.")
    parser.add_argument("--strict-warnings", action="store_true", help="Convierte las advertencias de pytest en errores.")
    parser.add_argument("--google-conversation", action="store_true",
                        help="Enviar únicamente voz sintética a Google para probar conversación sin Vosk en Windows.")
    parser.add_argument("--truncate-first-qwen", action="store_true",
                        help="Limitar a un token el primer intento de Qwen durante --google-conversation.")
    parser.add_argument("-k", metavar="EXPRESIÓN", help="Seleccionar casos por nombre con la expresión de pytest.")
    parser.add_argument("--soak-seconds", type=int, help="Medir una instancia aislada durante 10 a 86400 segundos.")
    parser.add_argument("--soak-label", help="Identificador único del informe, solo letras, números, guion y guion bajo.")
    options = parser.parse_args()
    if options.truncate_first_qwen and not options.google_conversation:
        parser.error("--truncate-first-qwen requiere --google-conversation.")
    if options.soak_label and not options.soak_seconds:
        parser.error("--soak-label requiere --soak-seconds")
    if options.soak_seconds is not None and not 10 <= options.soak_seconds <= 86400:
        parser.error("La duración debe estar entre 10 y 86400 segundos.")
    extended = options.extended or options.reviewed
    if options.require_qwen and not options.evaluate:
        parser.error("--require-qwen necesita --evaluate.")
    if options.qwen_transfer and not options.require_qwen:
        parser.error("--qwen-transfer necesita --require-qwen.")
    if options.qwen_reasoning and (not options.require_qwen or options.qwen_transfer):
        parser.error("--qwen-reasoning necesita --require-qwen y se ejecuta aparte de --qwen-transfer.")
    if options.max_qwen_calls is not None and (not options.require_qwen or options.max_qwen_calls < 1):
        parser.error("--max-qwen-calls requiere --require-qwen y un entero positivo.")
    if options.evaluate and (extended or options.k or options.soak_seconds or options.google_conversation):
        parser.error("--evaluate se ejecuta por separado.")
    if options.google_conversation:
        if extended or options.k or options.soak_seconds:
            parser.error("--google-conversation se ejecuta por separado.")
        if os.name != "nt" or importlib.util.find_spec("vosk") is not None:
            parser.error("La prueba requiere Windows y un intérprete sin Vosk.")
    with tempfile.TemporaryDirectory(prefix="liseth-verificacion-") as temp:
        root = Path(temp)
        folders = ["app", "core", "skills", "test"]
        files = ["index.html", "jarvis.html", "manifest.json", "liseth.ico", "access-mode.js", "pytest.ini", "SOUL.md",
                 "firebase.json", "firestore.rules", "storage.rules", "remoteconfig.template.json"]
        if extended:
            folders.extend(["lib", "tools", "scripts", "functions"])
            files.extend(["run.py", "desktop_app.py", "server.js", "package.json",
                          "Manual_Liseth.pdf", "README.md", "LEGAL_TERMS_AND_COPYRIGHT.md",
                          "INICIAR_WEB.bat", "INICIAR_ESCRITORIO.bat", "iniciar_liseth.bat"])
        else:
            folders.append("functions")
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
        if model.is_dir() and not options.google_conversation:
            env["LISETH_VOSK_MODEL"] = str(model.resolve())
        chat_dir = Path(os.environ.get("LISETH_TEST_CHAT_DIR") or ROOT / "data/local-chat")
        if (chat_dir / "model.gguf").is_file():
            env["LISETH_TEST_CHAT_DIR"] = str(chat_dir.resolve())
        if options.evaluate:
            if "LISETH_TEST_CHAT_DIR" in env:
                env["LISETH_LOCAL_CHAT_DIR"] = env["LISETH_TEST_CHAT_DIR"]
            env.update(OPENBLAS_NUM_THREADS="1", OMP_NUM_THREADS="1")
            tag = datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
            report = ROOT / "reports" / f"evaluation-{tag}-{secrets.token_hex(3)}.json"
            report.parent.mkdir(parents=True, exist_ok=True)
            print(report.name, flush=True)
            evaluation = ("from test.qwen_reasoning import evaluate_reasoning; m=asyncio.run(evaluate_reasoning(sys.argv[5])); "
                          if options.qwen_reasoning else
                          "m=asyncio.run(evaluate_local_models(transfer=sys.argv[5]=='transfer')); ")
            code = (
                "import asyncio,json,sys; from app.services.evaluation import evaluate_agents,evaluate_local_models; "
                "a=evaluate_agents(); " + evaluation +
                "f=open(sys.argv[1],'x',encoding='utf-8'); "
                "json.dump(dict(snapshot=sys.argv[2],agents=a,models=m),f,indent=2); f.write('\\n'); f.close(); "
                "print('Qwen', m['qwen'], m['qwenUsage'], flush=True); "
                "failure=a['failed'] or any('error' in r for r in m['models']); "
                "limit=int(sys.argv[4]); "
                "over_budget=limit > 0 and m['qwenUsage']['calls'] > limit; "
                "sys.exit(int(bool(failure or over_budget or (sys.argv[3]=='strict' and not m['qwen']['complete']))))"
            )
            return subprocess.run([sys.executable, "-c", code, str(report), snapshot_digest(root),
                                   "strict" if options.require_qwen else "report", str(options.max_qwen_calls or 0),
                                   options.qwen_reasoning or ("transfer" if options.qwen_transfer else "original")],
                                  env=env, cwd=root, creationflags=getattr(subprocess, "BELOW_NORMAL_PRIORITY_CLASS", 0)).returncode
        if options.google_conversation:
            if "LISETH_TEST_CHAT_DIR" not in env:
                parser.error("Falta el modelo de conversación local de prueba.")
            tag = datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
            report = ROOT / "reports" / f"conversacion-google-{tag}-{secrets.token_hex(3)}.json"
            report.parent.mkdir(parents=True, exist_ok=True)
            env.update(LISETH_GOOGLE_QA_REPORT=str(report), LISETH_GOOGLE_QA_DIGEST=snapshot_digest(root),
                       LISETH_QA_TRUNCATE_FIRST_QWEN="1" if options.truncate_first_qwen else "0",
                       OMP_NUM_THREADS="1", OPENBLAS_NUM_THREADS="1", MKL_NUM_THREADS="1")
            print(report.name, flush=True)
        if options.soak_seconds:
            shutil.copyfile(ROOT / "tools/soak_runtime.py", root / "soak_runtime.py")
            env["LISETH_SOAK_DIGEST"] = snapshot_digest(root)
            env.update(OMP_NUM_THREADS="1", OPENBLAS_NUM_THREADS="1", MKL_NUM_THREADS="1")
            try:
                report = reserve_report(ROOT / "reports", options.soak_seconds, options.soak_label)
            except (ValueError, FileExistsError):
                parser.error("La etiqueta no es válida o el informe ya existe.")
            print(report.name, flush=True)
            args = [sys.executable, "soak_runtime.py", str(options.soak_seconds), str(report)]
            code = 1
            try:
                code = subprocess.run(args, cwd=root, env=env, timeout=options.soak_seconds + 180,
                                      creationflags=getattr(subprocess, "BELOW_NORMAL_PRIORITY_CLASS", 0)).returncode
                return code
            finally:
                data = json.loads(report.read_text(encoding="utf-8"))
                if data["status"] in {"starting", "running"}:
                    data.update(status="interrupted", exitCode=code)
                    temp_report = report.with_suffix(".final.tmp")
                    temp_report.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
                    temp_report.replace(report)
        # Existing auth tests exercise account mode; free-mode tests select their mode explicitly.
        code = ("import asyncio, pytest, sys; from app.config import settings; "
                "from app.core.database import init_db; settings.FREE_ACCESS=False; "
                "asyncio.run(init_db()); sys.exit(pytest.main(sys.argv[1:]))")
        selected = sorted(path.stem for path in (root / "test").glob("test_*.py")) if extended else SUITE
        if options.reviewed:
            selected = sorted(REVIEWED)
        if options.google_conversation:
            selected = ["online_google_conversation"]
        args = [sys.executable, "-c", code, "-q", "--tb=short",
                *("test/" + name + ".py" for name in selected)]
        if options.strict_warnings or options.google_conversation:
            args.extend(["-W", "error"])
        if options.k:
            args.extend(["-k", options.k])
        return subprocess.run(args, env=env, cwd=root,
                              creationflags=getattr(subprocess, "BELOW_NORMAL_PRIORITY_CLASS", 0)).returncode


if __name__ == "__main__":
    raise SystemExit(main())
