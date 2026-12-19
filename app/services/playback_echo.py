"""Remove a delayed copy of local speech from the microphone during playback."""
import io
import logging
import time

import numpy as np

from app.services.microphone_manager import RATE


class PlaybackReference:
    def __init__(self, pcm):
        self.samples = pcm.astype(np.float32)
        self.started = time.monotonic()
        self._next = None
        self._gain = 0.0

    @classmethod
    def from_audio(cls, audio):
        if not audio or not audio.startswith(b"RIFF"):
            return None
        try:
            import speech_recognition as sr
            with sr.AudioFile(io.BytesIO(audio)) as source:
                pcm = sr.Recognizer().record(source).get_raw_data(convert_rate=RATE, convert_width=2)
            return cls(np.frombuffer(pcm, dtype="<i2"))
        except Exception as exc:
            # Never block playback on an unsupported reference format.
            logging.getLogger(__name__).debug("Referencia de eco no disponible (%s).", type(exc).__name__)
            return None

    def subtract(self, frame):
        """Estimate delay and gain only when the played waveform explains the input."""
        n = len(frame)
        expected = self._next
        if expected is not None:
            self._next += n
        position = int((time.monotonic() - self.started) * RATE)
        # Cover sound card buffering, acoustic delay and one early callback.
        start = max(0, position - n - int(.45 * RATE))
        section = self.samples[start:position + n]
        if not n or len(section) < n:
            return frame
        signal = frame.astype(np.float32)
        energy = signal @ signal
        if energy < n * 80 ** 2:
            return frame
        dots = np.correlate(section, signal, mode="valid")
        cumulative = np.cumsum(section ** 2, dtype=np.float64)
        powers = cumulative[n-1:].copy()
        powers[1:] -= cumulative[:-n]
        scores = dots ** 2 / (energy * np.maximum(powers, 1))
        offset = int(np.argmax(scores))
        gain = float(dots[offset] / max(powers[offset], 1))
        if scores[offset] >= .92 ** 2 and abs(gain) <= 1.5:
            self._next = start + offset + n
            self._gain = gain
        elif expected is not None and 0 <= expected - start < len(dots):
            # During double talk the user's voice can dominate. Keep the last
            # reliable alignment only if subtraction still reduces input energy.
            offset = expected - start
            gain = self._gain
            if 2 * gain * dots[offset] <= gain ** 2 * powers[offset]:
                return frame
        elif scores[offset] < .60 ** 2 or abs(gain) > 1.5:
            return frame
        residual = signal - gain * section[offset:offset + n]
        return np.clip(residual, -32768, 32767).astype(np.int16)
