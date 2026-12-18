"""Install a pinned Spanish-capable chat model and Windows CPU runtime in data/."""
import hashlib
import platform
import shutil
import tempfile
import urllib.request
import zipfile
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1] / "data" / "local-chat"
RUNTIME = "https://github.com/ggml-org/llama.cpp/releases/download/b13171/llama-b13171-bin-win-cpu-x64.zip"
MODEL = "https://huggingface.co/Qwen/Qwen2.5-0.5B-Instruct-GGUF/resolve/main/qwen2.5-0.5b-instruct-q4_k_m.gguf"


def download(url, target, sha256):
    with urllib.request.urlopen(url, timeout=90) as source, target.open("xb") as dest:
        shutil.copyfileobj(source, dest, 1024 * 1024)
    with target.open("rb") as stream:
        digest = hashlib.sha256()
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
        if digest.hexdigest() != sha256:
            raise ValueError(f"SHA-256 incorrecto en {target.name}.")


def main():
    if platform.system() != "Windows" or platform.machine().upper() not in {"AMD64", "X86_64"}:
        raise SystemExit("Esta distribución de CPU requiere Windows x64.")
    if (ROOT / "model.gguf").is_file() and (ROOT / "llama-server.exe").is_file():
        print("Motor y modelo ya instalados en data/local-chat.")
        return
    ROOT.parent.mkdir(exist_ok=True)
    if ROOT.exists():
        raise SystemExit("El destino ya existe y está incompleto. Revíselo antes de reinstalar.")
    with tempfile.TemporaryDirectory(dir=ROOT.parent, prefix=".chat-") as temp:
        stage = Path(temp)
        bundle = stage / "runtime.zip"
        download(RUNTIME, bundle, "5d91f747a77f5418ba825ec7f6b7a51c31fdbada720a51ad6ba3c3982525fbef")
        dest = stage / "install"
        dest.mkdir()
        with zipfile.ZipFile(bundle) as archive:
            for item in archive.infolist():
                name = Path(item.filename).name
                if name.lower() == "llama-server.exe" or name.lower().endswith((".dll", ".txt")):
                    with archive.open(item) as source, (dest / name).open("xb") as out:
                        shutil.copyfileobj(source, out)
        if not (dest / "llama-server.exe").is_file():
            raise ValueError("El paquete no contiene el servidor esperado.")
        download(MODEL, dest / "model.gguf", "74a4da8c9fdbcd15bd1f6d01d621410d31c6fc00986f5eb687824e7b93d7a9db")
        dest.rename(ROOT)
    print("Motor y modelo verificados e instalados en data/local-chat.")


if __name__ == "__main__":
    main()
