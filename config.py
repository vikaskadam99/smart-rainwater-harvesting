"""
config.py
---------
Centralized environment-based configuration for Flask, SQLite, Sessions, OTPs, and SMTP Email.
Loads .env from project root before Flask initialization.
"""

import os
import re
from datetime import timedelta
from typing import Tuple, List
from dotenv import load_dotenv

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
load_dotenv(os.path.join(BASE_DIR, ".env"))

_EMAIL_RE = re.compile(r"^[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}$")
_PLACEHOLDER_VALUES = {
    "your_sender_email@gmail.com",
    "your_email@gmail.com",
    "your_gmail_app_password",
    "your_app_password_here",
    "replace_with_a_secure_random_secret",
    "replace-with-a-long-random-secret-key",
}


def _env_bool(key: str, default: bool = False) -> bool:
    val = os.environ.get(key)
    if val is None:
        return default
    return val.strip().lower() in ("true", "1", "yes", "on")


def _env_int(key: str, default: int) -> int:
    val = os.environ.get(key)
    if val is None or not val.strip():
        return default
    return int(val.strip())


def _is_placeholder(val: str) -> bool:
    return not val or val.strip() in _PLACEHOLDER_VALUES


class Config:
    TESTING = False
    FLASK_ENV = os.environ.get("FLASK_ENV", "development").strip()
    DEBUG = _env_bool("FLASK_DEBUG", False)
    SECRET_KEY = os.environ.get("SECRET_KEY", "dev-only-change-in-production-klecet-2026")

    # Database (use PostgreSQL DATABASE_URL on Render when set; fallback to SQLite locally or /tmp/rainwater.db)
    _default_db_path = (
        "/tmp/rainwater.db"
        if (os.environ.get("RENDER") or FLASK_ENV == "production")
        else os.path.join(BASE_DIR, "instance", "rainwater.db")
    )
    DATABASE_PATH = os.environ.get("DATABASE_PATH", _default_db_path).strip()
    _abs_db_path = (
        DATABASE_PATH
        if os.path.isabs(DATABASE_PATH)
        else os.path.join(BASE_DIR, DATABASE_PATH)
    )
    os.makedirs(os.path.dirname(_abs_db_path), exist_ok=True)
    _raw_database_url = os.environ.get("DATABASE_URL", "").strip()
    if _raw_database_url.startswith("postgres://"):
        _raw_database_url = "postgresql://" + _raw_database_url[len("postgres://"):]
    SQLALCHEMY_DATABASE_URI = _raw_database_url or f"sqlite:///{_abs_db_path}"
    SQLALCHEMY_TRACK_MODIFICATIONS = False

    # Session & Cookie Security
    SESSION_COOKIE_HTTPONLY = True
    SESSION_COOKIE_SAMESITE = "Lax"
    SESSION_COOKIE_SECURE = FLASK_ENV == "production"
    PERMANENT_SESSION_LIFETIME = timedelta(days=7)

    # Centralized SMTP Mail Configuration (supports SMTP_* and MAIL_* aliases)
    MAIL_ENABLED = _env_bool("MAIL_ENABLED", True)
    MAIL_SERVER = (os.environ.get("SMTP_SERVER") or os.environ.get("MAIL_SERVER") or "smtp.gmail.com").strip()
    MAIL_PORT = int((os.environ.get("SMTP_PORT") or os.environ.get("MAIL_PORT") or "587").strip())
    MAIL_USE_TLS = _env_bool("MAIL_USE_TLS", MAIL_PORT != 465)
    MAIL_USE_SSL = _env_bool("MAIL_USE_SSL", MAIL_PORT == 465)
    MAIL_USERNAME = (os.environ.get("SMTP_EMAIL") or os.environ.get("MAIL_USERNAME") or "").strip()
    MAIL_PASSWORD = (os.environ.get("SMTP_PASSWORD") or os.environ.get("MAIL_PASSWORD") or "").strip()
    MAIL_DEFAULT_SENDER = (os.environ.get("MAIL_DEFAULT_SENDER") or MAIL_USERNAME).strip()
    SMTP_SERVER = MAIL_SERVER
    SMTP_PORT = MAIL_PORT
    SMTP_EMAIL = MAIL_USERNAME
    SMTP_PASSWORD = MAIL_PASSWORD
    MAIL_DEFAULT_SENDER_NAME = os.environ.get("MAIL_DEFAULT_SENDER_NAME", "Smart RWH System").strip()
    MAIL_SENDER_NAME = MAIL_DEFAULT_SENDER_NAME
    MAIL_DEBUG = _env_bool("MAIL_DEBUG", False)
    MAIL_SUPPRESS_SEND = _env_bool("MAIL_SUPPRESS_SEND", False)
    MAIL_TIMEOUT = _env_int("MAIL_TIMEOUT", 20)

    # HTTPS Email APIs (Mailjet primary, Resend fallback)
    MAILJET_API_KEY = os.environ.get("MAILJET_API_KEY", "").strip()
    MAILJET_SECRET_KEY = os.environ.get("MAILJET_SECRET_KEY", "").strip()
    SENDER_EMAIL = (os.environ.get("SENDER_EMAIL") or MAIL_DEFAULT_SENDER or "").strip()
    RESEND_API_KEY = os.environ.get("RESEND_API_KEY", "").strip()

    # OTP & Password Reset Security Constants
    OTP_LENGTH = _env_int("OTP_LENGTH", 6)
    OTP_EXPIRY_MINUTES = _env_int("OTP_EXPIRY_MINUTES", 10)
    PASSWORD_RESET_OTP_EXPIRY_MINUTES = _env_int("PASSWORD_RESET_OTP_EXPIRY_MINUTES", OTP_EXPIRY_MINUTES)
    OTP_MAX_ATTEMPTS = _env_int("OTP_MAX_ATTEMPTS", 5)
    OTP_RESEND_COOLDOWN_SECONDS = _env_int("OTP_RESEND_COOLDOWN_SECONDS", 60)
    OTP_MAX_RESENDS = _env_int("OTP_MAX_RESENDS", 5)
    OTP_MAX_RESENDS_PER_HOUR = OTP_MAX_RESENDS

    # Email Diagnostics
    EMAIL_LOG_ENABLED = _env_bool("EMAIL_LOG_ENABLED", True)
    EMAIL_LOG_MASK_RECIPIENT = _env_bool("EMAIL_LOG_MASK_RECIPIENT", True)

    @classmethod
    def validate_mail_config(cls) -> Tuple[bool, List[str]]:
        """Validate SMTP port, TLS/SSL mutual exclusion, sender, credentials, and SECRET_KEY."""
        issues: List[str] = []
        if cls.FLASK_ENV == "production" and _is_placeholder(cls.SECRET_KEY):
            issues.append("SECRET_KEY must be set to a secure random value in production.")
        if cls.MAIL_USE_TLS and cls.MAIL_USE_SSL:
            issues.append("MAIL_USE_TLS and MAIL_USE_SSL cannot both be True simultaneously.")
        if cls.MAIL_PORT == 587 and not cls.MAIL_USE_TLS:
            issues.append("Port 587 requires MAIL_USE_TLS=True (STARTTLS) and MAIL_USE_SSL=False.")
        if cls.MAIL_PORT == 465 and not cls.MAIL_USE_SSL:
            issues.append("Port 465 requires MAIL_USE_SSL=True and MAIL_USE_TLS=False.")
        if cls.MAIL_ENABLED and not cls.MAIL_SUPPRESS_SEND and not cls.TESTING:
            if not cls.MAIL_SERVER:
                issues.append("MAIL_SERVER is not configured.")
            if _is_placeholder(cls.MAIL_USERNAME) or _is_placeholder(cls.MAIL_PASSWORD):
                issues.append("MAIL_USERNAME and MAIL_PASSWORD must be set to real credentials in .env.")
            if _is_placeholder(cls.MAIL_DEFAULT_SENDER) or not _EMAIL_RE.match(cls.MAIL_DEFAULT_SENDER):
                issues.append("MAIL_DEFAULT_SENDER must be a valid sender email address in .env.")
        return len(issues) == 0, issues
