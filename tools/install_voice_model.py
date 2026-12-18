"""Install the official small Spanish Vosk model for offline recognition."""
import argparse
import hashlib
import shutil
import tempfile
import urllib.request
import zipfile
from pathlib import Path, PurePosixPath


NAME = "vosk-model-small-es-0.42"
URL = f"https://alphacephei.com/vosk/models/{NAME}.zip"
# Published by Alpha Cephei in /vosk/models/model-list.json.
EXPECTED_SIZE = 39817833
EXPECTED_MD5 = "2d5c94f9859a84881a0ef744738ebd31"


def install(archive=None):
    models = Path(__file__).resolve().parents[1] / "data" / "models"
    models.mkdir(exist_ok=True, parents=True)
    target = models / NAME
    if (target / "am/final.mdl").is_file():
        return target
    with tempfile.TemporaryDirectory(dir=models) as work:
        stage = Path(work)
        if archive is None:
            archive = stage / "model.zip"
            with urllib.request.urlopen(URL, timeout=45) as source, archive.open("xb") as dest:
                while chunk := source.read(65536):
                    if dest.tell() + len(chunk) > EXPECTED_SIZE:
                        raise ValueError("El archivo supera el tamaño publicado.")
                    dest.write(chunk)
        digest = hashlib.md5(usedforsecurity=False)
        with archive.open("rb") as source:
            for chunk in iter(lambda: source.read(65536), b""):
                digest.update(chunk)
        if archive.stat().st_size != EXPECTED_SIZE or digest.hexdigest() != EXPECTED_MD5:
            raise ValueError("El archivo difiere del modelo publicado por Alpha Cephei.")
        with zipfile.ZipFile(archive) as bundle:
            for entry in bundle.infolist():
                parts = PurePosixPath(entry.filename).parts
                if not parts or parts[0] != NAME or ".." in parts or "\\" in entry.filename:
                    raise ValueError("Ruta inesperada en el modelo.")
                if entry.is_dir():
                    continue
                dest = stage.joinpath(*parts)
                dest.parent.mkdir(parents=True, exist_ok=True)
                with bundle.open(entry) as source, dest.open("xb") as output:
                    shutil.copyfileobj(source, output)
        (stage / NAME).rename(target)
    return target


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive", type=Path, help="Utilizar una descarga local verificada.")
    print(install(parser.parse_args().archive))
