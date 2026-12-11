import os


class Config:
    """Application configuration loaded from environment variables with safe defaults."""

    BASE_DIR = os.path.abspath(os.path.dirname(__file__))
    SECRET_KEY = os.environ.get("SECRET_KEY") or "dev-mediqueue-pro-secret-key-change-in-prod-2026"
    DATABASE_PATH = os.environ.get("DATABASE_PATH") or os.path.join(BASE_DIR, "hospital.db")
    SESSION_COOKIE_HTTPONLY = True
    SESSION_COOKIE_SAMESITE = "Lax"
    WTF_CSRF_ENABLED = True
    DEFAULT_CONSULTATION_MINUTES = int(os.environ.get("DEFAULT_CONSULTATION_MINUTES", 15))
    HOSPITAL_NAME = "PulseCare Medical Center"
    APP_NAME = "MediQueue Pro"
