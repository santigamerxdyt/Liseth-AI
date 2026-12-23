"""Install the extracted Windows candidate, using only stdlib before creating its venv."""
import argparse
import ctypes
import hashlib
import json
import os
from pathlib import Path
import platform
import shutil
import subprocess
import sys
import sysconfig
import venv

SOURCE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SOURCE))
from app.ops.locks import local_path
from app.ops.release import verify_installation


def physical_memory_kib():
    class Memory(ctypes.Structure):
        _fields_ = [("length", ctypes.c_uint32), ("load", ctypes.c_uint32),
                    ("physical", ctypes.c_uint64), ("rest", ctypes.c_uint64 * 6)]

    info = Memory()
    info.length = ctypes.sizeof(info)
    if not ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(info)):
        raise RuntimeError("Windows no informó la memoria disponible.")
    return info.physical // 1024


def preflight(destination, *, space=shutil.disk_usage):
    if sys.platform != "win32" or sys.getwindowsversion().build < 22000 or sysconfig.get_platform() != "win-amd64":
        raise RuntimeError("Se requiere Windows 11 x64.")
    if sys.version_info[:2] != (3, 14) or sys.maxsize < 2**32:
        raise RuntimeError("Selecciona Python 3.14 de 64 bits.")
    if destination.exists():
        raise FileExistsError("La carpeta ya existe. Elige otra o abre el panel de la instalación actual.")
    if destination.is_relative_to(SOURCE):
        raise ValueError("Instala Liseth en una carpeta separada del distribuidor.")
    parent = next(p for p in destination.parents if p.is_dir())
    free = space(parent).free
    ram = physical_memory_kib()
    if free < 2 * 1024**3 or ram < 2 * 1024**2:
        raise RuntimeError("Se requieren al menos 2 GiB de RAM y 2 GiB libres para instalar.")
    return {"os": platform.release(), "python": platform.python_version(), "cpu": os.cpu_count(),
            "ram_mib": ram // 1024, "free_mib": free // 1024**2}


def validate_wheels(source):
    lock = (source / "requirements-windows.lock").read_text("utf-8")
    required = {line.split("--hash=sha256:")[1].strip() for line in lock.splitlines() if "--hash=sha256:" in line}
    folder = local_path(source / "wheels")
    found = set()
    for path in folder.glob("*.whl"):
        with local_path(path).open("rb") as stream:
            found.add(hashlib.file_digest(stream, "sha256").hexdigest())
    if not required or required != found:
        raise ValueError("Faltan dependencias o alguna rueda difiere del inventario. Vuelve a obtener el paquete completo.")
    return folder


def isolated_env():
    keep = {"SYSTEMROOT", "WINDIR", "PATH", "PATHEXT", "APPDATA", "LOCALAPPDATA", "USERPROFILE",
            "TEMP", "TMP", "COMSPEC", "PROGRAMFILES", "PROGRAMFILES(X86)", "PROGRAMW6432",
            "PROCESSOR_ARCHITECTURE", "NUMBER_OF_PROCESSORS"}
    return {k: v for k, v in os.environ.items() if k.upper() in keep}


def install(source, destination, *, origin=None, backup_id=None):
    destination = local_path(destination)
    system = preflight(destination)
    index = verify_installation(source)
    wheels = validate_wheels(source)
    destination.mkdir(mode=0o700, parents=True)
    marker = destination / ".installing"
    marker.write_text("preparing", encoding="ascii")
    for name in [*index["files"], "liseth-install.json"]:
        output = local_path(destination / name)
        output.parent.mkdir(parents=True, exist_ok=True)
        with (source / name).open("rb") as src, output.open("xb") as target:
            shutil.copyfileobj(src, target)
    verify_installation(destination)
    print("Preparando el entorno privado de Python…", flush=True)
    venv.EnvBuilder(with_pip=True, symlinks=False, system_site_packages=False).create(destination / ".venv")
    python = str(destination / ".venv/Scripts/python.exe")
    env = isolated_env()

    def run(*command, timeout=420):
        result = subprocess.run([python, "-I", "-B", *command], cwd=destination, env=env,
                                timeout=timeout, stdin=subprocess.DEVNULL, capture_output=True,
                                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        if result.returncode:
            stage = marker.read_text("ascii")
            raise RuntimeError(f"Fallo en {stage} (código {result.returncode}). La instalación queda inactiva.")
    print("Instalando y comprobando dependencias locales…", flush=True)
    marker.write_text("dependencias", encoding="ascii")
    run("-m", "pip", "--isolated", "install", "--disable-pip-version-check", "--no-cache-dir", "--no-input",
        "--no-index", "--no-compile", "--require-hashes", "--only-binary=:all:", "--find-links", str(wheels),
        "-r", "requirements-windows.lock")
    run("-m", "pip", "--isolated", "check")
    if origin is not None:
        marker.write_text("restauracion de la copia", encoding="ascii")
        run("tools/liseth_admin.py", "import-copy", str(local_path(origin)), backup_id)
    marker.write_text("inicio y almacenamiento", encoding="ascii")
    run("tools/liseth_admin.py", "initialize", timeout=120)
    marker.unlink()
    return {"installed": True, "version": index["version"], "system": system, "path": str(destination)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--destination", type=Path)
    parser.add_argument("--check", action="store_true")
    parser.add_argument("--silent", action="store_true")
    parser.add_argument("--from-installation", type=Path)
    parser.add_argument("--backup-id")
    args = parser.parse_args()
    if bool(args.from_installation) != bool(args.backup_id):
        parser.error("Usa --from-installation junto con --backup-id.")
    path = args.destination or Path(os.environ["LOCALAPPDATA"]) / "Liseth"
    if args.check:
        print(json.dumps(preflight(local_path(path))))
        return
    if not args.silent:
        import tkinter as tk
        from tkinter import messagebox, filedialog
        root = tk.Tk()
        root.withdraw()
        system = preflight(local_path(path)) if not path.exists() else None
        if not system:
            parent = filedialog.askdirectory(title="Ya existe Liseth. Elige otra carpeta para instalar una copia")
            if not parent:
                return
            path = Path(parent) / "Liseth"
            system = preflight(local_path(path))
        if not messagebox.askokcancel("Instalar Liseth 5 · Beta",
                f"Windows {system['os']} · {system['ram_mib']} MiB de memoria\n\n"
                f"Se instalará para esta cuenta en\n{path}\n\nSin descargas ni permisos de administrador."):
            return
    report = install(SOURCE, path, origin=args.from_installation, backup_id=args.backup_id)
    print(json.dumps(report, ensure_ascii=False))
    if not args.silent:
        subprocess.Popen([str(path / ".venv/Scripts/pythonw.exe"), "-I", "-B", "tools/liseth_admin.py", "wizard"],
                         cwd=path, env=isolated_env(), creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        print(f"Instalación incompleta · {type(exc).__name__} · {exc}")
        sys.exit(1)
