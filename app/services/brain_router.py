"""
BrainRouter - Autonomous Self-Healing Dual Brain Architecture.
Primary Brain: Google Gemini with Dynamic Live Auto-Discovery, Exponential Backoff, and Self-Healing.
Fallback Brain: Anthropic Claude
"""
import asyncio
import hashlib
import json
import logging
import os
import re
import time
import unicodedata
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple
import httpx
from app.config import settings
from app.services.action_dispatcher import action_dispatcher, SYSTEM_TOOL_DECLARATIONS
from app.services.local_chat import IncompleteLocalResponse, local_chat

logger = logging.getLogger("jarvis.brain")

DEFAULT_RATES = {
    "qwen-local-default": {"input_per_1k": 0, "output_per_1k": 0},
    "gemini-2.5-flash": {"input_per_1k": 0.0001, "output_per_1k": 0.0004},
    "gemini-2.0-flash": {"input_per_1k": 0.0001, "output_per_1k": 0.0004},
    "gemini-1.5-flash": {"input_per_1k": 0.000075, "output_per_1k": 0.0003},
    "gemini-2.5-flash-lite": {"input_per_1k": 0.000075, "output_per_1k": 0.0003},
    "gemini-flash-latest": {"input_per_1k": 0.0001, "output_per_1k": 0.0004},
    "gemini-3-flash-preview": {"input_per_1k": 0.0001, "output_per_1k": 0.0004},
    "gemini-3.1-flash-lite": {"input_per_1k": 0.000075, "output_per_1k": 0.0003},
    "gemini-3.5-flash-lite": {"input_per_1k": 0.000075, "output_per_1k": 0.0003},
    "gemini-3.5-flash": {"input_per_1k": 0.0001, "output_per_1k": 0.0004},
    "gemini-3.8-flash": {"input_per_1k": 0.0001, "output_per_1k": 0.0004},
    "gemini-3.7-flash": {"input_per_1k": 0.0001, "output_per_1k": 0.0004},
    "gemini-default": {"input_per_1k": 0.0001, "output_per_1k": 0.0004},
    "claude-default": {"input_per_1k": 0.003, "output_per_1k": 0.015},
    "groq-default": {"input_per_1k": 0.0005, "output_per_1k": 0.0008},
    "openai-default": {"input_per_1k": 0.00015, "output_per_1k": 0.0006},
    "ollama-default": {"input_per_1k": 0.0, "output_per_1k": 0.0},
}

# Ranked active candidates for Gemini in order of availability and speed
GEMINI_PRIORITY_MODELS = [
    "gemini-3.1-flash-lite",
    "gemini-2.5-flash",
    "gemini-2.0-flash",
    "gemini-2.5-flash-lite",
    "gemini-1.5-flash",
    "gemini-flash-latest",
]


# Precompiled regexes for sub-millisecond intent matching
_RE_WAKE_FILLERS = re.compile(r"^(?:oye\s+|hola\s+|hey\s+)?(?:liseth|liceth|jarvis)[,\s:]*", re.IGNORECASE)
_RE_POLITE_FILLERS = re.compile(r"^(?:por favor\s+|puedes\s+|podrias\s+|me puedes\s+|me podrias\s+)", re.IGNORECASE)
_RE_PUNCT = re.compile(r"[¿?¡!.,;:\"']")
_RE_VOL_SET = re.compile(r"^(?:pon|poner|ajusta|ajustar|cambia|cambiar|fija|fijar)?\s*(?:el\s+)?(?:volumen|sonido)\s+(?:al|en)?\s*(\d{1,3})%?$")
_RE_VOL_UP = re.compile(r"^(?:sube|subir|aumenta|aumentar|mas|subele al)\s+(?:el\s+)?(?:volumen|sonido|audio)")
_RE_VOL_DOWN = re.compile(r"^(?:baja|bajar|disminuye|disminuir|menos|bajale al)\s+(?:el\s+)?(?:volumen|sonido|audio)")
_RE_VOL_MUTE = re.compile(r"^(?:silencia|silenciar|mute|mutear|quitar el sonido|quita el sonido|desactiva el audio|desactivar el sonido|sin sonido|quitar sonido|quita el audio)")
_RE_BRIGHT_UP = re.compile(r"^(?:sube|subir|aumenta|aumentar|mas)\s+(?:el\s+)?brillo")
_RE_BRIGHT_DOWN = re.compile(r"^(?:baja|bajar|disminuye|disminuir|menos)\s+(?:el\s+)?brillo")
_RE_YT = re.compile(r"^(?:reproduce|reproducir|pon|poner|toca|tocar|escuchar)\s+(?:el video\s+|la cancion\s+|musica\s+|video\s+|en youtube\s+)?(.+)$")
_RE_OPEN_APP = re.compile(r"^(?:abre|abrir|ejecuta|ejecutar|inicia|iniciar|lanza|lanzar)\s+(?:el\s+|la\s+|los\s+|las\s+|un\s+|una\s+|app\s+|programa\s+|aplicacion\s+)?(.+)$")


def detect_direct_intent(user_text: str) -> Optional[Tuple[str, Dict[str, Any], str]]:
    """
    Detects deterministic Windows host automation commands with 0ms latency:
    - App launching ('abre calculadora', 'abrir chrome', 'inicia spotify')
    - Sound/volume ('sube el volumen', 'silencia', 'volumen al 50%')
    - Screen/brightness ('captura de pantalla', 'pantalla completa', 'sube el brillo')
    - System state ('como esta mi pc', 'rendimiento', 'bloquea la pantalla')
    - Media playback ('reproduce queen', 'pausa el video')
    - Undo ('deshacer')

    Returns:
        (tool_name, tool_args, friendly_reply) or None
    """
    if not user_text or not isinstance(user_text, str):
        return None

    raw = user_text.strip()
    # Remove leading conversational filler / wake words
    cleaned = _RE_WAKE_FILLERS.sub("", raw).strip()
    cleaned = _RE_POLITE_FILLERS.sub("", cleaned).strip()

    # Normalized for accent-insensitive matching
    norm = "".join(c for c in unicodedata.normalize('NFKD', cleaned) if not unicodedata.combining(c)).lower().strip()
    norm = _RE_PUNCT.sub("", norm).strip()

    if not norm:
        return None

    # 1. Volume Set: "volumen al 50", "pon el volumen al 80%", "volumen 30"
    m_vol_set = _RE_VOL_SET.match(norm)
    if m_vol_set:
        val = m_vol_set.group(1)
        return (
            "computer_settings",
            {"action": "volume_set", "value": val, "description": cleaned},
            f"He ajustado el volumen de su equipo al {val}%, señor Santiago."
        )

    # 2. Volume Up: "sube el volumen", "aumenta el volumen", "mas volumen", "sube sonido"
    if _RE_VOL_UP.search(norm) or norm in ["mas volumen", "sube volumen", "subir volumen", "volumen arriba", "volumen mas alto"]:
        return (
            "computer_settings",
            {"action": "volume_up", "description": cleaned},
            "He subido el volumen de su equipo, señor Santiago."
        )

    # 3. Volume Down: "baja el volumen", "disminuye el volumen", "menos volumen", "baja sonido"
    if _RE_VOL_DOWN.search(norm) or norm in ["menos volumen", "baja volumen", "bajar volumen", "volumen abajo", "volumen mas bajo"]:
        return (
            "computer_settings",
            {"action": "volume_down", "description": cleaned},
            "He bajado el volumen de su equipo, señor Santiago."
        )

    # 3b. Stop Speaking / Silence Assistant: "cállate", "silencio", "deja de hablar", "para de hablar"
    _STOP_SPEAKING_EXACT = {
        "callate", "cállate", "callate ya", "cállate ya", "deja de hablar",
        "para de hablar", "no hables mas", "no hables", "silencio liseth",
        "callate liseth", "liseth callate", "liseth cállate", "stop liseth",
        "para liseth", "basta liseth", "detente liseth", "shh", "shhh",
        "callese", "cállese", "para ya", "basta ya", "silencio ya",
        "deten la voz", "para la voz", "deja de decirme", "para de decirme"
    }
    if norm in _STOP_SPEAKING_EXACT or any(norm == p or norm.startswith(p + " ") or norm.endswith(" " + p) for p in ["callate", "cállate", "deja de hablar", "para de hablar"]):
        return (
            "stop_speaking",
            {"action": "stop_speaking", "description": cleaned},
            "En silencio, señor Santiago."
        )

    # 4. Volume Mute: "silencia", "silenciar", "mute", "mutear", "silencia el equipo", "quita el sonido"
    if _RE_VOL_MUTE.search(norm) or norm in ["silencio", "mute", "mutear", "silenciar", "silencia"]:
        return (
            "computer_settings",
            {"action": "volume_mute", "description": cleaned},
            "He silenciado el audio de su equipo, señor Santiago."
        )

    # 5. Brightness Up: "sube el brillo", "aumenta el brillo", "mas brillo"
    if _RE_BRIGHT_UP.search(norm) or norm in ["mas brillo", "sube brillo", "subir brillo", "brillo alto"]:
        return (
            "computer_settings",
            {"action": "brightness_up", "description": cleaned},
            "He aumentado el brillo de su pantalla, señor Santiago."
        )

    # 6. Brightness Down: "baja el brillo", "disminuye el brillo", "menos brillo"
    if _RE_BRIGHT_DOWN.search(norm) or norm in ["menos brillo", "baja brillo", "bajar brillo", "brillo bajo"]:
        return (
            "computer_settings",
            {"action": "brightness_down", "description": cleaned},
            "He reducido el brillo de su pantalla, señor Santiago."
        )

    # 7. Screenshot: "captura de pantalla", "pantallazo", "toma una captura"
    if any(k in norm for k in ["captura de pantalla", "pantallazo", "toma una captura", "tomar una captura", "haz una captura", "hacer una captura", "screenshot"]):
        return (
            "computer_settings",
            {"action": "take_screenshot", "description": cleaned},
            "He tomado una captura de pantalla y la he guardado en sus imágenes, señor Santiago."
        )

    # 8. Fullscreen: "pantalla completa", "modo pantalla completa"
    if "pantalla completa" in norm or norm in ["f11", "pantalla grande"]:
        return (
            "computer_settings",
            {"action": "full_screen", "description": cleaned},
            "He activado el modo de pantalla completa, señor Santiago."
        )

    # 9. Minimize / Desktop: "muestra el escritorio", "ir al escritorio", "minimiza todo"
    if any(k in norm for k in ["mostrar escritorio", "muestra el escritorio", "ver el escritorio", "ir al escritorio", "minimiza todo", "minimizar todo", "minimiza las ventanas", "minimizar ventanas", "minimiza la ventana"]):
        return (
            "computer_settings",
            {"action": "minimize_window", "description": cleaned},
            "He minimizado las ventanas y le muestro su escritorio, señor Santiago."
        )

    # 10. Maximize Window: "maximiza la ventana"
    if any(k in norm for k in ["maximiza la ventana", "maximizar la ventana", "maximiza ventana", "maximizar ventana"]):
        return (
            "computer_settings",
            {"action": "maximize_window", "description": cleaned},
            "He maximizado la ventana activa, señor Santiago."
        )

    # 11. Shutdown / Exit Liseth App: "cierra tu aplicacion", "cierra tu programa", "cierra liseth", "apagate"
    if any(k in norm for k in [
        "cierra tu aplicacion", "cierra tu aplicación", "cerrar tu aplicacion", "cerrar tu aplicación",
        "cierra tu programa", "cerrar tu programa", "cierra el programa", "cerrar el programa",
        "cierra tu ventana", "cerrar tu ventana",
        "cierra la aplicacion de liseth", "cierra la aplicación de liseth",
        "cierra la aplicacion", "cierra la aplicación", "cerrar la aplicacion", "cerrar la aplicación",
        "cierra el asistente", "cerrar el asistente",
        "cierra liseth", "cerrar liseth",
        "apagate liseth", "apágate liseth", "apagate", "apágate",
        "apaga el asistente", "apagar el asistente", "apaga el programa", "apagar el programa",
        "apaga tu programa", "apagar tu programa", "apaga tu aplicacion", "apagar tu aplicacion",
        "deten tu programa", "detén tu programa", "deten la aplicacion", "detén la aplicación",
        "detener tu programa", "detener la aplicacion", "detener el programa", "deten el programa",
        "salir de liseth", "sal de la aplicacion", "sal de la aplicación", "termina tu ejecucion", "termina tu ejecución"
    ]):
        return (
            "shutdown_app",
            {"delay_seconds": 2.0},
            "Hasta luego, señor Santiago. Ha sido un placer asistirle hoy. Cerrando la aplicación y deteniendo todos los servicios..."
        )

    # 12. Close Window: "cierra la ventana"
    if any(k in norm for k in ["cierra la ventana", "cerrar ventana", "cierra esta ventana", "cerrar esta ventana"]):
        return (
            "computer_settings",
            {"action": "close_window", "description": cleaned},
            "He cerrado la ventana activa, señor Santiago."
        )

    # 12. Lock Screen: "bloquea la pantalla"
    if any(k in norm for k in ["bloquea la pantalla", "bloquear la pantalla", "bloquear pantalla", "bloquea la pc", "bloquea el pc", "bloquea el equipo", "bloquear el equipo"]):
        return (
            "computer_settings",
            {"action": "lock_screen", "description": cleaned},
            "He bloqueado la pantalla de su equipo por seguridad, señor Santiago."
        )

    # 13. Media Controls: Next track, Prev track, Stop, Pause/Resume, Spotify
    if any(k in norm for k in ["siguiente cancion", "siguiente cancion en spotify", "pasa la cancion", "siguiente pista", "siguiente tema", "pasa la musica", "next song", "next track"]):
        return (
            "computer_settings",
            {"action": "media_next", "description": cleaned},
            "Pasando a la siguiente canción, señor Santiago."
        )

    if any(k in norm for k in ["cancion anterior", "anterior cancion", "pista anterior", "cancion previa", "musica anterior", "previous song", "prev track", "retrocede la cancion"]):
        return (
            "computer_settings",
            {"action": "media_prev", "description": cleaned},
            "Regresando a la pista anterior, señor Santiago."
        )

    if any(k in norm for k in ["deten la musica", "detener la musica", "para la musica", "parar la musica", "para la reproduccion", "deten la reproduccion", "detener reproduccion"]):
        return (
            "computer_settings",
            {"action": "media_stop", "description": cleaned},
            "He detenido la reproducción multimedia, señor Santiago."
        )

    if any(k in norm for k in ["pausa el video", "pausar el video", "pausa la musica", "pausar la musica", "pausa la reproduccion", "reanudar la reproduccion", "pausar video", "pausa video"]):
        return (
            "computer_settings",
            {"action": "pause_video", "description": cleaned},
            "He alternado la reproducción multimedia, señor Santiago."
        )

    # 13b. Spotify Native Playback: "pon en spotify coldplay", "reproduce en spotify queen"
    if "spotify" in norm and any(k in norm for k in ["pon ", "reproduce ", "busca ", "escuchar ", "toca "]):
        q = norm
        for prefix in ["pon en spotify", "reproduce en spotify", "busca en spotify", "toca en spotify", "escuchar en spotify", "abre spotify y pon", "abre spotify y reproduce", "en spotify reproduce", "en spotify pon"]:
            if prefix in q:
                q = q.replace(prefix, "").strip()
                break
        q = q.replace("en spotify", "").replace("spotify", "").strip()
        return (
            "computer_settings",
            {"action": "spotify_play", "value": q, "description": cleaned},
            f"Abriendo Spotify y reproduciendo {q or 'música'}, señor Santiago."
        )

    # 13c. Administrator Mode / Elevation check: "eres administradora", "tienes permisos de administrador"
    if any(k in norm for k in ["eres administradora", "tienes permisos de administrador", "estado de privilegios", "tienes acceso de administrador", "tienes acceso administrador", "modo administrador"]):
        from app.core.admin import is_admin
        is_adm = is_admin()
        status_msg = (
            "Sí, señor Santiago. Estoy ejecutándome con privilegios completos de Administrador en Windows. Tengo acceso total al sistema y hardware."
            if is_adm else
            "Señor Santiago, actualmente me encuentro en modo estándar sin privilegios elevados de Administrador."
        )
        return (
            "admin_privileges",
            {"check": True},
            status_msg
        )

    # 14. Telemetry: "estado de mi pc", "rendimiento", "como esta mi pc"
    if any(k in norm for k in ["estado de mi pc", "estado del pc", "estado de la pc", "estado del sistema", "como esta mi pc", "como esta el equipo", "rendimiento del equipo", "rendimiento de mi pc", "rendimiento del sistema", "uso de cpu", "uso de ram", "telemetria"]):
        return (
            "system_monitor",
            {"metric": "all"},
            "Consultando telemetría del sistema..."
        )

    # 15. Undo: "deshacer", "deshazlo", "revertir"
    if norm in ["deshacer", "deshazlo", "deshaz la accion", "revertir", "revertir accion", "ctrl z"]:
        return (
            "undo",
            {"action": "undo"},
            "Revirtiendo la última acción..."
        )

    # 16. YouTube / Media Playback: "reproduce bohemian rhapsody", "pon coldplay"
    m_yt = _RE_YT.match(norm)
    if m_yt:
        query = m_yt.group(1).strip()
        if query and not any(ign in query for ign in ["volumen", "brillo", "pantalla", "reposo", "dormir", "modo reposo"]):
            return (
                "youtube_video",
                {"action": "play", "query": query},
                f"Con mucho gusto, señor Santiago. Reproduciendo {query} ahora."
            )

    # 17. Deep Work & Pomodoro: "modo trabajo profundo", "iniciar pomodoro", "terminar pomodoro"
    if any(k in norm for k in ["terminar trabajo profundo", "cancelar trabajo profundo", "desactivar trabajo profundo", "detener trabajo profundo", "terminar modo concentracion", "cancelar modo concentracion", "terminar pomodoro", "cancelar pomodoro", "detener pomodoro", "salir de pomodoro", "terminar modo trabajo"]):
        return (
            "deep_work",
            {"action": "stop"},
            "Finalizando sesión de trabajo profundo..."
        )
    if any(k in norm for k in ["estado del pomodoro", "estado de trabajo profundo", "cuanto falta de trabajo profundo", "cuanto tiempo queda de pomodoro", "tiempo restante de pomodoro", "como va el pomodoro"]):
        return (
            "deep_work",
            {"action": "status"},
            "Consultando estado de la sesión de trabajo profundo..."
        )
    if any(k in norm for k in ["modo trabajo profundo", "trabajo profundo", "modo concentracion", "modo concentración", "iniciar pomodoro", "activa modo concentracion", "activar modo concentracion", "comenzar pomodoro", "modo pomodoro", "modo trabajo", "inicia un pomodoro"]):
        return (
            "deep_work",
            {"action": "start"},
            "Iniciando modo trabajo profundo y activando silencio de interrupciones..."
        )

    # 18. Screen Vision: "mira mi pantalla", "que estoy viendo"
    if any(k in norm for k in ["mira mi pantalla", "mira la pantalla", "que hay en mi pantalla", "que estoy viendo", "analiza mi pantalla", "que ves en mi pantalla", "mira esto", "mira lo que tengo en pantalla"]):
        return (
            "screen_process",
            {"query": cleaned},
            "Analizando visualmente lo que tiene en pantalla, señor Santiago..."
        )

    # 19. Calendar Agenda: "mis reuniones", "que reuniones tengo", "agenda de hoy"
    if any(k in norm for k in ["mis reuniones", "que reuniones tengo", "mi agenda de hoy", "agenda de hoy", "proxima reunion", "reuniones de hoy", "cuales son mis reuniones", "que tengo en el calendario"]):
        return (
            "manage_calendar",
            {"action": "list"},
            "Consultando su agenda y reuniones de hoy..."
        )

    # 20. RAM Optimization: "libera la memoria", "optimizar ram"
    if any(k in norm for k in ["libera la memoria", "liberar memoria", "optimiza la memoria", "optimizar memoria", "limpia la ram", "limpiar ram", "optimizar ram", "libera la ram", "liberar ram", "libera memoria", "optimiza memoria", "limpiar memoria"]):
        return (
            "optimize_ram",
            {},
            "Optimizando y liberando memoria del sistema..."
        )

    # 21. Do Not Disturb (DND): "desactiva no molestar" must be evaluated before "activa no molestar"
    if any(k in norm for k in ["desactiva no molestar", "desactivar no molestar", "quitar no molestar", "quitar silencio", "desactivar silencio", "desactiva el silencio", "quitar modo silencio", "desactiva silencio"]):
        return (
            "toggle_dnd",
            {"enabled": False},
            "Modo No Molestar desactivado, señor Santiago. Notificaciones normales restablecidas."
        )

    if any(k in norm for k in ["activa no molestar", "activar no molestar", "modo no molestar", "modo silencio", "silencio total", "no me molestes", "activar silencio", "activa silencio"]):
        return (
            "toggle_dnd",
            {"enabled": True},
            "Modo No Molestar activado, señor Santiago. He silenciado las alertas por voz."
        )

    # 22. Commitments / Tasks: "que tengo pendiente", "cuales son mis compromisos", "mis tareas"
    if any(k in norm for k in ["que tengo pendiente", "cuales son mis compromisos", "mis tareas", "compromisos pendientes", "tareas pendientes", "mis compromisos", "que tareas tengo"]):
        return (
            "manage_commitments",
            {"action": "list"},
            "Consultando sus compromisos pendientes..."
        )

    # 23. Weather: "como esta el clima", "el clima hoy", "va a llover", "que temperatura hace"
    if any(k in norm for k in ["como esta el clima", "el clima hoy", "clima hoy", "va a llover", "que temperatura hace", "como esta el tiempo", "cual es el clima", "pronostico del tiempo"]):
        return (
            "weather_report",
            {"city": "Bogotá"},
            "Consultando reporte del clima..."
        )

    # 24. Smart Clipboard: "analiza mi portapapeles", "que tengo copiado"
    if any(k in norm for k in ["analiza mi portapapeles", "analizar mi portapapeles", "revisa mi portapapeles", "revisar mi portapapeles", "mira mi portapapeles", "que tengo en el portapapeles", "que tengo copiado", "mira lo que copie", "mira lo que he copiado", "analiza lo que copie", "analiza lo que he copiado", "explica lo que copie", "explica lo que tengo copiado", "corrige lo que copie", "corrige lo que tengo copiado", "depura mi portapapeles"]):
        return (
            "smart_clipboard",
            {"action": "analyze", "query": cleaned},
            "Inspeccionando y analizando el contenido de su portapapeles, señor Santiago..."
        )

    # 25. Gmail Smart Inbox Summary: "revisa mi correo", "tengo correos urgentes", "resumen de mis correos"
    if any(k in norm for k in ["revisa mi correo", "revisa mi email", "revisar mi correo", "revisa mi gmail", "revisar mi gmail", "que correos tengo", "tengo correos urgentes", "resumen de mi correo", "resumen de mis correos", "resumen de correos", "hay correos nuevos", "hay algun correo importante", "correos no leidos"]):
        return (
            "gmail_summary",
            {"max_results": 10},
            "Analizando su bandeja de entrada de Gmail y clasificando correos importantes, señor Santiago..."
        )

    # 26. Background Autonomous Tasks: "tareas en segundo plano", "que tareas estan en segundo plano", "cancela la tarea en segundo plano"
    if any(k in norm for k in ["cancela la tarea en segundo plano", "cancelar tarea en segundo plano", "cancela la tarea de fondo", "deten la tarea en segundo plano"]):
        return (
            "background_task",
            {"action": "cancel"},
            "Cancelando tarea en segundo plano..."
        )
    if any(k in norm for k in ["tareas en segundo plano", "que tareas estan en segundo plano", "tareas de fondo", "estado de tareas en segundo plano", "cuales son las tareas en segundo plano", "como van las tareas en segundo plano", "lista de tareas en segundo plano"]):
        return (
            "background_task",
            {"action": "list"},
            "Consultando tareas en segundo plano, señor Santiago..."
        )
    if any(norm.startswith(p) for p in ["ejecuta en segundo plano", "haz en segundo plano", "encargate en segundo plano", "trabaja en segundo plano en", "procesa en segundo plano"]):
        task_desc = norm
        for p in ["ejecuta en segundo plano", "haz en segundo plano", "encargate en segundo plano", "trabaja en segundo plano en", "procesa en segundo plano"]:
            if task_desc.startswith(p):
                task_desc = task_desc[len(p):].strip()
                break
        return (
            "background_task",
            {"action": "create", "title": task_desc or "Tarea en segundo plano", "details": cleaned},
            "Delegando tarea a mi cola de trabajo autónomo en segundo plano..."
        )

    # 27. Workspace Sentinel: "estado del centinela", "como estan mis proyectos", "revisa mi codigo"
    if any(k in norm for k in ["escanea mis proyectos", "escanear mis proyectos", "escanea el espacio de trabajo", "escaneo de proyectos", "analiza el proyecto", "analiza mis proyectos"]):
        return (
            "workspace_sentinel",
            {"action": "scan"},
            "Iniciando escaneo de salud y sintaxis en sus proyectos de desarrollo, señor Santiago..."
        )
    if any(k in norm for k in ["estado del centinela", "como estan mis proyectos", "como esta mi codigo", "revisa mis proyectos", "revisa mi codigo", "salud de mis proyectos", "centinela de codigo", "centinela de proyectos", "proyectos bajo vigilancia"]):
        return (
            "workspace_sentinel",
            {"action": "status"},
            "Consultando el reporte del Centinela de Código en segundo plano..."
        )

    # 28. Automated Routines: "rutina de la mañana", "rutina de trabajo", "rutina de cierre", "mis rutinas"
    if any(k in norm for k in ["mis rutinas", "cuales son mis rutinas", "lista de rutinas", "que rutinas tienes", "que rutinas puedo ejecutar"]):
        return (
            "execute_routine",
            {"action": "list", "routine": "morning"},
            "Consultando las rutinas automatizadas disponibles, señor Santiago..."
        )
    if any(k in norm for k in ["rutina de la manana", "rutina de la mañana", "rutina matutina", "inicia mi rutina de la manana", "inicia mi rutina de la mañana", "inicia rutina matutina", "iniciar rutina de la manana", "iniciar rutina de la mañana", "ejecuta la rutina matutina", "comienza la rutina de la manana"]):
        return (
            "execute_routine",
            {"action": "execute", "routine": "morning"},
            "Iniciando su rutina matutina de preparación de jornada, señor Santiago..."
        )
    if any(k in norm for k in ["rutina de trabajo", "rutina de concentracion", "rutina de concentración", "rutina de enfoque", "inicia rutina de trabajo", "prepara mi entorno de trabajo", "prepara mi entorno"]):
        return (
            "execute_routine",
            {"action": "execute", "routine": "focus"},
            "Preparando su entorno de trabajo y concentración profunda, señor Santiago..."
        )
    if any(k in norm for k in ["rutina de cierre", "rutina de la noche", "rutina de la tarde", "inicia rutina de cierre", "finalizar jornada", "cierre de jornada"]):
        return (
            "execute_routine",
            {"action": "execute", "routine": "wrap_up"},
            "Ejecutando su rutina de cierre de jornada, señor Santiago..."
        )

    # 29. Daily Debrief & Activity Ledger: "que hiciste hoy", "resumen del dia", "bitacora de hoy", "reporte ejecutivo"
    if any(k in norm for k in ["lista de actividades de hoy", "bitacora de eventos", "historial de hoy"]):
        return (
            "daily_debrief",
            {"action": "list"},
            "Consultando el registro de actividades de hoy, señor Santiago..."
        )
    if any(k in norm for k in ["que hiciste hoy", "que has hecho hoy", "resumen del dia", "resumen de hoy", "bitacora de hoy", "reporte ejecutivo", "balance del dia", "balance de hoy", "reporte de hoy", "que hiciste mientras trabajaba"]):
        return (
            "daily_debrief",
            {"action": "summary"},
            "Generando su balance y reporte ejecutivo de trabajo autónomo, señor Santiago..."
        )

    # 30. Business Administration & Finance: VAN, TIR, ROI, Punto de Equilibrio, FODA, Canvas, PESTEL
    if any(k in norm for k in ["calcula el van", "calcula van", "valor actual neto", "evaluacion de van"]):
        return (
            "business_finance",
            {"operation": "van"},
            "Calculando Valor Actual Neto (VAN) del proyecto de inversión, señor Santiago..."
        )
    if any(k in norm for k in ["calcula la tir", "calcula tir", "tasa interna de retorno"]):
        return (
            "business_finance",
            {"operation": "tir"},
            "Calculando Tasa Interna de Retorno (TIR), señor Santiago..."
        )
    if any(k in norm for k in ["calcula el roi", "calcula roi", "retorno de inversion", "retorno sobre la inversion"]):
        return (
            "business_finance",
            {"operation": "roi"},
            "Calculando Retorno sobre la Inversión (ROI), señor Santiago..."
        )
    if any(k in norm for k in ["punto de equilibrio", "calcula el punto de equilibrio", "calcular punto de equilibrio"]):
        return (
            "business_finance",
            {"operation": "punto_equilibrio"},
            "Calculando Punto de Equilibrio operativo en unidades e ingresos..."
        )
    if any(k in norm for k in ["matriz foda", "matriz dofa", "analisis foda", "analisis dofa"]):
        m_org = re.sub(r"^(?:.*?matriz foda(?: de| para)?|.*?analisis foda(?: de| para)?)\s*", "", cleaned, flags=re.IGNORECASE).strip()
        return (
            "business_strategy",
            {"action": "foda", "organization": m_org or "Mi Empresa"},
            "Generando estructura y cruce estratégico de análisis FODA / DOFA, señor Santiago..."
        )
    if any(k in norm for k in ["modelo canvas", "business model canvas", "lienzo canvas"]):
        m_can = re.sub(r"^(?:.*?modelo canvas(?: de| para)?|.*?business model canvas(?: de| para)?)\s*", "", cleaned, flags=re.IGNORECASE).strip()
        return (
            "business_strategy",
            {"action": "canvas", "topic": m_can or "Negocio Digital"},
            "Generando Business Model Canvas de 9 bloques de Osterwalder, señor Santiago..."
        )
    if any(k in norm for k in ["analisis pestel", "matriz pestel"]):
        return (
            "business_strategy",
            {"action": "pestel", "industry": "Sector Empresarial"},
            "Generando análisis del macroentorno empresarial PESTEL..."
        )

    # 31. Academic & University Tools: Normas APA 7, Ensayos, Informes
    if any(k in norm for k in ["normas apa", "formato apa", "parametros apa", "margenes apa"]):
        return (
            "academic_helper",
            {"action": "normas"},
            "Consultando especificaciones oficiales de Normas APA 7ª Edición..."
        )
    if any(k in norm for k in ["cita apa", "referencia apa", "genera cita apa", "como citar en apa"]):
        return (
            "academic_helper",
            {"action": "apa"},
            "Generando referencia y cita bibliográfica en formato APA 7..."
        )
    if any(k in norm for k in ["estructura de ensayo", "estructura para ensayo", "como hacer un ensayo"]):
        return (
            "academic_helper",
            {"action": "estructura", "doc_type": "ensayo"},
            "Generando esquema metodológico para ensayo académico universitario..."
        )
    if any(k in norm for k in ["informe de consultoria", "consultoria gerencial", "blueprint de informe"]):
        return (
            "workspace_automation",
            {"action": "report_blueprint", "title": cleaned, "type": "consultoria"},
            "Generando estructura profesional para informe de consultoría gerencial..."
        )
    if any(k in norm for k in ["estructura de informe", "estructura para informe", "informe ejecutivo"]):
        return (
            "academic_helper",
            {"action": "estructura", "doc_type": "informe"},
            "Generando estructura profesional para informe ejecutivo y estudio de caso..."
        )

    # 32. Data & Developer Tools: Estadística descriptiva
    if any(k in norm for k in ["estadistica descriptiva", "resumen estadistico", "analisis de datos estadistico"]):
        return (
            "data_dev_tools",
            {"operation": "stats"},
            "Calculando análisis estadístico descriptivo de sus datos..."
        )

    # 33. Reverse Engineering & Binary Inspection (REA Engine)
    if any(k in norm for k in ["motor de ingenieria inversa", "estado de rea", "estado del motor de ingenieria", "herramientas de ingenieria inversa"]):
        return (
            "reverse_engineer",
            {"action": "status"},
            "Consultando estado del motor de ingeniería inversa REA..."
        )

    if any(k in norm for k in ["ingenieria inversa", "analiza el ejecutable", "analiza este ejecutable", "analiza el binario", "inspecciona el binario", "descompila el binario", "descompila el archivo", "extrae el asar", "analiza el asar", "entropia de"]):
        target_file = ""
        m_path = re.search(r"[\"']([^\"']+)[\"']", cleaned)
        if m_path:
            target_file = m_path.group(1).strip()
        else:
            m_win_path = re.search(r"([a-zA-Z]:\\[^\s]+|\S+\.(?:exe|dll|sys|asar|apk|wasm|elf|bin))", cleaned, re.IGNORECASE)
            if m_win_path:
                target_file = m_win_path.group(1).strip()

        act = "inspect"
        if "entropia" in norm:
            act = "entropy"
        elif "cadenas" in norm or "strings" in norm:
            act = "strings"
        elif "asar" in norm:
            act = "asar"

        return (
            "reverse_engineer",
            {"action": act, "target_path": target_file},
            f"Iniciando análisis de ingeniería inversa con el motor REA sobre {os.path.basename(target_file) if target_file else 'el archivo seleccionado'}, señor Santiago..."
        )

    # 33b. Ego Lite Browser Automation (token-slashing web tasks & task spaces)
    if any(k in norm for k in ["motor ego", "estado de ego", "estado de ego browser", "navegador ego", "ego browser"]):
        if any(w in norm for w in ["estado", "status", "como esta", "informacion", "salud"]):
            return (
                "ego_browser",
                {"action": "status"},
                "Consultando estado del motor de automatización web Ego Lite, señor Santiago..."
            )

    if any(k in norm for k in ["espacios de ego", "task spaces", "espacios de tarea", "espacios de navegacion"]):
        return (
            "ego_browser",
            {"action": "spaces"},
            "Listando los espacios de tarea activos de Ego Browser..."
        )

    if any(k in norm for k in ["busca en google con ego", "buscar en google con ego", "extraccion de google", "google con ego"]):
        q = re.sub(r"^(?:busca(?:r)? en google con ego|extraccion de google|google con ego)\s*", "", cleaned, flags=re.IGNORECASE).strip()
        return (
            "ego_browser",
            {"action": "google", "query": q},
            f"Ejecutando búsqueda y extracción limpia en Google para '{q}' con el motor Ego Lite..."
        )

    if any(k in norm for k in ["estadisticas de github", "metricas de github", "analiza el repo", "stats de github", "repositorio github"]):
        m_repo = re.search(r"github\.com/([a-zA-Z0-9_\-\.]+/[a-zA-Z0-9_\-\.]+)", cleaned, re.IGNORECASE)
        repo_id = m_repo.group(1) if m_repo else ""
        if not repo_id:
            m_words = re.search(r"(?:github|repo|repositorio)\s+([a-zA-Z0-9_\-\.]+/[a-zA-Z0-9_\-\.]+)", cleaned, re.IGNORECASE)
            if m_words:
                repo_id = m_words.group(1)
        return (
            "ego_browser",
            {"action": "github", "repo": repo_id or cleaned},
            f"Consultando estadísticas del repositorio de GitHub '{repo_id or cleaned}' con Ego Lite..."
        )

    if any(k in norm for k in ["snapshot de", "arbol de la pagina", "analiza la pagina", "navega con ego a", "entra con ego a", "navega a con ego"]):
        m_url = re.search(r"(https?://\S+|www\.\S+|\b[a-zA-Z0-9_\-]+\.[a-z]{2,6}\S*)", cleaned, re.IGNORECASE)
        target_url = m_url.group(1) if m_url else ""
        return (
            "ego_browser",
            {"action": "snapshot", "url": target_url},
            f"Navegando y extrayendo snapshot semántico de {target_url or 'la página web'} con Ego Lite, señor Santiago..."
        )

    if any(k in norm for k in ["haz clic en", "haz click en", "presiona la opcion", "pulsa el boton"]) and any(w in norm for w in ["con ego", "en el navegador", "ref="]):
        m_target = re.search(r"(?:ref[=:]\s*|\b)([0-9]+)\b", cleaned)
        tgt = m_target.group(1) if m_target else cleaned
        return (
            "ego_browser",
            {"action": "click", "target": tgt},
            f"Presionando el elemento interactivo {tgt} en el navegador..."
        )

    # 33c. Vercel Labs Agent Skills (Deployments, React Best Practices, Web Interface Guidelines)
    if any(k in norm for k in ["motor vercel", "estado de vercel", "vercel skills", "herramientas de vercel"]):
        return (
            "vercel_skills",
            {"action": "status"},
            "Consultando estado de la suite de desarrollo Vercel Labs, señor Santiago..."
        )

    if any(k in norm for k in ["despliega mi aplicacion", "desplegar proyecto a vercel", "despliega a vercel", "publica esta web en vercel", "publicar en vercel", "deploy to vercel", "deploy my app", "despliega este proyecto"]):
        m_path = re.search(r"[\"']([^\"']+)[\"']", cleaned)
        tgt_path = m_path.group(1).strip() if m_path else "."
        is_prod = any(w in norm for w in ["produccion", "prod", "production"])
        return (
            "vercel_skills",
            {"action": "deploy", "path": tgt_path, "prod": is_prod},
            f"Iniciando despliegue {'en producción' if is_prod else 'de vista previa'} en Vercel, señor Santiago..."
        )

    if any(k in norm for k in ["audita este componente react", "optimiza mi codigo react", "mejores practicas de react", "auditoria react", "audita este archivo react", "rendimiento de react", "audita react"]):
        m_path = re.search(r"[\"']([^\"']+)[\"']", cleaned)
        if not m_path:
            m_path = re.search(r"([a-zA-Z]:\\[^\s]+|\S+\.(?:tsx|jsx|js|ts))", cleaned, re.IGNORECASE)
        tgt_path = m_path.group(1).strip() if m_path else "."
        return (
            "vercel_skills",
            {"action": "audit_react", "path": tgt_path},
            "Auditando código React/Next.js según los estándares de ingeniería de Vercel, señor Santiago..."
        )

    if any(k in norm for k in ["revisa el diseno web", "revisa el diseño web", "diseno web", "diseño web", "audita la interfaz ui", "interfaz ui", "auditoria de accesibilidad", "directrices de diseno", "directrices de diseño", "audita el diseno", "audita el diseño", "web design guidelines"]):
        m_path = re.search(r"[\"']([^\"']+)[\"']", cleaned)
        if not m_path:
            m_path = re.search(r"([a-zA-Z]:\\[^\s]+|\S+\.(?:html|css|tsx|jsx|vue))", cleaned, re.IGNORECASE)
        tgt_path = m_path.group(1).strip() if m_path else "."
        return (
            "vercel_skills",
            {"action": "audit_design", "path": tgt_path},
            "Analizando cumplimiento de directrices de interfaz y accesibilidad web (Web Interface Guidelines)..."
        )

    # 33d. Security Audit Enterprise (Vulnerability Scanner & Secret Exposure)
    if any(k in norm for k in ["motor de seguridad", "estado de seguridad", "seguridad informatica", "herramientas de seguridad"]):
        return (
            "security_audit",
            {"action": "status"},
            "Consultando estado del motor de auditoría de ciberseguridad, señor Santiago..."
        )

    if any(k in norm for k in [
        "audita la seguridad", "auditoria de seguridad", "escanea vulnerabilidades",
        "busca vulnerabilidades", "revisa la seguridad", "analisis de seguridad",
        "analiza vulnerabilidades", "security audit", "busca secretos expuestos",
        "busca api keys expuestas", "claves expuestas"
    ]):
        m_path = re.search(r"[\"']([^\"']+)[\"']", cleaned)
        if not m_path:
            m_path = re.search(r"([a-zA-Z]:\\[^\s]+|\S+\.(?:py|js|ts|jsx|tsx|html|env|json|yaml|yml|sh|bat))", cleaned, re.IGNORECASE)
        tgt_path = m_path.group(1).strip() if m_path else "."
        return (
            "security_audit",
            {"action": "audit", "path": tgt_path},
            f"Iniciando escaneo de vulnerabilidades y ciberseguridad sobre {tgt_path}, señor Santiago..."
        )

    # 33e. SlopMonster & Deslop (AI Writing Detector & Copy Humanizer)
    if any(k in norm for k in ["motor anti slop", "estado de slopmonster", "motor de humanizacion", "slopmonster"]):
        if any(w in norm for w in ["estado", "status", "como esta", "informacion"]):
            return (
                "slopmonster",
                {"action": "status"},
                "Consultando estado del motor anti-slop y humanizador de redacción..."
            )

    if any(k in norm for k in ["humaniza este texto", "humaniza este documento", "humaniza este ensayo", "humanizar texto", "humaniza mi correo", "humaniza mi borrador", "humaniza el archivo"]):
        m_path = re.search(r"[\"']([^\"']+)[\"']", cleaned)
        if m_path:
            return (
                "slopmonster",
                {"action": "humanize", "path": m_path.group(1).strip()},
                f"Humanizando la redacción del archivo '{m_path.group(1).strip()}' con SlopMonster, señor Santiago..."
            )
        m_text = re.search(r"(?:texto|correo|borrador|ensayo)[\s:]+[\"']([^\"']+)[\"']", cleaned, re.IGNORECASE)
        text_arg = m_text.group(1).strip() if m_text else ""
        return (
            "slopmonster",
            {"action": "humanize", "text": text_arg or cleaned},
            "Humanizando el texto seleccionado para eliminar clichés y fórmulas robóticas de IA..."
        )

    if any(k in norm for k in ["deslop", "suena como ia", "detecta si es ia", "parece ia", "audita la redaccion", "analisis anti slop"]):
        m_path = re.search(r"[\"']([^\"']+)[\"']", cleaned)
        if m_path:
            return (
                "slopmonster",
                {"action": "deslop", "path": m_path.group(1).strip()},
                f"Evaluando patrones y huellas de IA en '{m_path.group(1).strip()}' con SlopMonster..."
            )
        return (
            "slopmonster",
            {"action": "deslop", "text": cleaned},
            "Analizando huellas de IA y calculando puntaje de humanidad (0-5)..."
        )

    # 33f. Git Auto-Sync & GitHub Cloud Synchronization
    if any(k in norm for k in ["sincroniza con github", "sincronizar con github", "sube los cambios a github", "subir cambios a github", "sube a github", "guarda mis cambios en github", "actualiza el repositorio", "actualizar el repositorio", "sincroniza el repositorio", "sincronizar el repositorio", "sube el proyecto a github"]):
        m_msg = re.search(r"(?:con mensaje|mensaje|commit)[\s:]+[\"']([^\"']+)[\"']", cleaned, re.IGNORECASE)
        msg_arg = m_msg.group(1).strip() if m_msg else None
        return (
            "git_sync",
            {"action": "sync", "message": msg_arg},
            "Sincronizando y subiendo los cambios del proyecto a su repositorio de GitHub, señor Santiago..."
        )

    if any(k in norm for k in ["estado de git", "estado de sincronizacion", "estado del repositorio", "estado de github", "cambios pendientes en git"]):
        return (
            "git_sync",
            {"action": "status"},
            "Consultando el estado de sincronización local contra el repositorio remoto en GitHub..."
        )

    if any(k in norm for k in ["centinela de github", "auto sync de github", "sincronizacion automatica"]) and any(w in norm for w in ["inicia", "activa", "empieza", "activar"]):
        return (
            "git_sync",
            {"action": "start_watcher"},
            "Activando centinela de sincronización automática en segundo plano con GitHub..."
        )

    if any(k in norm for k in ["centinela de github", "auto sync de github", "sincronizacion automatica"]) and any(w in norm for w in ["deten", "para", "apaga", "desactiva", "detener"]):
        return (
            "git_sync",
            {"action": "stop_watcher"},
            "Deteniendo centinela de sincronización automática con GitHub..."
        )

    # 33g. Academic Research & Scientific Literature
    if any(k in norm for k in ["motor academico", "estado de investigacion", "motor cientifico", "academic research"]):
        if any(w in norm for w in ["estado", "status", "como esta", "informacion"]):
            return (
                "academic_research",
                {"action": "status"},
                "Consultando estado del motor de investigación académica y científica..."
            )

    if any(k in norm for k in ["estado del arte de", "estado del arte sobre", "revision bibliografica de", "revision bibliografica sobre", "sintesis academica de"]):
        m_top = re.sub(r"^(?:estado del arte de|estado del arte sobre|revision bibliografica de|revision bibliografica sobre|sintesis academica de)\s*", "", cleaned, flags=re.IGNORECASE).strip()
        return (
            "academic_research",
            {"action": "literature_review", "query": m_top or cleaned},
            f"Elaborando Estado del Arte y revisión de literatura científica sobre '{m_top or cleaned}', señor Santiago..."
        )

    if any(k in norm for k in ["busca articulos sobre", "busca papers sobre", "articulos cientificos de", "articulos cientificos sobre", "papers cientificos de", "papers sobre"]):
        m_q = re.sub(r"^(?:busca(?:r)? articulos sobre|busca(?:r)? papers sobre|articulos cientificos de|articulos cientificos sobre|papers cientificos de|papers sobre)\s*", "", cleaned, flags=re.IGNORECASE).strip()
        return (
            "academic_research",
            {"action": "search", "query": m_q or cleaned},
            f"Buscando artículos científicos y literatura revisada por pares para '{m_q or cleaned}'..."
        )

    # 33h. Business Strategy & Advanced Corporate Finance
    if any(k in norm for k in ["motor de estrategia", "estado de business strategy", "estrategia empresarial"]):
        if any(w in norm for w in ["estado", "status", "como esta", "informacion"]):
            return (
                "business_strategy",
                {"action": "status"},
                "Consultando estado del motor de estrategia empresarial y finanzas corporativas..."
            )

    if any(k in norm for k in ["matriz foda de", "analisis foda de", "matriz foda para", "foda de", "swot de", "matriz swot"]):
        m_org = re.sub(r"^(?:matriz foda de|analisis foda de|matriz foda para|foda de|swot de|matriz swot(?:\s+de)?)\s*", "", cleaned, flags=re.IGNORECASE).strip()
        return (
            "business_strategy",
            {"action": "foda", "organization": m_org or "Mi Empresa"},
            f"Estructurando Matriz FODA y cruce estratégico para '{m_org or 'la organización'}', señor Santiago..."
        )

    if any(k in norm for k in ["5 fuerzas de porter", "cinco fuerzas de porter", "fuerzas de porter de", "fuerzas de porter para", "analisis porter"]):
        m_ind = re.sub(r"^(?:(?:5|cinco) fuerzas de porter(?:\s+de|\s+para)?|fuerzas de porter de|fuerzas de porter para|analisis porter(?:\s+de|\s+para)?)\s*", "", cleaned, flags=re.IGNORECASE).strip()
        return (
            "business_strategy",
            {"action": "porter", "industry": m_ind or "Sector Industrial"},
            f"Analizando las 5 Fuerzas de Michael Porter para '{m_ind or 'la industria seleccionada'}'..."
        )

    if any(k in norm for k in ["modelo canvas de", "modelo canvas para", "business model canvas de", "business model canvas para", "canvas de negocio"]):
        m_can = re.sub(r"^(?:modelo canvas de|modelo canvas para|business model canvas de|business model canvas para|canvas de negocio(?:\s+de)?)\s*", "", cleaned, flags=re.IGNORECASE).strip()
        return (
            "business_strategy",
            {"action": "canvas", "topic": m_can or "Negocio Digital"},
            f"Diseñando el Business Model Canvas de 9 bloques para '{m_can or 'el modelo de negocio'}'..."
        )

    if any(k in norm for k in ["proyeccion de flujo de caja", "flujo de caja libre", "proyecta el flujo de caja", "proyeccion financiera"]):
        return (
            "business_strategy",
            {"action": "cash_flow", "revenue": 100000.0, "growth": 0.15, "margin": 0.25, "periods": 5},
            "Calculando proyección de Estado de Resultados y Flujo de Caja Libre (FCF), señor Santiago..."
        )

    if any(k in norm for k in ["tabla de amortizacion", "amortizacion de prestamo", "amortizacion de credito", "amortizar credito", "amortizar prestamo"]):
        sys_choice = "aleman" if "aleman" in norm else "frances"
        return (
            "business_strategy",
            {"action": "amortization", "principal": 50000000.0, "rate": 18.0, "months": 12, "system": sys_choice},
            f"Generando tabla de amortización de crédito en Sistema {sys_choice.title()}..."
        )

    if any(k in norm for k in ["calcula el wacc", "calculo del wacc", "costo de capital wacc", "wacc de la empresa"]):
        return (
            "business_strategy",
            {"action": "wacc", "equity": 60000.0, "debt": 40000.0, "ke": 15.0, "kd": 10.0, "tax": 35.0},
            "Calculando Costo Promedio Ponderado de Capital (WACC), señor Santiago..."
        )

    # 33i. Data Science & Machine Learning Toolkit
    if any(k in norm for k in ["motor de machine learning", "motor de ciencia de datos", "data ml toolkit"]):
        if any(w in norm for w in ["estado", "status", "como esta", "informacion"]):
            return (
                "data_ml_toolkit",
                {"action": "status"},
                "Consultando estado del motor de analítica y Machine Learning..."
            )

    if any(k in norm for k in ["script de machine learning", "codigo de machine learning", "pipeline de scikit learn", "pipeline de ml"]):
        task_t = "regression" if "regresion" in norm else ("clustering" if "cluster" in norm else "classification")
        return (
            "data_ml_toolkit",
            {"action": "code", "task": task_t},
            f"Generando script optimizado de Machine Learning en Python ({task_t}), señor Santiago..."
        )

    # 33j. Workspace Automation & Office Productivity
    if any(k in norm for k in ["motor de ofimatica", "motor de hojas de calculo", "workspace automation"]):
        if any(w in norm for w in ["estado", "status", "como esta", "informacion"]):
            return (
                "workspace_automation",
                {"action": "status"},
                "Consultando estado de la suite de automatización ofimática y productividad..."
            )

    if any(k in norm for k in ["formula de excel para", "formula para excel", "como hago en excel", "formula de google sheets para", "formula en excel"]):
        req = re.sub(r"^(?:formula(?: de)? excel para|formula para excel|como hago en excel|formula(?: de)? google sheets para|formula en excel)\s*", "", cleaned, flags=re.IGNORECASE).strip()
        return (
            "workspace_automation",
            {"action": "excel_formula", "query": req or cleaned},
            f"Generando solución y fórmula de hoja de cálculo para: '{req or cleaned}'..."
        )

    if any(k in norm for k in ["estructura de informe de consultoria", "esquema para ensayo", "blueprint de informe", "esquema de tesis"]):
        dt = "ensayo" if "ensayo" in norm or "tesis" in norm else "consultoria"
        return (
            "workspace_automation",
            {"action": "report_blueprint", "title": cleaned, "type": dt},
            f"Estructurando esquema profesional para {dt}, señor Santiago..."
        )

    if any(k in norm for k in ["diapositivas para", "estructura de presentacion", "esquema de diapositivas", "diapositivas ejecutivas"]):
        topic_slide = re.sub(r"^(?:diapositivas para|estructura de presentacion(?: para)?|esquema de diapositivas(?: para)?|diapositivas ejecutivas(?: para)?)\s*", "", cleaned, flags=re.IGNORECASE).strip()
        return (
            "workspace_automation",
            {"action": "presentation_deck", "topic": topic_slide or "Presentación Ejecutiva", "slides": 5},
            f"Diseñando la arquitectura visual de diapositivas para '{topic_slide or 'la presentación'}'..."
        )

    # 33k. UNAL Palmira Business Administration Curriculum Companion (Acuerdo 19 de 2012)
    if any(k in norm for k in ["motor curricular unal", "estado de pensum", "estado del pensum", "unal pensum status"]):
        if any(w in norm for w in ["estado", "status", "como esta", "informacion"]):
            return (
                "unal_pensum",
                {"action": "status"},
                "Consultando estado del copiloto curricular UNAL Palmira..."
            )

    if any(k in norm for k in ["mi pensum", "pensum de administracion", "pensum unal", "malla curricular", "plan de estudios unal", "plan de estudios"]):
        return (
            "unal_pensum",
            {"action": "overview"},
            "Cargando resumen curricular completo del pensum de Administración de Empresas (UNAL Sede Palmira), señor Santiago..."
        )

    m_sem = re.search(r"(?:materias\s+(?:del\s+|de\s+)?|ver\s+en\s+el\s+)?semestre\s+([0-9]{1,2}|primer|segundo|tercer|cuarto|quinto|sexto|septimo|octavo|noveno|decimo)", norm)
    if m_sem and ("pensum" in norm or "unal" in norm or "materia" in norm or "asignatura" in norm or "semestre" in norm):
        sem_str = m_sem.group(1).lower()
        num_map = {
            "1": 1, "primer": 1, "primero": 1,
            "2": 2, "segundo": 2,
            "3": 3, "tercer": 3, "tercero": 3,
            "4": 4, "cuarto": 4,
            "5": 5, "quinto": 5,
            "6": 6, "sexto": 6,
            "7": 7, "septimo": 7,
            "8": 8, "octavo": 8,
            "9": 9, "noveno": 9,
            "10": 10, "decimo": 10
        }
        sem_num = num_map.get(sem_str, 1)
        return (
            "unal_pensum",
            {"action": "semester", "semester": sem_num},
            f"Consultando asignaturas y créditos del Semestre {sem_num} del pensum UNAL Palmira..."
        )

    if any(k in norm for k in ["prerrequisitos de", "prerrequisito de", "que necesito para ver", "que pide", "cadena curricular de"]):
        m_subj = re.sub(r"^(?:.*?(?:prerrequisitos? de|que necesito para ver|que pide|cadena curricular de))\s*", "", cleaned, flags=re.IGNORECASE).strip()
        return (
            "unal_pensum",
            {"action": "prerequisites", "query": m_subj or cleaned},
            f"Analizando cadena de prerrequisitos académicos para '{m_subj or cleaned}'..."
        )

    if any(k in norm for k in ["auditoria de creditos", "creditos para grado", "requisitos de grado", "cuantos creditos para grado", "auditoria para grado", "requisitos de grado unal"]):
        m_cr = re.search(r"([0-9]{1,3})\s*(?:creditos|cr)", norm)
        cr_val = int(m_cr.group(1)) if m_cr else None
        return (
            "unal_pensum",
            {"action": "checklist", "credits_approved": cr_val},
            "Realizando auditoría de créditos y requisitos de grado UNAL Palmira, señor Santiago..."
        )

    if any(k in norm for k in ["materia de ", "materia ", "asignatura de ", "asignatura ", "codigo de la materia ", "info de la materia "]):
        if any(w in norm for w in ["costos", "finanzas", "consultoria", "gestion ambiental", "microeconomia", "macroeconomia", "derecho comercial", "derecho laboral", "gestion publica", "investigacion de operaciones", "mercadeo", "pensamiento administrativo", "talento humano", "administracion", "contabilidad"]):
            m_sname = re.sub(r"^(?:.*?(?:materia(?: de)?|asignatura(?: de)?|codigo de la materia|info de la materia))\s*", "", cleaned, flags=re.IGNORECASE).strip()
            return (
                "unal_pensum",
                {"action": "subject", "query": m_sname or cleaned},
                f"Consultando ficha académica curricular para '{m_sname or cleaned}' en el pensum UNAL..."
            )

    # 33l. Credentials Vault & Authenticator Settings ("menú de apis", "bóveda de credenciales", "configurar autenticadores")
    if any(k in norm for k in [
        "menu de apis", "menu apis", "boveda de credenciales", "boveda de apis",
        "boveda central", "configurar apis", "configurar autenticadores",
        "configuracion de apis", "ajustes de apis", "boveda de autenticadores",
        "abrir menu de apis", "abre el menu de apis", "abre menu de apis",
        "abrir boveda de credenciales", "abre la boveda de credenciales",
        "abre boveda de credenciales", "configurar claves", "mis llaves api",
        "mis claves api", "panel de credenciales", "gestor de credenciales"
    ]):
        return (
            "credentials_vault",
            {"action": "open"},
            "Abriendo la Bóveda Central de Autenticadores y APIs para usted, señor Santiago."
        )

    # 33m. Real-Time Truthful Web Search & Live Internet Grounding ("busca en internet", "noticias de hoy", "precio de")
    # News queries: "noticias de hoy", "ultimas noticias de/sobre", "noticias recientes de"
    if any(k in norm for k in [
        "ultimas noticias sobre", "ultimas noticias de", "noticias recientes de",
        "noticias recientes sobre", "noticias de hoy sobre", "noticias de hoy de",
        "noticias de hoy", "que paso hoy con", "que paso con", "que sucedio con",
        "que ha pasado con", "noticias sobre", "noticias de "
    ]):
        q_news = re.sub(
            r"^(?:.*?)(?:ultimas noticias(?: de| sobre)?|noticias recientes(?: de| sobre)?|noticias de hoy(?: de| sobre)?|noticias(?: de| sobre)?|que paso hoy con|que paso con|que sucedio con|que ha pasado con)\s*",
            "", cleaned, flags=re.IGNORECASE
        ).strip()
        return (
            "web_search",
            {"query": q_news or cleaned, "mode": "news"},
            f"Consultando las últimas noticias verificadas sobre '{q_news or cleaned}' en tiempo real, señor Santiago..."
        )

    # Price / Market / Asset quotes: "precio actual de", "precio de hoy de", "cotizacion de", "cuanto vale hoy", "cuanto cuesta hoy"
    if any(k in norm for k in [
        "precio actual de", "precio de hoy de", "cotizacion actual de", "cotizacion de",
        "cuanto vale hoy", "cuanto cuesta hoy", "precio del dolar hoy", "cotizacion del dolar",
        "precio de mercado de", "valor actual de", "precio de "
    ]) and not any(ign in norm for ign in ["foda", "canvas", "porter", "van", "tir", "wacc"]):
        q_price = re.sub(
            r"^(?:.*?)(?:precio actual de|precio de hoy de|cotizacion actual de|cotizacion de|cuanto vale hoy|cuanto cuesta hoy|precio del dolar hoy|cotizacion del dolar|precio de mercado de|valor actual de|precio de)\s*",
            "", cleaned, flags=re.IGNORECASE
        ).strip()
        return (
            "web_search",
            {"query": q_price or cleaned, "mode": "price"},
            f"Consultando cotización y precio de mercado en tiempo real para '{q_price or cleaned}', señor Santiago..."
        )

    # Web search & Live Internet Information: "busca en internet", "busca en la web", "busca en google", "informacion reciente de", "informacion veridica de"
    if any(k in norm for k in [
        "busca en internet sobre", "busca en internet de", "busca en internet",
        "buscar en internet", "busca en la web sobre", "busca en la web",
        "buscar en la web", "busca en google sobre", "busca en google de",
        "busca en google", "buscar en google", "consulta en internet",
        "informacion reciente de", "informacion reciente sobre", "informacion veridica de",
        "informacion veridica sobre", "investiga en internet sobre", "investiga en internet",
        "busca en la red", "buscar en la red"
    ]):
        q_search = re.sub(
            r"^(?:.*?)(?:busca(?:r)? en internet(?: sobre| de)?|busca(?:r)? en la web(?: sobre| de)?|busca(?:r)? en google(?: sobre| de)?|consulta en internet(?: sobre| de)?|informacion reciente(?: de| sobre)?|informacion veridica(?: de| sobre)?|investiga(?:r)? en internet(?: sobre| de)?|busca(?:r)? en la red(?: sobre| de)?)\s*",
            "", cleaned, flags=re.IGNORECASE
        ).strip()
        mode_search = "research" if any(w in norm for w in ["investiga", "profund", "completo", "analisis"]) else "search"
        return (
            "web_search",
            {"query": q_search or cleaned, "mode": mode_search},
            f"Buscando información reciente y verídica en internet sobre '{q_search or cleaned}', señor Santiago..."
        )

    # 34. Open App / Program: "abre la calculadora", "abrir bloc de notas", "inicia chrome"
    m_open = _RE_OPEN_APP.match(norm)
    if m_open:
        target = m_open.group(1).strip()
        if target and target not in ["los ojos", "el corazon", "la mente", "bien los ojos", "las orejas", "pomodoro", "trabajo profundo"] and not target.startswith("modo "):
            return (
                "open_app",
                {"app_name": target},
                f"Con mucho gusto, señor Santiago. Abriendo {target} en su equipo."
            )

    return None


class BrainRouter:
    def __init__(self):
        self.primary_brain: str = "gemini"
        self.active_brain: str = "idle"
        self.active_model: str = ""
        self.forced_brain: Optional[str] = None
        self.active_gemini_model: str = settings.GEMINI_MODEL
        self.last_failover: Optional[dict] = None
        self._http_client: Optional[httpx.AsyncClient] = None
        self._http_client_loop: Optional[Any] = None
        self._provider_failures = {}
        self.stats: dict = {
            "today_date": datetime.now(timezone.utc).strftime("%Y-%m-%d"),
            "today": {
                "input": 0,
                "output": 0,
                "cost_estimate": 0.0,
                "by_brain": {
                    "gemini": {"input": 0, "output": 0, "cost_estimate": 0.0},
                    "claude": {"input": 0, "output": 0, "cost_estimate": 0.0},
                },
            },
            "month": {"input": 0, "output": 0, "cost_estimate": 0.0},
        }

    def get_client(self, timeout: float = 20.0) -> httpx.AsyncClient:
        """Returns or creates a reusable HTTP client safely bound to the active event loop."""
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            loop = None

        if (
            self._http_client is None
            or self._http_client.is_closed
            or self._http_client_loop is None
            or self._http_client_loop != loop
            or (self._http_client_loop and self._http_client_loop.is_closed())
        ):
            if self._http_client and not self._http_client.is_closed:
                old_client = self._http_client
                old_loop = self._http_client_loop
                # Safely close only if old_loop is still active and matches loop to avoid 'Event loop is closed'
                if old_loop and not old_loop.is_closed() and old_loop.is_running() and old_loop == loop:
                    async def _safe_close(c):
                        try:
                            await c.aclose()
                        except Exception:
                            pass
                    try:
                        asyncio.create_task(_safe_close(old_client))
                    except Exception:
                        pass
            self._http_client = httpx.AsyncClient(
                timeout=httpx.Timeout(timeout, connect=5.0),
                limits=httpx.Limits(max_keepalive_connections=10, max_connections=20),
            )
            self._http_client_loop = loop
        return self._http_client

    async def close(self):
        """Closes the underlying HTTP client connection pool."""
        if self._http_client and not self._http_client.is_closed:
            await self._http_client.aclose()
            self._http_client = None

    def _check_daily_rollover(self):
        today_str = datetime.now(timezone.utc).strftime("%Y-%m-%d")
        if self.stats.get("today_date") != today_str:
            self.stats["today_date"] = today_str
            self.stats["today"] = {
                "input": 0,
                "output": 0,
                "cost_estimate": 0.0,
                "by_brain": {
                    "gemini": {"input": 0, "output": 0, "cost_estimate": 0.0},
                    "claude": {"input": 0, "output": 0, "cost_estimate": 0.0},
                },
            }

    def record_usage(self, brain: str, input_tokens: int, output_tokens: int, model: Optional[str] = None):
        """Records token consumption and estimates cost."""
        self._check_daily_rollover()
        rates = DEFAULT_RATES.get(model or f"{brain}-default", DEFAULT_RATES[f"{brain}-default"])
        cost = (input_tokens / 1000.0 * rates["input_per_1k"]) + (output_tokens / 1000.0 * rates["output_per_1k"])

        self.stats["today"]["input"] += input_tokens
        self.stats["today"]["output"] += output_tokens
        self.stats["today"]["cost_estimate"] += cost

        brain_stats = self.stats["today"]["by_brain"].setdefault(brain, {"input": 0, "output": 0, "cost_estimate": 0.0})
        brain_stats["input"] += input_tokens
        brain_stats["output"] += output_tokens
        brain_stats["cost_estimate"] += cost

        self.stats["month"]["input"] += input_tokens
        self.stats["month"]["output"] += output_tokens
        self.stats["month"]["cost_estimate"] += cost

    def is_token_limit_exceeded(self) -> bool:
        """Checks if daily token usage exceeds the configured ceiling."""
        self._check_daily_rollover()
        total_today = self.stats["today"]["input"] + self.stats["today"]["output"]
        return total_today >= settings.DAILY_TOKEN_LIMIT

    async def fetch_live_gemini_models(self, api_key: str) -> List[str]:
        """
        Autonomously discovers all active models from Google API that support generateContent.
        """
        url = "https://generativelanguage.googleapis.com/v1beta/models"
        try:
            client = self.get_client()
            resp = await client.get(url, headers={"x-goog-api-key": api_key})
            if resp.status_code == 200:
                data = resp.json()
                discovered = []
                for m in data.get("models", []):
                    methods = m.get("supportedGenerationMethods", [])
                    name = m.get("name", "").replace("models/", "")
                    # Filter for text generation models excluding specialized tts/image/embeddings
                    if "generateContent" in methods and not any(x in name for x in ["tts", "image", "embedding", "aqa", "preview-10"]):
                        discovered.append(name)
                if discovered:
                    discovered.sort(key=lambda x: (
                        0 if "flash" in x else 1,
                        0 if ("3." in x or "3-" in x) else 1,
                        x
                    ))
                    logger.info(f"[AUTO_DISCOVERY] Modelos detectados en tiempo real: {discovered}")
                    return discovered
        except Exception as e:
            logger.warning(f"Error descubriendo modelos en vivo: {e}")
        return []

    async def probe_candidate_models(self, api_key: str) -> List[Dict[str, Any]]:
        """
        Tests candidate models one by one and updates self.active_gemini_model.
        """
        candidates = (await self.fetch_live_gemini_models(api_key))[:3]
        results = []
        client = self.get_client(timeout=8.0)
        for model in candidates:
            url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
            payload = {
                "contents": [{"role": "user", "parts": [{"text": "ping"}]}],
                "generationConfig": {"maxOutputTokens": 5}
            }
            try:
                resp = await client.post(url, headers={"x-goog-api-key": api_key}, json=payload, timeout=8.0)
                if resp.status_code == 200:
                    results.append({"model": model, "status": "working", "code": 200})
                    if not any(r["status"] == "working" for r in results[:-1]):
                        self.active_gemini_model = model
                        logger.info(f"[PROBE] Modelo fijado a: {model}")
                else:
                    results.append({"model": model, "status": "unavailable", "code": resp.status_code})
            except Exception as e:
                results.append({"model": model, "status": "error", "error": str(e)})

        return results

    async def _execute_gemini_request(
        self,
        api_key: str,
        models_to_try: List[str],
        formatted_contents: List[dict],
        system_prompt: Optional[str],
        tools: Optional[list],
        tenant: bool = False,
    ) -> dict:
        last_error = None
        payload: Dict[str, Any] = {
            "contents": formatted_contents,
            "generationConfig": {
                "temperature": 0.75,
                "maxOutputTokens": 3000,
            }
        }
        if system_prompt:
            payload["systemInstruction"] = {"parts": [{"text": system_prompt}]}
        tools_to_use = tools or []
        allowed_names = {entry["name"] for entry in tools_to_use}
        if tools_to_use:
            payload["tools"] = [{"functionDeclarations": tools_to_use}]

        attempted = set()
        queue = list(models_to_try)
        did_live_discovery = False

        while queue and len(attempted) < 3:
            model = queue.pop(0)
            if model in attempted:
                continue
            attempted.add(model)

            url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
            try:
                client = self.get_client()
                resp = await client.post(url, headers={"x-goog-api-key": api_key}, json=payload)

                if resp.status_code in [403, 400] and ("leaked" in resp.text.lower() or "API_KEY" in resp.text or "key" in resp.text.lower() or "forbidden" in resp.text.lower()):
                    logger.warning("[Gemini] El proveedor rechazó la clave de esta consulta.")
                    raise RuntimeError(f"HTTP {resp.status_code}")

                if resp.status_code in [503, 502, 504, 404, 429, 500]:
                    logger.warning(f"[AUTO_HEAL] {model} devolvió HTTP {resp.status_code}. Probando siguiente modelo...")
                    last_error = RuntimeError(f"HTTP {resp.status_code}")
                    if not tenant and resp.status_code == 404 and not did_live_discovery and not queue:
                        did_live_discovery = True
                        logger.info("[AUTO_HEAL] Modelos candidatos iniciales agotados con 404. Consultando modelos activos para esta clave...")
                        discovered = await self.fetch_live_gemini_models(api_key)
                        for dm in discovered:
                            if dm not in attempted:
                                queue.append(dm)
                    continue

                resp.raise_for_status()
                data = resp.json()
                candidates = data.get("candidates", [])
                if not candidates:
                    last_error = ValueError(f"Gemini {model} no devolvió candidatos.")
                    continue

                text = ""
                parts = candidates[0].get("content", {}).get("parts", [])
                for p in parts:
                    if "text" in p:
                        text += p["text"]

                executed_tools = []
                function_calls = [p["functionCall"] for p in parts if "functionCall" in p]
                if function_calls:
                    for fc in function_calls:
                        fn_name = fc.get("name")
                        fn_args = fc.get("args", {})
                        if fn_name not in allowed_names or not isinstance(fn_args, dict):
                            return {"brain": "gemini", "model": model, "text": "La herramienta solicitada no está autorizada.",
                                    "usage": {}, "executedTools": executed_tools}
                        try:
                            t_res = await action_dispatcher.request_tool(fn_name, fn_args)
                        except Exception:
                            t_res = "Error al ejecutar la herramienta."
                        if isinstance(t_res, dict) and t_res.get("requiresConfirmation"):
                            return {"brain": "gemini", "model": model, "text": t_res["message"],
                                    "usage": {}, "executedTools": executed_tools, "confirmations": [t_res["confirmation"]]}
                        executed_tools.append({"name": fn_name, "args": fn_args, "result": t_res})

                    followup_contents = list(formatted_contents)
                    followup_contents.append({"role": "model", "parts": parts})
                    followup_parts = [
                        {"functionResponse": {"name": et["name"], "response": {"result": et["result"]}}}
                        for et in executed_tools
                    ]
                    followup_contents.append({"role": "function", "parts": followup_parts})
                    followup_payload = dict(payload)
                    followup_payload["contents"] = followup_contents
                    try:
                        resp2 = await client.post(url, headers={"x-goog-api-key": api_key}, json=followup_payload)
                        if resp2.status_code == 200:
                            data2 = resp2.json()
                            cands2 = data2.get("candidates", [])
                            if cands2:
                                parts2 = cands2[0].get("content", {}).get("parts", [])
                                text = "".join(p.get("text", "") for p in parts2)
                    except Exception as fe:
                        logger.warning(f"Error en followup de Gemini: {fe}")

                    if not text:
                        text = "\n".join(str(et["result"]) for et in executed_tools)

                if not text.strip() or (not executed_tools and candidates[0].get("finishReason") == "MAX_TOKENS"):
                    raise ValueError("Gemini devolvió una respuesta vacía o incompleta.")
                usage = data.get("usageMetadata", {})
                inp_tok = usage.get("promptTokenCount", 0)
                out_tok = usage.get("candidatesTokenCount", 0)
                if not tenant:
                    self.record_usage("gemini", inp_tok, out_tok, model)

                if not tenant and self.active_gemini_model != model:
                    logger.info(f"[AUTO_HEAL] ¡Éxito! Modelo confirmado y actualizado a: {model}")
                    self.active_gemini_model = model

                return {
                    "text": text,
                    "brain": "gemini",
                    "model": model,
                    "usage": {"input": inp_tok, "output": out_tok},
                    "failover": False,
                    "executedTools": executed_tools,
                }
            except Exception as e:
                if "HTTP 403" in str(e) or "HTTP 400" in str(e):
                    raise e
                logger.warning("Error en Gemini (%s)", type(e).__name__)
                last_error = e
                continue

        raise last_error or RuntimeError("Todos los modelos de Gemini fallaron.")

    async def call_gemini(
        self,
        prompt: Optional[str] = None,
        contents: Optional[List[dict]] = None,
        system_prompt: Optional[str] = None,
        tools: Optional[list] = None,
        api_key_override: Optional[str] = None,
        **kwargs: Any,
    ) -> dict:
        """Calls Gemini API with candidate key cycling and self-healing model fallback."""
        api_key = api_key_override or settings.GEMINI_API_KEY
        if not api_key:
            raise ValueError("No hay una clave de Gemini disponible.")

        if contents:
            formatted_contents = contents
        elif prompt:
            formatted_contents = [{"role": "user", "parts": [{"text": prompt}]}]
        else:
            raise ValueError("Se requiere al menos un prompt o historial contents.")

        if kwargs.get("tenant_model"):
            return await self._execute_gemini_request(api_key, [kwargs["tenant_model"]], formatted_contents,
                                                      system_prompt, None, tenant=True)
        model = settings.GEMINI_MODEL or self.active_gemini_model
        models = [model] if model else (await self.fetch_live_gemini_models(api_key))[:3]
        if not models:
            raise ValueError("Gemini no anunció modelos disponibles para esta cuenta.")
        return await self._execute_gemini_request(api_key, models, formatted_contents, system_prompt, tools)

    async def call_claude(
        self,
        prompt: Optional[str] = None,
        contents: Optional[List[dict]] = None,
        system_prompt: Optional[str] = None,
        tools: Optional[list] = None,
        api_key_override: Optional[str] = None,
        **kwargs: Any,
    ) -> dict:
        """Calls Anthropic Claude API with automatic error diagnostics and model candidates."""
        api_key = api_key_override or settings.ANTHROPIC_API_KEY
        if not api_key:
            raise ValueError("ANTHROPIC_API_KEY no configurada o saldo en $0.")

        models_to_try = [kwargs.get("tenant_model") or settings.ANTHROPIC_MODEL]

        url = "https://api.anthropic.com/v1/messages"
        headers = {
            "x-api-key": api_key,
            "anthropic-version": "2023-06-01",
            "content-type": "application/json",
        }

        claude_messages = []
        if contents:
            for item in contents:
                role = "assistant" if item.get("role") in ["model", "assistant"] else "user"
                parts = item.get("parts", [])
                text_part = "".join(p.get("text", "") for p in parts if isinstance(p, dict))
                if text_part:
                    claude_messages.append({"role": role, "content": text_part})
        elif prompt:
            claude_messages.append({"role": "user", "content": prompt})

        if not claude_messages:
            claude_messages.append({"role": "user", "content": "Hola"})

        last_err = None
        client = self.get_client(timeout=45.0)
        for model in models_to_try:
            payload: Dict[str, Any] = {
                "model": model,
                "max_tokens": 4096,
                "messages": claude_messages,
            }
            if system_prompt:
                payload["system"] = system_prompt

            resp = await client.post(url, headers=headers, json=payload, timeout=45.0)
            if resp.status_code == 200:
                data = resp.json()
                text = ""
                for block in data.get("content", []):
                    if block.get("type") == "text":
                        text += block.get("text", "")

                if not text.strip() or data.get("stop_reason") == "max_tokens":
                    raise ValueError("Respuesta de Claude vacía o incompleta.")
                usage = data.get("usage", {})
                inp_tok = usage.get("input_tokens", 0)
                out_tok = usage.get("output_tokens", 0)
                if not kwargs.get("tenant_model"):
                    self.record_usage("claude", inp_tok, out_tok, model)

                return {
                    "text": text,
                    "brain": "claude",
                    "model": model,
                    "usage": {"input": inp_tok, "output": out_tok},
                    "failover": True,
                }
            else:
                err_text = resp.text
                if "credit balance is too low" in err_text.lower():
                    raise RuntimeError("Claude informó saldo insuficiente.")
                elif resp.status_code == 401:
                    raise RuntimeError("Anthropic Claude: Clave de API inválida o no autorizada (401).")
                last_err = f"HTTP {resp.status_code}"
                logger.warning(f"[Claude] Modelo {model} falló: {last_err}")

        raise RuntimeError(f"Claude falló: {last_err}")

    async def call_groq(
        self,
        prompt: Optional[str] = None,
        contents: Optional[List[dict]] = None,
        system_prompt: Optional[str] = None,
        tools: Optional[list] = None,
        api_key_override: Optional[str] = None,
        **kwargs: Any,
    ) -> dict:
        """Calls Groq API with automatic model candidate fallback."""
        api_key = api_key_override or settings.GROQ_API_KEY
        if not api_key:
            raise ValueError("GROQ_API_KEY no configurada o clave previamente invalidada (HTTP 401).")

        url = "https://api.groq.com/openai/v1/chat/completions"
        headers = {
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
        }

        messages = []
        if system_prompt:
            messages.append({"role": "system", "content": system_prompt})

        if contents:
            for item in contents:
                role = "assistant" if item.get("role") in ["model", "assistant"] else "user"
                parts = item.get("parts", [])
                text_part = "".join(p.get("text", "") for p in parts if isinstance(p, dict))
                if text_part:
                    messages.append({"role": role, "content": text_part})
        elif prompt:
            messages.append({"role": "user", "content": prompt})

        if not any(m.get("content") for m in messages if m.get("role") == "user"):
            messages.append({"role": "user", "content": prompt or "Hola Liseth"})

        models_to_try = [kwargs.get("tenant_model") or settings.GROQ_MODEL]

        from app.services.personality import personality_manager
        temp = float(kwargs.get("temperature", personality_manager.current.get_temperature()))
        last_err = None
        client = self.get_client(timeout=20.0)
        for model in models_to_try:
            payload = {
                "model": model,
                "messages": messages,
                "temperature": temp,
                "max_tokens": 3000,
            }
            try:
                resp = await client.post(url, headers=headers, json=payload, timeout=20.0)
                if resp.status_code == 200:
                    data = resp.json()
                    text = data.get("choices", [{}])[0].get("message", {}).get("content", "")
                    if not text or data["choices"][0].get("finish_reason") == "length":
                        raise ValueError("Respuesta de Groq vacía o incompleta.")
                    usage = data.get("usage", {})
                    inp_tok = usage.get("prompt_tokens", 0)
                    out_tok = usage.get("completion_tokens", 0)
                    if not kwargs.get("tenant_model"):
                        self.record_usage("groq", inp_tok, out_tok, model)
                    return {
                        "text": text,
                        "brain": "groq",
                        "model": model,
                        "usage": {"input": inp_tok, "output": out_tok},
                        "failover": True,
                    }
                elif resp.status_code == 401 or "invalid_api_key" in resp.text:
                    logger.warning("[Groq] Clave API inválida (HTTP 401). Desactivando reintentos con Groq.")
                    last_err = "HTTP 401"
                    break
                else:
                    last_err = f"HTTP {resp.status_code}"
                    logger.warning(f"[Groq] Modelo {model} no disponible: {last_err}")
            except Exception as e:
                last_err = str(e)
                logger.warning("Error en Groq (%s)", type(e).__name__)

        raise RuntimeError(f"Groq falló con todos los modelos candidatos: {last_err}")

    async def call_openai(
        self,
        prompt: Optional[str] = None,
        contents: Optional[List[dict]] = None,
        system_prompt: Optional[str] = None,
        tools: Optional[list] = None,
        api_key_override: Optional[str] = None,
        **kwargs: Any,
    ) -> dict:
        """Calls OpenAI API (GPT-4o / GPT-4o-mini)."""
        api_key = api_key_override or settings.OPENAI_API_KEY
        if not api_key:
            raise ValueError("OPENAI_API_KEY no está configurada.")

        url = "https://api.openai.com/v1/chat/completions"
        headers = {
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
        }

        messages = []
        if system_prompt:
            messages.append({"role": "system", "content": system_prompt})

        if contents:
            for item in contents:
                role = "assistant" if item.get("role") in ["model", "assistant"] else "user"
                parts = item.get("parts", [])
                text_part = "".join(p.get("text", "") for p in parts if isinstance(p, dict))
                if text_part:
                    messages.append({"role": role, "content": text_part})
        elif prompt:
            messages.append({"role": "user", "content": prompt})

        if not any(m.get("content") for m in messages if m.get("role") == "user"):
            messages.append({"role": "user", "content": prompt or "Hola Liseth"})

        from app.services.personality import personality_manager
        model = kwargs.get("tenant_model") or settings.OPENAI_MODEL or "gpt-4o-mini"
        payload = {
            "model": model,
            "messages": messages,
            "temperature": float(kwargs.get("temperature", personality_manager.current.get_temperature())),
            "max_tokens": 3000,
        }

        client = self.get_client(timeout=20.0)
        resp = await client.post(url, headers=headers, json=payload, timeout=20.0)
        resp.raise_for_status()
        data = resp.json()

        text = data.get("choices", [{}])[0].get("message", {}).get("content", "")
        if not text or data["choices"][0].get("finish_reason") == "length":
            raise ValueError("Respuesta de OpenAI vacía o incompleta.")
        usage = data.get("usage", {})
        inp_tok = usage.get("prompt_tokens", 0)
        out_tok = usage.get("completion_tokens", 0)
        if not kwargs.get("tenant_model"):
            self.record_usage("openai", inp_tok, out_tok, model)

        return {
            "text": text,
            "brain": "openai",
            "model": model,
            "usage": {"input": inp_tok, "output": out_tok},
            "failover": True,
        }

    async def call_ollama(
        self,
        prompt: Optional[str] = None,
        contents: Optional[List[dict]] = None,
        system_prompt: Optional[str] = None,
        tools: Optional[list] = None,
        **kwargs: Any,
    ) -> dict:
        """Calls Local Ollama LLM (100% offline on Santiago's PC)."""
        url = f"{settings.OLLAMA_BASE_URL.rstrip('/')}/api/chat"
        messages = []
        if system_prompt:
            messages.append({"role": "system", "content": system_prompt})

        if contents:
            for item in contents:
                role = "assistant" if item.get("role") in ["model", "assistant"] else "user"
                parts = item.get("parts", [])
                text_part = "".join(p.get("text", "") for p in parts if isinstance(p, dict))
                if text_part:
                    messages.append({"role": role, "content": text_part})
        elif prompt:
            messages.append({"role": "user", "content": prompt})

        payload = {
            "model": settings.OLLAMA_MODEL or "llama3.2",
            "messages": messages,
            "stream": False,
        }

        client = self.get_client(timeout=30.0)
        resp = await client.post(url, json=payload, timeout=30.0)
        resp.raise_for_status()
        data = resp.json()

        text = data.get("message", {}).get("content", "")
        if not text or data.get("done") is False or data.get("done_reason") == "length":
            raise ValueError("Respuesta de Ollama vacía o incompleta.")
        inp_tok = data.get("prompt_eval_count", 0)
        out_tok = data.get("eval_count", 0)
        self.record_usage("ollama", inp_tok, out_tok, settings.OLLAMA_MODEL)

        return {
            "text": text,
            "brain": "ollama",
            "model": settings.OLLAMA_MODEL,
            "usage": {"input": inp_tok, "output": out_tok},
            "failover": True,
        }

    async def generate_response(
        self,
        prompt: Optional[str] = None,
        contents: Optional[List[dict]] = None,
        system_prompt: Optional[str] = None,
        tools: Optional[list] = None,
        api_key_gemini: Optional[str] = None,
        api_key_claude: Optional[str] = None,
        api_key_groq: Optional[str] = None,
        api_key_openai: Optional[str] = None,
        user_id: Optional[str] = None,
        platform: Optional[str] = None,
        **kwargs: Any,
    ) -> dict:
        """
        Executes query on primary brain (Gemini with autonomous self-healing).
        Automatically cascades through auxiliary brains:
        1. Gemini (primary)
        2. Groq (ultra-fast Llama 3.3)
        3. Claude (deep reasoning)
        4. OpenAI (GPT-4o)
        5. Ollama (offline local)
        """
        if self.is_token_limit_exceeded():
            raise ValueError(f"Límite diario de tokens alcanzado ({settings.DAILY_TOKEN_LIMIT} tokens). Consulta pausada.")

        # Zero-latency local Windows automation check
        candidate_text = prompt
        if not candidate_text and contents:
            for c in reversed(contents):
                if c.get("role") in ["user"]:
                    parts = c.get("parts", [])
                    candidate_text = "".join(p.get("text", "") for p in parts if isinstance(p, dict))
                    if candidate_text:
                        break

        from app.ops.runtime import ACTIVE
        allow_host_tools = bool(kwargs.get("allow_host_tools", False)) and (not ACTIVE or ACTIVE["tools"])
        requested = None if tools is None else {t.get("name") for t in tools if isinstance(t, dict)}
        tools = [t for t in SYSTEM_TOOL_DECLARATIONS
                 if allow_host_tools and (requested is None or t["name"] in requested)]
        allowed = {t["name"] for t in tools}
        if candidate_text and allow_host_tools:
            direct_intent = detect_direct_intent(candidate_text)
            if direct_intent and direct_intent[0] in allowed:
                name, args, _ = direct_intent
                base = {"brain": "native-automation", "model": "direct-intent", "usage": {"input": 0, "output": 0},
                        "failover": False, "executedTools": []}
                try:
                    result = await action_dispatcher.request_tool(name, args)
                except Exception:
                    logger.exception("Fallo en la acción local %s", name)
                    return {**base, "text": "Error al ejecutar la acción local."}
                if isinstance(result, dict) and result.get("requiresConfirmation"):
                    return {**base, "text": result["message"], "confirmations": [result["confirmation"]]}
                return {**base, "text": str(result), "executedTools": [{"name": name, "args": args, "result": result}]}

        if not system_prompt:
            from app.services.soul_service import soul_service
            system_prompt = soul_service.build_system_instruction(owner=allow_host_tools, message=candidate_text or "")
            if allow_host_tools and candidate_text:
                try:
                    from app.knowledge.engine import knowledge_engine
                    if knowledge_engine.should_retrieve_for_message(candidate_text):
                        ctx = knowledge_engine.build_grounded_context(candidate_text, user_id="owner")
                        if ctx.get("used"):
                            system_prompt = f"{system_prompt}\n\n{ctx['prompt_block']}"
                except Exception:
                    pass

        if not candidate_text and not contents:
            raise ValueError("La consulta está vacía.")
        from app.services.model_orchestrator import model_orchestrator

        # Keep complete recent messages (including multimodal parts), starting with a user turn.
        text_only = True
        if contents:
            text_only = all("text" in part for turn in contents for part in turn.get("parts", []))
            if text_only and (len(contents) > 10 or sum(len(str(c)) for c in contents) > 10000):
                contents = model_orchestrator.compress_messages(contents, max_recent=8)
            recent = contents[-12:]
            offset = next((i for i, item in enumerate(recent) if item.get("role") == "user"), 0)
            contents = recent[offset:]

        use_host_providers = kwargs.get("use_host_providers", True)
        if use_host_providers and text_only and not self.forced_brain and candidate_text:
            from app.services.intelligence import exact_number
            number = exact_number(candidate_text)
            if number is not None:
                return {"brain": "native-automation", "model": "integer-v1", "text": number,
                        "usage": {"input": 0, "output": 0}, "failover": False}
        providers = (
            ("gemini", self.call_gemini, api_key_gemini or (settings.GEMINI_API_KEY if use_host_providers else None)),
            ("groq", self.call_groq, api_key_groq or (settings.GROQ_API_KEY if use_host_providers else None)),
            ("claude", self.call_claude, api_key_claude or (settings.ANTHROPIC_API_KEY if use_host_providers else None)),
            ("openai", self.call_openai, api_key_openai or (settings.OPENAI_API_KEY if use_host_providers else None)),
            ("ollama", self.call_ollama, settings.OLLAMA_ENABLED and use_host_providers),
        )
        # Prefer local CPU for short text turns. Multimodal input needs a compatible provider.
        local = ("qwen-local", local_chat.respond, use_host_providers and text_only and local_chat.installed())
        task_tier = model_orchestrator.classify_task(candidate_text or "")
        complex_task = task_tier == "heavy" or bool(re.search(
            r"\b(arquitectura|depura|demuestra|programa|optimiza|refactoriza|analiza)\b", candidate_text or "", re.I))
        providers = (*providers, local) if complex_task else (local, *providers)
        if ACTIVE:
            selected = ACTIVE["model"]
            remote = self.stats["today"]["by_brain"].get(selected, {})
            spent = remote.get("input", 0) + remote.get("output", 0)
            allow_remote = ACTIVE["profile"] != "offline" and spent < ACTIVE["remoteBudget"]
            providers = tuple(item for item in providers if item[0] == "qwen-local"
                              or (allow_remote and item[0] == selected))
            if allow_remote:
                providers = tuple(sorted(providers, key=lambda item: item[0] != selected))
        forced = self.forced_brain if use_host_providers else None
        if not forced and use_host_providers and kwargs.get("intent"):
            from app.services.intelligence import observations
            providers = observations.rank_local(providers, kwargs["intent"])

        async def _execute_cascade() -> dict:
            deadline = asyncio.get_running_loop().time() + 30
            failover_errors = []
            for name, provider, credential in providers:
                if not credential or (forced and name != forced):
                    continue
                fingerprint = hashlib.sha256(str(credential).encode()).digest()[:16]
                scope = (name, fingerprint)
                failures, retry_at = self._provider_failures.get(scope, (0, 0))
                if retry_at > time.monotonic():
                    failover_errors.append(f"{name} en espera de recuperación")
                    continue
                remaining = deadline - asyncio.get_running_loop().time()
                if remaining <= 0:
                    break
                try:
                    keyed = {} if name in {"ollama", "qwen-local"} else {"api_key_override": credential}
                    if name == "qwen-local" and platform == "voice":
                        keyed["voice"] = True
                    # Closed questions need neither profile data nor the default desktop tools.
                    compact = name == "qwen-local" and kwargs.get("standalone_local", False)
                    provider_system = None if compact else system_prompt
                    provider_tools = None if compact else tools
                    result = await asyncio.wait_for(provider(prompt, contents, provider_system, provider_tools, **keyed),
                                                    timeout=min(remaining, 27.0 if name == "qwen-local" else 12.0))
                    is_complete, completeness_reason = model_orchestrator.check_response_completeness(result)
                    if not is_complete:
                        raise ValueError(f"Respuesta incompleta ({completeness_reason}).")
                    self.active_brain = name
                    self.active_model = result.get("model", "")
                    self._provider_failures.pop(scope, None)
                    if failover_errors:
                        self.last_failover = {"timestamp": datetime.now(timezone.utc).isoformat(),
                                              "reason": failover_errors[0], "fallback": name}
                    if name == "qwen-local":
                        usage = result["usage"]
                        self.record_usage(name, usage["input"], usage["output"], result["model"])
                    result["failover"] = bool(failover_errors) or (not forced and name not in {"gemini", "qwen-local"})
                    result["taskTier"] = task_tier
                    return result
                except Exception as exc:
                    # A rejected answer is specific to this turn. The server was reachable.
                    if (name == "qwen-local" and isinstance(exc, IncompleteLocalResponse)
                            and exc.reason in {"unverified_step", "numeric_mismatch", "non_numeric"}):
                        self._provider_failures.pop(scope, None)
                        self.record_usage(name, exc.usage.get("input", 0), exc.usage.get("output", 0),
                                          "qwen-local-default")
                        failover_errors.append(f"{name} ({exc.reason}, llamadas={exc.calls})")
                        logger.warning("Respuesta local descartada por validación: %s", exc.reason)
                        continue
                    if scope not in self._provider_failures and len(self._provider_failures) >= 128:
                        self._provider_failures.pop(next(iter(self._provider_failures)))
                    failures = min(failures + 1, 6)
                    delay = 0 if failures == 1 else min(120, 5 * 2 ** (failures - 2))
                    status = getattr(getattr(exc, "response", None), "status_code", None)
                    if status in (401, 403) or "HTTP 401" in str(exc) or "(401)" in str(exc):
                        reason = f"{name} rechazó la credencial"
                        delay = 900
                    elif "saldo insuficiente" in str(exc).lower():
                        reason = f"{name} sin saldo disponible"
                        delay = 900
                    elif isinstance(exc, IncompleteLocalResponse):
                        reason = f"{name} ({exc.reason}, intentos={len(exc.attempts)})"
                    else:
                        reason = f"{name} HTTP {status}" if status else f"{name} ({type(exc).__name__})"
                    self._provider_failures[scope] = failures, time.monotonic() + delay
                    failover_errors.append(reason)
                    logger.warning("Proveedor no disponible: %s", reason)

            # 7. Ultimate Safeguard: Embedded Autonomous Cognitive Engine (100% Offline & Native)
            try:
                from app.services.embedded_brain import embedded_engine
                res = embedded_engine.process(
                    prompt=candidate_text or prompt or "",
                    user_name="Señor Santiago",
                    platform=platform or "general",
                )
                self.active_brain = "embedded-cognitive"
                self.active_model = res.get("model", "")
                self.last_failover = {"timestamp": datetime.now(timezone.utc).isoformat(), "reason": ", ".join(failover_errors) or "Sin proveedor disponible", "fallback": "embedded-engine"}
                res["text"] = "Modo local por reglas. " + res["text"]
                res["usage"] = {"input": 0, "output": 0}
                res["taskTier"] = task_tier
                return res
            except Exception as emb_err:
                logger.error(f"[FAILOVER] Error en motor cognitivo embebido: {emb_err}")

            # Si ningún cerebro auxiliar está configurado o todos fallaron
            diagnostics = "\n".join(f"• {e}" for e in failover_errors)
            return {
                "text": f"Señor Santiago, he intentado conectar con su cerebro principal y la cascada de cerebros auxiliares disponibles, pero se presentaron las siguientes novedades:\n\n{diagnostics}\n\nPor favor revise sus claves de API en el archivo `.env` o en el panel de configuración (⚙️) para restablecer la comunicación.",
                "brain": "system",
                "model": self.active_gemini_model,
                "usage": {"input": 0, "output": 0},
                "failover": False,
                "autonomousNotice": True,
                "taskTier": task_tier,
            }

        if not tools and text_only and candidate_text and user_id and use_host_providers:
            # Only share equivalent, read-only calls within an identified scope.
            # The in-flight table holds a digest, never the request or credentials.
            scope = json.dumps([user_id, platform, kwargs.get("conversation_id"), kwargs.get("project"),
                                prompt, contents, system_prompt, forced, allow_host_tools, kwargs.get("standalone_local"),
                                [credential for _, _, credential in providers]],
                               sort_keys=True, ensure_ascii=False, separators=(",", ":"))
            call_key = hashlib.sha256(scope.encode("utf-8")).hexdigest()
            return await model_orchestrator.coalesce(call_key, _execute_cascade)
        return await _execute_cascade()


brain_router = BrainRouter()
