"""Spanish & desktop speech synthesis using licensed voices installed locally on Windows."""
from __future__ import annotations

import io
import logging
import re
import shutil
import subprocess
import tempfile
import wave
from pathlib import Path
from typing import Any, Dict, List

logger = logging.getLogger("jarvis.local_speech")

SAPI_TOKENS_KEY = r"SOFTWARE\Microsoft\Speech\Voices\Tokens"


def list_local_voices() -> List[Dict[str, Any]]:
    """Lists locally installed Windows Win32 SAPI5 desktop voices with verified local-use terms."""
    try:
        import winreg
    except ImportError:
        return []

    voices: List[Dict[str, Any]] = []
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, SAPI_TOKENS_KEY) as tokens:
            for idx in range(winreg.QueryInfoKey(tokens)[0]):
                token_id = winreg.EnumKey(tokens, idx)
                try:
                    with winreg.OpenKey(tokens, token_id) as tok_key:
                        display_name = winreg.QueryValueEx(tok_key, "")[0]
                    with winreg.OpenKey(tokens, token_id + r"\Attributes") as attrs:
                        lang = winreg.QueryValueEx(attrs, "Language")[0].split(";")[0]
                        gender = winreg.QueryValueEx(attrs, "Gender")[0]
                    lang_int = int(lang, 16)
                    voices.append({
                        "id": token_id,
                        "name": display_name,
                        "language_hex": lang,
                        "is_spanish": (lang_int & 0x3FF) == 0x0A,
                        "gender": gender,
                        "provider": "windows",
                        "offline": True,
                        "license_notes": "Incluida con la licencia local de Windows SAPI5 para uso en el dispositivo sin suscripción adicional.",
                    })
                except (OSError, ValueError):
                    continue
    except OSError:
        return []

    voices.sort(key=lambda item: (not item["is_spanish"], item["gender"].lower() != "female", item["name"]))
    return voices


def _apply_safe_pitch_ffmpeg(wav_bytes: bytes, pitch_hz: int) -> bytes:
    """
    Applies smooth formant-light pitch shift in a subprocess via ffmpeg when pitch != 0Hz,
    avoiding Windows SAPI XML `<pitch>` COM exception `0xe0000002`.
    """
    ffmpeg_bin = shutil.which("ffmpeg")
    if not ffmpeg_bin or pitch_hz == 0:
        return wav_bytes

    with io.BytesIO(wav_bytes) as bio:
        with wave.open(bio, "rb") as w:
            sample_rate = w.getframerate() or 22050

    # Subtle gentle range suitable for sweet natural speech (capped +/- 18%)
    semitone_ratio = max(0.88, min(1.18, 1.0 + (pitch_hz / 120.0)))
    tempo_comp = 1.0 / semitone_ratio
    filt = f"asetrate={int(sample_rate * semitone_ratio)},atempo={tempo_comp:.4f},aresample={sample_rate}"

    with tempfile.TemporaryDirectory() as td:
        src = Path(td) / "in.wav"
        dst = Path(td) / "out.wav"
        src.write_bytes(wav_bytes)
        proc = subprocess.run(
            [ffmpeg_bin, "-y", "-loglevel", "error", "-i", str(src), "-af", filt, str(dst)],
            capture_output=True,
            timeout=10,
        )
        if proc.returncode == 0 and dst.exists() and dst.stat().st_size > 44:
            return dst.read_bytes()
    return wav_bytes


def synthesize_windows(
    text: str,
    rate: str = "+0%",
    pitch: str = "+0Hz",
    volume: int = 100,
) -> bytes:
    """
    Synthesizes Spanish speech offline using Windows SAPI5 (preferring female voices).
    Speaks plain text with SVSFDefault (0) rather than SVSFIsXML `<pitch>` so Windows
    desktop tokens do not raise internal Win32 C++ SEH `0xe0000002` exceptions under faulthandler.
    """
    import pythoncom
    import win32com.client
    import winreg

    candidates = []
    with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, SAPI_TOKENS_KEY) as tokens:
        for n in range(winreg.QueryInfoKey(tokens)[0]):
            name = winreg.EnumKey(tokens, n)
            try:
                with winreg.OpenKey(tokens, name + r"\Attributes") as attrs:
                    language = winreg.QueryValueEx(attrs, "Language")[0].split(";")[0]
                    gender = winreg.QueryValueEx(attrs, "Gender")[0]
                if int(language, 16) & 0x3FF == 0x0A:
                    candidates.append((gender.lower() != "female", name))
            except (OSError, ValueError):
                continue

    if not candidates:
        raise RuntimeError("Instale una voz española de escritorio en Windows.")
    if not re.fullmatch(r"[+-]?\d{1,3}%", rate) or not re.fullmatch(r"[+-]?\d{1,3}Hz", pitch):
        raise ValueError("Velocidad o tono inválido.")

    clean_text = " ".join((text or "").replace("\r", " ").replace("\n", " ").split())
    if not clean_text:
        raise ValueError("El texto a sintetizar está vacío.")

    clamped_volume = max(0, min(100, int(volume)))
    pitch_hz = int(pitch[:-2])

    pythoncom.CoInitialize()
    try:
        dispatch = win32com.client.Dispatch
        token = dispatch("SAPI.SpObjectToken")
        token.SetId("HKEY_LOCAL_MACHINE\\" + SAPI_TOKENS_KEY + "\\" + min(candidates)[1])
        voice = dispatch("SAPI.SpVoice")
        voice.Voice = token
        voice.Rate = max(-10, min(10, round(int(rate[:-1]) / 10)))
        voice.Volume = clamped_volume
        stream = dispatch("SAPI.SpMemoryStream")
        voice.AudioOutputStream = stream
        # Use plain SVSFDefault (0) to eliminate Win32 SAPI XML parser exception 0xe0000002
        voice.Speak(clean_text, 0)
        fmt = stream.Format.GetWaveFormatEx()
        pcm = bytes(stream.GetData())
        if not pcm:
            raise RuntimeError("Windows no generó muestras de audio.")
        out = io.BytesIO()
        with wave.open(out, "wb") as wav:
            wav.setparams((fmt.Channels, fmt.BitsPerSample // 8, fmt.SamplesPerSec, 0, "NONE", ""))
            wav.writeframes(pcm)
        wav_bytes = out.getvalue()
    finally:
        pythoncom.CoUninitialize()

    if pitch_hz != 0:
        try:
            return _apply_safe_pitch_ffmpeg(wav_bytes, pitch_hz)
        except Exception as exc:
            logger.debug(f"[local_speech] Ajuste de tono opcional omitido: {exc}")
    return wav_bytes
