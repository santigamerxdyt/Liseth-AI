"""
Compatibility bridge replacing legacy `core.gemini` imports across action modules.
Uses `app.config.settings` (or optional legacy keys file) and Google GenAI / HTTP REST
without hardcoded keys, blocking loops, or crashes on unconfigured APIs.
"""
from __future__ import annotations

import logging
from types import SimpleNamespace
from typing import Any, Optional

from app.config import settings

logger = logging.getLogger("jarvis.legacy_gemini_bridge")


class _LegacyGeminiBridge:
    FAST = "fast"
    SMART = "smart"

    def call(
        self,
        contents: Any,
        tier: str = "fast",
        timeout_ms: int = 30_000,
        config: Any = None,
    ) -> Optional[SimpleNamespace]:
        api_key = (settings.GEMINI_API_KEY or "").strip()
        if not api_key:
            logger.warning("[LegacyGeminiBridge] GEMINI_API_KEY no configurada.")
            return None

        model_name = settings.GEMINI_MODEL or (
            "gemini-2.5-pro" if tier == self.SMART else "gemini-2.5-flash"
        )
        try:
            from google import genai
            from google.genai import types

            http_opts = types.HttpOptions(timeout=max(5_000, int(timeout_ms)))
            with genai.Client(api_key=api_key, http_options=http_opts) as client:
                kwargs = {"model": model_name, "contents": contents}
                if config is not None:
                    kwargs["config"] = config
                resp = client.models.generate_content(**kwargs)
                return SimpleNamespace(text=getattr(resp, "text", "") or "")
        except Exception as exc:
            logger.warning(f"[LegacyGeminiBridge] Fallo llamando a Gemini ({type(exc).__name__}): {exc}")
            return None


gemini = _LegacyGeminiBridge()
