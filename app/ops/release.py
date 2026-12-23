"""Inventario cerrado del instalador y publicación firmada de LISETH 5 para Windows."""
from __future__ import annotations

import base64
from datetime import datetime, timedelta, timezone
import hashlib
import io
import json
from pathlib import Path
import re
import stat
from zipfile import BadZipFile, ZIP_DEFLATED, ZipFile, ZipInfo
import zlib

CHANNELS = ("stable", "beta", "development")
INDEX = "liseth-install.json"
LOCK = "requirements-windows.lock"
MAX_PACKAGE = 64 * 1024 * 1024
MAX_CONTENT = 96 * 1024 * 1024
MAX_FILE = 16 * 1024 * 1024
MAX_JSON = 256 * 1024
# No se consulta Git, no se recorren carpetas y no se lee el SOUL del equipo de origen.
DEFAULT_SOUL = (
    "# Liseth\n\nEres Liseth, una asistente personal. Respeta la privacidad y los permisos "
    "de cada persona. Solicita confirmación antes de enviar mensajes o modificar datos sensibles.\n"
).encode()
_MODULES = {
    "app": """
        __init__ config main
    """,
    "app/actions": """
        academic_helper academic_research_action background_monitor bank_reconciliation_action
        biocognitive_habits_action bsc_okrs_action business_canvas_ansoff_action business_finance
        business_strategy_action business_valuation_action clipboard_helper code_helper
        colombia_macro_action computer_control computer_settings credit_amortization_action
        daily_debrief_action data_dev_tools data_ml_action deep_work desktop dian_tax_action
        dividend_screener_action dupont_altman_action ego_browser_action esg_governance_action
        executive_prioritizer_action file_controller file_processor fleet_routes_action
        forex_radar_action git_sync_action investment_evaluator_action lean_six_sigma_action
        legal_contracts_action logistics_inventory_action marketing_growth_action
        meeting_minutes_action monte_carlo_action negotiation_engine_action nfc_action open_app
        personal_finance_action pitch_generator_action predictive_intelligence_action
        pricing_elasticity_action proactive reminder reverse_engineering_action
        risk_matrix_action routine_action sagrilaft_compliance_action screen_processor
        security_audit_action send_message slopmonster_action stark_vault_action
        stock_trading_action system_monitor system_shutdown talent_management_action
        task_delegator tax_payment_action treasury_working_capital_action unal_pensum_action
        vercel_skills_action video_player weather_report web_search workspace_automation_action
        workspace_sentinel_action youtube_video
    """,
    "app/autonomous": """
        __init__ agents core events evolution goals planner scheduler security store
    """,
    "app/connectors": """
        base google_workspace system_connector
    """,
    "app/core": """
        __init__ admin audio_devices auth confirm crypto database echo migrator models undo
        workspaces
    """,
    "app/routers": """
        __init__ audit_router auth_router autonomous_router brain_router code_router
        credentials_router files_router google_router memory_router nfc_router
        notifications_router projects saas_router scheduler_router suite_router system_router
        tts_router voice_router
    """,
    "app/services": """
        __init__ academic_research_service action_dispatcher archify_service audio_manager
        audit_manager background_worker_service bank_reconciliation_service
        biocognitive_habits_service brain_router bsc_okrs_service business_canvas_ansoff_service
        business_strategy_service business_valuation_service calendar_service capabilities
        closed_reasoning code_analyzer colombia_macro_service commitment_service
        credit_amortization_service daily_debrief_service data_ml_service diagnostics_service
        dian_tax_service diffin_service dividend_screener_service document_tools document_writer
        dupont_altman_service ego_browser_service embedded_brain esg_governance_service
        evaluation executive_prioritizer_service fleet_routes_service focus_engine_service
        forex_radar_service git_sync_service heartbeat_service hermes_adapter hermes_orchestrator
        intelligence investment_evaluator_service invoice_service lean_six_sigma_service
        legacy_gemini_bridge legacy_reader legal_contracts_service local_chat local_speech
        logistics_inventory_service marketing_growth_service meeting_minutes_service
        memory_service microphone_manager model_orchestrator monte_carlo_service
        negotiation_engine_service nfc_hardware nfc_service omniroute_gateway openmontage_adapter
        personal_finance_service personality pitch_generator_service playback_echo
        predictive_intelligence_service pricing_elasticity_service projects
        resource_optimizer_service reverse_engineering_service risk_matrix_service routine_engine
        saas_service sagrilaft_compliance_service security_audit_service slopmonster_service
        soul_service speech_input stark_vault_service stock_trading_service
        talent_management_service tax_payment_service telegram_service terminal_payments
        token_optimizer_service treasury_working_capital_service tts_service unal_pensum_service
        vercel_skills_service voice_engine workflows workspace_automation_service
        workspace_sentinel
    """,
    "core": """
        __init__ audio_devices confirm echo undo
    """,
    "app/ops": """
        __init__ backup diagnostics incidents locks maintenance migrations recovery release updates
        profiles runtime wizard lifecycle
    """,
    "tools": """
        liseth_setup liseth_admin prepare_google_speech install_local_chat install_voice_model
        project_recovery
    """,
}
FILES = frozenset({
    "run.py", "desktop_app.py", "index.html", "jarvis.html", "liseth.ico", "manifest.json",
    "SOUL.md", "access-mode.js", "requirements.txt", LOCK, "INSTALAR_LISETH.bat", "LISETH.bat",
    "LISETH_PRODUCTION_READINESS.md",
    "INSTALLATION_GUIDE.md", "UPDATE_SYSTEM.md", "BACKUP_AND_RECOVERY.md", "DATABASE_MIGRATIONS.md",
    "SELF_RECOVERY.md", "DIAGNOSTIC_CENTER.md", "LOGGING_AND_INCIDENTS.md", "OFFLINE_MODE.md",
    "RELEASE_PROCESS.md", "USER_ONBOARDING.md", "OPERATIONS_MANUAL.md", "RELEASE_NOTES_5.md",
    "app/static/css/style.css",
    "app/static/images/liseth_avatar.jpg",
    "app/static/images/liseth_avatar.png",
    "app/static/index.html",
    "app/static/js/app.js",
    "app/static/js/three.min.js",
    "app/static/liseth.ico",
    "app/static/liseth_avatar.jpg",
    "app/static/liseth_avatar.png",
    "app/static/manifest.json",
    "app/static/projects.js",
    "app/static/sw.js",
    "skills/contratos/SKILL.md",
    "skills/redaccion_email/SKILL.md",
    "skills/resumen_agenda/SKILL.md",
    *(f"{folder}/{name}.py" for folder, modules in _MODULES.items() for name in modules.split()),
})
CHECKS = frozenset({
    "changes", "tests", "dependencies", "security", "privacy", "migrations",
    "clean_install", "update", "rollback", "compatibility", "notes",
})
_SECRET = re.compile(
    rb"-----BEGIN (?:[A-Z0-9 ]+ )?PRIVATE KEY-----|AIza[\w-]{35}|sk-(?:proj-)?[\w-]{32,}"
    rb"|(?:sk_live_|rk_live_|ghp_|github_pat_|xox[baprs]-)[\w-]{16,}|AKIA[A-Z0-9]{16}"
    rb"|https?://[^\s/]{1,64}:[^\s/]{1,100}@"
    rb"|(?i:(?<![-\w])(?:[\w]*api[_-]?key|password|secret[_-]?key|access[_-]?token|bot[_-]?token)"
    rb"""['"]?\s*[:=]\s*['"][a-zA-Z0-9_./+=-]{12,}['"])"""
)
_PERSONAL = re.compile(
    rb"(?i)(?:[\w.+-]+@(?:gmail\.com|unal\.edu\.co)\b|@nequi[a-z]+\d+|"
    rb"\b1:\d{10,}:web:[a-f0-9]{12,}|\b(?:57[ -]?)?312[ -]?\d{3}[ -]?\d{4}\b)"
)


def canonical(obj: dict) -> bytes:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()


def parse_json(raw: bytes) -> dict:
    def unique(pairs):
        output = dict(pairs)
        if len(output) != len(pairs):
            raise ValueError("Clave JSON duplicada.")
        return output

    if len(raw) > MAX_JSON:
        raise ValueError("JSON demasiado grande.")
    try:
        obj = json.loads(raw.decode("utf-8-sig"), object_pairs_hook=unique)
    except (ValueError, RecursionError) as exc:
        raise ValueError("JSON no válido.") from exc
    if not isinstance(obj, dict):
        raise ValueError("Se esperaba un objeto JSON.")
    return obj


def require(condition, message):
    if not condition:
        raise ValueError(message)


def version_tuple(version: str) -> tuple[int, ...]:
    require(isinstance(version, str) and re.fullmatch(r"(?:0|[1-9]\d{0,5})(?:\.(?:0|[1-9]\d{0,5})){2}",
                                                     version, re.ASCII), "Versión inválida.")
    return tuple(map(int, version.split(".")))


def sha(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def regular(root: Path, name: str) -> Path:
    """Solo recibe rutas de la lista permitida o nombres internos ya validados."""
    path = root
    for part in name.split("/"):
        require(part not in ("", ".", "..") and not any(x in part for x in "\\:"),
                "Ruta inválida.")
        path = path / part
        try:
            info = path.lstat()
        except FileNotFoundError:
            continue
        require(not stat.S_ISLNK(info.st_mode) and not getattr(info, "st_file_attributes", 0) &
                stat.FILE_ATTRIBUTE_REPARSE_POINT, "Enlace no permitido en la instalación.")
        require(stat.S_ISDIR(info.st_mode) or stat.S_ISREG(info.st_mode) and info.st_nlink == 1,
                "Tipo de archivo no permitido.")
    return path


def read_limited(path: Path, limit: int) -> bytes:
    with path.open("rb") as stream:
        content = stream.read(limit + 1)
    require(len(content) <= limit, "Se superó el tamaño máximo permitido.")
    return content


def validate_index(raw: bytes) -> dict:
    index = parse_json(raw)
    require(set(index) == {"schema", "version", "channel", "files"} and
            type(index["schema"]) is int and index["schema"] == 1, "Índice incompatible.")
    version_tuple(index["version"])
    require(index["channel"] in CHANNELS, "Canal desconocido.")
    files = index["files"]
    require(isinstance(files, dict) and set(files) == FILES, "Inventario inesperado.")
    require(all(isinstance(digest, str) and re.fullmatch("[0-9a-f]{64}", digest)
                for digest in files.values()), "Huella inválida.")
    require(files["SOUL.md"] == sha(DEFAULT_SOUL), "La plantilla de identidad no es la autorizada.")
    return index


def verify_installation(root: Path, *, allow_personalization=False) -> dict:
    """Verificación local de integridad. La procedencia exige contrastar el ZIP por separado."""
    root = Path(root).resolve(strict=True)
    index = validate_index(read_limited(regular(root, INDEX), MAX_JSON))
    for name, digest in index["files"].items():
        if allow_personalization and name == "SOUL.md":
            continue
        require(sha(read_limited(regular(root, name), MAX_FILE)) == digest,
                f"Archivo modificado o dañado en {name}.")
    return index


def inspect_archive(raw: bytes) -> tuple[dict, dict[str, bytes]]:
    """Valida en memoria la lista completa antes de materializar cualquier entrada."""
    require(len(raw) <= MAX_PACKAGE, "Paquete demasiado grande.")
    try:
        with ZipFile(io.BytesIO(raw), "r") as archive:
            items = archive.infolist()
            require(len(items) == len(FILES) + 1 and
                    {item.filename for item in items} == FILES | {INDEX}, "Contenido ZIP inesperado.")
            require(sum(item.file_size for item in items) <= MAX_CONTENT, "ZIP demasiado grande.")
            content = {}
            for item in items:
                mode = stat.S_IFMT(item.external_attr >> 16)
                require(item.orig_filename == item.filename and mode in (0, stat.S_IFREG)
                        and not item.flag_bits & 1 and item.compress_type == ZIP_DEFLATED
                        and 0 < item.file_size <= MAX_FILE, "Entrada ZIP inválida.")
                content[item.filename] = archive.read(item)
    except (BadZipFile, zlib.error, EOFError, RuntimeError) as exc:
        raise ValueError("Paquete ZIP dañado.") from exc
    index = validate_index(content[INDEX])
    for name, digest in index["files"].items():
        require(sha(content[name]) == digest, f"Integridad inválida en {name}.")
        if not name.endswith((".ico", ".png", ".jpg")):
            require(not _SECRET.search(content[name]), f"Posible credencial en {name}.")
            require(not _PERSONAL.search(content[name]), f"Datos de plantilla sin sustituir en {name}.")
    return index, content


def build_installer(root: Path, output: Path, *, version="5.0.0", channel="beta") -> dict:
    """Crea un ZIP candidato nuevo, reproducible para entradas iguales, sin firmar."""
    root = Path(root).resolve(strict=True)
    version_tuple(version)
    require(channel in CHANNELS, "Canal desconocido.")
    files = {}
    buffer = io.BytesIO()
    total = 0
    with ZipFile(buffer, "w", compression=ZIP_DEFLATED) as archive:
        for name in sorted(FILES):
            raw = DEFAULT_SOUL if name == "SOUL.md" else read_limited(regular(root, name), MAX_FILE)
            total += len(raw)
            require(total <= MAX_CONTENT, "Instalador demasiado grande.")
            files[name] = sha(raw)
            archive.writestr(ZipInfo(name), raw, compress_type=ZIP_DEFLATED)
        index = {"schema": 1, "version": version, "channel": channel, "files": files}
        archive.writestr(ZipInfo(INDEX), canonical(index), compress_type=ZIP_DEFLATED)
    payload = buffer.getvalue()
    inspect_archive(payload)
    with Path(output).open("xb") as stream:
        stream.write(payload)
    return {"version": version, "channel": channel, "sha256": sha(payload), "size": len(payload),
            "files": len(files)}


def sign_release(package: Path, evidence: dict, key, *, critical=False) -> dict:
    """Firma exclusivamente un artefacto ya probado. La clave privada nunca forma parte del ZIP."""
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

    require(isinstance(key, Ed25519PrivateKey), "Se necesita una clave Ed25519.")
    raw = read_limited(package, MAX_PACKAGE)
    index, contents = inspect_archive(raw)
    version, channel = index["version"], index["channel"]
    require(package.name == f"liseth-{version}-{channel}.zip", "Nombre de paquete incorrecto.")
    require(evidence.get("sha256") == sha(raw) and evidence.get("version") == version and
            evidence.get("channel") == channel, "Evidencia de otra compilación.")
    checks = evidence.get("checks")
    require(isinstance(checks, dict) and set(checks) == CHECKS and
            all(value is True for value in checks.values()), "Hay controles pendientes o fallidos.")
    require(type(evidence.get("critical_issues")) is int and evidence["critical_issues"] == 0,
            "La publicación requiere cero incidencias críticas abiertas.")
    require(isinstance(evidence.get("report"), str) and evidence["report"].strip(),
            "Se necesita la referencia al informe de pruebas.")
    now = datetime.now(timezone.utc)
    manifest = {
        "schema": 1, "product": "liseth-windows-amd64-py314", "version": version, "channel": channel,
        "critical": critical, "size": len(raw), "sha256": sha(raw),
        "unpacked": sum(map(len, contents.values())), "lock_sha256": index["files"][LOCK],
        "issued": int(now.timestamp()), "expires": int((now + timedelta(days=30)).timestamp()),
        "evidence_sha256": sha(canonical(evidence)),
    }
    signature = key.sign(canonical(manifest))
    key.public_key().verify(signature, canonical(manifest))
    return {"manifest": manifest, "signature": base64.b64encode(signature).decode("ascii")}
