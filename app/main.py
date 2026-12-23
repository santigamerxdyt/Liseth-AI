"""
JARVIS / Liseth - FastAPI Application Entrypoint.
Provides secure API endpoints, authentication middleware, CORS protection, and static file serving.
"""
import logging
from contextlib import asynccontextmanager
from fastapi import FastAPI, Request, Response, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from app.config import settings, BASE_DIR
from app import __version__
from app.ops import runtime
from app.core.auth import is_authenticated, is_owner_or_creator_authenticated
from app.core.database import engine
from app.core.migrator import run_migration_if_needed
from app.routers.auth_router import router as auth_router
from app.routers.files_router import router as files_router
from app.routers.brain_router import router as brain_router
from app.routers.system_router import router as system_router
from app.routers.audit_router import router as audit_router
from app.routers.tts_router import router as tts_router
from app.routers.voice_router import router as voice_router
from app.routers.google_router import router as google_router
from app.routers.scheduler_router import router as scheduler_router
from app.routers.notifications_router import router as notifications_router
from app.routers.credentials_router import router as credentials_router
from app.routers.nfc_router import router as nfc_router
from app.routers.suite_router import router as suite_router
from app.routers.saas_router import router as saas_router
from app.routers.memory_router import router as memory_router
from app.routers.code_router import router as code_router
from app.routers.autonomous_router import router as autonomous_router
from app.routers.network_router import router as network_router
from app.routers.knowledge_router import router as knowledge_router
from app.routers.intelligence_router import firebase_router, router as intelligence_router
from app.routers.projects import public as project_reports_router, router as projects_router


# Setup logger with automatic secret/token redaction filter (CWE-532 protection)
import re as _re


class SensitiveLogRedactionFilter(logging.Filter):
    """Redacts API keys, Telegram bot tokens, and bearer tokens from log records."""

    _PATTERNS = (
        (_re.compile(r"(https?://api\.telegram\.org/bot)\d+:[A-Za-z0-9_-]+"), r"\1[REDACTED_BOT_TOKEN]"),
        (_re.compile(r"([?&](?:key|api_key|token|access_token)=)[^&\s\"']+"), r"\1[REDACTED]"),
        (_re.compile(r"\b(sk-ant-[A-Za-z0-9_-]{8,}|sk-[A-Za-z0-9_-]{16,}|gsk_[A-Za-z0-9_-]{16,}|AQ\.[A-Za-z0-9_-]{16,}|AIza[0-9A-Za-z_-]{20,})\b"), "[REDACTED_API_KEY]"),
    )

    @classmethod
    def sanitize_text(cls, text: str) -> str:
        if not isinstance(text, str) or not text:
            return text
        out = text
        for pattern, repl in cls._PATTERNS:
            out = pattern.sub(repl, out)
        return out

    def filter(self, record: logging.LogRecord) -> bool:
        try:
            msg = record.getMessage()
            redacted = self.sanitize_text(msg)
            if redacted != msg:
                record.msg = redacted
                record.args = ()
        except Exception:
            pass
        return True


logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s"
)
_redaction_filter = SensitiveLogRedactionFilter()
logging.getLogger().addFilter(_redaction_filter)
for _handler in logging.getLogger().handlers:
    _handler.addFilter(_redaction_filter)
# Prevent httpx/httpcore from logging full outbound URLs with tokens at INFO level
logging.getLogger("httpx").setLevel(logging.WARNING)
logging.getLogger("httpcore").setLevel(logging.WARNING)

logger = logging.getLogger("jarvis.server")


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Application lifespan manager for startup and shutdown routines."""
    logger.info("Iniciando JARVIS / Liseth...")
    import time
    app.state.started_at = time.monotonic()

    # 1. Attach diagnostics logger & check security configuration
    from app.services.diagnostics_service import diagnostics_service
    diagnostics_service.attach_logger("jarvis")
    try:
        settings.validate_security(strict=bool(runtime.ACTIVE) or settings.ENV == "production")
    except Exception as e:
        if runtime.ACTIVE or settings.ENV == "production":
            raise
        logger.warning(f"Aviso de seguridad en configuración: {e}")

    app.state.storage_ready = False
    # 2. Initialize database & migrate legacy JSON if needed
    try:
        migration_stats = await run_migration_if_needed()
        app.state.storage_ready = True
        logger.info(f"Base de datos SQLite inicializada. Migración: {migration_stats}")
        from app.services.saas_service import saas_service
        if not settings.FREE_ACCESS and not runtime.ACTIVE:
            await saas_service.ensure_seeded()
            logger.info("Plataforma SaaS inicializada.")
    except Exception as e:
        logger.error(f"Error inicializando base de datos / migración: {e}", exc_info=True)
        if runtime.ACTIVE or settings.ENV == "production":
            raise

    # 3. Configure native voice engine loop
    import asyncio
    from app.services.voice_engine import voice_engine
    voice_engine.set_event_loop(asyncio.get_running_loop())
    from app.services.background_worker_service import background_worker
    background_worker.start()

    # 4. Start Autonomous Background Heartbeat Sentinel
    try:
        from app.services.heartbeat_service import heartbeat_service
        if settings.BACKGROUND_ENABLED:
            heartbeat_service.start()
    except Exception as e:
        logger.error(f"Error iniciando centinela autónomo (heartbeat): {e}", exc_info=True)

    # 5. Start Bidirectional Telegram Polling Bot if configured
    try:
        from app.services.telegram_service import telegram_service
        if settings.BACKGROUND_ENABLED and (not runtime.ACTIVE or runtime.ACTIVE["notifications"]):
            telegram_service.start()
    except Exception as e:
        logger.error(f"Error iniciando bot bidireccional de Telegram: {e}", exc_info=True)

    # 6. Initialize LISETH 3.0 Autonomous Core (always recover persisted tasks; loop only when BACKGROUND_ENABLED)
    try:
        from app.autonomous.core import autonomous_core
        if settings.BACKGROUND_ENABLED and (not runtime.ACTIVE or (
                runtime.ACTIVE["autonomy"] == 2 and runtime.ACTIVE["agents"] == ["local"])):
            autonomous_core.start()
        elif runtime.ACTIVE:
            from app.ops.recovery import recover_tasks
            recover_tasks(BASE_DIR, autonomous_core.scheduler)
        else:
            autonomous_core.scheduler.recover_after_restart()
    except Exception as e:
        logger.error(f"Error iniciando Autonomous Core: {e}", exc_info=True)

    supervisor = None
    if runtime.ACTIVE:
        from app.ops.lifecycle import supervise
        stopping = asyncio.Event()
        supervisor = asyncio.create_task(supervise(BASE_DIR, stopping, background_worker, engine))
    try:
        yield
    finally:
        app.state.storage_ready = False
        if supervisor:
            stopping.set()
            await supervisor
        background_worker.shutdown()
        # Shutdown
        logger.info("Cerrando motor de voz, centinela autónomo y conexiones...")
        try:
            from app.autonomous.core import autonomous_core
            autonomous_core.stop()
        except Exception:
            pass
        try:
            from app.network.hub import intelligence_network
            await intelligence_network.shutdown()
        except Exception:
            pass
        try:
            from app.services.telegram_service import telegram_service
            telegram_service.stop()
        except Exception:
            pass
        try:
            from app.services.heartbeat_service import heartbeat_service
            heartbeat_service.stop()
        except Exception:
            pass
        voice_engine.stop()
        try:
            from app.services.ego_browser_service import ego_browser_service
            await asyncio.to_thread(ego_browser_service.shutdown)
        except Exception:
            logger.warning("No se pudo cerrar el navegador de pruebas de Liseth.")
        try:
            from app.services.audio_manager import audio_manager
            audio_manager.shutdown()
        except Exception:
            pass
        await engine.dispose()
        from app.services.local_chat import local_chat
        await asyncio.to_thread(local_chat.close)
        try:
            from app.services.brain_router import brain_router
            await brain_router.close()
        except Exception:
            pass
        diagnostics_service.detach_logger("jarvis")
        logger.info("JARVIS / Liseth detenido correctamente.")


app = FastAPI(
    title="Liseth - AI Personal Assistant",
    description="Sistema de asistencia personal con doble cerebro (Gemini/Claude) y herramientas avanzadas.",
    version=__version__,
    lifespan=lifespan,
)

# Configure CORS restricted to own origin and configured origins
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.ALLOWED_ORIGINS,
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "DELETE", "OPTIONS", "PATCH"],
    allow_headers=["*"],
)


# Security: Whitelist of local loopback client addresses
LOCAL_IPS = {"127.0.0.1", "::1", "localhost", "testclient"}


@app.middleware("http")
async def local_only_guard_middleware(request: Request, call_next):
    """
    Enforces strict local machine access. Rejects any connection from external LAN or remote IPs.
    """
    if settings.LOCAL_ONLY or settings.FREE_ACCESS:
        import os as _os
        peer_route = request.url.path.startswith("/api/network/peer/")
        allow_peers = _os.getenv("LISETH_NETWORK_ACCEPT_PEERS", "false").lower() in ("true", "1", "yes")
        client_host = request.client.host if request.client else None
        if client_host not in LOCAL_IPS and not (peer_route and allow_peers):
            logger.warning(f"Acceso externo no autorizado bloqueado desde IP: {client_host}")
            return JSONResponse(
                status_code=status.HTTP_403_FORBIDDEN,
                content={
                    "ok": False,
                    "error": "Acceso restringido: Liseth opera exclusivamente en modo local privado para Santiago. Conexiones externas bloqueadas.",
                },
            )
    return await call_next(request)


# Security Authentication Middleware for /api/* routes
# The exact v1 report path enforces its own scoped API key, even in free mode.
EXEMPT_API_PATHS = {
    "/api/v1/project-report",
    "/api/status",
    "/api/system/status",
    "/api/auth/login",
    "/api/auth/status",
    "/api/auth/logout",
    "/api/auth/verify-launch-code",
    "/api/health",
    "/api/saas/auth/register",
    "/api/saas/auth/login",
    "/api/saas/auth/logout",
    "/api/saas/auth/firebase",
    "/api/saas/auth/verify-email",
    "/api/saas/auth/forgot-password",
    "/api/saas/auth/reset-password",
    "/api/saas/firebase/config",
    "/api/saas/plans",
    "/api/saas/billing/gateways",
    "/api/saas/billing/quote",
    "/api/saas/billing/webhook",
    "/api/nfc/payments/webhook",
    "/api/saas/startup-sequence",
}





# These subsystems operate on one computer and share its local state.
HOST_ONLY_PREFIXES = (
    "/api/voice", "/api/system", "/api/audit", "/api/google", "/api/scheduler",
    "/api/notifications", "/api/credentials", "/api/nfc", "/api/suite",
    "/api/config", "/api/history", "/api/brain/soul", "/api/brain/memories",
    "/api/memory", "/api/personality", "/api/code", "/api/autonomous",
    "/api/network", "/api/knowledge", "/api/intelligence", "/api/firebase",
)
HOST_OWNER_ONLY_API_PATHS = {
    "/api/brain/switch", "/api/brain/force", "/api/brain/test-models", "/api/brain/chat",
    "/api/brain/status", "/api/brain/stats", "/api/brain/skills",
}


@app.middleware("http")
async def api_auth_middleware(request: Request, call_next):
    """
    Protects all /api/* routes by verifying authentication sessions.
    Returns 401 JSON if unauthorized, or 403 if a standard SaaS tenant attempts host-level commands.
    """
    path = request.url.path
    clean_path = path.rstrip("/") or "/"
    blocked = runtime.restricted(clean_path, request.method)
    if blocked:
        return JSONResponse(status_code=403, content={"ok": False, "error": "profile_restriction", "detail": blocked})

    if settings.LOCAL_ONLY or settings.FREE_ACCESS:
        import os as _os
        peer_route = clean_path.startswith("/api/network/peer/")
        allow_peers = _os.getenv("LISETH_NETWORK_ACCEPT_PEERS", "false").lower() in ("true", "1", "yes")
        allowed_hosts = {"127.0.0.1", "localhost", "::1"}
        if request.client and request.client.host == "testclient":
            allowed_hosts.add("testserver")
        if request.url.hostname not in allowed_hosts and not (peer_route and allow_peers):
            return JSONResponse(status_code=403, content={"error": "Servidor local. Host no autorizado."})
    origin = request.headers.get("origin")
    if path.startswith("/api/") and origin and origin not in settings.ALLOWED_ORIGINS:
        return JSONResponse(status_code=403, content={"error": "Origen no autorizado."})

    if settings.FREE_ACCESS and (clean_path == "/api/saas" or clean_path.startswith("/api/saas/")):
        return JSONResponse(status_code=403, content={"ok": False, "freeAccess": True, "error": "Cuentas y monetizacion desactivadas. Usa el asistente en modo libre."})

    # Check if request targets an API route that is not exempt
    public_link = request.method == "GET" and clean_path.startswith(("/api/nfc/l/", "/api/nfc/files/download/"))
    peer_signed_route = clean_path.startswith("/api/network/peer/")
    if path.startswith("/api") and not public_link and not peer_signed_route and path not in EXEMPT_API_PATHS and clean_path not in EXEMPT_API_PATHS:
        # Preflight OPTIONS requests are handled by CORS middleware
        if request.method != "OPTIONS":
            if not is_authenticated(request):
                return JSONResponse(
                    status_code=status.HTTP_401_UNAUTHORIZED,
                    content={
                        "ok": False,
                        "authRequired": True,
                        "error": "Acceso restringido. Por favor ingrese su PIN de acceso personal (Santiago).",
                    },
                )
            is_host_only = clean_path in HOST_OWNER_ONLY_API_PATHS or (
                any(clean_path == prefix or clean_path.startswith(prefix + "/") for prefix in HOST_ONLY_PREFIXES)
            )
            if is_host_only and not is_owner_or_creator_authenticated(request):
                return JSONResponse(
                    status_code=status.HTTP_403_FORBIDDEN,
                    content={
                        "ok": False,
                        "error": "Acceso denegado: Esta acción de control del sistema anfitrión es exclusiva del propietario CREATOR (Señor Santiago).",
                    },
                )

    # Add security headers to response
    response: Response = await call_next(request)
    if runtime.ACTIVE and runtime.ACTIVE["profile"] == "offline":
        response.headers["Content-Security-Policy"] = (
            "default-src 'self' data: blob:; connect-src 'self'; script-src 'self' 'unsafe-inline' blob:; "
            "style-src 'self' 'unsafe-inline'; object-src 'none'; frame-ancestors 'none'; base-uri 'self'")
        response.headers["X-DNS-Prefetch-Control"] = "off"
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
    response.headers["X-XSS-Protection"] = "1; mode=block"
    mic = "()" if runtime.ACTIVE and runtime.ACTIVE["voice"] == "off" else "(self)"
    response.headers["Permissions-Policy"] = f"camera=(), microphone={mic}, geolocation=()"
    response.headers["Cross-Origin-Opener-Policy"] = "same-origin-allow-popups"
    return response


# Include Routers
app.include_router(system_router)
app.include_router(audit_router)
app.include_router(auth_router)
app.include_router(files_router)
app.include_router(brain_router)
app.include_router(tts_router)
app.include_router(voice_router)
app.include_router(google_router)
app.include_router(scheduler_router)
app.include_router(notifications_router)
app.include_router(credentials_router)
app.include_router(nfc_router)
app.include_router(suite_router)
app.include_router(saas_router)
app.include_router(memory_router)
app.include_router(code_router)
app.include_router(autonomous_router)
app.include_router(network_router)
app.include_router(knowledge_router)
app.include_router(intelligence_router)
app.include_router(firebase_router)
app.include_router(projects_router)
app.include_router(project_reports_router)



@app.get("/static/access-mode.js", include_in_schema=False)
@app.get("/access-mode.js", include_in_schema=False)
async def access_mode_script():
    return FileResponse(BASE_DIR / "access-mode.js", media_type="application/javascript", headers={"Cache-Control": "no-store"})


@app.get("/static/index.html", include_in_schema=False)
async def static_liseth_index():
    return await serve_index()


# Mount Static Files
app.mount("/static", StaticFiles(directory=str(settings.STATIC_DIR)), name="static")


@app.get("/health", tags=["system"])
@app.get("/api/health", tags=["system"])
async def health_check():
    """Health check endpoint."""
    return {
        "status": "online",
        "system": "JARVIS / Liseth",
        "version": __version__,
        "instance": getattr(app.state, "instance", None),
        "database": "sqlite",
    }


@app.get("/api/system/installation", tags=["system"])
def installation_info():
    return {"version": __version__, **runtime.public_status()}


@app.get("/api/system/capabilities", tags=["system"])
def capabilities_catalog():
    from app.services.capabilities import registry
    return registry()


@app.get("/api/system/diagnostics", tags=["system"])
async def runtime_diagnostics():
    """Inspect runtime state without contacting providers or opening audio devices."""
    import asyncio
    import importlib.util
    import time
    import psutil
    from sqlalchemy import text
    from app.services.action_dispatcher import SYSTEM_TOOL_DECLARATIONS
    from app.services.background_worker_service import background_worker
    from app.services.heartbeat_service import heartbeat_service
    from app.services.microphone_manager import microphone_manager
    from app.services.voice_engine import voice_engine
    from app.services.audio_manager import audio_manager
    from app.services.telegram_service import telegram_service
    from app.services.brain_router import brain_router

    async def probe_storage():
        async with engine.connect() as conn:
            await conn.execute(text("SELECT id FROM user_profiles LIMIT 1"))

    probe_start = time.monotonic()
    ready = getattr(app.state, "storage_ready", False)
    try:
        await asyncio.wait_for(probe_storage(), 2)
    except Exception:
        ready = False
    providers = {provider: bool(getattr(settings, prop)) for provider, prop in (
        ("gemini", "GEMINI_API_KEY"), ("claude", "ANTHROPIC_API_KEY"),
        ("groq", "GROQ_API_KEY"), ("openai", "OPENAI_API_KEY"), ("ollama", "OLLAMA_ENABLED"))}
    from app.services.local_chat import local_chat
    providers["qwen-local"] = local_chat.installed()
    jobs = background_worker.list_tasks(limit=256)
    now = time.monotonic()
    issues = []
    if background_worker.persistence_error:
        issues.append({"module": "tareas", "severity": "alta", "evidence": "persistence_error",
                       "action": "Revisa la copia de seguridad, los permisos y el espacio antes de reanudar la cola."})
    if not ready:
        issues.append({"module": "sqlite", "severity": "alta", "evidence": "storage=false",
                       "action": "Comprueba permisos de la carpeta data y espacio libre."})
    if audio_manager.last_error or voice_engine.last_error:
        issues.append({"module": "voz", "severity": "media", "evidence": "audioError=true",
                       "action": "Comprueba la voz española y los dispositivos de entrada y salida."})
    if any(task.status.value == "failed" for task in jobs):
        issues.append({"module": "tareas", "severity": "media", "evidence": "trabajos fallidos recientes",
                       "action": "Abre el panel de tareas y revisa el error antes de repetir el trabajo."})
    cooldowns = sorted({key[0] for key, (_, retry_at) in list(brain_router._provider_failures.items())
                        if retry_at > now})
    if cooldowns:
        issues.append({"module": "proveedores", "severity": "media", "evidence": cooldowns,
                       "action": "Comprueba la conexión y la cuenta del proveedor. La siguiente consulta reintentará al terminar la espera."})
    from app.services.diagnostics_service import diagnostics_service
    subsystems = diagnostics_service.collect_subsystem_health(storage_ready=ready)
    structured_reports = diagnostics_service.build_structured_reports(subsystems)
    from app.services.intelligence import observations
    from app.services.projects import activity
    return {
        "intelligence": observations.summary(), "workflows": await asyncio.to_thread(activity),
        "diskFreeGiB": round(psutil.disk_usage(str(settings.DATA_DIR)).free / 1073741824, 1),
        "processCount": len(psutil.pids()),
        "status": "ready" if ready and not background_worker.persistence_error else "degraded", "storage": ready,
        "issues": issues, "storageProbeMs": round((now - probe_start) * 1000, 1),
        "uptimeSeconds": round(now - getattr(app.state, "started_at", now)),
        "processRssMiB": round(psutil.Process().memory_info().rss / 1048576, 1),
        "providersConfigured": providers, "voice": voice_engine.state,
        "microphoneActive": microphone_manager.is_capturing,
        "audioError": bool(audio_manager.last_error or voice_engine.last_error),
        "sttInstalled": importlib.util.find_spec("vosk") is not None,
        "toolsDeclared": len(SYSTEM_TOOL_DECLARATIONS),
        "jobsPending": sum(t.status.value in ("queued", "running") for t in jobs),
        "heartbeat": heartbeat_service.is_running, "telegram": telegram_service.is_running,
        "subsystems": subsystems,
        "reports": structured_reports,
        "recentErrorsCount": len(diagnostics_service.get_recent_errors(limit=200)),
    }


@app.get("/", tags=["frontend"])
@app.get("/register", tags=["frontend"], include_in_schema=False)
@app.get("/legal", tags=["frontend"], include_in_schema=False)
@app.get("/index.html", tags=["frontend"], include_in_schema=False)
@app.get("/jarvis.html", tags=["frontend"], include_in_schema=False)
async def serve_index():
    """Serves the main Liseth frontend HTML with fresh cache headers."""
    root_index = BASE_DIR / "index.html"
    index_file = root_index if root_index.exists() else (settings.STATIC_DIR / "index.html")
    if not index_file.exists():
        return JSONResponse(
            status_code=500,
            content={"error": "Frontend static file index.html not found"}
        )
    if runtime.ACTIVE:
        response = Response(runtime.managed_index(index_file.read_text("utf-8")), media_type="text/html")
    else:
        response = FileResponse(index_file)
    response.headers["Cache-Control"] = "no-cache, no-store, must-revalidate"
    response.headers["Pragma"] = "no-cache"
    response.headers["Expires"] = "0"
    return response


@app.get("/manifest.json", include_in_schema=False)
async def serve_manifest():
    manifest_file = BASE_DIR / "manifest.json"
    if manifest_file.exists():
        return FileResponse(manifest_file, media_type="application/manifest+json")
    return Response(status_code=status.HTTP_404_NOT_FOUND)


@app.get("/liseth.ico", include_in_schema=False)
@app.get("/favicon.ico", include_in_schema=False)
async def serve_favicon():
    ico_file = BASE_DIR / "liseth.ico"
    if not ico_file.exists():
        ico_file = settings.STATIC_DIR / "liseth.ico"
    if ico_file.exists():
        return FileResponse(ico_file, media_type="image/x-icon")
    return Response(status_code=status.HTTP_204_NO_CONTENT)
