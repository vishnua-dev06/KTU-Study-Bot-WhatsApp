import os
import sys
from pathlib import Path
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

load_dotenv(ROOT / ".env")

DATABASE_URL = os.getenv("DATABASE_URL", "")
MONGODB_DB_NAME = os.getenv("MONGODB_DB_NAME", "ktu_study_bot")
INTERNAL_API_TOKEN = os.getenv("INTERNAL_API_TOKEN", "")
ADMINS = {
    "".join(ch for ch in x.strip() if ch.isdigit())
    for x in os.getenv("WHATSAPP_ADMINS", "").split(",")
    if x.strip()
} - {""}
STORAGE_BACKEND = os.getenv("STORAGE_BACKEND", "local").strip().lower()
if STORAGE_BACKEND not in {"local", "gridfs"}:
    STORAGE_BACKEND = "local"
STORAGE_DIR = Path(os.getenv("STORAGE_DIR", str(ROOT / "storage"))).resolve()
MAX_UPLOAD_MB = int(os.getenv("MAX_UPLOAD_MB", "30"))
SESSION_TTL_HOURS = int(os.getenv("SESSION_TTL_HOURS", "24"))
RATE_LIMIT_MAX_REQUESTS = int(os.getenv("RATE_LIMIT_MAX_REQUESTS", "25"))
RATE_LIMIT_WINDOW_SECONDS = int(os.getenv("RATE_LIMIT_WINDOW_SECONDS", "60"))
LOG_LEVEL = os.getenv("LOG_LEVEL", "INFO").upper()
