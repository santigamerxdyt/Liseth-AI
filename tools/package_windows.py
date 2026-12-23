"""Assemble a private, offline Windows build from a closed inventory and a checked wheelhouse."""
import argparse
import ast
import hashlib
from pathlib import Path
import re
import sys
from tempfile import TemporaryDirectory
from zipfile import ZipFile, ZipInfo, ZIP_DEFLATED

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from app.ops import release
from tools.liseth_setup import validate_wheels


def neutral(name, raw):
    if name.endswith((".ico", ".png", ".jpg", "three.min.js")):
        return raw
    source = raw.decode("utf-8-sig")
    if name.endswith((".py", ".js", ".html", ".json", ".md")):
        source = re.sub(r'Path\(r"C:\\Users\\[^"]+\\screenshots"\)',
                        'Path("archivos_creados/screenshots")', source)
        source = re.sub(r'r"C:\\Users\\[^"]+\\vercel.cmd",', '', source)
        for pattern, value in (
            (r"[\w.+-]+@(?:gmail\.com|unal\.edu\.co|liseth\.ai)\b", "usuario@example.invalid"),
            (r"\b1:\d{10,}:web:[a-f0-9]{12,}\b", ""),
            (r"\b353\d{9}\b", ""),
            (r"liseth-saas-ai(?:\.[\w.-]+)?", ""),
            (r"(?:\+?57[ .-]?)?312[ .-]?\d{3}[ .-]?\d{4}\b", ""),
            (r"@?nequisan\d+", ""),
            (r"settings\.JARVIS_ACCESS_PIN or [\x22\x27]SantiagoCreator\d+[\x22\x27]",
             "settings.JARVIS_ACCESS_PIN or secrets.token_urlsafe(32)"),
            (r"santiago(?:[ \t]+hu[eé]rfano(?:[ \t]+l[oó]pez)?)?", "Usuario"),
            (r"hu[eé]rfano(?:[ \t]+l[oó]pez)?", "Usuario"),
            (r"Todos los sistemas en línea\.", "Consulta los servicios en el panel de Liseth."),
            (r"Proyecto Firebase vinculado", "Proyecto Firebase sin configurar"),
        ):
            source = re.sub(pattern, value, source, flags=re.I)
        if name.endswith(".html"):
            source = re.sub(r'<script src="https://www\.gstatic\.com/firebasejs/[^"]+"></script>', "", source)
    if not source and name.endswith(".css"):
        source = "/* Estilos integrados en index.html */\n"
    if name.endswith(".py"):
        ast.parse(source, filename=name)
    return source.encode()


def stage(root, destination):
    for name in sorted(release.FILES):
        target = destination / name
        target.parent.mkdir(parents=True, exist_ok=True)
        data = (release.DEFAULT_SOUL if name == "SOUL.md" else
                neutral(name, release.read_limited(release.regular(root, name), release.MAX_FILE)))
        target.write_bytes(data)


def package(output, wheelhouse):
    with TemporaryDirectory(prefix="liseth-build-") as folder:
        build = Path(folder)
        source = build / "src"
        stage(ROOT, source)
        code = build / "liseth-5.0.0-beta.zip"
        result = release.build_installer(source, code)
        from shutil import copyfile
        (source / "wheels").mkdir()
        for wheel in sorted(wheelhouse.glob("*.whl")):
            copyfile(wheel, source / "wheels" / wheel.name)
        wheels = validate_wheels(source)
        with ZipFile(output, "x") as outer, ZipFile(code) as inner:
            for name in inner.namelist():
                outer.writestr(ZipInfo(name), inner.read(name), compress_type=ZIP_DEFLATED)
            for wheel in sorted(wheels.iterdir()):
                outer.writestr(ZipInfo("wheels/" + wheel.name), wheel.read_bytes())
        with ZipFile(output) as archive:
            if archive.testzip() is not None:
                raise ValueError("Fallo de integridad en el instalador.")
        with output.open("rb") as stream:
            return {"code": result, "sha256": hashlib.file_digest(stream, "sha256").hexdigest(),
                    "bytes": output.stat().st_size, "wheels": len(list(wheels.iterdir()))}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--wheelhouse", type=Path, default=ROOT / "dist/wheels")
    args = parser.parse_args()
    print(package(args.output, args.wheelhouse))
