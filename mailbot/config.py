import os
from pathlib import Path
from datetime import datetime, timedelta, timezone
from dotenv import load_dotenv

load_dotenv()
IST = timezone(timedelta(hours=5, minutes=30), "Asia/Kolkata")
def now():
    return datetime.now(IST)

def number(key, default):
    return max(1, int(os.getenv(key, default)))

HOST = os.getenv("IMAP_HOST", "mailstore.iitd.ac.in")
PORT = number("IMAP_PORT", 993)
legacy_db = Path("data/mailbox.db")
DB = os.getenv("DATABASE_PATH", str(legacy_db) if legacy_db.is_file() else "data/mailbot.db")
MODEL = os.getenv("EMBEDDING_MODEL", "sentence-transformers/all-MiniLM-L6-v2")
GEMINI = os.getenv("GEMINI_MODEL") or "gemini-3.5-flash-lite"
SIZE = min(240, number("CHUNK_SIZE", 180))
OVERLAP = min(SIZE-1, max(0, int(os.getenv("CHUNK_OVERLAP", 30))))
BATCH = number("EMBEDDING_BATCH_SIZE", 32)
TOP = number("RETRIEVAL_TOP_K", 8)
POOL = max(TOP, number("RETRIEVAL_CANDIDATES", 25))
RRF = number("RRF_K", 60)
CALLS = number("MAX_AGENT_TOOL_CALLS", 8)

