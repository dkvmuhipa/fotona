import os
import secrets
import warnings
from pathlib import Path
from dotenv import load_dotenv

load_dotenv()

BASE_DIR = Path(__file__).resolve().parent.parent
APP_DIR = BASE_DIR / "app"
STORAGE_DIR = APP_DIR / "storage"
DEMO_DIR = STORAGE_DIR / "demo"
CACHE_DIR = STORAGE_DIR / "cache"

DEMO_DIR.mkdir(parents=True, exist_ok=True)
CACHE_DIR.mkdir(parents=True, exist_ok=True)

APP_NAME = os.getenv("APP_NAME", "Fotona")
_env_secret = os.getenv("SECRET_KEY", "").strip()
if not _env_secret:
    warnings.warn("SECRET_KEY belum diatur; memakai key acak sementara (sesi reset saat restart).")
    _env_secret = secrets.token_urlsafe(32)
SECRET_KEY = _env_secret
DATABASE_URL = os.getenv("DATABASE_URL", f"sqlite:///{(BASE_DIR / 'fotona.db').as_posix()}")
BASE_URL = os.getenv("BASE_URL", "http://127.0.0.1:8000").rstrip("/")
COOKIE_SECURE = BASE_URL.startswith("https://")
DEMO_MODE = os.getenv("DEMO_MODE", "false").lower() == "true"
GOOGLE_DRIVE_API_KEY = os.getenv("GOOGLE_DRIVE_API_KEY", "").strip()
SESSION_COOKIE_NAME = "fotona_session"
SESSION_MAX_AGE = 60 * 60 * 24 * 7  # 7 hari
