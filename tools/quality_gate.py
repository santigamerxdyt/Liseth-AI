"""Reproducible local checks. Optional full mode uses verify_local's isolated copy."""
import argparse
import ast
import json
from pathlib import Path
import subprocess
import sys


ROOT = Path(__file__).resolve().parents[1]


def run(*args):
    subprocess.run(args, cwd=ROOT, check=True)


def check_pyflakes():
    lint = subprocess.run([sys.executable, "-X", "utf8", "-m", "pyflakes", "app"], cwd=ROOT,
                          capture_output=True, text=True, encoding="utf8", errors="replace")
    if lint.stdout or lint.stderr or lint.returncode:
        details = "\n".join(msg.strip() for msg in (lint.stdout, lint.stderr) if msg.strip())
        raise SystemExit(details or "Pyflakes no pudo completar el análisis.")
    print("Pyflakes · 0 avisos en app.", flush=True)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--full", action="store_true", help="Incluye pytest en una copia temporal.")
    args = parser.parse_args()
    files = sorted(path for folder in ("app", "tools", "test") for path in (ROOT / folder).rglob("*.py"))
    for path in files:
        ast.parse(path.read_bytes(), filename=str(path))
    print(f"Sintaxis Python correcta en {len(files)} archivos.", flush=True)
    check_pyflakes()
    run(sys.executable, "-m", "pip", "check")
    run(sys.executable, "tools/sync_jarvis_html.py", "--check")
    source = (ROOT / "index.html").read_text("utf8")
    for marker in ["triggerSimulatedTap", "triggerTapSuccess", "simulateReadTag(", "new NDEFWriter", "SIM-NFC-TAP", "STARK-SECRET:", "beamVaultPasswordNfc"]:
        if marker in source:
            raise SystemExit(f"Revisar simulación de NFC en el panel · {marker}")
    lock = json.loads((ROOT / "package-lock.json").read_text("utf8"))
    if not lock.get("packages") or any(key and "integrity" not in pkg and not pkg.get("link")
                                       for key, pkg in lock["packages"].items()):
        raise SystemExit("Revisar integridad en package-lock.json.")
    run("node", "--check", "server.js")
    run("node", "--test", "test/suite.js")
    if args.full:
        run(sys.executable, "tools/verify_local.py", "--extended")


if __name__ == "__main__":
    main()
