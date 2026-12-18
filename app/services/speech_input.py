"""Transcribe in memory using an installed Vosk model or explicit Google consent."""
import json
import os
from functools import lru_cache
from pathlib import Path


@lru_cache(maxsize=1)
def _vosk_model(path: str):
    from vosk import Model
    return Model(path)


def transcribe(audio, allow_remote: bool = False) -> str:
    model_dir = os.environ.get("LISETH_VOSK_MODEL", "").strip()
    if not model_dir:
        installed = Path(__file__).resolve().parents[2] / "data/models/vosk-model-small-es-0.42"
        if installed.is_dir():
            model_dir = str(installed)
    if model_dir:
        if not Path(model_dir).is_dir():
            raise RuntimeError("No se encuentra el modelo local LISETH_VOSK_MODEL.")
        from vosk import KaldiRecognizer
        recognizer = KaldiRecognizer(_vosk_model(model_dir), 16000)
        pcm = audio.get_raw_data(convert_rate=16000, convert_width=2)
        segments = []
        for start in range(0, len(pcm), 8000):
            if recognizer.AcceptWaveform(pcm[start:start + 8000]):
                segments.append(json.loads(recognizer.Result()).get("text", ""))
        segments.append(json.loads(recognizer.FinalResult()).get("text", ""))
        return " ".join(part.strip() for part in segments if part.strip())
    if not allow_remote:
        raise PermissionError("Configure Vosk local o autorice Google para esta grabación.")
    import speech_recognition as sr
    engine = sr.Recognizer()
    engine.operation_timeout = 8
    try:
        return engine.recognize_google(audio, language="es-CO").strip()
    except sr.UnknownValueError:
        return ""
