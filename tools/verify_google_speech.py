"""Opt-in Google STT check. The only input is a fixed Windows synthetic voice."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile


ROOT = Path(__file__).resolve().parents[1]
PHRASE = "Naranja, planeta y ventana."


def verify_child():
    import importlib.util
    import io
    import time
    import wave

    if importlib.util.find_spec("vosk") is not None:
        raise RuntimeError("Se requiere un entorno de prueba sin Vosk.")
    sys.path.insert(0, str(Path.cwd()))
    from app.services.speech_input import transcribe

    with wave.open(io.BytesIO(sys.stdin.buffer.read()), "rb") as source:
        rate = source.getframerate()
        if source.getnchannels() != 1 or source.getsampwidth() != 2 or source.getnframes() > 10 * rate:
            raise ValueError("Se esperaba una frase corta en PCM16 mono.")
        pcm = source.readframes(source.getnframes())
    try:
        transcribe(pcm, sample_rate=rate)
    except PermissionError:
        pass
    else:
        raise RuntimeError("Falló el control de consentimiento.")
    if "speech_recognition" in sys.modules:
        raise RuntimeError("Se cargó el proveedor antes del consentimiento.")
    start = time.monotonic()
    try:
        result = transcribe(pcm, allow_remote=True, sample_rate=rate)
    except Exception as exc:
        raise RuntimeError(f"No se pudo realizar la prueba de Google ({type(exc).__name__}).") from None
    import speech_recognition as sr
    ok = result.casefold().replace(",", "").strip(". ") == "naranja planeta y ventana"
    report = dict(provider="Google Speech", language="es-CO", source="Windows SAPI",
                  sampleRate=rate, durationSeconds=round(len(pcm) / (2 * rate), 2),
                  seconds=round(time.monotonic() - start, 3), speechRecognition=sr.__version__,
                  transcript=result, consentChecked=True, voskInstalled=False,
                  aifcLoaded="aifc" in sys.modules, matched=ok)
    print(json.dumps(report, ensure_ascii=True))
    return int(not ok or report["aifcLoaded"])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--online", action="store_true", required=True,
                        help="Enviar a Google únicamente la frase sintética naranja, planeta y ventana.")
    parser.add_argument("--python-no-vosk", type=Path, required=True)
    args = parser.parse_args()
    sys.path.insert(0, str(ROOT))
    from app.services.local_speech import synthesize_windows

    wav = synthesize_windows(PHRASE)
    env = {k: v for k, v in os.environ.items() if k.upper() in {
        "SYSTEMROOT", "WINDIR", "PATH", "TEMP", "TMP", "COMSPEC", "PATHEXT"
    }}
    with tempfile.TemporaryDirectory(prefix="liseth-google-test-") as tmp:
        folder = Path(tmp)
        # Only the speech adapter is copied. There are no local models, settings or recordings.
        target = folder / "app/services/speech_input.py"
        target.parent.mkdir(parents=True)
        target.write_bytes((ROOT / "app/services/speech_input.py").read_bytes())
        code = "import runpy,sys; sys.exit(runpy.run_path(sys.argv[1])['verify_child']())"
        cmd = [str(args.python_no_vosk.resolve(strict=True)), "-I", "-X", "utf8", "-W", "error",
               "-c", code, str(Path(__file__).resolve())]
        return subprocess.run(cmd, input=wav, env=env, cwd=folder, timeout=35).returncode


if __name__ == "__main__":
    sys.exit(main())
