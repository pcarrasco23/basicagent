"""Settings, read from environment variables (or a .env file in backend/)."""
import os

from dotenv import load_dotenv

load_dotenv()

REDIS_URL = os.getenv("REDIS_URL", "redis://localhost:6379/0")

# Anthropic (the SDK reads ANTHROPIC_API_KEY itself)
ANTHROPIC_MODEL = os.getenv("ANTHROPIC_MODEL", "claude-sonnet-5-5")
MAX_TOKENS = int(os.getenv("MAX_TOKENS", "2048"))
MAX_AGENT_TURNS = int(os.getenv("MAX_AGENT_TURNS", "6"))

# Chroma: set CHROMA_HOST to use the Chroma server; leave it empty for a local folder
CHROMA_HOST = os.getenv("CHROMA_HOST", "")
CHROMA_PORT = int(os.getenv("CHROMA_PORT", "8001"))
CHROMA_PATH = os.getenv("CHROMA_PATH", "./chroma_data")
CHROMA_COLLECTION = os.getenv("CHROMA_COLLECTION", "knowledge_base")

EVENT_TTL_S = 3600  # how long a job's event stream is kept in Redis
