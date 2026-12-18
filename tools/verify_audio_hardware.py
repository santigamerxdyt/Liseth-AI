"""Prueba de los dispositivos de audio predeterminados de Windows. Procesa las muestras en memoria."""
import argparse
import io
import json
import sys
import time
import wave
from contextlib import contextmanager
from pathlib import Path

import numpy as np
import pygame
import sounddevice as sd
import speech_recognition as sr

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app.services.speech_input import transcribe
from app.services.local_speech import synthesize_windows
from app.services.microphone_manager import RATE, microphone_manager


def test_signal():
    rendered = synthesize_windows("Prueba de audio de Liseth. Naranja, planeta y ventana.", "+0%", "+0Hz")
    with wave.open(io.BytesIO(rendered)) as stream:
        assert stream.getsampwidth() == 2
        speech = np.frombuffer(stream.readframes(stream.getnframes()), dtype="<i2")
        speech = speech.reshape(-1, stream.getnchannels()).mean(axis=1)
        rate = stream.getframerate()
    index = np.arange(round(len(speech) * RATE / rate)) * rate / RATE
    speech = np.interp(index, np.arange(len(speech)), speech)
    t = np.arange(int(RATE * .45)) / RATE
    marker = np.hanning(len(t)) * np.sin(2 * np.pi * (600 * t + 1300 * t**2))
    signal = np.concatenate([marker * 3500, np.zeros(RATE // 5), speech * .6])
    return marker, np.round(signal).astype("<i2")


def marker_score(samples, marker):
    if len(samples) < len(marker):
        return 0.0
    samples = samples.astype(float)
    samples -= samples.mean()
    size = 1 << (len(samples) + len(marker) - 2).bit_length()
    cross = np.fft.irfft(np.fft.rfft(samples, size) * np.fft.rfft(marker[::-1], size), size)
    cross = cross[len(marker) - 1:len(samples)]
    energy = np.r_[0, np.cumsum(samples * samples)]
    scale = (energy[len(marker):] - energy[:-len(marker)]) * np.dot(marker, marker)
    return float(np.max(np.abs(cross) / np.sqrt(np.maximum(scale, 1))))


@contextmanager
def capture():
    chunks = []
    receive = chunks.append
    microphone_manager.subscribe(receive)
    try:
        if not microphone_manager.start_capture():
            raise RuntimeError(microphone_manager.last_error or "No se pudo abrir el micrófono")
        yield chunks
    finally:
        microphone_manager.stop_capture()
        microphone_manager.unsubscribe(receive)


def phrase_words(samples):
    if not samples.size or not np.any(samples):
        return []
    text = transcribe(sr.AudioData(samples.tobytes(), RATE, 2), allow_remote=False)
    return list(dict.fromkeys(word for word in text.casefold().split() if word in {"naranja", "planeta", "ventana"}))


def capture_metrics(chunks):
    samples = np.concatenate(chunks) if chunks else np.array([], dtype=np.int16)
    try:
        words = phrase_words(samples)
        stt_error = None
    except (OSError, RuntimeError, ImportError) as exc:
        words = []
        stt_error = f"Reconocimiento local no disponible ({type(exc).__name__})."
    route = microphone_manager.get_status()["inputRoute"] or {}
    return samples, {
        "entrada": route.get("deviceName"), "interfaz_entrada": route.get("hostApi"),
        "segundos_capturados": round(len(samples) / RATE, 2),
        "pico_pcm": int(np.max(np.abs(samples.astype(np.int32)))) if samples.size else 0,
        "palabras_de_prueba": words, "error_reconocimiento": stt_error,
        "microfono_liberado": not microphone_manager.is_capturing,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--voz-usuario", action="store_true", help="Escuchar la frase de prueba durante diez segundos.")
    if parser.parse_args().voz_usuario:
        with capture() as chunks:
            print("Ahora diga «naranja, planeta y ventana».", flush=True)
            time.sleep(10)
        _, metrics = capture_metrics(chunks)
        print(json.dumps(metrics, ensure_ascii=False))
        return 0 if len(metrics["palabras_de_prueba"]) == 3 else 2

    marker, signal = test_signal()
    from pycaw.pycaw import AudioUtilities, IAudioMeterInformation
    from comtypes import CLSCTX_ALL
    speaker = AudioUtilities.GetSpeakers()
    device = getattr(speaker, "_dev", speaker)
    meter = device.Activate(IAudioMeterInformation._iid_, CLSCTX_ALL, None).QueryInterface(IAudioMeterInformation)
    endpoint_peak = 0.0
    output_finished = False
    try:
        with capture() as chunks:
            time.sleep(.6)
            baseline_peak = meter.GetPeakValue()
            pygame.mixer.init(frequency=RATE, size=-16, channels=1)
            sound = pygame.mixer.Sound(buffer=signal.tobytes())
            channel = sound.play()
            if channel is None:
                raise RuntimeError("No hay canal de salida disponible.")
            deadline = time.monotonic() + len(signal) / RATE + 3
            while channel.get_busy() and time.monotonic() < deadline:
                endpoint_peak = max(endpoint_peak, meter.GetPeakValue())
                time.sleep(.025)
            output_finished = not channel.get_busy()
            time.sleep(.6)
    finally:
        pygame.mixer.quit()
    samples, metrics = capture_metrics(chunks)
    score = marker_score(samples, marker)
    metrics.update(salida_predeterminada=sd.query_devices(kind="output")["name"],
                   pico_salida_windows=round(endpoint_peak, 4), nivel_previo_salida=round(baseline_peak, 4),
                   salida_completada=output_finished, correlacion_marcador=round(score, 3))
    print(json.dumps(metrics, ensure_ascii=False))
    return 0 if output_finished and (score >= .20 or len(metrics["palabras_de_prueba"]) >= 2) else 2


if __name__ == "__main__":
    raise SystemExit(main())
