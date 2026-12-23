"""Create an independent Windows installation for one offline endurance run."""
import argparse
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from app.ops.locks import local_path
from tools.liseth_setup import isolated_env

PACKAGE = "Liseth-5.0.0-beta-Windows-x64.zip"
REPORT = "liseth5-acceptance-20261220.json"


def setup(base, label):
    if not re.fullmatch(r"[A-Za-z0-9-]{1,42}", label):
        raise ValueError("Identificador de prueba inválido.")
    evidence = json.loads(local_path(base / "reports" / REPORT).read_bytes())
    folder = local_path(base / "scratch" / ("l5-estabilidad-" + label))
    target = folder / "installed"
    with local_path(base / "dist" / PACKAGE).open("rb") as stream:
        digest = hashlib.file_digest(stream, "sha256").hexdigest()
        if (evidence["version"] != "5.0.0" or evidence["clean_install"] is not True or
                digest != evidence["sha256"] or digest !=
                "439395b7e4af0f1587226e8cc49ee9a11136b4539ae25850a62b8a0a11a2cf2a"):
            raise ValueError("El paquete no coincide con la candidata verificada.")
        folder.mkdir(mode=0o700, parents=True)
        env = isolated_env()
        env.update(OMP_NUM_THREADS="1", OPENBLAS_NUM_THREADS="1", SDL_AUDIODRIVER="dummy")
        with tempfile.TemporaryDirectory(dir=folder) as temp:
            with ZipFile(stream) as archive:
                archive.extractall(temp)
            flags = subprocess.CREATE_NO_WINDOW | subprocess.BELOW_NORMAL_PRIORITY_CLASS
            subprocess.run([sys.executable, "-I", "-B", "-X", "utf8", "tools/liseth_setup.py", "--silent",
                            "--destination", target], check=True, env=env, cwd=temp, timeout=600,
                           creationflags=flags)
        subprocess.run([target / ".venv/Scripts/python.exe", "-I", "-B", "tools/liseth_admin.py",
                        "configure", "offline"], cwd=target, check=True, env=env, creationflags=flags,
                       timeout=60, stdout=subprocess.DEVNULL)
    (folder / "source.sha256").write_text(digest, encoding="ascii")
    shutil.copyfile(ROOT / "tools/soak_installed.py", folder / "soak_installed.py")
    return folder, env


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seconds", type=int, default=86400)
    parser.add_argument("--label", default=datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S"))
    args = parser.parse_args()
    if sys.platform != "win32" or not 10 <= args.seconds <= 86400:
        parser.error("Se requiere Windows y una duración de 10 a 86400 segundos.")
    folder, env = setup(ROOT, args.label)
    return subprocess.run([folder / "installed/.venv/Scripts/python.exe", "-I", "-B", "-X", "utf8",
                           "soak_installed.py", str(args.seconds)], env=env, cwd=folder,
                          creationflags=subprocess.BELOW_NORMAL_PRIORITY_CLASS | subprocess.CREATE_NO_WINDOW).returncode


if __name__ == "__main__":
    raise SystemExit(main())
