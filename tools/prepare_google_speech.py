"""Build a local SpeechRecognition wheel with AIFF imports deferred until use."""
import argparse
import base64
import csv
import hashlib
import io
from pathlib import Path
import subprocess
import sys
import tempfile
import urllib.request
from zipfile import ZIP_DEFLATED, ZipFile


UPSTREAM = "3.18.0"
VERSION = UPSTREAM + "+liseth.1"
URL = ("https://files.pythonhosted.org/packages/f4/c8/656a14d94bfbe4825aa2116fcad60d111baafb9d43ba9cf94cd3419cf73e/"
       "speechrecognition-3.18.0-py3-none-any.whl")
SHA256 = "cc8cf4312c510888199e06f1f354b462404c08cac5c7b5a92f904e60c6e1499a"
DIST = f"speechrecognition-{VERSION}.dist-info"


def adjust(path, data):
    if path in ("speech_recognition/__init__.py", "speech_recognition/audio.py"):
        data = data.replace(b"import aifc\n", b"", 1)
        anchor = (b"        except (wave.Error, EOFError):\n" if path.endswith("__init__.py")
                  else b"        with io.BytesIO() as aiff_file:\n")
        if data.count(anchor) != 1:
            raise ValueError(f"No se reconoce la rama AIFF de {path}")
        data = data.replace(anchor, anchor + b"            import aifc\n")
        compile(data, path, "exec")
    elif path == "speech_recognition/version.txt":
        data = (VERSION + "\n").encode()
    elif path == f"{DIST}/METADATA":
        data = data.replace(f"Version: {UPSTREAM}\n".encode(), f"Version: {VERSION}\n".encode(), 1)
    return data


def build(source, folder):
    if hashlib.sha256(source).hexdigest() != SHA256:
        raise ValueError("La huella del paquete no coincide con la versión verificada de PyPI.")
    wheel = folder / f"speechrecognition-{VERSION}-py3-none-any.whl"
    records = io.StringIO()
    rows = csv.writer(records, lineterminator="\n")
    with ZipFile(io.BytesIO(source)) as original, ZipFile(wheel, "x", ZIP_DEFLATED) as out:
        for item in original.infolist():
            path = item.filename.replace(f"speechrecognition-{UPSTREAM}.dist-info/", DIST + "/")
            if path == f"{DIST}/RECORD":
                continue
            data = adjust(path, original.read(item))
            # Preserve upstream licenses, file permissions and bundled FLAC binaries.
            item.filename = path
            out.writestr(item, data)
            digest = base64.urlsafe_b64encode(hashlib.sha256(data).digest()).decode().rstrip("=")
            rows.writerow((path, "sha256=" + digest, len(data)))
        rows.writerow((f"{DIST}/RECORD", "", ""))
        out.writestr(f"{DIST}/RECORD", records.getvalue())
    return wheel


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, help="Archivo original de PyPI para preparación sin red.")
    parser.add_argument("--output-dir", type=Path, help="Solo generar el paquete, sin instalarlo.")
    args = parser.parse_args()
    if not args.output_dir and sys.prefix == sys.base_prefix:
        parser.error("Utiliza el entorno virtual de Liseth o indica --output-dir.")
    if args.source:
        source = args.source.read_bytes()
    else:
        with urllib.request.urlopen(URL, timeout=45) as response:
            source = response.read(40_000_000)
    if args.output_dir:
        args.output_dir.mkdir(parents=True, exist_ok=True)
        print(build(source, args.output_dir))
        return
    with tempfile.TemporaryDirectory(prefix="liseth-speech-") as folder:
        wheel = build(source, Path(folder))
        subprocess.run([sys.executable, "-m", "pip", "install", "--no-index", "--no-deps", str(wheel)], check=True)


if __name__ == "__main__":
    main()
