"""Qdrant client singleton + collection bootstrap.

Owns the one QdrantClient instance used by every indexer/retriever in
app/context/. Nothing outside this file should import QdrantClient
directly — always go through get_qdrant_client() (see docs/tasks.md
"Rules everyone must follow").
"""
import os
from functools import lru_cache

from qdrant_client import QdrantClient
from qdrant_client.models import Distance, VectorParams

from app.observability.logger import get_logger

logger = get_logger(__name__)

# RunwayAI's 5 RAG collections (see docs/summary.md "RAG Collections" table).
# This dict is the single source of truth for collection names + defaults —
# indexers and retrievers both import it instead of hardcoding strings.
#   top_k       -> default number of results to return for that collection
#   filter_key  -> the payload field retrieve() filters on for that collection
COLLECTIONS = {
    "user_requirements":       {"top_k": 10, "filter_key": "session_id"},
    "reference_architectures": {"top_k": 3,  "filter_key": "app_type"},
    "policies":                {"top_k": 10, "filter_key": "applicable_services"},
    "user_preferences":        {"top_k": 5,  "filter_key": "user_id"},
    "infra_patterns":          {"top_k": 3,  "filter_key": "app_type"},
}

VECTOR_SIZE = 1536  # output dimension of text-embedding-3-small (app/llm/factory.py get_embedder())


@lru_cache(maxsize=1)
def get_qdrant_client() -> QdrantClient:
    """Return the process-wide QdrantClient singleton.

    @lru_cache(maxsize=1) makes this function only actually run once per
    process — the first call builds the client and connects; every call
    after that (from any module) instantly returns the same cached object
    instead of opening a new connection. This is the "singleton" pattern
    docs/tasks.md P2-1 asks for, without a manual global + None check.
    """
    url = os.getenv("QDRANT_URL")
    api_key = os.getenv("QDRANT_API_KEY")
    if not url:
        raise RuntimeError("QDRANT_URL is not set — check your .env file")

    logger.info(f"Connecting to Qdrant at {url}")
    return QdrantClient(url=url, api_key=api_key)


def ensure_collections() -> None:
    """Create any of the 5 RAG collections that don't exist yet.

    Idempotent — safe to call every time the app starts. Existing
    collections are left completely untouched; only missing ones get
    created. Called once from app/main.py at session startup, before the
    orchestrator is built.
    """
    client = get_qdrant_client()

    # get_collections() lists every collection currently in the Qdrant
    # instance; we diff that against COLLECTIONS to find what's missing.
    existing = {c.name for c in client.get_collections().collections}

    for name in COLLECTIONS:
        if name in existing:
            logger.debug(f"Collection already exists, skipping: {name}")
            continue

        logger.info(f"Creating missing Qdrant collection: {name}")
        # cosine distance is the standard choice for OpenAI embeddings —
        # matches what docs/tasks.md P2-1 specifies (1536 dims, cosine).
        client.create_collection(
            collection_name=name,
            vectors_config=VectorParams(size=VECTOR_SIZE, distance=Distance.COSINE),
        )
