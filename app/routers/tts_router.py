"""
TTS API Router for JARVIS / Liseth.
Streams WAV/MP3 audio for requested text and exposes verified voice catalog & licensing metadata.
"""
import asyncio
import logging
from typing import Any, Dict, List, Literal
from pydantic import BaseModel, Field
from fastapi import APIRouter, HTTPException, Query, Response
from app.services.local_speech import list_local_voices
from app.services.tts_service import synthesize_local, synthesize_speech

logger = logging.getLogger("jarvis.tts_router")

router = APIRouter(prefix="/api", tags=["tts"])


VERIFIED_VOICE_CATALOG: List[Dict[str, Any]] = [
    {
        "id": "windows",
        "name": "Microsoft Helena Desktop (Español - Voz Local Windows)",
        "provider": "windows",
        "gender": "Female",
        "lang": "es-ES",
        "offline": True,
        "recommended": True,
        "cost": "Gratuita en equipo con licencia Windows válida (sin API ni pagos recurrentes)",
        "license": "Incluida con Windows SAPI5 para ejecución local en escritorio; no redistribuible fuera del SO.",
        "notes": "Cero latencia de red, estable 24/7 sin internet.",
    },
    {
        "id": "es-MX-DaliaNeural",
        "name": "Dalia Neural (Español México - Dulce y Expresiva)",
        "provider": "edge",
        "gender": "Female",
        "lang": "es-MX",
        "offline": False,
        "recommended": True,
        "cost": "Sin tarifa mediante cliente edge-tts (requiere conexión a Internet)",
        "license": "Wrapper edge-tts (LGPL-3.0) contra servicio público Web Read Aloud de Microsoft; sin garantía SLA ni licencia comercial explícita.",
        "notes": "Entonación muy humana cuando hay conexión a Internet.",
    },
    {
        "id": "es-CO-SalomeNeural",
        "name": "Salomé Neural (Español Colombia - Clara y Cálida)",
        "provider": "edge",
        "gender": "Female",
        "lang": "es-CO",
        "offline": False,
        "recommended": False,
        "cost": "Sin tarifa mediante cliente edge-tts (requiere conexión a Internet)",
        "license": "Wrapper edge-tts (LGPL-3.0) contra endpoint web público de Microsoft; sujeto a disponibilidad online.",
        "notes": "Acento colombiano natural para entorno diario.",
    },
]

OPEN_SOURCE_OPTIONAL_ENGINES: List[Dict[str, Any]] = [
    {
        "id": "kokoro-onnx",
        "voice_example": "ef_dora (Español femenino)",
        "license": "Apache 2.0 (código y pesos)",
        "installed": False,
        "ram_estimate": "~350 MB en inferencia CPU ONNX",
        "notes": "Alternativa 100% open-source comercialmente permisible; requiere descargar pesos ONNX y runtime espeak-ng.",
    },
    {
        "id": "piper-tts",
        "voice_example": "es_AR-daniela-high / es_ES-mls_10246-low",
        "license": "Motor GPL-3.0-or-later (piper1-gpl); revisar licencia individual por dataset de voz",
        "installed": False,
        "ram_estimate": "~120-220 MB CPU",
        "notes": "Muy ligero y 100% offline tras descargar modelo .onnx/.onnx.json.",
    },
]


class SpeechRequest(BaseModel):
    text: str = Field(min_length=1, max_length=2000)
    voice: str = Field(default="es-CO-SalomeNeural", max_length=100)
    provider: Literal["windows", "edge"] = "windows"
    rate: str = Field(default="+0%", pattern=r"^[+-]?\d{1,3}%$")
    pitch: str = Field(default="+0Hz", pattern=r"^[+-]?\d{1,3}Hz$")
    volume: float = Field(default=1.0, ge=0.0, le=1.0)


@router.get("/tts/voices")
async def get_available_tts_voices():
    """Returns verified local and optional remote female voices plus honest license/free-tier notes."""
    local_tokens = await asyncio.to_thread(list_local_voices)
    return {
        "ok": True,
        "voices": VERIFIED_VOICE_CATALOG,
        "localTokens": local_tokens,
        "openSourceAlternatives": OPEN_SOURCE_OPTIONAL_ENGINES,
    }


@router.post("/tts")
async def render_speech(req: SpeechRequest):
    try:
        from app.ops.runtime import ACTIVE
        if req.provider == "windows" or (ACTIVE and ACTIVE["voice"] == "local"):
            render = synthesize_local(req.text, req.rate, req.pitch, volume=int(round(req.volume * 100)))
            media_type = "audio/wav"
        else:
            render = synthesize_speech(text=req.text, voice=req.voice, rate=req.rate, pitch=req.pitch)
            media_type = "audio/mpeg"
        audio = await asyncio.wait_for(render, timeout=30)
        if not audio:
            raise RuntimeError("El proveedor no devolvió audio.")
    except Exception as exc:
        logger.warning("Síntesis %s fallida (%s).", req.provider, type(exc).__name__)
        raise HTTPException(503, "Síntesis de voz no disponible para el proveedor seleccionado.") from exc
    return Response(audio, media_type=media_type, headers={"Cache-Control": "no-store"})


@router.get("/tts")
async def tts_endpoint(
    text: str = Query(..., min_length=1, max_length=2000),
    voice: str = Query("es-CO-SalomeNeural", max_length=100),
    rate: str = Query("+0%", pattern=r"^[+-]?\d{1,3}%$"),
    pitch: str = Query("+10Hz", pattern=r"^[+-]?\d{1,3}Hz$"),
    provider: Literal["windows", "edge"] = "edge",
    volume: float = Query(1.0, ge=0.0, le=1.0),
):
    return await render_speech(
        SpeechRequest(text=text, voice=voice, rate=rate, pitch=pitch, provider=provider, volume=volume)
    )
