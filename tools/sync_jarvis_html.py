"""Generate compatibility files from the same page used by FastAPI and Node."""
import argparse
import os
from pathlib import Path
import tempfile

ROOT = Path(__file__).resolve().parents[1]


def sync(check=False):
    content = (ROOT / "index.html").read_bytes()
    if b'id="chat-messages"' not in content or b"</html>" not in content:
        raise ValueError("La fuente de la interfaz parece incompleta.")
    copies = (ROOT / "jarvis.html", ROOT / "app/static/index.html")
    for target in copies:
        if target.is_file() and target.read_bytes() == content:
            continue
        if check:
            raise SystemExit(f"Copia desactualizada en {target.name}")
        with tempfile.NamedTemporaryFile(dir=target.parent, delete=False) as stream:
            stream.write(content)
        try:
            os.replace(stream.name, target)
        finally:
            Path(stream.name).unlink(missing_ok=True)
    print("Interfaz sincronizada con index.html")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    sync(parser.parse_args().check)
