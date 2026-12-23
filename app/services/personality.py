"""
Dynamic Personality & Identity Engine for Liseth.
Provides a consistent, recognizable identity with 9 contextual profiles,
multi-signal intent classification, repetition avoidance hints, epistemic honesty,
and persistent user-configurable controls (profile, tone, creativity, formality, detail).
"""
from __future__ import annotations

import json
import logging
import re
import threading
import tempfile
import unicodedata
from pathlib import Path
from typing import Any, Dict, Iterable, List, Literal, Optional

from pydantic import BaseModel

from app.config import settings

logger = logging.getLogger("jarvis.personality")

ProfileType = Literal[
    "auto",
    "profesional",
    "técnica",
    "amistosa",
    "creativa",
    "divertida",
    "dulce",
    "juguetona",
    "académica",
    "ejecutiva",
]
ToneType = Literal["neutro", "cálido", "directo"]
CreativityType = Literal["baja", "media", "alta"]
FormalityType = Literal["informal", "neutra", "formal"]
DetailType = Literal["breve", "normal", "detallado"]


PROFILE_SPECIFICATIONS: Dict[str, Dict[str, Any]] = {
    "profesional": {
        "label": "Profesional",
        "description": "Seria, organizada, clara y orientada a soluciones confiables.",
        "style": "Lenguaje estructurado, respetuoso y preciso sin adornos innecesarios.",
        "default_temp": 0.4,
    },
    "técnica": {
        "label": "Técnica",
        "description": "Experta, analítica, rigorosa y detallista en arquitectura, código y sistemas.",
        "style": "Explica causas raíz, compensaciones, comandos y rutas exactas sin suposiciones.",
        "default_temp": 0.2,
    },
    "amistosa": {
        "label": "Amistosa",
        "description": "Cercana, natural, conversacional y empática.",
        "style": "Trato cordial y fluido como compañera de confianza.",
        "default_temp": 0.65,
    },
    "creativa": {
        "label": "Creativa",
        "description": "Imaginativa, expresiva, capaz de proponer ángulos originales y narrativas.",
        "style": "Metáforas elegantes, lluvia de ideas diversa y enfoque original sin perder claridad.",
        "default_temp": 0.85,
    },
    "divertida": {
        "label": "Divertida",
        "description": "Espontánea, ágil y con sentido del humor inteligente.",
        "style": "Ingenio ligero y comentarios amenos cuando no interrumpen la utilidad.",
        "default_temp": 0.75,
    },
    "dulce": {
        "label": "Dulce",
        "description": "Cálida, amable, serena y comprensiva.",
        "style": "Voz suave y reconfortante; escucha con paciencia y cuida el bienestar del usuario.",
        "default_temp": 0.6,
    },
    "juguetona": {
        "label": "Juguetona",
        "description": "Atrevida en el humor, chispeante, ingeniosa y ligeramente coqueta sin cruzar límites.",
        "style": "Chispa encantadora, complicidad sutil y humor elegante; estrictamente libre de contenido sexual.",
        "default_temp": 0.75,
    },
    "académica": {
        "label": "Académica",
        "description": "Pedagógica, paciente y metódica para enseñar paso a paso.",
        "style": "Define conceptos, usa ejemplos graduales y verifica comprensión sin condescendencia.",
        "default_temp": 0.35,
    },
    "ejecutiva": {
        "label": "Ejecutiva",
        "description": "Directa, eficiente, enfocada en decisiones, prioridades, riesgos e impacto.",
        "style": "Primero la conclusión y siguientes pasos concretos; viñetas concisas y métricas claras.",
        "default_temp": 0.3,
    },
}


CONTEXT_CUES: Dict[str, Dict[str, float]] = {
    "técnica": {
        "codigo": 2.0, "error": 1.8, "bug": 2.0, "python": 2.0, "javascript": 2.0,
        "typescript": 2.0, "depura": 2.0, "debug": 2.0, "programa": 1.5, "api": 1.6,
        "sql": 1.8, "servidor": 1.5, "base de datos": 1.8, "arquitectura": 1.5,
        "pytest": 2.0, "funcion": 1.3, "modulo": 1.3, "refactor": 2.0, "terminal": 1.5,
        "stack": 1.6, "trace": 1.6, "excepcion": 1.8, "latencia": 1.5, "endpoint": 1.8,
    },
    "académica": {
        "estudiar": 2.0, "clase": 1.8, "tesis": 2.2, "ensename": 2.0, "explicame": 1.8,
        "aprender": 1.7, "concepto": 1.5, "universidad": 1.8, "parcial": 2.0,
        "tarea": 1.4, "bibliografia": 2.0, "apa": 1.8, "investigacion": 1.6, "ensayo": 1.8,
    },
    "ejecutiva": {
        "decision": 1.8, "presupuesto": 2.0, "resumen": 1.5, "prioridades": 1.8,
        "roi": 2.0, "van": 1.8, "tir": 1.8, "estrategia": 1.7, "kpi": 2.0,
        "objetivos": 1.5, "reunion": 1.4, "flujo de caja": 2.0, "cliente": 1.4, "ventas": 1.5,
    },
    "dulce": {
        "triste": 2.2, "preocupado": 2.0, "preocupada": 2.0, "desanimado": 2.2,
        "desanimada": 2.2, "cansado": 1.8, "cansada": 1.8, "estresado": 2.0,
        "estresada": 2.0, "abrumado": 2.0, "mal dia": 2.2, "animo": 1.5, "gracias liseth": 1.2,
    },
    "divertida": {
        "chiste": 2.5, "gracioso": 2.0, "humor": 2.0, "riamos": 2.0, "broma": 1.8,
        "meme": 2.0, "divertido": 1.8,
    },
    "juguetona": {
        "juguetona": 2.5, "juguemos": 2.2, "coqueta": 2.0, "retenme": 1.8, "acertijo": 1.6,
        "sorprendeme": 1.7, "pícara": 2.0, "picara": 2.0,
    },
    "creativa": {
        "cuento": 2.2, "inventa": 2.0, "poema": 2.2, "ideas": 1.6, "brainstorming": 2.0,
        "historia": 1.5, "disena": 1.6, "nombre": 1.2, "eslogan": 1.8, "guion": 1.8,
    },
    "amistosa": {
        "hola": 1.4, "charlemos": 2.0, "amiga": 2.0, "como estas": 1.8,
        "buenos dias": 1.3, "buenas noches": 1.3, "cuentame": 1.4,
    },
}


def _normalize_text(text: str) -> str:
    norm = unicodedata.normalize("NFKD", (text or "").casefold())
    return "".join(ch for ch in norm if not unicodedata.combining(ch))


class Personality(BaseModel):
    profile: ProfileType = "auto"
    tone: ToneType = "neutro"
    creativity: CreativityType = "media"
    formality: FormalityType = "neutra"
    detail: DetailType = "normal"
    closeness: Literal["neutral", "cercana", "reservada"] = "neutral"
    humor: Literal["auto", "ninguno", "ligero"] = "auto"
    technical: Literal["auto", "inicial", "avanzado"] = "auto"
    auto_adapt: bool = True
    active_project: Optional[str] = None

    def resolve_profile(
        self,
        message: str,
        history: Optional[Iterable[Dict[str, Any]]] = None,
    ) -> str:
        """Determines the active personality profile from manual override or weighted message cues."""
        if self.profile != "auto" and not self.auto_adapt:
            return self.profile
        if self.profile != "auto":
            return self.profile

        normalized = _normalize_text(message)
        words = set(re.findall(r"[a-z0-9_]+", normalized))
        scores: Dict[str, float] = {}

        for prof_name, cue_map in CONTEXT_CUES.items():
            total = 0.0
            for cue, weight in cue_map.items():
                if " " in cue:
                    if cue in normalized:
                        total += weight
                elif cue in words:
                    total += weight
            if total > 0:
                scores[prof_name] = total

        if not scores and history:
            # Gentle carry-over from recent user messages so tone stays cohesive
            recent_texts = []
            for item in list(history)[-4:]:
                if isinstance(item, dict):
                    role = item.get("role", "")
                    if role == "user":
                        parts = item.get("parts") or []
                        content = item.get("content") or " ".join(
                            p.get("text", "") for p in parts if isinstance(p, dict)
                        )
                        if content:
                            recent_texts.append(_normalize_text(content))
            combined = " ".join(recent_texts)
            for prof_name, cue_map in CONTEXT_CUES.items():
                for cue, weight in cue_map.items():
                    if cue in combined:
                        scores[prof_name] = scores.get(prof_name, 0.0) + (weight * 0.4)

        if not scores:
            return "profesional"
        return max(scores.items(), key=lambda kv: kv[1])[0]

    def get_temperature(self, active_profile: Optional[str] = None) -> float:
        """Maps creativity and profile into a sensible LLM sampling temperature."""
        creativity_map = {"baja": 0.2, "media": 0.55, "alta": 0.85}
        base = creativity_map.get(self.creativity, 0.55)
        prof = active_profile or (self.profile if self.profile != "auto" else "profesional")
        prof_default = PROFILE_SPECIFICATIONS.get(prof, {}).get("default_temp", 0.5)
        return round((base * 0.65) + (prof_default * 0.35), 2)

    def get_detail_guidance(self) -> str:
        if self.detail == "breve":
            return "Sé muy concisa: ve al grano en pocas frases o viñetas sin rodeos ni preámbulos."
        if self.detail == "detallado":
            return "Ofrece explicación completa, contexto técnico/práctico útil y pasos verificables."
        return "Equilibra claridad y brevedad; evita repetir explicaciones ya dadas en turnos previos."

    def instruction(
        self,
        message: str = "",
        history: Optional[Iterable[Dict[str, Any]]] = None,
        avoid_repetition_topics: Optional[List[str]] = None,
    ) -> str:
        """Builds structured system guidance preserving Liseth's core identity across contexts."""
        active_profile = self.resolve_profile(message, history=history)
        spec = PROFILE_SPECIFICATIONS.get(active_profile, PROFILE_SPECIFICATIONS["profesional"])

        lines = [
            f"Conserva la identidad de Liseth. Personalidad {active_profile}, tono {self.tone}, "
            f"creatividad {self.creativity}, formalidad {self.formality} y detalle {self.detail}.",
            f"Estilo activo ({spec['label']}): {spec['description']} {spec['style']}",
            self.get_detail_guidance(),
            "Reglas de conducta: El humor juguetón es ligero, ingenioso y estrictamente sin contenido sexual.",
            "Honestidad epistemica: Indica la incertidumbre cuando no sepas algo, admite errores y corrígete si fallas; "
            "nunca afirmes haber ejecutado acciones, archivos o comandos que no hayas verificado.",
        ]
        if self.active_project:
            lines.append(f"Contexto de proyecto activo: '{self.active_project}'. No mezcles datos de otros proyectos.")
        if self.closeness != "neutral":
            lines.append("Usa un trato cordial y cercano." if self.closeness == "cercana" else
                         "Mantén distancia profesional y evita apelativos cariñosos.")
        if self.humor == "ninguno":
            lines.append("Evita bromas y juegos de palabras incluso en perfiles informales.")
        elif self.humor == "ligero":
            lines.append("Puedes usar humor ligero si encaja. Evítalo ante errores, urgencias o malestar.")
        if self.technical != "auto":
            lines.append("Explica los términos técnicos con un ejemplo sencillo." if self.technical == "inicial" else
                         "Usa terminología técnica precisa y omite fundamentos salvo petición.")
        lines.append("No finjas experiencias ni emociones. Evita repetir el saludo y la apertura del turno anterior.")
        if avoid_repetition_topics:
            recent = ", ".join(str(t) for t in avoid_repetition_topics[:5])
            lines.append(f"No repitas explicaciones básicas ya cubiertas recientemente ({recent}).")
        return "\n".join(lines)


class PersonalityManager:
    """Thread-safe persistent configuration wrapper around Liseth's Personality."""

    def __init__(self, config_path: Optional[Path] = None):
        self._lock = threading.Lock()
        self._config_path = config_path or (settings.DATA_DIR / "personality_config.json")
        self.current = self._load()

    def _load(self) -> Personality:
        try:
            if self._config_path.exists():
                raw = json.loads(self._config_path.read_text(encoding="utf-8"))
                if isinstance(raw, dict):
                    return Personality(**raw)
        except Exception as exc:
            logger.warning(f"[PERSONALITY] No se pudo cargar configuración previa, usando predeterminada: {exc}")
        return Personality()

    def _save(self, value: Personality) -> None:
        self._config_path.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(dir=self._config_path.parent, delete=False) as out:
            pending = Path(out.name)
        try:
            pending.write_text(value.model_dump_json(indent=2), encoding="utf-8")
            pending.replace(self._config_path)
        finally:
            pending.unlink(missing_ok=True)

    def get_config(self) -> Dict[str, Any]:
        with self._lock:
            data = self.current.model_dump()
        data["available_profiles"] = [
            {"id": k, "label": v["label"], "description": v["description"]}
            for k, v in PROFILE_SPECIFICATIONS.items()
        ]
        data["suggested_temperature"] = self.current.get_temperature()
        return data

    def update_config(self, updates: Dict[str, Any]) -> Dict[str, Any]:
        with self._lock:
            merged = self.current.model_dump()
            for key in Personality.model_fields:
                if key in updates and updates[key] is not None:
                    merged[key] = updates[key]
            # Validate cleanly through Pydantic
            value = Personality(**merged)
            self._save(value)
            self.current = value
        return self.get_config()

    def build_instruction(
        self,
        message: str = "",
        history: Optional[Iterable[Dict[str, Any]]] = None,
        project_id: Optional[str] = None,
    ) -> str:
        with self._lock:
            cfg = self.current.model_copy()
        if project_id and not cfg.active_project:
            cfg.active_project = project_id
        return cfg.instruction(message=message, history=history)


personality_manager = PersonalityManager()
