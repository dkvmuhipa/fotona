import os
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
SECRET_KEY = os.getenv("SECRET_KEY", "fotona-dev-secret-change-in-production-9f8e7d6c")
DATABASE_URL = os.getenv("DATABASE_URL", f"sqlite:///{(BASE_DIR / 'fotona.db').as_posix()}")
BASE_URL = os.getenv("BASE_URL", "http://127.0.0.1:8000").rstrip("/")
GOOGLE_DRIVE_API_KEY = os.getenv("GOOGLE_DRIVE_API_KEY", "").strip()
SESSION_COOKIE_NAME = "fotona_session"
SESSION_MAX_AGE = 60 * 60 * 24 * 7  # 7 hari
