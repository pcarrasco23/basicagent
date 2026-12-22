"""Connection to the knowledge-base MCP server (kb_server/)."""
from collections.abc import AsyncIterator
from contextlib import AsyncExitStack, asynccontextmanager

from mcp import Client

from . import config


class KnowledgeBaseUnavailable(RuntimeError):
    pass


@asynccontextmanager
async def connect() -> AsyncIterator[Client]:
    """Open an MCP session to the knowledge-base server for the length of the block."""
    async with AsyncExitStack() as stack:
        try:
            client = await stack.enter_async_context(Client(config.KB_MCP_URL))
        except Exception as exc:
            raise KnowledgeBaseUnavailable(
                f"Can't reach the knowledge-base MCP server at {config.KB_MCP_URL}. "
                "Is it running? (cd kb_server && uv run python -m kb_server.server)"
            ) from exc
        yield client
