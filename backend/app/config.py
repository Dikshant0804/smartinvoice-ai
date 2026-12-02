"""Runtime configuration. Everything is overridable with environment variables (or a .env file)."""
import os
from pathlib import Path

from dotenv import load_dotenv

BACKEND_DIR = Path(__file__).resolve().parent.parent
PROJECT_DIR = BACKEND_DIR.parent
load_dotenv(PROJECT_DIR / ".env")
load_dotenv(BACKEND_DIR / ".env")

DATA_DIR = Path(os.getenv("DATA_DIR", BACKEND_DIR / "data"))
UPLOAD_DIR = DATA_DIR / "uploads"
SAMPLES_DIR = BACKEND_DIR / "samples"
FRONTEND_DIST = Path(os.getenv("FRONTEND_DIST", PROJECT_DIR / "frontend" / "dist"))
UPLOAD_DIR.mkdir(parents=True, exist_ok=True)

# --- AI extraction -------------------------------------------------------------
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY") or ""
# "gemini-flash-latest" is Google's alias that always points at the newest Flash model.
GEMINI_MODEL = os.getenv("GEMINI_MODEL", "gemini-flash-latest")
GEMINI_TIMEOUT_MS = int(os.getenv("GEMINI_TIMEOUT_MS", "60000"))

# --- Storage -------------------------------------------------------------------
MONGO_URI = os.getenv("MONGO_URI", "")
MONGO_DB = os.getenv("MONGO_DB", "smartinvoice")

# --- Business rules (AP policy) ------------------------------------------------
# An invoice may exceed the remaining PO balance by at most this % AND this absolute amount.
TOLERANCE_PCT = float(os.getenv("TOLERANCE_PCT", "2.0"))
TOLERANCE_ABS = float(os.getenv("TOLERANCE_ABS", "250"))
# Invoices older than this are flagged as stale.
MAX_INVOICE_AGE_DAYS = int(os.getenv("MAX_INVOICE_AGE_DAYS", "180"))
# Fuzzy duplicate: same vendor + same total within this many days, different invoice number.
FUZZY_DUP_WINDOW_DAYS = int(os.getenv("FUZZY_DUP_WINDOW_DAYS", "14"))
# Below this average OCR confidence a human must confirm the extracted values.
MIN_OCR_CONFIDENCE = float(os.getenv("MIN_OCR_CONFIDENCE", "0.80"))

# --- OCR -------------------------------------------------------------------------
# Threads for ONNX Runtime. -1 = all cores (fastest on a laptop). In a CPU-limited container
# (e.g. Render) use 1: extra threads only compete for the same small CPU quota.
OCR_THREADS = int(os.getenv("OCR_THREADS", "-1"))
# Longest side (pixels) a page is rendered at for OCR. Memory scales with image area:
# 2200 px (~200 DPI Letter) peaks ~610 MB; 1320 px (~120 DPI) ~350 MB with full accuracy on the
# samples. Use 1320 on a 512 MB instance.
OCR_MAX_SIDE = int(os.getenv("OCR_MAX_SIDE", "2200"))

# --- Demo pacing ----------------------------------------------------------------
# Small pause per stage so a human can follow the live run view. Set to 0 for max speed.
STAGE_DELAY = float(os.getenv("STAGE_DELAY", "0.45"))
MAX_UPLOAD_MB = int(os.getenv("MAX_UPLOAD_MB", "15"))
