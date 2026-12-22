"""Settings, read from environment variables (or a .env file in kb_server/)."""
import os

from dotenv import load_dotenv

load_dotenv()

# Where this MCP server listens: http://KB_HOST:KB_PORT/mcp
KB_HOST = os.getenv("KB_HOST", "127.0.0.1")
KB_PORT = int(os.getenv("KB_PORT", "8002"))
# Extra Host headers to accept besides localhost, e.g. "kb-server:*" inside Docker.
# (Guards against DNS-rebinding attacks from web pages; comma-separated.)
KB_ALLOWED_HOSTS = [h.strip() for h in os.getenv("KB_ALLOWED_HOSTS", "").split(",") if h.strip()]

# Chroma: the docker-compose server by default. Set CHROMA_HOST= (empty) to use a local folder.
CHROMA_HOST = os.getenv("CHROMA_HOST", "localhost")
CHROMA_PORT = int(os.getenv("CHROMA_PORT", "8001"))
CHROMA_PATH = os.getenv("CHROMA_PATH", "./chroma_data")
CHROMA_COLLECTION = os.getenv("CHROMA_COLLECTION", "knowledge_base")
