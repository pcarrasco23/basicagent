"""MCP server that owns the knowledge base (ChromaDB).

Run from kb_server/:  uv run python -m kb_server.server
Serves Streamable HTTP at http://127.0.0.1:8002/mcp (see config.py to change).
"""
from typing import Annotated

from mcp.server.mcpserver import MCPServer
from mcp.server.transport_security import TransportSecuritySettings
from pydantic import BaseModel, Field

from . import config, vectorstore

mcp = MCPServer(
    "knowledge-base",
    instructions="Search the user's knowledge base of documents, and add new documents to it.",
)


class Passage(BaseModel):
    source: str
    chunk: int
    text: str
    distance: float


class SearchResult(BaseModel):
    passages: list[Passage]


class DocumentAdded(BaseModel):
    source: str
    chunks: int


@mcp.tool()
def search_knowledge_base(
    query: Annotated[str, Field(description="What to search for.")],
    n_results: Annotated[
        int, Field(ge=1, le=10, description="How many passages to return (default 5).")
    ] = 5,
) -> SearchResult:
    """Semantic search over the user's knowledge base. Returns the most relevant text
    passages with their source names. Use short, specific queries."""
    return SearchResult(passages=[Passage(**h) for h in vectorstore.search(query, n_results)])


@mcp.tool()
def add_document(
    text: Annotated[str, Field(min_length=1, description="The document's full text.")],
    source: Annotated[
        str, Field(min_length=1, max_length=200, description="A name, e.g. a filename.")
    ],
) -> DocumentAdded:
    """Add a document to the knowledge base, replacing any document with the same source."""
    return DocumentAdded(source=source, chunks=vectorstore.add_document(text, source))


def _transport_security() -> TransportSecuritySettings:
    """Accept localhost plus KB_ALLOWED_HOSTS. Set explicitly because the SDK only turns
    this protection on by itself when bound to localhost, and Docker binds to 0.0.0.0."""
    local = ["127.0.0.1:*", "localhost:*", "[::1]:*"]
    return TransportSecuritySettings(
        enable_dns_rebinding_protection=True,
        allowed_hosts=local + config.KB_ALLOWED_HOSTS,
        allowed_origins=[f"http://{h}" for h in local + config.KB_ALLOWED_HOSTS],
    )


if __name__ == "__main__":
    mcp.run(
        "streamable-http",
        host=config.KB_HOST,
        port=config.KB_PORT,
        transport_security=_transport_security(),
    )
