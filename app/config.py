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
APP_ENV = os.getenv("APP_ENV", "development").strip().lower()
IS_PRODUCTION = APP_ENV in {"prod", "production"}

_raw_secret = os.getenv("SECRET_KEY", "").strip()
if not _raw_secret:
    if IS_PRODUCTION:
        raise RuntimeError("SECRET_KEY wajib diisi di environment saat APP_ENV=production.")
    _raw_secret = secrets.token_urlsafe(32)
    warnings.warn(
        "SECRET_KEY belum diset di .env; menggunakan random key sementara (sesi reset saat restart).",
        stacklevel=2,
    )
SECRET_KEY = _raw_secret

DATABASE_URL = os.getenv("DATABASE_URL", f"sqlite:///{(BASE_DIR / 'fotona.db').as_posix()}")
BASE_URL = os.getenv("BASE_URL", "http://127.0.0.1:8000").rstrip("/")
GOOGLE_DRIVE_API_KEY = os.getenv("GOOGLE_DRIVE_API_KEY", "").strip()
SESSION_COOKIE_NAME = "fotona_session"
SESSION_MAX_AGE = 60 * 60 * 24 * 7  # 7 hari

COOKIE_SECURE = os.getenv("COOKIE_SECURE", "true" if IS_PRODUCTION else "false").strip().lower() in {
    "1", "true", "yes", "on"
}
ALLOW_DEMO_PAYMENT = os.getenv(
    "ALLOW_DEMO_PAYMENT", "false" if IS_PRODUCTION else "true"
).strip().lower() in {"1", "true", "yes", "on"}

MAX_CACHE_FILES = max(50, int(os.getenv("MAX_CACHE_FILES", "500")))

# Pembayaran QRIS langsung (bank / e-wallet) & WhatsApp admin konfirmasi
QRIS_IMAGE_URL = os.getenv("QRIS_IMAGE_URL", "").strip()
ADMIN_WHATSAPP = os.getenv("ADMIN_WHATSAPP", "").strip()
