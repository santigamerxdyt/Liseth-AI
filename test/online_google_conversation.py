"""Opt-in live check, intentionally outside normal pytest discovery."""
import datetime
import importlib.util
import json
import os
from pathlib import Path
import sys
import time

from test.test_runtime_local import exercise_voice_conversation

pytest_plugins = ("test.test_runtime_local",)


def test_google_conversation(local, monkeypatch):
    path = Path(os.environ["LISETH_GOOGLE_QA_REPORT"])
    assert Path.cwd().name.startswith("liseth-verificacion-")
    assert os.environ["SDL_AUDIODRIVER"] == "dummy"
    assert os.environ["LISETH_BACKGROUND_ENABLED"] == "false"
    assert not os.environ.get("LISETH_VOSK_MODEL") and not Path("data/models/vosk-model-small-es-0.42").exists()
    assert importlib.util.find_spec("vosk") is None
    import pygame
    import speech_recognition as sr
    from app.services import voice_engine as engine
    from app.services.local_chat import local_chat
    from app.services.speech_input import GOOGLE_SPEECH_ENDPOINT

    truncate_first = os.environ.get("LISETH_QA_TRUNCATE_FIRST_QWEN") == "1"
    report = dict(status="failed", startedUtc=datetime.datetime.now(datetime.timezone.utc).isoformat(),
                  snapshotSha256=os.environ["LISETH_GOOGLE_QA_DIGEST"], source="Windows SAPI",
                  output="SDL dummy", microphone="simulated", provider=GOOGLE_SPEECH_ENDPOINT,
                  speechRecognition=sr.__version__, voskInstalled=False, language="es-CO",
                  transcriptions=[], interruptions=[], voiceAttempts=[], forcedFirstTruncation=truncate_first)
    original = engine.transcribe
    respond = local_chat.respond

    async def measured_response(*args, **kwargs):
        try:
            with monkeypatch.context() as limit:
                if truncate_first and not report["voiceAttempts"]:
                    limit.setattr(local_chat, "MAX_TOKENS", 1)
                answer = await respond(*args, **kwargs)
        except Exception as exc:
            report["modelFailure"] = type(exc).__name__
            if hasattr(exc, "attempts"):
                report["failedAttempts"] = exc.attempts
            raise
        report.setdefault("responseTokens", []).append(answer["usage"]["output"])
        report["voiceAttempts"].append(answer["voiceAttempts"])
        return answer

    def measured_transcribe(pcm, allow_remote):
        calls = report["transcriptions"]
        if allow_remote is not True or len(calls) >= 5:
            report["requestBlocked"] = "missing_consent" if not allow_remote else "five_request_limit"
            raise AssertionError("Solicitud fuera de la prueba autorizada.")
        entry = dict(duringPlayback=bool(engine.voice_engine.is_speaking and pygame.mixer.music.get_busy()))
        calls.append(entry)
        start = time.monotonic()
        try:
            entry["text"] = original(pcm, allow_remote)
            return entry["text"]
        finally:
            entry["seconds"] = round(time.monotonic() - start, 3)

    monkeypatch.setattr(engine, "transcribe", measured_transcribe)
    monkeypatch.setattr(local_chat, "respond", measured_response)
    try:
        exercise_voice_conversation(local, monkeypatch, google_report=report)
        assert "requestBlocked" not in report and len(report["responseTokens"]) == 3
        assert all(turn[-1]["finish"] == "stop" for turn in report["voiceAttempts"])
        if truncate_first:
            first, retry = report["voiceAttempts"][0]
            assert first == {"finish": "length", "tokens": 1, "limit": 1}
            assert retry["finish"] == "stop" and retry["tokens"] > 1
        assert [c["duringPlayback"] for c in report["transcriptions"]] == [False, True, False, True, False]
        assert "silencio" in engine.normalize_text(report["transcriptions"][1]["text"])
        assert "basta ya" in engine.normalize_text(report["transcriptions"][3]["text"])
        assert "aifc" not in sys.modules and "vosk" not in sys.modules
        report["status"] = "passed"
    except Exception as exc:
        report["failureType"] = type(exc).__name__
        raise
    finally:
        report.update(aifcLoaded="aifc" in sys.modules, voskLoaded="vosk" in sys.modules,
                      finishedUtc=datetime.datetime.now(datetime.timezone.utc).isoformat())
        with path.open("x", encoding="utf-8") as output:
            json.dump(report, output, indent=2, ensure_ascii=False)
            output.write("\n")
