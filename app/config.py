import os
from pathlib import Path
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[1]
load_dotenv(ROOT / ".env")

APP_HOST = os.getenv("APP_HOST", "127.0.0.1")
APP_PORT = int(os.getenv("APP_PORT", "8765"))
DATABASE_PATH = Path(os.getenv("DATABASE_PATH", "./data/evidence_agent.db"))
MAX_AGENT_TURNS = int(os.getenv("MAX_AGENT_TURNS", "18"))
OPENAI_BASE_URL = os.getenv("OPENAI_BASE_URL", "https://api.openai.com/v1").rstrip("/")
OPENAI_API_KEY = os.getenv("OPENAI_API_KEY", "")
OPENAI_MODEL = os.getenv("OPENAI_MODEL", "")
LLM_CONFIGURED = bool(OPENAI_API_KEY and OPENAI_MODEL)
