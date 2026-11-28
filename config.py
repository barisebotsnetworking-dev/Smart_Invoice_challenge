"""Environment-driven configuration. Every value has a default, so an empty .env works."""
import os
import secrets
from decimal import Decimal, InvalidOperation
from pathlib import Path

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent
load_dotenv(BASE_DIR / ".env")


def _int(name: str, default: int) -> int:
    try:
        return int(os.getenv(name, "").strip() or default)
    except ValueError:
        return default


def _decimal(name: str, default: str) -> Decimal:
    try:
        return Decimal(os.getenv(name, "").strip() or default)
    except InvalidOperation:
        return Decimal(default)


class Config:
    # Random per-boot fallback: sessions reset on restart unless SECRET_KEY is set.
    SECRET_KEY = os.getenv("SECRET_KEY") or secrets.token_hex(32)

    # local (default) | gemini | auto (gemini only if GEMINI_API_KEY is present)
    EXTRACTION_ENGINE = (os.getenv("EXTRACTION_ENGINE") or "local").strip().lower()
    GEMINI_API_KEY = (os.getenv("GEMINI_API_KEY") or "").strip()
    GEMINI_MODEL = (os.getenv("GEMINI_MODEL") or "gemini-3.8-flash").strip()
    DAILY_LIVE_CAP = _int("DAILY_LIVE_CAP", 50)      # Gemini engine only
    SESSION_LIVE_CAP = _int("SESSION_LIVE_CAP", 8)   # Gemini engine only

    PO_THRESHOLD = _decimal("PO_THRESHOLD", "500.00")
    STALE_DAYS = _int("STALE_DAYS", 180)

    # Local OCR: RapidOCR max_side_len. 1200 measured at ~270 MB peak; 2000 (library default) ~510 MB.
    OCR_MAX_SIDE_LEN = _int("OCR_MAX_SIDE_LEN", 1200)

    OCR_MAX_PAGES = _int("OCR_MAX_PAGES", 3)
    OCR_DEADLINE_SECONDS = _int("OCR_DEADLINE_SECONDS", 60)
    OCR_LOCK_WAIT_SECONDS = _int("OCR_LOCK_WAIT_SECONDS", 20)
    OCR_CONF_THRESHOLD = float(os.getenv("OCR_CONF_THRESHOLD", "").strip() or 0.80)
    MAX_RENDER_SIDE_PX = _int("MAX_RENDER_SIDE_PX", 2000)
    MAX_IMAGE_PIXELS = _int("MAX_IMAGE_PIXELS", 25_000_000)
    MAX_STORED_FILES = _int("MAX_STORED_FILES", 200)

    MAX_UPLOAD_BYTES = 10 * 1024 * 1024
    MAX_PAGES = 5
    MAX_CONTENT_LENGTH = 10 * 1024 * 1024 + 64 * 1024  # Flask hard limit; the gate still checks 10 MB exactly

    UPLOAD_RATE_PER_MIN = _int("UPLOAD_RATE_PER_MIN", 10)  # per IP: uploads and sample replays
    WRITE_RATE_PER_MIN = _int("WRITE_RATE_PER_MIN", 60)    # per IP: every other POST
    TRUST_PROXY = _int("TRUST_PROXY", 0)                   # 1 behind Render's proxy (ProxyFix, secure cookie)

    DATABASE_PATH = os.getenv("DATABASE_PATH") or str(BASE_DIR / "database" / "smartinvoice.db")
    UPLOAD_DIR = os.getenv("UPLOAD_DIR") or str(BASE_DIR / "uploads")
