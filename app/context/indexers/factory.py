"""Returns the upsert_chunks() function for whichever vector-store provider
is configured. Mirrors retrievers/factory.py — see that file for why this
indirection exists even though only "qdrant" is implemented today.
"""
from app.config import config
from app.observability.logger import get_logger

logger = get_logger(__name__)


def get_indexer():
    """Return the upsert_chunks(collection, chunks) function for the
    provider named in config.yaml's `rag.provider` key.

    Usage (from a skill file, e.g. ingest_requirements_doc):
        from app.context.indexers.factory import get_indexer
        upsert_chunks = get_indexer()
        upsert_chunks("user_requirements", [{"content": "...", "session_id": "abc"}])
    """
    provider = config["rag"]["provider"]
    logger.debug(f"Resolving indexer for provider: {provider}")

    if provider == "qdrant":
        from app.context.indexers.qdrant_indexer import upsert_chunks
        return upsert_chunks

    raise ValueError(f"Unsupported RAG provider: {provider}")
