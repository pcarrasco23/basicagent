"""Settings, read from environment variables (or a .env file in backend/)."""
import os
from typing import Literal

from dotenv import load_dotenv

load_dotenv()

REDIS_URL = os.getenv("REDIS_URL", "redis://localhost:6379/0")

# Anthropic (the SDK reads ANTHROPIC_API_KEY itself)
ANTHROPIC_MODEL = os.getenv("ANTHROPIC_MODEL", "claude-sonnet-5-5")

# Local model served by vLLM, which accepts the same Messages API requests as Anthropic
VLLM_BASE_URL = os.getenv("VLLM_BASE_URL", "http://127.0.0.1:8003")
VLLM_MODEL = os.getenv("VLLM_MODEL", "qwen3.5-9b")  # --served-model-name in docker-compose.yml

Provider = Literal["anthropic", "vllm"]  # who answers; chosen per question

MAX_TOKENS = int(os.getenv("MAX_TOKENS", "2048"))
# Earlier questions and answers sent along with a new one; the oldest are dropped past this
HISTORY_MAX_CHARS = int(os.getenv("HISTORY_MAX_CHARS", "24000"))  # roughly 6,000 tokens
MAX_AGENT_TURNS = int(os.getenv("MAX_AGENT_TURNS", "6"))
AGENT_TIMEOUT_S = int(os.getenv("AGENT_TIMEOUT_S", "300"))  # a whole agent run, all turns

# The knowledge-base MCP server (kb_server/), which owns ChromaDB
KB_MCP_URL = os.getenv("KB_MCP_URL", "http://127.0.0.1:8002/mcp")

EVENT_TTL_S = 3600  # how long a job's event stream is kept in Redis
