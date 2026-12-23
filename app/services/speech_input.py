"""Transcribe in memory using an installed Vosk model or explicit Google consent."""
import io
import json
import os
import wave
from functools import lru_cache
from pathlib import Path


GOOGLE_SPEECH_ENDPOINT = "https://www.google.com/speech-api/v2/recognize"


@lru_cache(maxsize=1)
def _vosk_model(path: str):
    from vosk import Model
    return Model(path)


def _resample(pcm: bytes, source_rate: int, target_rate: int) -> bytes:
    if source_rate <= 0 or target_rate <= 0 or len(pcm) % 2:
        raise ValueError("PCM de 16 bits inválido.")
    if source_rate == target_rate:
        return pcm
    import audioop
    return audioop.ratecv(pcm, 2, 1, source_rate, target_rate, None)[0]


def playback_pcm16(data: bytes, rate: int) -> bytes:
    """Decode the mixer's WAV reference without loading any remote STT provider."""
    with wave.open(io.BytesIO(data), "rb") as source:
        channels, width = source.getnchannels(), source.getsampwidth()
        if channels not in (1, 2) or width not in (1, 2, 3, 4):
            raise ValueError("Formato de referencia de audio incompatible.")
        pcm = source.readframes(source.getnframes())
        source_rate = source.getframerate()
    if channels != 1 or width != 2:
        import audioop
        if width == 1:  # WAV stores 8-bit samples as unsigned.
            pcm = audioop.bias(pcm, 1, -128)
        if channels == 2:
            pcm = audioop.tomono(pcm, width, 0.5, 0.5)
        if width != 2:
            pcm = audioop.lin2lin(pcm, width, 2)
    return _resample(pcm, source_rate, rate)


def transcribe(audio, allow_remote: bool = False, *, sample_rate: int = 16000) -> str:
    """Accept mono PCM16 bytes or an existing SpeechRecognition AudioData object."""
    from app.ops.runtime import ACTIVE
    if ACTIVE:
        if ACTIVE["voice"] == "off":
            return ""
        allow_remote = allow_remote and ACTIVE["voice"] == "online"
    if isinstance(audio, bytes):
        if not audio:
            return ""
        if len(audio) % 2 or sample_rate <= 0:
            raise ValueError("PCM de 16 bits inválido.")
    model_dir = os.environ.get("LISETH_VOSK_MODEL", "").strip()
    if not model_dir:
        installed = Path(__file__).resolve().parents[2] / "data/models/vosk-model-small-es-0.42"
        if installed.is_dir():
            model_dir = str(installed)
    if model_dir and not Path(model_dir).is_dir():
        if not allow_remote:
            raise RuntimeError("No se encuentra el modelo local LISETH_VOSK_MODEL.")
        model_dir = ""
    if model_dir:
        try:
            from vosk import KaldiRecognizer
        except ModuleNotFoundError as exc:
            if exc.name != "vosk":
                raise
            if not allow_remote:
                raise RuntimeError("Vosk no está instalado. No se ha enviado audio.") from exc
            model_dir = ""
    if model_dir:
        recognizer = KaldiRecognizer(_vosk_model(model_dir), 16000)
        pcm = (_resample(audio, sample_rate, 16000) if isinstance(audio, bytes)
               else audio.get_raw_data(convert_rate=16000, convert_width=2))
        segments = []
        for start in range(0, len(pcm), 8000):
            if recognizer.AcceptWaveform(pcm[start:start + 8000]):
                segments.append(json.loads(recognizer.Result()).get("text", ""))
        segments.append(json.loads(recognizer.FinalResult()).get("text", ""))
        return " ".join(part.strip() for part in segments if part.strip())
    if not allow_remote:
        raise PermissionError("Configure Vosk local o autorice Google para esta grabación.")
    import speech_recognition as sr
    if isinstance(audio, bytes):
        audio = sr.AudioData(audio, sample_rate, 2)
    engine = sr.Recognizer()
    engine.operation_timeout = 8
    try:
        return engine.recognize_google(audio, language=os.getenv("LISETH_LOCALE", "es-CO"), endpoint=GOOGLE_SPEECH_ENDPOINT).strip()
    except sr.UnknownValueError:
        return ""
    except (sr.RequestError, OSError, json.JSONDecodeError) as exc:
        raise RuntimeError("No se pudo completar la transcripción de Google.") from exc
