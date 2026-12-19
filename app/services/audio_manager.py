"""
Liseth Single Audio Manager (LisethAudioManager)
Centralized Single Audio Controller for Liseth // JARVIS.

Core Responsibilities:
- Uses the configured voice for the current turn.
- Strictly enforces ONE active audio playback system across all agents and interfaces.
- Prevents concurrent / overlapping audio speech.
- Provides atomic turn_id and playback_id deduplication.
- Supports interruption during playback.
- Graceful resource reclamation and safe shutdown.
"""
import asyncio
import hashlib
import io
import logging
import threading
import time
import uuid
from collections import deque
from typing import Any, Callable, Dict, List, Optional

from app.services.playback_echo import PlaybackReference
from app.services.tts_service import synthesize_local, synthesize_speech

logger = logging.getLogger("jarvis.audio_manager")


class LisethAudioManager:
    """
    Singleton central audio playback controller.
    Arbitrates all speech output for Liseth to ensure only ONE voice plays at any given time.
    """
    _instance = None
    _lock = threading.Lock()

    def __new__(cls, *args, **kwargs):
        with cls._lock:
            if cls._instance is None:
                cls._instance = super(LisethAudioManager, cls).__new__(cls)
            return cls._instance

    def __init__(self):
        if hasattr(self, "_initialized") and self._initialized:
            return

        self._initialized = True
        self.official_voice: str = "windows"
        self.fallback_voice: str = "es-MX-DaliaNeural"
        self.default_rate: str = "+6%"
        self.default_pitch: str = "+4Hz"
        self.default_volume: float = 0.95

        # Playback synchronization
        self._playback_lock = threading.RLock()
        self._is_playing: bool = False
        self._is_paused: bool = False
        self._stop_requested: bool = False

        # Turn & Execution IDs
        self.current_turn_id: Optional[str] = None
        self.current_playback_id: Optional[str] = None
        self.echo_reference: Optional[PlaybackReference] = None
        self.last_playback_id: Optional[str] = None
        self.last_speech_end_time: float = 0.0

        # Deduplication cache (text_hash -> timestamp)
        self._recent_playbacks: Dict[str, float] = {}
        self._recent_turns = deque(maxlen=128)
        self._pending = None
        self.last_error = None

        # Telemetry & Callbacks
        self._on_start_callbacks: List[Callable[[Dict[str, Any]], None]] = []
        self._on_end_callbacks: List[Callable[[Dict[str, Any]], None]] = []

        # Background playback worker
        self._playback_thread: Optional[threading.Thread] = None

        logger.info(f"[LisethAudioManager] Inicializado con voz oficial: '{self.official_voice}'")

    def initialize(self) -> bool:
        """Initializes underlying Pygame audio mixer safely."""
        with self._playback_lock:
            try:
                import pygame
                if not pygame.mixer.get_init():
                    pygame.mixer.init(frequency=24000, size=-16, channels=1, buffer=1024)
                    logger.info("[LisethAudioManager] Pygame mixer inicializado a 24kHz mono.")
                return True
            except Exception as e:
                logger.warning(f"[LisethAudioManager] Fallo al inicializar Pygame mixer: {e}")
                return False

    def get_active_voice(self) -> str:
        """Returns the official voice ID."""
        return self.official_voice

    def set_volume(self, volume: float) -> float:
        """Sets playback volume between 0.0 and 1.0."""
        clamped = max(0.0, min(1.0, float(volume)))
        with self._playback_lock:
            self.default_volume = clamped
            try:
                import pygame
                if pygame.mixer.get_init():
                    pygame.mixer.music.set_volume(clamped)
            except Exception:
                pass
        return clamped

    def configure(
        self,
        voice: Optional[str] = None,
        rate: Optional[str] = None,
        pitch: Optional[str] = None,
        volume: Optional[float] = None,
    ) -> Dict[str, Any]:
        """Updates voice output settings cleanly."""
        with self._playback_lock:
            if voice:
                self.official_voice = voice.strip()[:100]
            if rate:
                self.default_rate = rate.strip()
            if pitch:
                self.default_pitch = pitch.strip()
            if volume is not None:
                self.set_volume(volume)
            return self.get_settings()

    def get_settings(self) -> Dict[str, Any]:
        with self._playback_lock:
            return {
                "voice": self.official_voice,
                "fallback_voice": self.fallback_voice,
                "rate": self.default_rate,
                "pitch": self.default_pitch,
                "volume": self.default_volume,
            }

    def is_playing(self) -> bool:
        """Checks if speech audio is currently playing."""
        with self._playback_lock:
            return self._is_playing

    def is_paused(self) -> bool:
        """Checks if playback is paused."""
        return self._is_paused

    def register_callback(self, event_type: str, callback: Callable[[Dict[str, Any]], None]):
        """Registers listener for playback lifecycle events ('start', 'end')."""
        if event_type == "start":
            self._on_start_callbacks.append(callback)
        elif event_type == "end":
            self._on_end_callbacks.append(callback)

    def _hash_text(self, text: str) -> str:
        """Produces normalized SHA-256 digest of speech text."""
        norm = " ".join(text.lower().strip().split())
        return hashlib.sha256(norm.encode("utf-8")).hexdigest()

    def speak(
        self,
        text: str,
        turn_id: Optional[str] = None,
        playback_id: Optional[str] = None,
        voice: Optional[str] = None,
        rate: Optional[str] = None,
        pitch: Optional[str] = None,
        priority: str = "normal",
        on_start: Optional[Callable] = None,
        on_end: Optional[Callable] = None,
    ) -> Dict[str, Any]:
        """
        Dispatches text speech through the single authorized audio pipeline.
        Deduplicates identical turns and prevents parallel overlapping output.
        """
        clean_text = text.strip()[:2000]
        if not clean_text:
            return {"ok": False, "reason": "empty_text"}
        with self._playback_lock:
            text_hash = self._hash_text(clean_text)
            now = time.monotonic()
            self._recent_playbacks = {h: ts for h, ts in self._recent_playbacks.items() if now - ts < 2}
            if turn_id in self._recent_turns or (text_hash in self._recent_playbacks and priority != "urgent"):
                return {"ok": False, "reason": "duplicate_suppressed"}
            if self.current_playback_id:
                self.stop()
            assigned_turn = turn_id or str(uuid.uuid4())
            assigned_playback = playback_id or str(uuid.uuid4())
            self._recent_turns.append(assigned_turn)
            self._recent_playbacks[text_hash] = now
            self.current_turn_id = assigned_turn
            self.current_playback_id = assigned_playback
            self.last_error = None
            self._stop_requested = False
            voice = voice or self.official_voice
            self._pending = (clean_text, assigned_turn, assigned_playback, voice,
                             rate or self.default_rate, pitch or self.default_pitch, on_start, on_end)
            if self._playback_thread is None:
                self._playback_thread = threading.Thread(target=self._consume, name="LisethAudio", daemon=True)
                self._playback_thread.start()
            return {"ok": True, "turn_id": assigned_turn, "playback_id": assigned_playback,
                    "voice": voice, "text": clean_text}

    def _consume(self):
        while True:
            with self._playback_lock:
                if self._pending is None:
                    self._playback_thread = None
                    return
                job, self._pending = self._pending, None
            self._execute_playback_worker(*job)

    def _notify(self, callbacks, payload):
        for callback in callbacks:
            if callback:
                try:
                    callback(payload)
                except Exception:
                    logger.exception("Error en un observador del reproductor.")

    def _execute_playback_worker(self, text, turn_id, playback_id, voice, rate, pitch, on_start, on_end):
        payload = {"turn_id": turn_id, "playback_id": playback_id, "voice": voice}
        stream = None
        try:
            render = (synthesize_local(text, rate, pitch) if voice == "windows"
                      else synthesize_speech(text, voice=voice, rate=rate, pitch=pitch))
            audio = asyncio.run(asyncio.wait_for(render, timeout=20))
            reference = PlaybackReference.from_audio(audio)
            with self._playback_lock:
                if self.current_playback_id != playback_id:
                    return
                if not self.initialize() or not audio:
                    raise RuntimeError("Audio o dispositivo de salida no disponible.")
                import pygame
                stream = io.BytesIO(audio)
                pygame.mixer.music.load(stream)
                pygame.mixer.music.set_volume(self.default_volume)
                pygame.mixer.music.play()
                if reference is not None:
                    reference.started = time.monotonic()
                self.echo_reference = reference
                self._is_playing = True
                self._notify([on_start, *self._on_start_callbacks], {**payload, "event": "start", "text": text})
            while True:
                with self._playback_lock:
                    if self.current_playback_id != playback_id:
                        return
                    if not self._is_paused and not pygame.mixer.music.get_busy():
                        break
                time.sleep(0.03)
        except Exception as exc:
            with self._playback_lock:
                if self.current_playback_id == playback_id:
                    self.last_error = "No se pudo sintetizar o reproducir la voz seleccionada."
                    payload["error"] = self.last_error
            logger.warning("Error de síntesis o reproducción (%s).", type(exc).__name__)
        finally:
            with self._playback_lock:
                if self.current_playback_id == playback_id:
                    self.current_playback_id = None
                    self.echo_reference = None
                    self.current_turn_id = None
                    self._is_playing = self._is_paused = False
                    self.last_speech_end_time = time.time()
                    self.last_playback_id = playback_id
                    self._notify([on_end, *self._on_end_callbacks], {**payload, "event": "end", "interrupted": False})
                if stream is not None:
                    stream.close()

    def stop(self, interrupted: bool = True) -> bool:
        with self._playback_lock:
            current = self.current_playback_id
            self._stop_requested = True
            self._pending = None
            self.current_playback_id = None
            self.echo_reference = None
            turn, self.current_turn_id = self.current_turn_id, None
            if self._is_playing or self._is_paused:
                try:
                    import pygame
                    pygame.mixer.music.stop()
                except Exception:
                    logger.debug("No se pudo detener el mezclador.", exc_info=True)
            self._is_playing = self._is_paused = False
            self.last_speech_end_time = time.time()
            if current:
                self._notify(self._on_end_callbacks, {"event": "end", "turn_id": turn,
                             "playback_id": current, "interrupted": interrupted})
            return True

    def pause(self) -> bool:
        """Pauses speech playback."""
        with self._playback_lock:
            if not self._is_playing or self._is_paused:
                return False
            try:
                import pygame
                if pygame.mixer.get_init():
                    pygame.mixer.music.pause()
                    self._is_paused = True
                    logger.info("[LisethAudioManager] Reproducción pausada.")
                    return True
            except Exception as e:
                logger.debug(f"[LisethAudioManager] Error pausando mixer: {e}")
            return False

    def resume(self) -> bool:
        """Resumes paused speech playback."""
        with self._playback_lock:
            if not self._is_paused:
                return False
            try:
                import pygame
                if pygame.mixer.get_init():
                    pygame.mixer.music.unpause()
                    self._is_paused = False
                    logger.info("[LisethAudioManager] Reproducción reanudada.")
                    return True
            except Exception as e:
                logger.debug(f"[LisethAudioManager] Error reanudando mixer: {e}")
            return False

    def interrupt(self) -> bool:
        """Alias for high-priority barge-in stop."""
        return self.stop(interrupted=True)

    def shutdown(self):
        """Cleanly releases audio hardware and terminates worker threads."""
        logger.info("[LisethAudioManager] Liberando recursos de audio y apagando mixer...")
        self.stop(interrupted=True)
        try:
            import pygame
            if pygame.mixer.get_init():
                pygame.mixer.quit()
        except Exception as e:
            logger.debug(f"[LisethAudioManager] Error apagando pygame mixer: {e}")
        logger.info("[LisethAudioManager] Apagado completado.")


# Global Singleton Instance
audio_manager = LisethAudioManager()
