"""
Configuration module for JARVIS / Liseth
Validates environment variables, enforces security baselines, and prevents startup with insecure defaults.
"""
import os
import json
import secrets
from pathlib import Path
from typing import List
from dotenv import load_dotenv

# Base project directory
BASE_DIR = Path(__file__).resolve().parent.parent

# Load .env file
ENV_PATH = BASE_DIR / ".env"
MANAGED = (BASE_DIR / "liseth-install.json").exists() or (BASE_DIR / "data/ops/secrets.dpapi").exists()
if MANAGED:
    from app.ops import runtime
    from app.ops.profiles import secrets_for
    if not runtime.ACTIVE:
        raise RuntimeError("Inicia la instalación gestionada con LISETH.bat para proteger los datos.")
else:
    load_dotenv(dotenv_path=ENV_PATH)

# Insecure default values that MUST NOT be used in production
FORBIDDEN_PINS = {"1234", "0000", "1111", "123456", "admin", "password", ""}
FORBIDDEN_MASTER_KEYS = {
    "jarvis-secret-key-32-chars-change-me",
    "jarvis-liseth-default-secure-key-32b",
    "",
}


class SecurityConfigurationError(Exception):
    """Raised when critical security parameters are missing or set to insecure defaults."""
    pass


class Settings:
    def __init__(self):
        # Shared with both frontends and the Node server; restart after changes.
        mode_source = (BASE_DIR / "access-mode.js").read_text(encoding="utf-8")
        self.FREE_ACCESS = json.loads(mode_source.split("=", 1)[1].strip().rstrip(";"))["freeAccess"] is True
        # Security: Local-Only Mode (Private to Santiago, external access blocked)
        self.LOCAL_ONLY: bool = self.FREE_ACCESS or os.getenv("LOCAL_ONLY", "true").lower() in ("true", "1", "yes")

        # Server settings
        self.PORT: int = int(os.getenv("PORT", "3000"))
        if self.LOCAL_ONLY:
            self.HOST: str = "127.0.0.1"
        else:
            self.HOST: str = os.getenv("HOST", "127.0.0.1")
        self.BACKGROUND_ENABLED = os.getenv("LISETH_BACKGROUND_ENABLED", "true").lower() in ("true", "1", "yes")
        self.ENV: str = os.getenv("ENV", "development").lower()
        self.DESKTOP_MODE: bool = os.getenv("DESKTOP_MODE", "false").lower() in ("true", "1", "yes")

        # Directories
        self.BASE_DIR: Path = BASE_DIR
        self.DATA_DIR: Path = BASE_DIR / "data"
        self.UPLOADS_DIR: Path = BASE_DIR / "uploads"
        self.ARCHIVOS_CREADOS_DIR: Path = BASE_DIR / "archivos_creados"
        self.TOKENS_DIR: Path = BASE_DIR / "tokens"
        self.STATIC_DIR: Path = BASE_DIR / "app" / "static"

        # Ensure directories exist
        for directory in [self.DATA_DIR, self.UPLOADS_DIR, self.ARCHIVOS_CREADOS_DIR, self.TOKENS_DIR]:
            directory.mkdir(parents=True, exist_ok=True)

        # Database
        self.DATABASE_URL: str = os.getenv(
            "DATABASE_URL",
            f"sqlite+aiosqlite:///{self.DATA_DIR / 'jarvis.db'}"
        )

        # Security: Access PIN
        bootstrap = secrets_for(BASE_DIR) if MANAGED else os.environ
        self.JARVIS_ACCESS_PIN: str = bootstrap.get("JARVIS_ACCESS_PIN", "").strip()

        # Security: Master Encryption Key
        self.MASTER_ENCRYPTION_KEY: str = bootstrap.get("MASTER_ENCRYPTION_KEY", "").strip()

        # Security: Session Secret
        session_secret = bootstrap.get("SESSION_SECRET", "").strip()
        if not session_secret:
            # Generate or persist a session secret
            secret_file = self.DATA_DIR / ".session_secret"
            if secret_file.exists():
                session_secret = secret_file.read_text(encoding="utf-8").strip()
            else:
                session_secret = secrets.token_hex(32)
                try:
                    secret_file.write_text(session_secret, encoding="utf-8")
                except Exception:
                    pass
        self.SESSION_SECRET: str = session_secret

        # CORS Allowed Origins
        allowed_env = os.getenv("ALLOWED_ORIGINS", "")
        origins: List[str] = [
            f"http://127.0.0.1:{self.PORT}",
            f"http://localhost:{self.PORT}",
            "http://127.0.0.1:3000",
            "http://localhost:3000",
            "http://127.0.0.1:3001",
            "http://localhost:3001",
            "http://127.0.0.1:3002",
            "http://localhost:3002",
            "http://127.0.0.1:8000",
            "http://localhost:8000",
            "http://127.0.0.1:8080",
            "http://localhost:8080",
        ]
        # Preserve order and deduplicate
        dedup_origins: List[str] = []
        for orig in origins:
            if orig not in dedup_origins:
                dedup_origins.append(orig)
        origins = dedup_origins

        if not self.LOCAL_ONLY and allowed_env:
            for item in allowed_env.split(","):
                clean = item.strip()
                if clean.startswith(("http://", "https://")) and clean not in origins:
                    origins.append(clean)
        self.ALLOWED_ORIGINS: List[str] = origins

        # LLM Brains
        self.GEMINI_API_KEY: str = os.getenv("GEMINI_API_KEY", "").strip()
        self.ANTHROPIC_API_KEY: str = os.getenv("ANTHROPIC_API_KEY", "").strip()
        self.GEMINI_MODEL: str = os.getenv("GEMINI_MODEL", "").strip()
        self.ANTHROPIC_MODEL: str = os.getenv("ANTHROPIC_MODEL", "claude-3-5-sonnet-20241022").strip()
        # Auxiliary Brains (Failover Fallbacks)
        self.GROQ_API_KEY: str = os.getenv("GROQ_API_KEY", "").strip()
        self.GROQ_MODEL: str = os.getenv("GROQ_MODEL", "llama-3.3-70b-versatile").strip()
        self.OPENAI_API_KEY: str = os.getenv("OPENAI_API_KEY", "").strip()
        self.OPENAI_MODEL: str = os.getenv("OPENAI_MODEL", "gpt-4o-mini").strip()
        self.OLLAMA_BASE_URL: str = os.getenv("OLLAMA_BASE_URL", "http://localhost:11434").strip()
        self.OLLAMA_MODEL: str = os.getenv("OLLAMA_MODEL", "llama3.2").strip()
        self.OLLAMA_ENABLED: bool = os.getenv("OLLAMA_ENABLED", "false").lower() in ("true", "1", "yes")

        # Token limits
        self.DAILY_TOKEN_LIMIT: int = int(os.getenv("DAILY_TOKEN_LIMIT", "100000"))
        self.ALERT_THRESHOLD_PCT: int = int(os.getenv("ALERT_THRESHOLD_PCT", "80"))

        # Google OAuth
        self.GOOGLE_CLIENT_ID: str = os.getenv("GOOGLE_CLIENT_ID", "").strip()
        self.GOOGLE_CLIENT_SECRET: str = os.getenv("GOOGLE_CLIENT_SECRET", "").strip()
        self.GOOGLE_REDIRECT_URI: str = os.getenv(
            "GOOGLE_REDIRECT_URI",
            f"http://127.0.0.1:{self.PORT}/api/google/oauth2callback"
        ).strip()

        # Notifications
        self.META_WA_PHONE_NUMBER_ID: str = os.getenv("META_WA_PHONE_NUMBER_ID", "").strip()
        self.META_WA_ACCESS_TOKEN: str = os.getenv("META_WA_ACCESS_TOKEN", "").strip()
        self.META_WA_VERIFY_TOKEN: str = os.getenv("META_WA_VERIFY_TOKEN", "").strip()
        self.META_WA_RECIPIENT_PHONE: str = os.getenv("META_WA_RECIPIENT_PHONE", "").strip()

        self.TELEGRAM_BOT_TOKEN: str = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
        self.TELEGRAM_CHAT_ID: str = os.getenv("TELEGRAM_CHAT_ID", "").strip()

        # Voice APIs (Optional external providers)
        self.ELEVENLABS_API_KEY: str = os.getenv("ELEVENLABS_API_KEY", "").strip()
        self.ELEVENLABS_VOICE_ID: str = os.getenv("ELEVENLABS_VOICE_ID", "").strip()
        self.ELEVENLABS_MODEL_ID: str = os.getenv("ELEVENLABS_MODEL_ID", "eleven_multilingual_v2").strip()
        self.OPENAI_API_KEY: str = os.getenv("OPENAI_API_KEY", "").strip()

        # Firebase Project & Authentication Configuration (No Firebase Hosting)
        self.FIREBASE_PROJECT_NAME: str = os.getenv("FIREBASE_PROJECT_NAME", "liseth-saas-ai").strip() or "liseth-saas-ai"
        self.FIREBASE_PROJECT_ID: str = os.getenv("FIREBASE_PROJECT_ID", "liseth-saas-ai").strip() or "liseth-saas-ai"
        self.FIREBASE_PROJECT_NUMBER: str = os.getenv("FIREBASE_PROJECT_NUMBER", "353398586852").strip() or "353398586852"
        self.FIREBASE_API_KEY: str = os.getenv("FIREBASE_API_KEY", "").strip()
        self.FIREBASE_AUTH_DOMAIN: str = os.getenv(
            "FIREBASE_AUTH_DOMAIN",
            f"{self.FIREBASE_PROJECT_ID}.firebaseapp.com"
        ).strip()
        self.FIREBASE_STORAGE_BUCKET: str = os.getenv(
            "FIREBASE_STORAGE_BUCKET",
            f"{self.FIREBASE_PROJECT_ID}.firebasestorage.app"
        ).strip()
        self.FIREBASE_MESSAGING_SENDER_ID: str = (
            os.getenv("FIREBASE_MESSAGING_SENDER_ID", self.FIREBASE_PROJECT_NUMBER).strip()
            or self.FIREBASE_PROJECT_NUMBER
        )
        self.FIREBASE_APP_ID: str = (
            os.getenv("FIREBASE_APP_ID", "1:353398586852:web:8a548c1b56e8948b065bf1").strip()
            or "1:353398586852:web:8a548c1b56e8948b065bf1"
        )
        self.FIREBASE_MEASUREMENT_ID: str = (
            os.getenv("FIREBASE_MEASUREMENT_ID", "G-33Y6VVGX3K").strip()
            or "G-33Y6VVGX3K"
        )
        self.FIREBASE_HOSTING_ENABLED: bool = os.getenv("FIREBASE_HOSTING_ENABLED", "false").lower() in ("true", "1", "yes")

        # SaaS Payment Gateways & Monetization Configuration
        self.STRIPE_PUBLISHABLE_KEY: str = os.getenv("STRIPE_PUBLISHABLE_KEY", "").strip()
        self.STRIPE_SECRET_KEY: str = os.getenv("STRIPE_SECRET_KEY", "").strip()
        self.STRIPE_WEBHOOK_SECRET: str = os.getenv("STRIPE_WEBHOOK_SECRET", "").strip()
        self.WOMPI_PUBLIC_KEY: str = os.getenv("WOMPI_PUBLIC_KEY", "").strip()
        self.WOMPI_INTEGRITY_SECRET: str = os.getenv("WOMPI_INTEGRITY_SECRET", "").strip()
        self.MERCADOPAGO_PUBLIC_KEY: str = os.getenv("MERCADOPAGO_PUBLIC_KEY", "").strip()
        self.MERCADOPAGO_ACCESS_TOKEN: str = os.getenv("MERCADOPAGO_ACCESS_TOKEN", "").strip()
        self.PAYPAL_CLIENT_ID: str = os.getenv("PAYPAL_CLIENT_ID", "").strip()
        self.PAYPAL_BUSINESS_EMAIL: str = os.getenv("PAYPAL_BUSINESS_EMAIL", "").strip()
        self.NEQUI_NUMBER: str = os.getenv("NEQUI_NUMBER", "3122376474").strip()
        self.BANCOLOMBIA_ACCOUNT: str = os.getenv("BANCOLOMBIA_ACCOUNT", "").strip()
        self.BRE_B_KEY: str = os.getenv("BRE_B_KEY", "@NEQUISAN243100").strip()
        self.WHATSAPP_SALES_PHONE: str = os.getenv("WHATSAPP_SALES_PHONE", "+573122376474").strip()
        try:
            self.TRM_USD_COP: float = float(os.getenv("TRM_USD_COP", "4200.0").strip())
        except ValueError:
            self.TRM_USD_COP = 4200.0

    def validate_security(self, strict: bool = True):
        """
        Validates security credentials to prevent booting with known default/insecure values.
        """
        errors = []

        # Check PIN
        if not self.JARVIS_ACCESS_PIN or self.JARVIS_ACCESS_PIN in FORBIDDEN_PINS:
            errors.append(
                "JARVIS_ACCESS_PIN es inseguro o utiliza el valor por defecto. "
                "Por favor define un PIN seguro en tu archivo .env (diferente de 1234, 0000, etc.)."
            )

        # Check MASTER_ENCRYPTION_KEY
        if not self.MASTER_ENCRYPTION_KEY or self.MASTER_ENCRYPTION_KEY in FORBIDDEN_MASTER_KEYS:
            errors.append(
                "MASTER_ENCRYPTION_KEY es inseguro o utiliza el valor por defecto del ejemplo. "
                "Por favor define una clave de al menos 32 caracteres seguros en tu archivo .env."
            )

        if errors and strict:
            raise SecurityConfigurationError("\n[!] ERROR CRÍTICO DE SEGURIDAD:\n" + "\n".join(f"- {e}" for e in errors))

        return len(errors) == 0


settings = Settings()
