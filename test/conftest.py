import os

# Prevent background internet polling during tests in sandboxed environment
os.environ["TELEGRAM_BOT_TOKEN"] = ""

from app.services.heartbeat_service import heartbeat_service
from app.services.telegram_service import telegram_service

heartbeat_service.start = lambda: None
telegram_service.start = lambda: None

import pytest


@pytest.fixture
def simulated_voice_io(monkeypatch):
    import importlib
    import io
    import wave
    from unittest.mock import AsyncMock, MagicMock
    from app.services.voice_engine import voice_engine

    audio = importlib.import_module("app.services.audio_manager")
    microphone = MagicMock()
    monkeypatch.setattr("sounddevice.InputStream", microphone)
    monkeypatch.setenv("SDL_AUDIODRIVER", "dummy")
    monkeypatch.setattr(voice_engine, "_play_tone", lambda *args: None)
    wav = io.BytesIO()
    with wave.open(wav, "wb") as writer:
        writer.setparams((1, 2, 16000, 0, "NONE", ""))
        writer.writeframes(bytes(16000))
    monkeypatch.setattr(audio, "synthesize_local", AsyncMock(return_value=wav.getvalue()))
    yield microphone
    voice_engine.stop()
    worker = audio.audio_manager._playback_thread
    if worker:
        worker.join(timeout=3)
        assert not worker.is_alive()
    audio.audio_manager.shutdown()


@pytest.fixture
def signed_webhook(monkeypatch):
    import hashlib
    import hmac
    import json
    import secrets
    import time
    from app.config import settings
    secret = secrets.token_hex(32)
    monkeypatch.setattr(settings, "STRIPE_WEBHOOK_SECRET", secret)

    def send(client, payload):
        body = json.dumps(payload).encode("utf-8")
        stamp = str(int(time.time()))
        digest = hmac.new(secret.encode(), stamp.encode() + b"." + body, hashlib.sha256).hexdigest()
        return client.post("/api/saas/billing/webhook", content=body, headers={
            "Content-Type": "application/json", "Stripe-Signature": f"t={stamp},v1={digest}",
        })
    return send

@pytest.fixture
def offline_accounting(monkeypatch):
    """Legacy plan, loyalty and ledger scenarios start AFTER external settlement.
    A test-only boundary. These assertions do not verify a payment provider.
    """
    import importlib
    billing = importlib.import_module("app.services.saas_service")
    monkeypatch.setattr(billing, "_require_receipt", lambda *a, **kw: None)
    monkeypatch.setattr(billing, "_checkout_event", lambda event: event["data"]["object"])
