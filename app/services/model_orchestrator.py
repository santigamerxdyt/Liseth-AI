"""
Model Orchestrator Helper for Liseth.
Centralizes:
- Task complexity classification (light / medium / heavy) & economical vs advanced tier selection
- Conversation history compression to avoid sending bloated transcripts unnecessarily
- Concurrent in-flight request deduplication (prevents duplicate parallel LLM calls)
- Incomplete response detection (MAX_TOKENS / length / empty output)
- Provider health snapshot for monitoring
"""
from __future__ import annotations

import asyncio
import hashlib
import logging
import time
from typing import Any, Awaitable, Callable, Dict, List, Optional, Tuple

from app.services.token_optimizer_service import token_optimizer_service

logger = logging.getLogger("jarvis.model_orchestrator")

PROVIDER_MODEL_TIERS: Dict[str, Dict[str, str]] = {
    "gemini": {
        "light": "gemini-2.5-flash",
        "medium": "gemini-2.5-flash",
        "heavy": "gemini-2.5-pro",
    },
    "groq": {
        "light": "llama-3.1-8b-instant",
        "medium": "llama-3.3-70b-versatile",
        "heavy": "llama-3.3-70b-versatile",
    },
    "claude": {
        "light": "claude-3-5-haiku-latest",
        "medium": "claude-3-5-sonnet-latest",
        "heavy": "claude-3-5-sonnet-latest",
    },
    "openai": {
        "light": "gpt-4o-mini",
        "medium": "gpt-4o-mini",
        "heavy": "gpt-4o",
    },
}


class ModelOrchestrator:
    """Coordinates model tiering, context compression, deduplication, and quality guards."""

    def __init__(self) -> None:
        self._inflight: Dict[str, asyncio.Task[Dict[str, Any]]] = {}
        self._lock: Optional[asyncio.Lock] = None
        self.stats: Dict[str, int] = {
            "concurrent_dedups": 0,
            "incomplete_detected": 0,
            "compressed_histories": 0,
            "light_routed": 0,
            "medium_routed": 0,
            "heavy_routed": 0,
        }

    def _get_lock(self) -> asyncio.Lock:
        if self._lock is None:
            self._lock = asyncio.Lock()
        return self._lock

    def classify_task(self, prompt: str) -> str:
        """Maps prompt into 'light', 'medium', or 'heavy' task tiers."""
        text = (prompt or "").strip()
        routing = token_optimizer_service.route_model(text, user_plan="CREATOR")
        complexity = routing.get("complexity", "moderate")
        tier = {"simple": "light", "moderate": "medium", "complex": "heavy"}.get(complexity, "medium")
        lower = text.lower()
        heavy_markers = (
            "arquitectura", "refactor", "diagnostico", "traceback",
            "auditoria", "flujo de caja", "van", "tir", "modelo financiero",
            "multi-agente", "multiagente", "escribe un modulo", "soluciona el error",
        )
        if tier != "heavy" and (len(text) > 700 or any(m in lower for m in heavy_markers)):
            tier = "heavy"
        stat_key = f"{tier}_routed"
        if stat_key in self.stats:
            self.stats[stat_key] += 1
        return tier

    def preferred_model_for(self, provider: str, prompt: str, explicit_model: Optional[str] = None) -> Optional[str]:
        if explicit_model:
            return explicit_model
        tier = self.classify_task(prompt)
        return PROVIDER_MODEL_TIERS.get(provider, {}).get(tier)

    def compress_messages(
        self,
        contents: Optional[List[Dict[str, Any]]],
        max_recent: int = 8,
        max_total_chars: int = 10000,
    ) -> List[Dict[str, Any]]:
        """
        Compresses long conversation histories instead of dumping unbounded turns.
        Preserves recent turns verbatim and summarizes older turns compactly.
        """
        if not contents:
            return []
        if len(contents) <= max_recent:
            total = sum(len(str(c)) for c in contents)
            if total <= max_total_chars:
                return contents

        # Convert Gemini-style contents into role/content pairs for token_optimizer
        normalized: List[Dict[str, str]] = []
        for msg in contents:
            if not isinstance(msg, dict):
                continue
            role = msg.get("role", "user")
            parts = msg.get("parts")
            if isinstance(parts, list):
                txt = " ".join(p.get("text", "") for p in parts if isinstance(p, dict))
            else:
                txt = str(msg.get("content", ""))
            normalized.append({"role": role, "content": txt})

        compressed, _meta = token_optimizer_service.compress_conversation_history(
            normalized,
            max_tokens_budget=2600,
            keep_last_turns=max_recent,
        )
        self.stats["compressed_histories"] += 1

        # Re-emit in Gemini contents structure while trimming oversized single messages
        out: List[Dict[str, Any]] = []
        running_chars = 0
        # Keep from newest backward inside budget if history still large
        for item in reversed(compressed):
            txt = item.get("content", "")
            if len(txt) > 3500:
                txt = txt[:3200] + "\n...[recortado para optimizar contexto]"
            if running_chars + len(txt) > max_total_chars and out:
                continue
            running_chars += len(txt)
            out.append({"role": item.get("role", "user"), "parts": [{"text": txt}]})
        out.reverse()
        return out

    def check_response_completeness(self, result: Optional[Dict[str, Any]]) -> Tuple[bool, str]:
        """
        Validates that an LLM response is non-empty and not silently truncated.
        Returns (is_complete, reason).
        """
        if not isinstance(result, dict):
            self.stats["incomplete_detected"] += 1
            return False, "invalid_payload"

        text = (result.get("text") or "").strip()
        if not text:
            self.stats["incomplete_detected"] += 1
            return False, "empty_text"

        finish_reason = str(result.get("finish_reason") or "").lower()
        if finish_reason in ("max_tokens", "length"):
            self.stats["incomplete_detected"] += 1
            return False, f"truncated_{finish_reason}"

        # Unbalanced markdown code fences indicate cut-off stream on longer technical output
        if len(text) > 250 and text.count("```") % 2 == 1:
            self.stats["incomplete_detected"] += 1
            return False, "unclosed_code_fence"

        return True, "ok"

    def make_call_key(self, prompt: str, forced_brain: Optional[str], extra: str = "") -> str:
        raw = f"{forced_brain or 'auto'}::{(prompt or '').strip()}::{extra}"
        return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:24]

    async def coalesce(
        self,
        key: str,
        factory: Callable[[], Awaitable[Dict[str, Any]]],
    ) -> Dict[str, Any]:
        """
        Coalesces concurrent identical in-flight calls onto one task.
        Sequential calls execute independently so retries/cooldowns behave normally.
        """
        loop = asyncio.get_running_loop()
        task: Optional[asyncio.Task[Dict[str, Any]]] = None
        created = False

        async with self._get_lock():
            existing = self._inflight.get(key)
            if existing is not None and not existing.done() and existing.get_loop() is loop:
                task = existing
                self.stats["concurrent_dedups"] += 1
            else:
                task = asyncio.create_task(factory())
                self._inflight[key] = task
                created = True

        try:
            result = await asyncio.shield(task)
            return dict(result) if isinstance(result, dict) else result
        finally:
            if created:
                async with self._get_lock():
                    if self._inflight.get(key) is task:
                        self._inflight.pop(key, None)


model_orchestrator = ModelOrchestrator()
