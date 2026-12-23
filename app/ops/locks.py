"""Nonblocking locks shared by the managed launcher and local maintenance."""
from __future__ import annotations

from contextlib import contextmanager
import os
from pathlib import Path
import stat


def reject_link(path: Path) -> None:
    try:
        info = path.lstat()
    except FileNotFoundError:
        return
    if (stat.S_ISLNK(info.st_mode)
            or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
            or (stat.S_ISREG(info.st_mode) and info.st_nlink > 1)):
        raise ValueError("Ruta enlazada o redirigida. Usa una carpeta local privada.")


def local_path(path: Path) -> Path:
    """Reject UNC, device paths and redirected parents before opening any files."""
    path = Path(os.path.abspath(path))
    if path.drive.startswith("\\\\") or any(os.path.isreserved(p) for p in path.parts[1:]):
        raise ValueError("Usa una ruta local sin nombres reservados.")
    for part in (*reversed(path.parents), path):
        reject_link(part)
    return path


@contextmanager
def _exclusive(root: Path, name: str):
    import msvcrt

    root = local_path(root)
    if not root.is_dir():
        raise FileNotFoundError("Falta la carpeta de instalación.")
    lock = local_path(root / "data" / "ops" / name)
    lock.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    # A Windows byte-range lock can extend past EOF. Never unlink a live lock.
    with lock.open("a+b") as stream:
        stream.seek(0)
        try:
            msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
        except OSError:
            raise RuntimeError("Hay otra instancia u operación de Liseth en curso.") from None
        try:
            yield
        finally:
            stream.seek(0)
            msvcrt.locking(stream.fileno(), msvcrt.LK_UNLCK, 1)


def instance_lock(root: Path):
    """Hold from before importing application services through shutdown."""
    return _exclusive(root, "instance.lock")


def operation_lock(root: Path):
    """Serialize snapshots and schema work, including under an instance lock."""
    return _exclusive(root, "data.lock")
