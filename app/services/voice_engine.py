"""
Liseth Voice Engine (Single Voice Architecture)
Coordinates:
- 16-State Central State Machine with strict transition governance:
  IDLE, INITIALIZING, LISTENING, SPEECH_DETECTED, RECORDING,
  TRANSCRIBING, PROCESSING, THINKING, RESPONSE_READY, SYNTHESIZING,
  SPEAKING, INTERRUPTED, STOPPING, RECONNECTING, PAUSED, ERROR.
- Single owner of hardware microphone (via LisethMicrophoneManager).
- Single owner of speech playback (via LisethAudioManager).
- Hermes AI Multi-Agent reasoning synchronization.
- Voice interruption during playback and acoustic echo suppression.
"""
import asyncio
import queue
import logging
import re
import threading
import time
import unicodedata
import uuid
from collections import deque
from typing import Any, Dict, List, Optional, Set

import numpy as np

from app.services.audio_manager import audio_manager
from app.services.speech_input import transcribe
from app.services.microphone_manager import microphone_manager

logger = logging.getLogger("jarvis.voice_engine")

RATE = 16000
CHANNELS = 1
CHUNK = 1024
DTYPE = "int16"

# 16-State State Machine
VALID_STATES: Set[str] = {
    "IDLE",
    "INITIALIZING",
    "LISTENING",
    "SPEECH_DETECTED",
    "RECORDING",
    "TRANSCRIBING",
    "PROCESSING",
    "THINKING",
    "RESPONSE_READY",
    "SYNTHESIZING",
    "SPEAKING",
    "INTERRUPTED",
    "STOPPING",
    "RECONNECTING",
    "PAUSED",
    "ERROR",
}

WAKE_WORDS = [
    "liseth", "liceth", "lizeth", "lizet", "liset", "lissette",
    "lisset", "lised", "lisseth", "lise", "asistente", "jarvis"
]

STOP_TRIGGERS = [
    "callate", "cállate", "silencio", "para", "parar", "detente", "deténte",
    "stop", "basta", "deja de hablar", "no hables", "shh", "shhh",
    "callese", "cállese", "para ya", "basta ya", "silencio ya", "cancelar"
]

SLEEP_TRIGGERS = [
    "duermete", "ve a dormir", "a dormir", "descansa", "modo reposo", "ponte en reposo"
]

HALLUCINATIONS = [
    "subtitulado por", "subtítulos por", "amara.org", "gracias por ver",
    "suscríbete", "suscribete", "transcripción por", "..."
]


def normalize_text(text: str) -> str:
    """Normalizes text by stripping accents, diacritics, and lowercase."""
    if not text:
        return ""
    nfkd = unicodedata.normalize("NFKD", text)
    cleaned = "".join(c for c in nfkd if not unicodedata.combining(c))
    return cleaned.lower().strip()


def is_stop_command(text: str) -> bool:
    words = normalize_text(text).strip(" .,!¡¿?")
    words = re.sub(r"^(?:" + "|".join(map(re.escape, WAKE_WORDS)) + r")\b[\s,:;.-]*", "", words)
    return words in {normalize_text(trigger) for trigger in STOP_TRIGGERS}


def contains_wake_word(text: str, custom_name: Optional[str] = None) -> bool:
    """Checks if speech contains Liseth or custom assistant wake word."""
    norm = normalize_text(text)
    words = list(WAKE_WORDS)
    if custom_name:
        words.append(normalize_text(custom_name))
    pattern = r"\b(?:" + "|".join(re.escape(w) for w in words) + r")\b"
    return bool(re.search(pattern, norm, re.IGNORECASE))


def extract_command(text: str, custom_name: Optional[str] = None) -> str:
    """Extracts command text following the wake word."""
    words = list(WAKE_WORDS)
    if custom_name:
        words.append(normalize_text(custom_name))
    pattern = r"^.*?\b(?:" + "|".join(re.escape(w) for w in words) + r")\b[\s,:;.-]*"
    return re.sub(pattern, "", text, flags=re.IGNORECASE).strip()


class VoiceEngine:
    """
    Central Voice Engine orchestrator.
    Guarantees strict single-voice execution and unifies audio input/output lifecycle.
    """
    def __init__(self):
        self._state: str = "IDLE"
        self.is_running: bool = False
        self.is_speaking: bool = False
        self.is_thinking: bool = False
        self._master_thread: Optional[threading.Thread] = None

        # VAD & Energy parameters
        self.energy_threshold: float = 280.0
        self.dynamic_energy_threshold: bool = True
        self.min_speech_duration_ms: float = 300.0  # Minimum 300ms of audio
        self.min_rms_threshold: float = 120.0       # Ignore absolute silence/hiss

        # Telemetry & Diagnostics
        self.last_transcript: str = ""
        self.last_role: str = ""
        self.last_activity_time: float = time.time()
        self.speech_end_time: float = 0.0
        self.last_error: Optional[str] = None
        self.current_execution_token: Optional[str] = None

        # Event subscribers for real-time SSE / WebSocket
        self._subscribers: List[asyncio.Queue] = []
        self._loop: Optional[asyncio.AbstractEventLoop] = None
        self._lock = threading.Lock()
        self._stop_requested: bool = False

        self._lifecycle_lock = threading.RLock()
        self._allow_remote = False
        self._frames = queue.Queue(maxsize=32)
        self._audio_buffer = []
        self._interrupt_buffer = []
        # Keep 192 ms of quiet onset, including soft consonants before the energy threshold.
        self._pre_roll = deque(maxlen=3)
        self._interrupt_worker = None
        self._capture_session = 0

        # Connect with audio manager callbacks
        audio_manager.register_callback("start", self._on_playback_start)
        audio_manager.register_callback("end", self._on_playback_end)

    def _on_playback_start(self, data: Dict[str, Any]):
        """Called when LisethAudioManager physically begins playing audio on output hardware."""
        self.is_speaking = True
        self.set_state("SPEAKING", details={"turn_id": data.get("turn_id")})
        self.broadcast_event("speaking", {"isSpeaking": True, "text": data.get("text"), "token": data.get("turn_id")})

    def _on_playback_end(self, data: Dict[str, Any]):
        """Called when LisethAudioManager finishes speech playback or is interrupted."""
        self.is_speaking = False
        self.speech_end_time = time.time()
        if data.get("error"):
            self.last_error = data["error"]
            self.broadcast_event("voice_error", {"error": self.last_error})
        self.broadcast_event("speaking", {"isSpeaking": False, "interrupted": data.get("interrupted", False)})
        if self.state in ["SPEAKING", "SYNTHESIZING"]:
            self.set_state("LISTENING" if self.is_running else "IDLE")

    def set_event_loop(self, loop: asyncio.AbstractEventLoop):
        """Injects running event loop for threadsafe SSE broadcasts."""
        self._loop = loop

    def subscribe(self) -> asyncio.Queue:
        """Registers a queue for real-time SSE event delivery."""
        q: asyncio.Queue = asyncio.Queue(maxsize=64)
        with self._lock:
            self._subscribers.append(q)
        return q

    def unsubscribe(self, q: asyncio.Queue):
        """Unregisters an SSE event queue."""
        with self._lock:
            if q in self._subscribers:
                self._subscribers.remove(q)

    def broadcast_event(self, event_type: str, data: Dict[str, Any]):
        """Dispatches event to all active SSE subscribers."""
        payload = {"type": event_type, "timestamp": time.time(), **data}
        with self._lock:
            subs = list(self._subscribers)
        def deliver(q):
            if q.full():
                q.get_nowait()
            q.put_nowait(payload)

        for q in subs:
            if self._loop and self._loop.is_running():
                self._loop.call_soon_threadsafe(deliver, q)
            else:
                deliver(q)

    @property
    def state(self) -> str:
        return self._state

    @property
    def remote_allowed(self) -> bool:
        return self.is_running and self._allow_remote

    def set_state(self, new_state: str, details: Optional[Dict[str, Any]] = None, play_chime: bool = False):
        """Applies state machine transition and broadcasts event."""
        upper_state = new_state.upper()
        # Backward compatibility aliases
        if upper_state == "GENERATING_RESPONSE":
            upper_state = "RESPONSE_READY"
        elif upper_state == "REQUESTING_PERMISSION":
            upper_state = "INITIALIZING"

        if upper_state not in VALID_STATES:
            logger.warning(f"[VoiceEngine] Rechazado estado inválido: '{new_state}'")
            return

        old_state = self._state
        if old_state == upper_state and upper_state != "RECORDING":
            return

        self._state = upper_state
        logger.info(f"[VoiceEngine] Estado: {old_state} -> {upper_state}")

        event_data = {
            "previous_state": old_state,
            "current_state": upper_state,
            "state": upper_state,
            "isRunning": self.is_running,
            "remoteAllowed": self.remote_allowed,
            "isSpeaking": self.is_speaking,
            "details": details or {}
        }
        self.broadcast_event("state_change", event_data)

        if upper_state == "LISTENING" and play_chime:
            threading.Thread(target=self._play_tone, args=(740, 0.12), daemon=True).start()
        elif upper_state == "PAUSED" and play_chime:
            threading.Thread(target=self._play_tone, args=(440, 0.15), daemon=True).start()

    def start(self, allow_remote=False):
        """Open the microphone for a user-requested session."""
        with self._lifecycle_lock:
            if self.is_running:
                return True
            self.set_state("INITIALIZING")
            self._allow_remote = allow_remote is True
            self._capture_session += 1
            self._frames = queue.Queue(maxsize=32)
            self._pre_roll.clear()
            self._audio_buffer.clear()
            self._interrupt_buffer.clear()
            self._is_recording = self._is_recording_interrupt = False
            self._quiet_samples = self._interrupt_quiet_samples = 0
            microphone_manager.subscribe(self._on_incoming_audio_frame)
            if not microphone_manager.start_capture():
                self._allow_remote = False
                microphone_manager.unsubscribe(self._on_incoming_audio_frame)
                self.last_error = microphone_manager.last_error
                self.set_state("ERROR", details={"error": self.last_error})
                return False
            self.last_error = None
            self.is_running = True
            self.last_activity_time = time.time()
            self._master_thread = threading.Thread(target=self._vad_consumer_loop,
                                                   args=(self._capture_session, self._frames),
                                                   name="LisethVoiceVAD", daemon=True)
            self._master_thread.start()
            self.set_state("LISTENING")
            return True

    def stop(self):
        with self._lifecycle_lock:
            self.is_running = False
            self._allow_remote = False
            self._capture_session += 1
            self.set_state("STOPPING")
            self._pre_roll.clear()
            microphone_manager.unsubscribe(self._on_incoming_audio_frame)
            microphone_manager.stop_capture()
            self._frames = queue.Queue(maxsize=32)
            self._audio_buffer.clear()
            self._interrupt_buffer.clear()
            self._is_recording = self._is_recording_interrupt = False
            self.stop_speaking()
            self.set_state("IDLE")

    def pause(self):
        with self._lifecycle_lock:
            self.stop()
            self.set_state("PAUSED")

    def resume(self):
        return self.start(allow_remote=self._allow_remote)

    def stop_speaking(self, interrupted: bool = False):
        """Immediately halts active speech output (Barge-In) via LisethAudioManager."""
        with self._lifecycle_lock:
            self._cancel_response(interrupted)

    def _cancel_response(self, interrupted: bool):
        self._stop_requested = True
        self.current_execution_token = None
        self.is_thinking = False
        audio_manager.stop(interrupted=interrupted)
        self.is_speaking = False
        self.speech_end_time = time.time()

        if interrupted:
            self.set_state("INTERRUPTED", details={"reason": "barge_in"})

        self.broadcast_event("speaking", {"isSpeaking": False, "interrupted": interrupted})
        self.broadcast_event("stop_speaking", {"interrupted": interrupted})
        if interrupted and self.is_running:
            self.last_activity_time = time.time()
            self.set_state("LISTENING")
        logger.info("[VoiceEngine] Habla y síntesis detenidas de inmediato (Barge-In ejecutado).")

    def calibrate_noise_floor(self, duration_ms: int = 500) -> float:
        """
        Measures ambient noise RMS over `duration_ms` without crashing on headless systems
        and updates `energy_threshold` smoothly within [180.0, 2200.0].
        """
        samples = []
        deadline = time.monotonic() + max(0.2, duration_ms / 1000.0)
        try:
            while time.monotonic() < deadline:
                if not self._frames.empty():
                    chunk = self._frames.get_nowait()
                    if len(chunk) > 0:
                        rms = float(np.sqrt(np.mean(chunk.astype(np.float32) ** 2)))
                        samples.append(rms)
                else:
                    time.sleep(0.02)
        except Exception as exc:
            logger.debug(f"[VoiceEngine] Calibración de ruido interrumpida: {exc}")

        if samples:
            ambient = float(np.median(samples))
            self.energy_threshold = round(max(180.0, min(2200.0, ambient * 1.65)), 2)
            self.broadcast_event("noise_calibrated", {"energyThreshold": self.energy_threshold})
        return self.energy_threshold

    def speak(self, text: str, voice: Optional[str] = None, token: Optional[str] = None):
        """Validate the turn and enqueue audio atomically with respect to cancellation."""
        with self._lifecycle_lock:
            self._queue_response(text, voice, token)

    def _queue_response(self, text, voice, token):
        if not text or not text.strip():
            return

        if token and token != self.current_execution_token:
            return
        if not token:
            token = str(uuid.uuid4())
            self.current_execution_token = token

        self.set_state("SYNTHESIZING", details={"token": token})

        # Delegate exclusively to single audio manager
        playback = audio_manager.speak(
            text=text,
            turn_id=token,
            voice=voice,
        )
        if not playback["ok"] and self.current_execution_token == token:
            self.current_execution_token = None
            self.set_state("LISTENING" if self.is_running else "IDLE")

    def _play_tone(self, freq: int = 580, duration: float = 0.15):
        """Plays gentle confirmation tone using Pygame if available."""
        try:
            import pygame
            if not pygame.mixer.get_init():
                pygame.mixer.init(frequency=22050, size=-16, channels=1)
            sample_rate = 22050
            n_samples = int(sample_rate * duration)
            t = np.linspace(0, duration, n_samples, False)
            envelope = np.sin(np.pi * np.linspace(0, 1, n_samples))
            wave_data = (np.sin(2 * np.pi * freq * t) * envelope * 16384).astype(np.int16)
            sound = pygame.sndarray.make_sound(wave_data)
            sound.play()
        except Exception:
            pass

    # ── VAD & Incoming Audio Frame Processing ──────────────────────────────────
    _is_recording: bool = False
    _quiet_samples: int = 0

    # Barge-In interrupt state
    _is_recording_interrupt: bool = False
    _interrupt_quiet_samples: int = 0

    def _on_incoming_audio_frame(self, chunk: np.ndarray):
        """Callback fed directly by LisethMicrophoneManager."""
        if not self.is_running or self.state in ["IDLE", "PAUSED", "ERROR"]:
            return

        try:
            self._frames.put_nowait(chunk)
        except queue.Full:
            pass

    def _classify_frame(self, chunk):
        reference = audio_manager.echo_reference
        if reference is not None:
            chunk = reference.subtract(chunk)
        rms = float(np.sqrt(np.mean(chunk.astype(np.float32) ** 2)))

        # ── 1. Barge-In Interruption while speaking ─────────────────────────
        if self.is_speaking or audio_manager.is_playing():
            if rms > self.energy_threshold * 1.25:
                if not self._is_recording_interrupt:
                    self._is_recording_interrupt = True
                    self._interrupt_buffer.clear()
                    self._interrupt_buffer.extend(self._pre_roll)
                    self._pre_roll.clear()
                self._interrupt_buffer.append(chunk)
                self._interrupt_quiet_samples = 0
            elif self._is_recording_interrupt:
                self._interrupt_buffer.append(chunk)
                self._interrupt_quiet_samples += len(chunk)
            else:
                self._pre_roll.append(chunk)
            return
        else:
            if self._is_recording_interrupt:
                self._is_recording_interrupt = False
                self._interrupt_buffer.clear()
                self._interrupt_quiet_samples = 0

        # ── 2. Acoustic Echo Window Suppression ──────────────────────────────
        now = time.time()
        if (now - self.speech_end_time) < 0.45:
            self._pre_roll.clear()
            return  # Suppress trailing speaker echoes

        # ── 3. Normal User Speech VAD Detection ──────────────────────────────
        if rms > self.energy_threshold:
            if not self._is_recording:
                self._is_recording = True
                self._audio_buffer.clear()
                self._audio_buffer.extend(self._pre_roll)
                self._pre_roll.clear()
                self.set_state("SPEECH_DETECTED")
                self.set_state("RECORDING")
            self._audio_buffer.append(chunk)
            self._quiet_samples = 0
        elif self._is_recording:
            self._audio_buffer.append(chunk)
            self._quiet_samples += len(chunk)
        else:
            self._pre_roll.append(chunk)

    def _vad_consumer_loop(self, session, frames):
        """Monitors silence timeouts and dispatches speech buffers."""
        while self.is_running and session == self._capture_session:
            try:
                chunk = frames.get(timeout=0.1)
            except queue.Empty:
                chunk = None
            with self._lifecycle_lock:
                if session != self._capture_session:
                    return
                collected = self._consume_frame(chunk, session)
            # Recognition can take seconds. Stopping capture must never wait for it.
            if collected is not None:
                self._process_speech(collected, session)

    def _consume_frame(self, chunk, session):
        if chunk is not None:
            self._classify_frame(chunk)
        if time.time() - self.last_activity_time > 90 and not self.is_thinking and not self.is_speaking:
            self.pause()
            return

        # Barge-in completed evaluation
        if (self.is_speaking or audio_manager.is_playing()) and self._is_recording_interrupt:
            # A short name followed by a pause ("Liseth, silencio") should go
            # to Google as one request. Keep the short cutoff for longer orders.
            before_pause = len(self._interrupt_buffer) * CHUNK - self._interrupt_quiet_samples
            short_prefix = self.remote_allowed and before_pause <= RATE * .75
            quiet_limit = RATE * .55 if short_prefix else RATE // 4
            if len(self._interrupt_buffer) >= 80 or self._interrupt_quiet_samples >= quiet_limit:
                if self._interrupt_worker and self._interrupt_worker.is_alive():
                    # Retain the next command while the previous audio is being decoded.
                    del self._interrupt_buffer[:-80]
                    return
                self._is_recording_interrupt = False
                self._interrupt_quiet_samples = 0
                if len(self._interrupt_buffer) >= 3:
                    collected = np.concatenate(self._interrupt_buffer)
                    self._interrupt_worker = threading.Thread(
                        target=self._check_and_handle_interrupt,
                        args=(collected, session, self.current_execution_token, audio_manager.current_playback_id),
                        daemon=True,
                    )
                    self._interrupt_worker.start()
                self._interrupt_buffer.clear()

        # Normal speech phrase completion
        if not self.is_speaking and not audio_manager.is_playing() and self._is_recording:
            # Measure recorded silence, independent of scheduling delays while decoding.
            if len(self._audio_buffer) >= 468 or self._quiet_samples >= RATE * 0.9:
                self._is_recording = False
                self._quiet_samples = 0
                total_chunks = len(self._audio_buffer)
                speech_ms = (total_chunks * CHUNK / RATE) * 1000.0
                if speech_ms >= self.min_speech_duration_ms:
                    collected = np.concatenate(self._audio_buffer)
                    self._audio_buffer.clear()
                    return collected
                else:
                    self._audio_buffer.clear()
                    self.set_state("LISTENING")

    def _check_and_handle_interrupt(self, pcm_array, session, token, playback_id=None):
        try:
            with self._lifecycle_lock:
                if session != self._capture_session or token != self.current_execution_token:
                    return
                if playback_id is not None and playback_id != audio_manager.current_playback_id:
                    return
                allow_remote = self.remote_allowed
            text = transcribe(pcm_array.tobytes(), allow_remote)
            if not is_stop_command(text):
                return
            with self._lifecycle_lock:
                if session != self._capture_session or token != self.current_execution_token:
                    return
                if playback_id is not None and playback_id != audio_manager.current_playback_id:
                    return
                if self.is_running and self.is_speaking and audio_manager.is_playing():
                    self.stop_speaking(interrupted=True)
        except Exception as exc:
            logger.debug("Fallo al interpretar interrupción (%s).", type(exc).__name__)

    def _process_speech(self, pcm_array: np.ndarray, session=None):
        """
        Executes strict execution order:
        LISTENING -> SPEECH_DETECTED -> RECORDING -> TRANSCRIBING ->
        PROCESSING -> THINKING -> RESPONSE_READY -> SYNTHESIZING -> SPEAKING -> LISTENING.
        """
        try:
            with self._lifecycle_lock:
                if session is not None and session != self._capture_session:
                    return
                self.set_state("TRANSCRIBING")
                allow_remote = self.remote_allowed
                rms = float(np.sqrt(np.mean(pcm_array.astype(np.float32) ** 2)))
                if rms < self.min_rms_threshold:
                    self.set_state("LISTENING")
                    return

            transcript = transcribe(pcm_array.tobytes(), allow_remote)
            with self._lifecycle_lock:
                if session is None or session == self._capture_session:
                    self._handle_transcript(transcript)
        except Exception as e:
            with self._lifecycle_lock:
                if session is None or session == self._capture_session:
                    self.last_error = str(e)
                    self.pause()
                    self.set_state("ERROR", details={"error": self.last_error})

    def _handle_transcript(self, transcript):
        norm = normalize_text(transcript)

        if not transcript or any(h in norm for h in HALLUCINATIONS):
            self.set_state("LISTENING")
            return

        self.last_transcript = transcript
        self.last_activity_time = time.time()
        self.broadcast_event("transcript", {"text": transcript, "role": "user"})

        self.set_state("PROCESSING")

        # Direct Stop / Silence trigger
        if is_stop_command(transcript):
            logger.info(f"[VoiceEngine] Comando de silencio recibido: '{transcript}'")
            self.stop_speaking(interrupted=True)
            ack = "En silencio, señor Santiago."
            self.broadcast_event("response", {"text": ack, "role": "assistant"})
            self.set_state("LISTENING")
            return

        # Direct Sleep trigger
        if any(trig in norm for trig in SLEEP_TRIGGERS):
            logger.info(f"[VoiceEngine] Modo reposo recibido: '{transcript}'")
            self.pause()
            ack = "Entendido, Santiago. Quedo en pausa."
            self.broadcast_event("response", {"text": ack, "role": "assistant"})
            self.speak(ack)
            return

        # Wake word or direct command
        cmd = extract_command(transcript) if contains_wake_word(transcript) else transcript
        if not cmd:
            greeting = "¿Sí, Santiago? Le escucho atentamente."
            self.set_state("RESPONSE_READY")
            self.broadcast_event("response", {"text": greeting, "role": "assistant"})
            self.speak(greeting)
            return

        self._execute_user_command(cmd)

    def _execute_user_command(self, text: str):
        """Sends command to Hermes AI Orchestrator enforcing single-voice sequencing."""
        token = str(uuid.uuid4())
        self.current_execution_token = token
        self.is_thinking = True

        # Enter THINKING before Hermes begins
        self.set_state("THINKING", details={"token": token, "query": text})
        self.broadcast_event("thinking", {"text": text, "token": token})

        def run_async():
            try:
                from app.services.hermes_orchestrator import hermes_orchestrator
                res = asyncio.run(hermes_orchestrator.route_and_execute(prompt=text, modality="voice"))

                with self._lifecycle_lock:
                    # Ensure token wasn't canceled during reasoning
                    if self.current_execution_token != token:
                        logger.info("[VoiceEngine] Respuesta descartada por token obsoleto o interrupción.")
                        return

                    # Enter RESPONSE_READY once Hermes completes
                    self.set_state("RESPONSE_READY", details={"token": token})
                    response_text = res.get("text", "")
                    executed_tools = res.get("executedTools", [])

                    logger.info("[VoiceEngine] Respuesta lista para reproducción.")
                    self.broadcast_event("response", {
                        "text": response_text,
                        "agent": res.get("agent", "hermes"),
                        "executedTools": executed_tools,
                        "confirmations": res.get("confirmations", []),
                        "role": "assistant",
                        "token": token
                    })

                    if any(t.get("name") == "stop_speaking" for t in executed_tools):
                        self.stop_speaking()
                        self.set_state("LISTENING")
                        return

                    # Speak single response through LisethAudioManager
                    self.speak(response_text, token=token)

            except Exception as e:
                with self._lifecycle_lock:
                    if self.current_execution_token != token:
                        return
                    logger.error(f"[VoiceEngine] Error en orquestación Hermes: {e}", exc_info=True)
                    err_msg = "Disculpe, Santiago, hubo un inconveniente al coordinar la respuesta."
                    self.set_state("RESPONSE_READY", details={"token": token})
                    self.broadcast_event("response", {"text": err_msg, "role": "assistant", "token": token})
                    self.speak(err_msg, token=token)
            finally:
                with self._lifecycle_lock:
                    if self.current_execution_token in (None, token):
                        self.is_thinking = False

        threading.Thread(target=run_async, daemon=True).start()


# Global Singleton Instance
voice_engine = VoiceEngine()
