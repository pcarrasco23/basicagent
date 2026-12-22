"""ChromaDB knowledge base: chunking, ingestion and search."""
import chromadb
from chromadb.utils import embedding_functions

from . import config

_client = None
_collection = None


def get_embedding_function():
    """Local all-MiniLM-L6-v2 model (downloaded on first use, no API key).

    Swap this for e.g. embedding_functions.VoyageAIEmbeddingFunction for
    higher-quality embeddings. If you change it, re-ingest your documents.
    """
    return embedding_functions.DefaultEmbeddingFunction()


def get_client():
    """Create the client lazily so each Celery worker process gets its own."""
    global _client
    if _client is None:
        if config.CHROMA_HOST:
            _client = chromadb.HttpClient(host=config.CHROMA_HOST, port=config.CHROMA_PORT)
        else:
            _client = chromadb.PersistentClient(path=config.CHROMA_PATH)
    return _client


def get_collection():
    global _collection
    if _collection is None:
        _collection = get_client().get_or_create_collection(
            name=config.CHROMA_COLLECTION,
            embedding_function=get_embedding_function(),
            metadata={"hnsw:space": "cosine"},
        )
    return _collection


def chunk_text(text: str, size: int = 1000, overlap: int = 150) -> list[str]:
    """Split text into ~size-char chunks, preferring paragraph/sentence breaks."""
    text = text.strip()
    if len(text) <= size:
        return [text] if text else []

    chunks: list[str] = []
    start = 0
    while start < len(text):
        end = min(start + size, len(text))
        if end < len(text):
            cut = text.rfind("\n\n", start + size // 2, end)
            if cut == -1:
                cut = text.rfind(". ", start + size // 2, end)
            if cut != -1:
                end = cut + 1
        chunks.append(text[start:end].strip())
        if end >= len(text):
            break
        start = max(end - overlap, start + 1)
    return [c for c in chunks if c]


def reset() -> None:
    """Delete every document by dropping the collection; it is recreated on next use."""
    global _collection
    if config.CHROMA_COLLECTION in [c.name for c in get_client().list_collections()]:
        get_client().delete_collection(config.CHROMA_COLLECTION)
    _collection = None


def add_document(text: str, source: str) -> int:
    """Add (or replace) a document. Returns the number of chunks stored."""
    return add_chunks(chunk_text(text), source)


def add_chunks(chunks: list[str], source: str) -> int:
    """Store ready-made chunks for a source, replacing any it had. Returns the count."""
    col = get_collection()
    col.delete(where={"source": source})  # re-ingesting a source replaces it
    if chunks:
        col.add(
            ids=[f"{source}::{i}" for i in range(len(chunks))],
            documents=chunks,
            metadatas=[{"source": source, "chunk": i} for i in range(len(chunks))],
        )
    return len(chunks)


def search(query: str, n_results: int = 5) -> list[dict]:
    """Return the closest chunks as dicts: text, source, chunk, distance."""
    col = get_collection()
    count = col.count()
    if count == 0:
        return []
    res = col.query(query_texts=[query], n_results=min(n_results, count))
    return [
        {"text": doc, "source": meta["source"], "chunk": meta["chunk"], "distance": round(dist, 4)}
        for doc, meta, dist in zip(res["documents"][0], res["metadatas"][0], res["distances"][0])
    ]
