"""
Voice Router Master Overhaul for Liseth // JARVIS.
Exposes REST and SSE endpoints for:
- 16-state voice state machine telemetry.
- Barge-In speech cancellation and stop speaking.
- Audio buffer ingestion and STT transcription via Hermes AI Orchestrator.
- Multi-agent inspection and OmniRoute gateway status.
- Real-time Server-Sent Events (SSE) stream for HUD synchronization.
"""
import asyncio
import io
import json
import logging
from typing import Optional
from fastapi import APIRouter, Form, File, HTTPException, Request, UploadFile
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field, StrictBool

from app.services.audio_manager import audio_manager
from app.services.microphone_manager import microphone_manager
from app.services.voice_engine import voice_engine
from app.services.hermes_orchestrator import hermes_orchestrator
from app.services.hermes_adapter import hermes_adapter
from app.services.omniroute_gateway import omniroute_gateway
from app.services.archify_service import archify_service

logger = logging.getLogger("jarvis.voice_router")

router = APIRouter(prefix="/api/voice", tags=["voice"])


class StateChangeRequest(BaseModel):
    state: str  # Any valid 16-state value e.g. "LISTENING", "PAUSED", "IDLE"
    allow_remote: StrictBool = False


class AudioProcessRequest(BaseModel):
    text: str = Field(min_length=1, max_length=4000)
    session_id: Optional[str] = "default_session"
    modality: Optional[str] = "voice"


class SpeakRequest(BaseModel):
    text: str = Field(min_length=1, max_length=4000)
    voice: Optional[str] = None
    turn_id: Optional[str] = None


class VoiceConfigRequest(BaseModel):
    voice: Optional[str] = Field(default=None, max_length=100)
    rate: Optional[str] = Field(default=None, pattern=r"^[+-]?\d{1,3}%$")
    pitch: Optional[str] = Field(default=None, pattern=r"^[+-]?\d{1,3}Hz$")
    volume: Optional[float] = Field(default=None, ge=0.0, le=1.0)
    energy_threshold: Optional[float] = Field(default=None, ge=80.0, le=5000.0)
    dynamic_energy_threshold: Optional[bool] = None


def _voice_status():
    return {
        "ok": True,
        "state": voice_engine.state,
        "isRunning": voice_engine.is_running,
        "remoteAllowed": voice_engine.remote_allowed,
        "isSpeaking": voice_engine.is_speaking or audio_manager.is_playing(),
        "isThinking": voice_engine.is_thinking,
    }


@router.post("/stop")
async def stop_voice_speaking():
    """Immediately halts active speech output (Barge-In) and notifies connected clients."""
    await asyncio.to_thread(voice_engine.stop_speaking, interrupted=True)
    return {**_voice_status(), "stopped": True}


@router.get("/state")
async def get_voice_state():
    """Returns current 16-state machine value, activity indicators, and single audio manager status."""
    return {
        **_voice_status(),
        "activeVoice": audio_manager.get_active_voice(),
        "lastTranscript": voice_engine.last_transcript,
        "lastError": voice_engine.last_error,
        "energyThreshold": voice_engine.energy_threshold,
        "voiceConfig": audio_manager.get_settings(),
        "microphone": microphone_manager.get_status(),
        "currentTurnId": audio_manager.current_turn_id,
        "currentPlaybackId": audio_manager.current_playback_id,
    }


@router.post("/speak")
async def speak_text_endpoint(req: SpeakRequest):
    """Routes explicit text speech through the single authorized LisethAudioManager."""
    res = audio_manager.speak(
        text=req.text,
        voice=req.voice or audio_manager.official_voice,
        turn_id=req.turn_id
    )
    return res


@router.get("/config")
async def get_voice_configuration():
    """Returns current TTS + VAD voice configuration."""
    return {
        "ok": True,
        "config": {
            **audio_manager.get_settings(),
            "energyThreshold": voice_engine.energy_threshold,
            "dynamicEnergyThreshold": voice_engine.dynamic_energy_threshold,
            "minSpeechDurationMs": voice_engine.min_speech_duration_ms,
        },
    }


@router.post("/config")
async def update_voice_configuration(req: VoiceConfigRequest):
    """Updates active voice, rate, pitch, volume, and VAD noise threshold."""
    cfg = audio_manager.configure(
        voice=req.voice,
        rate=req.rate,
        pitch=req.pitch,
        volume=req.volume,
    )
    if req.energy_threshold is not None:
        voice_engine.energy_threshold = float(req.energy_threshold)
    if req.dynamic_energy_threshold is not None:
        voice_engine.dynamic_energy_threshold = bool(req.dynamic_energy_threshold)
    return {
        "ok": True,
        "config": {
            **cfg,
            "energyThreshold": voice_engine.energy_threshold,
            "dynamicEnergyThreshold": voice_engine.dynamic_energy_threshold,
        },
    }


@router.post("/calibrate")
async def calibrate_voice_noise_floor(duration_ms: int = 500):
    """Calibrates microphone ambient noise threshold safely."""
    threshold = await asyncio.to_thread(voice_engine.calibrate_noise_floor, max(200, min(2000, duration_ms)))
    return {"ok": True, "energyThreshold": threshold}


@router.post("/toggle")
async def toggle_voice_state():
    """Toggles voice engine between LISTENING, PAUSED, and IDLE."""
    if voice_engine.is_running:
        await asyncio.to_thread(voice_engine.pause)
    elif not await asyncio.to_thread(voice_engine.start):
        raise HTTPException(503, "Micrófono no disponible.")

    return _voice_status()


@router.post("/state")
async def set_voice_state(req: StateChangeRequest):
    """Sets voice assistant state explicitly."""
    target = req.state.upper().strip()
    from app.services.voice_engine import VALID_STATES
    if target not in VALID_STATES:
        raise HTTPException(
            status_code=400,
            detail=f"Estado inválido. Opciones válidas: {sorted(list(VALID_STATES))}"
        )

    if target == "IDLE":
        await asyncio.to_thread(voice_engine.stop)
    elif target == "PAUSED":
        await asyncio.to_thread(voice_engine.pause)
    elif target == "LISTENING":
        if not await asyncio.to_thread(voice_engine.start, allow_remote=req.allow_remote):
            raise HTTPException(503, "Micrófono no disponible.")
        if voice_engine.remote_allowed != req.allow_remote:
            raise HTTPException(409, "Cierra la conversación activa antes de cambiar el permiso de Google.")
    else:
        raise HTTPException(400, "El motor administra las transiciones de procesamiento y reproducción.")

    return _voice_status()


@router.post("/execute")
async def execute_voice_command(req: AudioProcessRequest):
    """
    Direct endpoint to process command text through Hermes AI Orchestrator
    and return structured response, agent metadata, and tools.
    """
    res = await hermes_orchestrator.route_and_execute(
        prompt=req.text,
        session_id=req.session_id or "default_session",
        modality=req.modality or "voice"
    )
    return res


def _decode_wav(data: bytes, allow_remote: bool) -> str:
    import wave
    from app.services.speech_input import transcribe
    try:
        with wave.open(io.BytesIO(data)) as wav:
            if wav.getnchannels() != 1 or wav.getsampwidth() != 2 or not 8000 <= wav.getframerate() <= 48000:
                raise ValueError("Se requiere WAV PCM, mono, de 16 bits.")
            if wav.getnframes() > 30 * wav.getframerate():
                raise ValueError("La grabación supera 30 segundos.")
            rate = wav.getframerate()
            audio = wav.readframes(wav.getnframes())
            if len(audio) != 2 * wav.getnframes():
                raise ValueError("Grabación WAV incompleta.")
    except (EOFError, wave.Error) as exc:
        raise ValueError("WAV inválido.") from exc
    return transcribe(audio, allow_remote=allow_remote, sample_rate=rate)


@router.post("/transcribe")
async def transcribe_audio_file(file: UploadFile = File(...), allow_remote: bool = Form(False)):
    """Transcribe one recording. The chat submits the resulting text once."""
    try:
        data = await file.read(3_000_001)
        if len(data) > 3_000_000:
            raise HTTPException(413, "Grabación demasiado extensa.")
        transcript = await asyncio.to_thread(_decode_wav, data, allow_remote)
        if not transcript:
            return {"ok": False, "error": "No se detectó habla."}
        return {"ok": True, "text": transcript}
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    except (PermissionError, RuntimeError) as exc:
        raise HTTPException(503, str(exc)) from exc
    except (ImportError, OSError) as exc:
        raise HTTPException(503, "Motor de transcripción no disponible.") from exc
    finally:
        await file.close()


@router.get("/agents")
async def get_hermes_agents():
    """Returns catalog of registered Hermes Named Agents."""
    return {"ok": True, "agents": hermes_adapter.list_named_agents()}


@router.get("/skills")
async def get_hermes_skills():
    """Returns catalog of active skills available to Hermes and Liseth."""
    return {"ok": True, "skills": hermes_adapter.list_available_skills()}


@router.get("/gateway")
async def get_omniroute_status():
    """Returns OmniRoute AI Gateway health status and latency telemetry."""
    return {"ok": True, "gateway": omniroute_gateway.get_provider_status()}


@router.get("/diagram")
async def get_architecture_diagram():
    """Returns Mermaid architecture diagram generated via Archify."""
    return {
        "ok": True,
        "voice_pipeline": archify_service.generate_voice_pipeline_diagram(),
        "multiagent": archify_service.generate_hermes_multiagent_diagram(),
        "topology": archify_service.generate_system_topology()
    }


@router.get("/events")
async def voice_events_sse(request: Request):
    """
    Server-Sent Events (SSE) stream for real-time synchronization between the native
    Python voice engine and the Web/Desktop Cyber-HUD.
    """
    queue = voice_engine.subscribe()

    async def event_generator():
        initial = {
            "type": "state_change",
            **_voice_status(),
            "singleVoiceActive": True,
            "officialVoice": audio_manager.get_active_voice(),
        }
        yield f"data: {json.dumps(initial)}\n\n"

        try:
            while True:
                if await request.is_disconnected():
                    break
                try:
                    event_data = await asyncio.wait_for(queue.get(), timeout=20.0)
                    yield f"data: {json.dumps(event_data)}\n\n"
                except asyncio.TimeoutError:
                    yield ": ping\n\n"
        finally:
            voice_engine.unsubscribe(queue)

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        }
    )
