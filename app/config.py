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

# OpenCode runs as a separately authenticated local service. Credentials stay server-side.
OPENCODE_BASE_URL = os.getenv("OPENCODE_BASE_URL", "").rstrip("/")
OPENCODE_USERNAME = os.getenv("OPENCODE_USERNAME", "opencode")
OPENCODE_PASSWORD = os.getenv("OPENCODE_PASSWORD", "")
OPENCODE_MODEL = os.getenv("OPENCODE_MODEL", "")
OPENCODE_AGENT = os.getenv("OPENCODE_AGENT", "evidence-decision")
OPENCODE_DIRECTORY = os.getenv("OPENCODE_DIRECTORY", str(ROOT / "data" / "opencode-workspace"))
OPENCODE_TIMEOUT = float(os.getenv("OPENCODE_TIMEOUT", "120"))
OPENCODE_CONFIGURED = bool(OPENCODE_BASE_URL)
